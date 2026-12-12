"""Publish DataOps evidence after Relay confirms the announcement was sent."""

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from email_app.services.relay_campaigns import RelayCampaignError, get_native_campaign_stats
from events.models import WorkshopAnnouncement
from events.services import dataops_release
from events.services.dataops_completion import ANNOUNCEMENT_SENT, _hash, record_completion
from events.services.dataops_completion_client import CompletionError, DataOpsCompletionClient
from events.services.recording_pipeline_alerts import deliver_pipeline_alert
from integrations.config import site_base_url


def _confirmed_sent_count(row):
    stats = get_native_campaign_stats(row.external_key, allow_not_found=True)
    if not stats or stats.get('pending_count') != 0:
        return None
    sent = stats['sent_count']
    if sent < row.recipients_count:
        raise CompletionError('Relay finished with fewer sends than expected')
    return sent


def _record_relay_receipt(row, sent_count):
    client = DataOpsCompletionClient(*dataops_release.connection_config())
    source_commit = getattr(row.workshop, 'source_commit', '')
    manifest = {
        'campaign_key': row.external_key,
        'workshop_id': row.workshop_id,
        'sent_count': sent_count,
        'workshop_commit': source_commit,
    }
    if row.sent_at:
        manifest['submitted_at'] = row.sent_at.isoformat()
    return record_completion(
        client, base_url=site_base_url(), event_id=row.event_id, stage=ANNOUNCEMENT_SENT,
        delivery_id=row.external_key, commit_sha=source_commit or settings.VERSION,
        manifest_hash=_hash(manifest),
        receipt_details=f'Sent recipients: {sent_count}\nRelay confirmation checked at: {timezone.now().isoformat()}',
    )


def _alert_once(row, error):
    if row.alerted_reason == 'evidence_failed':
        return
    if deliver_pipeline_alert(
        row.event, f'AISL workshop announcement evidence NOT written for event {row.event_id}',
        f'Campaign {row.external_key}: {error}. The announcement sweep will retry recording evidence.',
    ):
        row.alerted_reason = 'evidence_failed'
        row.save(update_fields=['alerted_reason', 'updated_at'])


@transaction.atomic
def write_dataops_evidence(announcement_id):
    """Retry the receipt without re-submitting the Relay campaign."""
    row = WorkshopAnnouncement.objects.select_for_update().filter(
        pk=announcement_id, status=WorkshopAnnouncement.STATUS_SENT, dataops_evidence_at__isnull=True,
        recipients_count__gt=0,
    ).first()
    if row is None:
        return False
    try:
        sent_count = _confirmed_sent_count(row)
        if sent_count is None:
            return False
        result = _record_relay_receipt(row, sent_count)
    except (CompletionError, RelayCampaignError, KeyError, TypeError, ValueError) as error:
        detail = 'Unable to verify the Relay or DataOps response'
        if isinstance(error, CompletionError):
            detail = str(error)
        _alert_once(row, detail)
        return False
    row.dataops_evidence_at = timezone.now()
    row.dataops_task_id = result['task_id']
    row.save(update_fields=['dataops_evidence_at', 'dataops_task_id', 'updated_at'])
    return True
