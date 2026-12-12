"""Event-audience workshop-ready broadcast service (issue #1118)."""

import logging

from django.db import transaction
from django.utils.html import strip_tags
from django.utils.text import Truncator

from email_app.relay_transactional import recipient_template_context
from email_app.services.relay_templates import relay_template_subject
from events.models import Event
from events.services.post_event_dedupe import followup_already_delivered
from events.services.post_event_mail import reserves_combined_attendee_mail
from events.services.relay_event_notice import (
    build_relay_recipient,
    submit_event_notice_campaign,
)
from events.services.workshop_ready_recipients import (
    relay_recipient_identity as _relay_recipient_identity,
)
from events.services.workshop_ready_recipients import (
    render_recipient_user as _render_user,
)
from events.services.workshop_ready_recipients import (
    resolve_workshop_ready_recipients,
)
from integrations.config import site_base_url
from notifications.models import EventReminderLog, Notification

logger = logging.getLogger(__name__)

EMAIL_TYPE = 'event_workshop_ready'
INTERVAL_WORKSHOP_READY = 'workshop_ready'


class WorkshopReadyNotReady(ValueError):
    """Raised when an event cannot send the workshop-ready broadcast yet."""


def assert_workshop_ready(event):
    """Return the linked published workshop or raise ``WorkshopReadyNotReady``."""
    workshop = getattr(event, 'workshop', None)
    if workshop is None:
        raise WorkshopReadyNotReady('A linked published workshop is required.')
    if workshop.status != 'published':
        raise WorkshopReadyNotReady('The linked workshop must be published first.')
    if not workshop.get_absolute_url():
        raise WorkshopReadyNotReady('The linked workshop needs a public URL.')
    return workshop


def notify_workshop_ready(event):
    """Send the workshop-ready broadcast to the event audience in one Relay request."""
    with transaction.atomic():
        locked_event = Event.objects.select_for_update().get(pk=event.pk)
        return _notify_workshop_ready(locked_event)


def _notify_workshop_ready(event):
    workshop = assert_workshop_ready(event)
    recipients = resolve_workshop_ready_recipients(event)

    results = []
    pending = []
    registrant_ids = set()
    if reserves_combined_attendee_mail(event):
        registrant_ids = set(event.registrations.values_list('user_id', flat=True))
    for recipient in recipients:
        if _already_sent(event, recipient):
            results.append(_recipient_result(recipient, 'already_sent'))
        elif getattr(recipient.user, 'pk', None) in registrant_ids:
            results.append(_recipient_result(recipient, 'skipped_combined_followup'))
        else:
            pending.append(recipient)

    if not pending:
        return _build_summary(event, workshop, results)

    base_context = _build_context(event, workshop)
    members, pending_meta = _render_workshop_ready(pending, base_context)
    return _submit_workshop_ready(event, workshop, members, pending_meta, base_context, results)


def _render_workshop_ready(pending, base_context):
    members = []
    pending_meta = []
    for recipient in pending:
        user = _render_user(recipient)
        member_ctx = recipient_template_context(user, base_context)
        identity = _relay_recipient_identity(recipient)
        members.append(build_relay_recipient(recipient.email, identity, member_ctx))
        pending_meta.append((
            recipient,
            identity,
            relay_template_subject(EMAIL_TYPE, member_ctx),
        ))

    return members, pending_meta


def _submit_workshop_ready(event, workshop, members, pending_meta, base_context, results):
    external_key = f'event-workshop-ready-{event.pk}'
    try:
        submit_event_notice_campaign(
            external_key=external_key,
            subject=pending_meta[0][2],
            template_key=EMAIL_TYPE,
            recipients=members,
            context=base_context,
            metadata={'event_id': event.pk, 'email_type': EMAIL_TYPE},
        )
    except Exception as exc:
        logger.exception(
            'Failed to submit %s batch for event %s',
            EMAIL_TYPE, event.pk,
        )
        for recipient, _identity, _subject in pending_meta:
            results.append(
                _recipient_result(
                    recipient,
                    'failed',
                    reason=exc.__class__.__name__,
                )
            )
        return _build_summary(event, workshop, results)

    for recipient, _identity, subject in pending_meta:
        results.append(
            _record_sent(event, workshop, recipient, _identity, subject, external_key)
        )

    return _build_summary(event, workshop, results)


def _record_sent(event, workshop, recipient, identity, subject, message_id):
    dedupe_key = f'{EMAIL_TYPE}:{event.pk}:{identity}'
    with transaction.atomic():
        if _already_sent(event, recipient):
            return _recipient_result(recipient, 'already_sent')

        from email_app.models import EmailLog

        email_log, created = EmailLog.objects.get_or_create(
            dedupe_key=dedupe_key,
            defaults={
                'event': event,
                'user': recipient.user,
                'recipient_email': recipient.email,
                'email_type': EMAIL_TYPE,
                'subject': subject,
                'ses_message_id': message_id,
            },
        )
        if not created:
            return _recipient_result(recipient, 'already_sent')
        notification = None
        if recipient.user is not None:
            EventReminderLog.objects.get_or_create(
                event=event,
                user=recipient.user,
                interval=INTERVAL_WORKSHOP_READY,
            )
            notification = Notification.objects.create(
                user=recipient.user,
                title=f'Workshop ready: {workshop.title}',
                body=f'The workshop write-up for {event.title} is ready.',
                url=workshop.get_absolute_url(),
                notification_type='announcement',
            )

    return _recipient_result(
        recipient,
        'sent',
        email_log_id=email_log.pk,
        notification_id=notification.pk if notification else None,
    )


def _already_sent(event, recipient):
    return followup_already_delivered(
        event.pk, getattr(recipient.user, "pk", None), recipient.email,
    )


def _build_context(event, workshop):
    base_url = site_base_url()
    return {
        'event_title': event.title,
        'workshop_title': workshop.title,
        'workshop_url': f'{base_url}{workshop.get_absolute_url()}',
        'event_url': f'{base_url}{event.get_absolute_url()}',
        'workshop_description': _workshop_excerpt(workshop),
    }


def _workshop_excerpt(workshop):
    source = workshop.description_html or workshop.description or ''
    text = strip_tags(source).strip()
    return Truncator(text).chars(320) if text else ''


def _recipient_result(
    recipient,
    status,
    *,
    reason='',
    email_log_id=None,
    notification_id=None,
):
    result = {
        'email': recipient.email,
        'source': recipient.source,
        'status': status,
        'email_only': recipient.email_only,
    }
    if recipient.user is not None:
        result['user_id'] = recipient.user.pk
    if reason:
        result['reason'] = reason
    if email_log_id:
        result['email_log_id'] = email_log_id
    if notification_id:
        result['notification_id'] = notification_id
    return result


def _build_summary(event, workshop, results):
    emailed = sum(1 for item in results if item['status'] == 'sent')
    notified = sum(
        1 for item in results
        if item['status'] == 'sent' and not item['email_only']
    )
    already_sent = sum(1 for item in results if item['status'] == 'already_sent')
    failed = sum(1 for item in results if item['status'] == 'failed')
    return {
        'event': {
            'id': event.pk,
            'slug': event.slug,
            'title': event.title,
        },
        'workshop': {
            'id': workshop.pk,
            'slug': workshop.slug,
            'title': workshop.title,
            'url': workshop.get_absolute_url(),
        },
        'emailed': emailed,
        'notified': notified,
        'already_sent': already_sent,
        'failed': failed,
        'results': results,
    }
