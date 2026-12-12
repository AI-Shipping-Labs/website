"""Background tasks for the post-event follow-up email (issue #680).

Submits one transactional Relay batch with a stable key per recipient.
"""

from __future__ import annotations

from django.db import transaction

from email_app.relay_transactional import recipient_template_context
from email_app.services.relay_campaigns import submit_transient_list
from email_app.services.relay_templates import relay_template_subject
from events.models import Event
from events.services.post_event_attendees import eligible_followup_recipients
from events.services.post_event_mail import (
    build_followup_context,
    followup_readiness_error,
)

INTERVAL_FOLLOWUP = "followup"
FOLLOWUP_TEMPLATE = "post_event_followup"


def enqueue_post_event_followup(event_id):
    """Enqueue the post-event follow-up batch submission."""
    from jobs.tasks import async_task, build_task_name

    return async_task(
        "events.tasks.send_post_event_followup.send_post_event_followup_fanout",
        event_id,
        max_retries=3,
        task_name=build_task_name(
            "Send post-event follow-up",
            f"event #{event_id}",
            "post-event recap fan-out",
        ),
    )


def send_post_event_followup_fanout(event_id):
    """Submit all eligible post-event follow-ups as one transactional Relay batch."""
    from events.services.workshop_announcement import (  # noqa: PLC0415
        is_gated_workshop_release,
        run_workshop_announcement,
    )

    event = Event.objects.filter(pk=event_id).first()
    if event is not None and is_gated_workshop_release(event):
        # The checklist-gated release announcement is this event's one mail.
        return run_workshop_announcement(event_id)
    with transaction.atomic():
        event = Event.objects.select_for_update().filter(pk=event_id).first()
        if event is None:
            return {"status": "skipped", "reason": "missing_event", "event_id": event_id}
        reason = followup_readiness_error(event)
        if reason is not None:
            return {"status": "skipped", "reason": reason, "event_id": event_id}
        eligible = eligible_followup_recipients(event)
        if not eligible:
            return {"status": "skipped", "reason": "no_recipients", "event_id": event_id, "count": 0}
        _verify_recording_asset(event)
        return _submit_followup_batch(event, eligible)


def _verify_recording_asset(event):
    """Confirm the object the protected player will request exists and has bytes."""
    from jobs.tasks.recordings_s3 import extract_s3_key, get_recordings_s3_client, get_recordings_s3_config

    config = get_recordings_s3_config()
    key = extract_s3_key(event.recording_s3_url, config.bucket, config.region)
    metadata = get_recordings_s3_client(config).head_object(Bucket=config.bucket, Key=key)
    if not metadata.get("ContentLength"):
        raise ValueError(f"Protected recording for event #{event.pk} has no content")


def _submit_followup_batch(event, eligible):
    subject, members, base_context = _render_followup(event, eligible)
    external_key = f"event-followup-{event.pk}-combined"
    result = submit_transient_list(
        list_key=external_key,
        idempotency_key=external_key,
        name="Event recording and notes",
        template_key=FOLLOWUP_TEMPLATE,
        members=members,
        context=base_context,
        category="transactional",
    )
    confirmed = _confirmed_recipients(eligible, external_key, result)
    _record_followup_logs(event, confirmed, external_key, subject)
    return {
        "status": "submitted",
        "event_id": event.pk,
        "count": len(confirmed),
        "external_key": external_key,
    }


def _confirmed_recipients(eligible, external_key, result):
    if result.get("idempotency_key") != external_key or result.get("template_key") != FOLLOWUP_TEMPLATE:
        raise RuntimeError(f"Unexpected Relay receipt for {external_key}")
    skipped = set()
    for recipient in result["skipped"]:
        skipped.add(recipient["source_object_key"])
    if result["created_count"] + result["idempotent_replay_count"] != len(eligible):
        raise RuntimeError(f"Incomplete Relay receipt for {external_key}")
    confirmed = []
    for user in eligible:
        if f"user-{user.pk}" not in skipped:
            confirmed.append(user)
    return confirmed


def _render_followup(event, eligible):
    base_context = build_followup_context(event)
    members = []
    for user in eligible:
        members.append({
            "email": user.email,
            "source_object_key": f"user-{user.pk}",
            "metadata": recipient_template_context(user, {}),
        })
    subject = relay_template_subject(
        FOLLOWUP_TEMPLATE, recipient_template_context(eligible[0], base_context),
    )
    return subject, members, base_context


def _record_followup_logs(event, users, external_key: str, subject: str):
    from email_app.models import EmailLog
    from notifications.models import EventReminderLog

    EventReminderLog.objects.bulk_create(
        [EventReminderLog(event=event, user=user, interval=INTERVAL_FOLLOWUP) for user in users],
        ignore_conflicts=True,
    )
    for user in users:
        EmailLog.objects.get_or_create(
            dedupe_key=f"post_event_followup:{event.pk}:{user.pk}",
            defaults={
                "user": user,
                "event": event,
                "recipient_email": user.email,
                "email_type": "post_event_followup",
                "subject": subject,
                "ses_message_id": external_key,
            },
        )
