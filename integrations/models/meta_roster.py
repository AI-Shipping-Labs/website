"""Current verified Maven roster and the independent Meta delivery ledger."""

from django.db import models

__all__ = ["MetaPaidRosterSnapshot", "MetaPaidRosterEntry", "MetaPurchaseDelivery"]


class MetaPaidRosterSnapshot(models.Model):
    """The latest source snapshot for the single supported course and cohort."""

    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    captured_at = models.DateTimeField()
    imported_at = models.DateTimeField(auto_now=True)
    source_valid = models.BooleanField(default=False)
    invalid_count = models.PositiveIntegerField(default=0)
    excluded_count = models.PositiveIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(pk=1),
                name="meta_paid_roster_single_source",
            ),
        ]


class MetaPaidRosterEntry(models.Model):
    """Unsent paid roster candidates, replaced by each newer snapshot."""

    event_id = models.UUIDField(primary_key=True, editable=False)
    snapshot = models.ForeignKey(MetaPaidRosterSnapshot, on_delete=models.CASCADE)
    email = models.EmailField()
    enrolled_at = models.DateTimeField()


class MetaPurchaseDelivery(models.Model):
    """Purchase attempts survive snapshot replacements without retaining email."""

    event_id = models.UUIDField(primary_key=True, editable=False)
    dataset_id = models.CharField(max_length=32, blank=True)
    first_attempted_at = models.DateTimeField(null=True, blank=True)
    intercepted_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
