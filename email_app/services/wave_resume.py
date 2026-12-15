"""Resume a failed verification upload under its original Relay key."""

from django.db import transaction

from email_app.models import CampaignDelivery, CampaignWave, EmailCampaign, EmailLog
from email_app.services.campaign_resume import (
    CampaignResumeConflict,
    CampaignResumeResult,
    _mark_campaign_resuming,
)
from email_app.services.relay_campaigns import RelayCampaignError, get_native_campaign_stats
from email_app.tasks.campaign_delivery_recovery import live_batch_delivery_ids


def _released_wave(campaign, key):
    waves = list(campaign.waves.select_for_update())
    if (
        campaign.status != "needs_attention"
        or campaign.relay_campaign_state not in {"failed", "timed_out"}
        or campaign.audience_verification != "unverified_only"
        or not campaign.verify_deadline_days
        or not campaign.audience_snapshotted_at
        or campaign.relay_campaign_key != key
        or campaign.relay_campaign_keys != [key]
        or len(waves) != 1
        or waves[0].number != 1
        or not waves[0].released_at
        or waves[0].state != CampaignWave.State.SENDING
        or waves[0].relay_campaign_key != key
        or waves[0].relay_campaign_stats is not None
        or campaign.relay_campaign_stats is not None
        or campaign.sent_count
        or EmailLog.objects.filter(campaign=campaign).exists()
    ):
        raise CampaignResumeConflict(
            "Only an unqueued verification wave can resume.", code="campaign_waves_unsupported",
        )
    return waves[0]


def _pending_ids(campaign, wave):
    deliveries = list(campaign.deliveries.select_for_update().order_by("pk"))
    ids = []
    for delivery in deliveries:
        if delivery.wave_id != wave.pk or delivery.state != CampaignDelivery.State.PENDING or delivery.email_log_id or delivery.ses_message_id:
            raise CampaignResumeConflict("Wave is not entirely pending.", code="deliveries_not_pending")
        ids.append(delivery.pk)
    if not ids or set(ids) & live_batch_delivery_ids():
        raise CampaignResumeConflict("No idle pending wave.", code="campaign_resume_in_progress")
    return ids


def _require_absent(key):
    try:
        stats = get_native_campaign_stats(key, allow_not_found=True)
    except RelayCampaignError as exc:
        raise CampaignResumeConflict("Cannot verify Relay state.", code="relay_unavailable") from exc
    if stats is not None:
        raise CampaignResumeConflict("Relay already has this wave.", code="external_stats_present")


def resume_wave(campaign_id, source):
    from jobs.tasks import async_task, build_task_name

    key = f"aishl-campaign-{campaign_id}-wave-1"
    _require_absent(key)
    with transaction.atomic():
        campaign = EmailCampaign.objects.select_for_update().get(pk=campaign_id)
        wave = _released_wave(campaign, key)
        delivery_ids = _pending_ids(campaign, wave)
        _mark_campaign_resuming(campaign, key)

        task_id = async_task(
            "email_app.tasks.send_campaign.send_campaign_batch",
            campaign.pk,
            delivery_ids=delivery_ids,
            wave_id=wave.pk,
            task_name=build_task_name("Resume campaign wave", f"#{campaign.pk} wave 1", source),
        )

        return CampaignResumeResult(
            campaign=campaign,
            pending_count=len(delivery_ids),
            external_key=key,
            task_id=task_id,
        )
