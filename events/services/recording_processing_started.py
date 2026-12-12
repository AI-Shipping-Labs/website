"""Notify event hosts of a confirmed native Hub start."""

import logging
from hashlib import sha256
from zoneinfo import ZoneInfo

from email_app.models import EmailLog
from email_app.relay_transactional import RelayTransactionalError, send_relay_transactional
from email_app.services.relay_templates import RelayTemplateError, relay_template_subject
from events.models import RecordingPreparation
from events.services.recording_pipeline_alerts import deliver_pipeline_alert
from events.services.recording_ready_notification import (
    recording_recipient_identity,
    resolve_recording_ready_recipients,
)
from integrations.config import site_base_url

EMAIL_TYPE = 'workshop_processing_started'
logger = logging.getLogger(__name__)


def queue_processing_started_notice(preparation):
    from jobs.tasks import async_task, build_task_name

    # The ORM broker writes on the same connection as the locked receipt.
    # Both rows commit together and the worker only sees a committed start.
    async_task(
        'events.services.recording_processing_started.send_processing_started_notice',
        preparation.pk,
        preparation.delivery_id,
        task_name=build_task_name('Email recording preparation start', f'event #{preparation.event_id}', 'Hub'),
    )


def send_processing_started_notice(preparation_id, delivery_id):
    preparation = RecordingPreparation.objects.select_related('event').filter(
        pk=preparation_id, delivery_id=delivery_id, started_at__isnull=False,
    ).first()
    if preparation is None:
        return
    event = preparation.event
    recipients = resolve_recording_ready_recipients(event, include_staff_fallback=False)
    context = _template_context(preparation)
    had_error = False
    for recipient in recipients:
        try:
            _send_to_host(preparation, recipient, context)
        except (RelayTemplateError, RelayTransactionalError) as error:
            had_error = True
            logger.warning('Processing started email failed for event %s (%s)', event.pk, error.code)
    if had_error:
        deliver_pipeline_alert(
            event,
            f'Recording preparation start email failed (event {event.pk})',
            f'Hub confirmed the start. Check Relay delivery for the host notice. Studio: {context["studio_url"]}',
        )
        # Django-Q retries this email job independently of preparation.
        raise RelayTransactionalError('processing_started_notice_failed')


def _template_context(preparation):
    event = preparation.event
    started = preparation.started_at.astimezone(ZoneInfo('Europe/Berlin'))
    return {
        'event_title': event.title,
        'zoom_recording': preparation.recording_uuid or event.recording_zoom_uuid or event.zoom_meeting_id,
        'started_at_berlin': started.strftime('%Y-%m-%d %H:%M:%S %Z (Europe/Berlin)'),
        'studio_url': f'{site_base_url()}{event.get_studio_edit_url()}',
    }


def _send_to_host(preparation, recipient, context):
    digest = sha256(preparation.delivery_id.encode()).hexdigest()
    key = f'{EMAIL_TYPE}:{preparation.event_id}:{digest}:{recording_recipient_identity(recipient)}'
    if EmailLog.objects.filter(dedupe_key=key).exists():
        return
    subject = relay_template_subject(EMAIL_TYPE, context)
    delivery = send_relay_transactional(
        recipient.email, EMAIL_TYPE, context,
        idempotency_key=key, safe_correlation=f'event-{preparation.event_id}',
    )
    EmailLog.objects.get_or_create(
        dedupe_key=key,
        defaults={
            'event_id': preparation.event_id,
            'user': recipient.user,
            'recipient_email': recipient.email,
            'email_type': EMAIL_TYPE,
            'subject': subject,
            'ses_message_id': delivery.message_id,
        },
    )
