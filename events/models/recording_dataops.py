"""Local receipt of the DataOps checklist items confirmed for one recording."""

from django.db import models


class RecordingDataopsSync(models.Model):
    event = models.OneToOneField(
        'events.Event', on_delete=models.CASCADE, related_name='recording_dataops_sync',
    )
    card_id = models.CharField(max_length=64, blank=True, default='')
    completed = models.JSONField(
        default=list, blank=True,
        help_text='DataOps task refs already confirmed done or skipped for this recording.',
    )
    last_error = models.CharField(max_length=200, blank=True, default='')
    checked_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
