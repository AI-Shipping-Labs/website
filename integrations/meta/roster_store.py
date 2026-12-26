"""Replace staging atomically, retaining only an independent accepted ledger."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from integrations.meta.config import suppression_key
from integrations.models.meta_registration import MetaSuppression
from integrations.models.meta_roster import (
    MetaPaidRosterEntry,
    MetaPaidRosterSnapshot,
    MetaPurchaseDelivery,
)

SNAPSHOT_ID = 1
SOURCE_MAX_AGE = timedelta(hours=36)


@transaction.atomic
def replace_roster_snapshot(roster, captured_at):
    """Apply the latest import, making an incomplete current input fail closed."""
    snapshot, _ = MetaPaidRosterSnapshot.objects.select_for_update().get_or_create(
        pk=SNAPSHOT_ID, defaults={"captured_at": captured_at},
    )
    if captured_at < snapshot.captured_at:
        return {"status": "older_than_current_source"}
    snapshot.captured_at = captured_at
    snapshot.source_valid = roster.source_valid
    snapshot.invalid_count = roster.invalid_count
    snapshot.excluded_count = roster.excluded_count
    snapshot.save()

    MetaPaidRosterEntry.objects.filter(snapshot=snapshot).delete()
    summary = roster.summary()
    source = source_status(snapshot)
    summary["status"] = source
    if source == "ready":
        summary.update(_stage_ready_enrollments(roster.paid, snapshot))
    return summary


def _stage_ready_enrollments(paid, snapshot):
    delivered = set(
        MetaPurchaseDelivery.objects.filter(pk__in=paid, accepted_at__isnull=False).values_list("pk", flat=True),
    )
    suppression_keys = {
        event_id: suppression_key(enrollment.email) for event_id, enrollment in paid.items()
    }
    blocked = set(MetaSuppression.objects.filter(
        email_key__in=suppression_keys.values(),
    ).values_list("email_key", flat=True))
    entries = []
    suppressed = 0
    for event_id, enrollment in paid.items():
        if event_id in delivered:
            continue
        if suppression_keys[event_id] in blocked:
            suppressed += 1
            continue
        entries.append(MetaPaidRosterEntry(
            event_id=event_id, snapshot=snapshot, email=enrollment.email,
            enrolled_at=enrollment.enrolled_at,
        ))
    MetaPaidRosterEntry.objects.bulk_create(entries)
    return {"staged": len(entries), "already_sent": len(delivered), "suppressed": suppressed}


def source_status(snapshot):
    if snapshot is None:
        return "no_source"
    if not snapshot.source_valid:
        return "invalid_source"
    if timezone.now() - snapshot.captured_at > SOURCE_MAX_AGE:
        return "stale_source"
    return "ready"


@transaction.atomic
def current_roster():
    """Return a consistent current view and purge staging that cannot be sent."""
    snapshot = MetaPaidRosterSnapshot.objects.select_for_update().filter(pk=SNAPSHOT_ID).first()
    status = source_status(snapshot)
    if status != "ready":
        if snapshot is not None:
            MetaPaidRosterEntry.objects.filter(snapshot=snapshot).delete()
        return status, []
    return status, list(MetaPaidRosterEntry.objects.filter(snapshot=snapshot).values_list("pk", flat=True))
