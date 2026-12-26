"""Reconcile current authoritative Cohort 5 purchases against durable delivery."""

from collections import Counter
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from accounts.services.email_resolution import resolve_user_by_email
from integrations.config import get_config, is_enabled
from integrations.meta.config import email_suppressed, get_meta_config, member_suppressed
from integrations.meta.roster_input import aware_datetime
from integrations.meta.roster_store import SNAPSHOT_ID, current_roster, source_status
from integrations.meta.transport import hashed_email, hashed_external_id, send_event
from integrations.models.meta_registration import MetaAttribution
from integrations.models.meta_roster import (
    MetaPaidRosterEntry,
    MetaPaidRosterSnapshot,
    MetaPurchaseDelivery,
)

EVENT_MAX_AGE = timedelta(days=7)
# Allow for transport time within Meta's documented 48-hour event ID window.
RETRY_LIMIT = timedelta(hours=47)


def reconcile_meta_purchases():
    """Scheduled cohort diff with a PII-free result in Django-Q task history."""
    source, event_ids = current_roster()
    blocked, _, _ = _purchase_config()
    result = {"status": source, "source_status": source, "candidates": len(event_ids)}
    if blocked:
        result.update(status="blocked", reason=blocked)
    if source != "ready" or blocked:
        return result

    counts = Counter()
    for event_id in event_ids:
        outcome = _record_attempt(event_id)
        if outcome == "attempt":
            outcome = _dispatch_event(event_id)
        counts[outcome] += 1
    result.update(counts)
    result["status"] = _run_status(counts)
    return result


def _run_status(counts):
    if counts["failed"] or counts["retry_expired"]:
        return "failed"
    if counts["blocked"] or counts["source_changed"] or counts["dataset_changed"]:
        return "blocked"
    if counts["sent"]:
        return "sent"
    if counts["intercepted"]:
        return "intercepted"
    return "no_new_eligible"


def _purchase_config():
    if not is_enabled("META_PURCHASE_ENABLED"):
        return "purchase_disabled", None, None
    boundary = aware_datetime(str(get_config("META_PURCHASE_ACTIVATED_AT", "") or "").strip())
    if boundary is None or boundary > timezone.now():
        return "missing_activation_boundary", None, None
    config = get_meta_config()
    if config is None:
        return "configuration_or_privacy_gate", None, None
    if config.test_event_code:
        return "test_event_code_configured", None, None
    return "", boundary, config


def _current_entry(event_id):
    snapshot = MetaPaidRosterSnapshot.objects.select_for_update().filter(pk=SNAPSHOT_ID).first()
    if source_status(snapshot) != "ready":
        return None
    return MetaPaidRosterEntry.objects.select_for_update().filter(snapshot=snapshot, event_id=event_id).first()


def _absent_entry_status(event_id):
    if MetaPurchaseDelivery.objects.filter(pk=event_id, accepted_at__isnull=False).exists():
        return "already_sent"
    return "source_changed"


def _enrollment_gate(entry, boundary):
    if entry.enrolled_at < boundary:
        return "before_activation"
    if timezone.now() - entry.enrolled_at >= EVENT_MAX_AGE:
        return "event_too_old"
    return ""


@transaction.atomic
def _record_attempt(event_id):
    entry = _current_entry(event_id)
    if entry is None:
        return _absent_entry_status(event_id)
    blocked, boundary, config = _purchase_config()
    if blocked:
        return "blocked"
    skipped = _enrollment_gate(entry, boundary)
    if skipped:
        return skipped
    if not config.intercepted:
        # Keep the first attempt timestamp even if the worker dies after Meta receives it.
        delivery, _ = MetaPurchaseDelivery.objects.get_or_create(event_id=event_id)
        if delivery.first_attempted_at is None:
            delivery.dataset_id = config.dataset_id
            delivery.first_attempted_at = timezone.now()
            delivery.save(update_fields=["dataset_id", "first_attempted_at"])
    return "attempt"


@transaction.atomic
def _dispatch_event(event_id):
    entry = _current_entry(event_id)
    if entry is None:
        return _absent_entry_status(event_id)
    blocked, boundary, config = _purchase_config()
    if blocked:
        return "blocked"
    skipped = _enrollment_gate(entry, boundary)
    if skipped:
        return skipped
    event = _purchase_event(entry, config)
    if event is None:
        entry.delete()
        return "suppressed"
    if config.intercepted:
        return _send_intercepted_purchase(event_id, event, config)
    return _send_live_purchase(event_id, event, config, entry)


def _send_intercepted_purchase(event_id, event, config):
    delivery, _ = MetaPurchaseDelivery.objects.get_or_create(event_id=event_id)
    if delivery.intercepted_at is not None:
        return "already_intercepted"
    if not send_event(event, config):
        return "failed"
    delivery.intercepted_at = timezone.now()
    delivery.save(update_fields=["intercepted_at"])
    return "intercepted"


def _send_live_purchase(event_id, event, config, entry):
    delivery = MetaPurchaseDelivery.objects.filter(pk=event_id).first()
    if delivery is None or delivery.first_attempted_at is None:
        return "blocked"
    if delivery.accepted_at is not None:
        return "already_sent"
    if delivery.dataset_id != config.dataset_id:
        return "dataset_changed"
    if timezone.now() - delivery.first_attempted_at >= RETRY_LIMIT:
        return "retry_expired"
    if not send_event(event, config):
        return "failed"
    delivery.accepted_at = timezone.now()
    delivery.save(update_fields=["accepted_at"])
    entry.delete()
    return "sent"


def _purchase_event(entry, config):
    if email_suppressed(entry.email):
        return None
    user = resolve_user_by_email(entry.email)
    if user is not None and member_suppressed(user):
        return None
    user_data = {"em": [hashed_email(entry.email)]}
    if user is not None:
        _add_linked_match_data(user, user_data, config)
    return {
        "event_name": "Purchase",
        "event_id": str(entry.event_id),
        "event_time": int(entry.enrolled_at.timestamp()),
        # Maven is a third-party checkout, without browser metadata available to ASL.
        "action_source": "other",
        "user_data": user_data,
        "custom_data": {"value": 1799, "currency": "USD"},
    }


def _add_linked_match_data(user, user_data, config):
    user_data["external_id"] = [hashed_external_id(user.pk)]
    attribution = MetaAttribution.objects.filter(
        user=user, dataset_id=config.dataset_id, intercepted=config.intercepted,
    ).first()
    if attribution is None:
        return
    if attribution.fbc:
        user_data["fbc"] = attribution.fbc
    if attribution.fbp:
        user_data["fbp"] = attribution.fbp
