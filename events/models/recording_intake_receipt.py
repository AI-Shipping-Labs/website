from django.db import models


class RecordingIntakeReceipt(models.Model):
    """Durable launch claim for one Zoom occurrence and delivery phase."""

    event = models.ForeignKey('events.Event', on_delete=models.CASCADE)
    recording_uuid = models.CharField(max_length=255)
    phase = models.CharField(max_length=40)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('recording_uuid', 'phase'), name='unique_recording_intake_phase'),
        ]
