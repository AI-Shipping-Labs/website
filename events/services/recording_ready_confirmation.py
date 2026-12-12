"""Confirm recording-ready host delivery and queue its DataOps evidence."""

from django.utils import timezone


def _host_campaign_completion(event):
    from email_app.services.relay_campaigns import RelayCampaignError, get_native_campaign_stats
    from events.services.recording_ready_notification import resolve_recording_ready_recipients

    delivery_id = f'event-recording-ready-{event.pk}'
    try:
        stats = get_native_campaign_stats(delivery_id, allow_not_found=True)
    except RelayCampaignError:
        return None
    if not stats:
        return None
    expected = len(resolve_recording_ready_recipients(event))
    sent_count = stats.get('sent_count', 0)
    if expected > 0 and sent_count >= expected and stats.get('pending_count', 0) == 0:
        return delivery_id, {'recording_s3_url': event.recording_s3_url, 'host_email_sent_count': sent_count}
    return None


def refresh_host_notice(event_id):
    from django.db import transaction

    from email_app.models import EmailLog
    from events.models import Event
    from events.services.dataops_completion import RECORDING_READY, enqueue_completion
    from events.services.recording_ready_notification import EMAIL_TYPE, notify_recording_ready

    event = Event.objects.get(pk=event_id)
    if not event.recording_s3_url or event.recording_ready_completed_at:
        return
    if not EmailLog.objects.filter(event=event, email_type=EMAIL_TYPE).exists():
        notify_recording_ready(event)
    completion = _host_campaign_completion(event)
    if completion is None:
        return
    delivery_id, manifest = completion
    now = timezone.now()
    with transaction.atomic():
        changed = Event.objects.filter(
            pk=event_id, recording_ready_completed_at__isnull=True, recording_s3_url=event.recording_s3_url,
        ).update(recording_ready_completed_at=now, updated_at=now)
        if changed:
            enqueue_completion(event, RECORDING_READY, delivery_id, manifest)
