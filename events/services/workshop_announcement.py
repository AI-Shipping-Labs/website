"""Publication-triggered, checklist-gated workshop announcement (intake cbf4c034).

Requester (intake 1f596393 AC22): "the announcmenets should be send
automatically when we publish these things".

For a workshop occurrence that starts on or after ``AUTO_ANNOUNCE_START``:

1. Trigger: the workshops-content sync (or any later change) that leaves a
   published past event with its protected recording and its published
   linked workshop (the notes) schedules ``run_workshop_announcement``. A
   sweep every few minutes re-checks held, failed and unevidenced releases.
2. Gate: the DataOps release checklist for the workshop's Card must be done
   (``dataops_release.RELEASE_GATE_STEPS``). An unmet gate, or a DataOps
   that cannot answer, holds the send and alerts staff once per reason.
3. Send: one ``workshop_announcement`` Relay campaign to the registrants who
   can watch the recording and have not been mailed about this occurrence.
   It links only the canonical event page. It replaces the immediate
   attendee follow-up for these events, so each registrant gets one mail.
4. Exactly once: a ``WorkshopAnnouncement`` row per (event, kind) is claimed
   under the event row lock; Relay is idempotent on the campaign key.
5. Evidence: campaign key, recipient count and timestamp go to the
   ``announce-published-workshop`` DataOps Task; a failed send or a failed
   evidence write alerts staff.

Older occurrences keep the existing follow-up path; the 9 and 10 December
2026 releases were announced by hand (Relay campaigns 34 and 35).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from email_app.relay_transactional import recipient_template_context
from events.models import Event, WorkshopAnnouncement
from events.services import dataops_release
from events.services.post_event_attendees import eligible_followup_recipients
from events.services.post_event_mail import followup_readiness_error
from events.services.relay_event_notice import (
    build_relay_recipient,
    submit_event_notice_campaign,
)

logger = logging.getLogger(__name__)

TEMPLATE_KEY = 'workshop_announcement'
EMAIL_TYPE = 'workshop_announcement'
KIND = WorkshopAnnouncement.KIND_WORKSHOP_ANNOUNCEMENT
AUTO_ANNOUNCE_START = datetime(2026, 12, 12, tzinfo=UTC)
MAX_SEND_ATTEMPTS = 3
SWEEP_WINDOW_DAYS = 30
SWEEP_LIMIT = 50
ALERT_RECIPIENT = 'dev@dtcdev.click'


def external_key_for(event):
    return f'workshop-announcement-{event.pk}'


def _linked_workshop(event):
    return getattr(event, 'workshop', None)


def is_gated_workshop_release(event):
    """True for workshop occurrences whose release mail waits for the checklist."""
    if event is None or event.is_external or not event.start_datetime:
        return False
    if event.start_datetime < AUTO_ANNOUNCE_START:
        return False
    return event.kind == 'workshop' or _linked_workshop(event) is not None


# ---------------------------------------------------------------- triggers

def enqueue_workshop_announcement(event_id):
    from jobs.tasks import async_task, build_task_name  # noqa: PLC0415 - jobs imports events

    return async_task(
        'events.services.workshop_announcement.run_workshop_announcement',
        event_id,
        max_retries=0,
        task_name=build_task_name(
            'Send workshop release announcement',
            f'event #{event_id}',
            'checklist-gated',
        ),
    )


def sweep_workshop_announcements(now=None):
    """Re-check recent gated releases that are not sent and evidenced yet."""
    now = now or timezone.now()
    finished = (
        WorkshopAnnouncement.objects
        .filter(kind=KIND, status=WorkshopAnnouncement.STATUS_SENT, dataops_evidence_at__isnull=False)
        .values_list('event_id', flat=True)
    )
    candidates = (
        Event.objects
        .filter(
            start_datetime__gte=max(AUTO_ANNOUNCE_START, now - timedelta(days=SWEEP_WINDOW_DAYS)),
            start_datetime__lte=now,
            workshop__status='published',
            published=True,
        )
        .exclude(pk__in=finished)
        .order_by('start_datetime')
        .values_list('pk', flat=True)[:SWEEP_LIMIT]
    )
    results = []
    for event_id in list(candidates):
        try:
            results.append(run_workshop_announcement(event_id))
        except Exception:  # noqa: BLE001 - one event must not stop the sweep
            logger.exception('Workshop announcement sweep failed for event %s', event_id)
    return results


# ---------------------------------------------------------------- core

def run_workshop_announcement(event_id, *, gate_check=None, submit=None):
    """Send the gated announcement for ``event_id`` at most once.

    ``gate_check`` and ``submit`` exist for the no-send fixture; production
    uses the DataOps gate and the Relay campaign submit.
    """
    gate_check = gate_check or dataops_release.check_release_gate
    submit = submit or submit_event_notice_campaign
    with transaction.atomic():
        event = (
            Event.objects.select_for_update()
            .filter(pk=event_id)
            .first()
        )
        if event is None:
            return _result(event_id, 'skipped', reason='missing_event')
        if not is_gated_workshop_release(event):
            return _result(event_id, 'skipped', reason='not_gated_workshop_release')
        reason = followup_readiness_error(event)
        if reason is not None:
            return _result(event_id, 'skipped', reason=reason)

        row, _ = WorkshopAnnouncement.objects.select_for_update().get_or_create(
            event=event,
            kind=KIND,
            defaults={
                'status': WorkshopAnnouncement.STATUS_HELD,
                'workshop': _linked_workshop(event),
                'external_key': external_key_for(event),
            },
        )
        if row.status == WorkshopAnnouncement.STATUS_SENT:
            outcome = _result(event_id, 'already_sent', row=row)
        elif row.status == WorkshopAnnouncement.STATUS_FAILED and row.attempts >= MAX_SEND_ATTEMPTS:
            outcome = _result(event_id, 'failed', reason='max_attempts', row=row)
        else:
            outcome = _gate_and_send(event, row, gate_check, submit)

    if outcome['status'] in ('sent', 'already_sent'):
        write_dataops_evidence(outcome['announcement_id'])
    return outcome


def _gate_and_send(event, row, gate_check, submit):
    try:
        gate = gate_check(event)
    except dataops_release.DataOpsUnavailable as exc:
        gate = dataops_release.GateResult(False, f'dataops_unavailable: {exc}')
    row.gate_detail = gate.as_detail()
    if gate.announce_task_id:
        row.dataops_task_id = gate.announce_task_id
    if not gate.passed:
        return _hold(event, row, gate.reason)

    recipients = eligible_followup_recipients(event)
    row.status = WorkshopAnnouncement.STATUS_SENDING
    row.hold_reason = ''
    row.attempts += 1
    row.external_key = external_key_for(event)
    row.save()
    if not recipients:
        return _mark_sent(row, 0)

    context = announcement_context(event)
    subject = _subject(recipients[0], context)
    members = [
        build_relay_recipient(
            user.email,
            f'user:{user.pk}',
            recipient_template_context(user, context),
        )
        for user in recipients
    ]
    try:
        response = submit(
            external_key=row.external_key,
            subject=subject,
            template_key=TEMPLATE_KEY,
            recipients=members,
            context=context,
            metadata={'event_id': event.pk, 'email_type': EMAIL_TYPE, 'announcement_id': row.pk},
        )
    except Exception as exc:  # noqa: BLE001 - recorded, alerted, retried by the sweep
        logger.exception('Workshop announcement submit failed for event %s', event.pk)
        row.status = WorkshopAnnouncement.STATUS_FAILED
        row.last_error = f'{type(exc).__name__}: {exc}'[:2000]
        row.save()
        _alert(
            f'AISL workshop announcement FAILED for event {event.pk}',
            f'{event.title}\ncampaign: {row.external_key}\nattempt: {row.attempts}/{MAX_SEND_ATTEMPTS}\n'
            f'error: {row.last_error}\nThe sweep retries safely (Relay is idempotent on the campaign key).',
        )
        return _result(event.pk, 'failed', reason=row.last_error, row=row)

    _record_email_logs(event, recipients, row.external_key, subject)
    count = _receipt_count(response, len(recipients))
    return _mark_sent(row, count)


def _receipt_count(response, fallback):
    response = response or {}
    campaign = response.get('campaign') or {}
    for value in (response.get('recipient_count'), campaign.get('recipient_count')):
        if isinstance(value, int):
            return value
    return fallback


def _mark_sent(row, count):
    row.status = WorkshopAnnouncement.STATUS_SENT
    row.recipients_count = count
    row.sent_at = timezone.now()
    row.last_error = ''
    row.save()
    return _result(row.event_id, 'sent', row=row)


def _hold(event, row, reason):
    row.status = WorkshopAnnouncement.STATUS_HELD
    row.hold_reason = reason[:300]
    alert_key = reason.split(':', 1)[0][:300]
    if row.alerted_reason != alert_key:
        row.alerted_reason = alert_key
        _alert(
            f'AISL workshop announcement HELD for event {event.pk}: {alert_key}',
            f'{event.title}\nreason: {reason}\n'
            'The workshop is published but its DataOps release checklist is not complete '
            '(or DataOps could not be asked), so the announcement was not sent. '
            'Finish the checklist in DataOps; the sweep sends it automatically within minutes.',
        )
    row.save()
    return _result(event.pk, 'held', reason=reason, row=row)


def _subject(user, context):
    from email_app.services.relay_templates import relay_template_subject  # noqa: PLC0415

    try:
        return relay_template_subject(TEMPLATE_KEY, recipient_template_context(user, context))
    except Exception:  # noqa: BLE001 - the subject is a label; Relay renders the real one
        return f'New workshop: {context["workshop_title"]}'


def _record_email_logs(event, users, external_key, subject):
    from email_app.models import EmailLog  # noqa: PLC0415

    for user in users:
        EmailLog.objects.get_or_create(
            dedupe_key=f'{EMAIL_TYPE}:{event.pk}:{user.pk}',
            defaults={
                'user': user,
                'event': event,
                'recipient_email': user.email,
                'email_type': EMAIL_TYPE,
                'subject': subject[:255],
                'ses_message_id': external_key,
            },
        )


def announcement_context(event):
    """The ``workshop_announcement`` context: one link, the canonical event page."""
    from email_app.hooks import workshop_announcement_context  # noqa: PLC0415
    from integrations.config import site_base_url  # noqa: PLC0415

    context = workshop_announcement_context(_linked_workshop(event))
    context['site_url'] = site_base_url().rstrip('/')
    return context


# ---------------------------------------------------------------- evidence

def evidence_note(row):
    sent_at = row.sent_at.astimezone(UTC).strftime('%Y-%m-%d %H:%M:%S UTC') if row.sent_at else 'unknown'
    campaign = row.external_key or 'none (no eligible recipients)'
    return (
        f'AISL automatic workshop announcement sent. Campaign: {campaign}. '
        f'Recipients: {row.recipients_count}. Sent at: {sent_at}. '
        f'AISL event {row.event_id}, template {TEMPLATE_KEY}, ledger row {row.pk}. '
        'Exactly once per event; retries replay the same campaign.'
    )


def write_dataops_evidence(announcement_id):
    """Write the delivery receipt to the announce-published-workshop Task once.

    The row lock makes concurrent callers (racing workers, the sweep) write
    the note at most once.
    """
    with transaction.atomic():
        row = WorkshopAnnouncement.objects.select_for_update().filter(pk=announcement_id).first()
        if row is None or row.status != WorkshopAnnouncement.STATUS_SENT or row.dataops_evidence_at:
            return False
        try:
            if not row.dataops_task_id:
                raise dataops_release.DataOpsUnavailable('no announce-published-workshop Task on the Card')
            dataops_release.add_task_note(row.dataops_task_id, evidence_note(row))
        except Exception as exc:  # noqa: BLE001 - alert once, the sweep retries
            logger.warning('DataOps evidence write failed for announcement %s: %s', row.pk, exc)
            if row.alerted_reason != 'evidence_failed':
                row.alerted_reason = 'evidence_failed'
                row.save(update_fields=['alerted_reason', 'updated_at'])
                _alert(
                    f'AISL workshop announcement evidence NOT written for event {row.event_id}',
                    f'{evidence_note(row)}\nerror: {type(exc).__name__}: {exc}\n'
                    'Add this receipt to the announce-published-workshop Task by hand if it persists.',
                )
            return False
        row.dataops_evidence_at = timezone.now()
        row.save(update_fields=['dataops_evidence_at', 'updated_at'])
        return True


# ---------------------------------------------------------------- alerts

def _alert(subject, body):
    """Staff Slack alert channel plus the dev mailbox; never raises."""
    delivered = False
    try:
        from community.slack_config import slack_api_enabled  # noqa: PLC0415
        from notifications.services.staff_slack import (  # noqa: PLC0415
            escape_slack_text,
            message_payload,
            mrkdwn,
            post_staff_slack_message,
            staff_alert_channel_id,
        )

        channel_id = staff_alert_channel_id() if slack_api_enabled() else None
        if channel_id:
            text = f'*{escape_slack_text(subject)}*\n{escape_slack_text(body)}'
            delivered = post_staff_slack_message(
                channel_id, message_payload(text, [{'type': 'section', 'text': mrkdwn(text)}]),
            ).ok
    except Exception:  # noqa: BLE001
        logger.exception('Slack alert for workshop announcement failed')
    try:
        delivered = bool(send_mail(subject[:200], body, None, [ALERT_RECIPIENT])) or delivered
    except Exception:  # noqa: BLE001
        logger.exception('Email alert for workshop announcement failed')
    if not delivered:
        logger.critical('Every alert route failed: %s', subject)
    return delivered


def _result(event_id, status, *, reason='', row=None):
    result = {'event_id': event_id, 'status': status}
    if reason:
        result['reason'] = reason
    if row is not None:
        result.update({
            'announcement_id': row.pk,
            'external_key': row.external_key,
            'recipients_count': row.recipients_count,
            'sent_at': row.sent_at.isoformat() if row.sent_at else None,
        })
    return result
