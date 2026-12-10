"""Background tasks for the post-event follow-up email (issue #680).

Submits all eligible post-event follow-up notices as ONE Relay campaign
so Relay owns pacing, retries, and deduplication.

Unsubscribed users still receive the follow-up — the message is
transactional (the recipient registered for this event).
"""

from __future__ import annotations

import logging

from django.db import transaction

from email_app.relay_transactional import recipient_template_context
from email_app.services.relay_templates import relay_template_subject
from events.models import Event, EventRegistration
from events.services.event_audience import email_skip_status
from events.services.post_event_mail import (
    build_followup_context,
    followup_readiness_error,
    is_recording_followup_ready,
)
from events.services.relay_event_notice import (
    build_relay_recipient,
    submit_event_notice_campaign,
)

logger = logging.getLogger(__name__)

INTERVAL_FOLLOWUP = "followup"


def enqueue_post_event_followup(event_id):
    """Enqueue the post-event follow-up campaign submission."""
    from jobs.tasks import async_task, build_task_name

    return async_task(
        "events.tasks.send_post_event_followup.send_post_event_followup_fanout",
        event_id,
        task_name=build_task_name(
            "Send post-event follow-up",
            f"event #{event_id}",
            "post-event recap fan-out",
        ),
    )


def maybe_enqueue_post_event_followup(event, *, was_ready):
    """Queue the automatic recording notice on a not-ready -> ready transition."""
    from notifications.models import EventReminderLog

    if was_ready:
        return False
    if not is_recording_followup_ready(event):
        return False
    already_sent = EventReminderLog.objects.filter(
        event_id=event.pk,
        interval=INTERVAL_FOLLOWUP,
    ).exists()
    if already_sent:
        return False
    event_id = event.pk
    transaction.on_commit(lambda: enqueue_post_event_followup(event_id))
    return True


def _eligible_followup_recipients(event):
    """Return active, unsuppressed, not-yet-sent registrants for this occurrence."""
    from notifications.models import EventReminderLog

    already_sent_ids = set(
        EventReminderLog.objects.filter(event=event, interval=INTERVAL_FOLLOWUP)
        .values_list("user_id", flat=True),
    )
    registrations = (
        EventRegistration.objects.filter(event=event)
        .select_related("user")
        .order_by("user_id")
    )
    eligible = []
    seen_ids = set()
    for reg in registrations:
        user = reg.user
        if user.pk in seen_ids or user.pk in already_sent_ids:
            continue
        if not user.is_active:
            continue
        if email_skip_status(user, signed_up=True):
            continue
        seen_ids.add(user.pk)
        eligible.append(user)
    return eligible


def send_post_event_followup_fanout(event_id):
    """Submit all eligible post-event follow-ups as one Relay campaign."""
    event = Event.objects.filter(pk=event_id).first()
    if event is None:
        logger.warning("send_post_event_followup_fanout: event %s no longer exists", event_id)
        return {"status": "skipped", "reason": "missing_event", "event_id": event_id}

    reason = followup_readiness_error(event)
    if reason is not None:
        logger.warning(
            "send_post_event_followup_fanout: event %s skipped (%s)",
            event_id,
            reason,
        )
        return {"status": "skipped", "reason": reason, "event_id": event_id}

    eligible = _eligible_followup_recipients(event)
    if not eligible:
        return {"status": "skipped", "reason": "no_recipients", "event_id": event_id, "count": 0}

    return _submit_followup_campaign(event, eligible)


def _submit_followup_campaign(event, eligible):
    base_context = build_followup_context(event)
    recipients = [
        build_relay_recipient(
            user.email,
            f"user-{user.pk}",
            recipient_template_context(user, base_context),
        )
        for user in eligible
    ]
    external_key = f"event-followup-{event.pk}"
    subject = relay_template_subject(
        "post_event_followup",
        recipient_template_context(eligible[0], base_context),
    )
    submit_event_notice_campaign(
        external_key=external_key,
        subject=subject,
        template_key="post_event_followup",
        recipients=recipients,
        context=base_context,
        metadata={"event_id": event.pk, "email_type": "post_event_followup"},
    )
    _record_followup_logs(event, eligible, external_key, subject)
    logger.info(
        'Submitted post-event follow-up campaign %s for event "%s" (%d recipients)',
        external_key, event.title, len(eligible),
    )
    return {
        "status": "submitted",
        "event_id": event.pk,
        "count": len(eligible),
        "external_key": external_key,
    }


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
