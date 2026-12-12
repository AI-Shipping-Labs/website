"""Audited media revisions for an event's served recording (intake 8da15aed).

Each staff attachment of an edited MP4 is one row. The row is created
``pending`` when the presigned upload is issued and only becomes ``active``
after the server has verified the uploaded object (size, SHA-256 and MP4
duration). Activating a revision points ``Event.recording_s3_url`` at the
revision's own versioned key and records the URL it replaced, so the
previous file (for example a Zoom original) stays in the private bucket and
in the audit trail instead of being overwritten.
"""

from django.conf import settings
from django.db import models

__all__ = [
    'EventRecordingRevision',
    'REVISION_STATUS_ACTIVE',
    'REVISION_STATUS_FAILED',
    'REVISION_STATUS_PENDING',
    'REVISION_STATUS_SUPERSEDED',
]

REVISION_STATUS_PENDING = 'pending'
REVISION_STATUS_ACTIVE = 'active'
REVISION_STATUS_SUPERSEDED = 'superseded'
REVISION_STATUS_FAILED = 'failed'

REVISION_STATUS_CHOICES = [
    (REVISION_STATUS_PENDING, 'Pending upload'),
    (REVISION_STATUS_ACTIVE, 'Active'),
    (REVISION_STATUS_SUPERSEDED, 'Superseded'),
    (REVISION_STATUS_FAILED, 'Failed verification'),
]


class EventRecordingRevision(models.Model):
    """One staff-attached edited recording file for an event."""

    event = models.ForeignKey(
        'events.Event',
        on_delete=models.CASCADE,
        related_name='recording_revisions',
    )
    status = models.CharField(
        max_length=20,
        choices=REVISION_STATUS_CHOICES,
        default=REVISION_STATUS_PENDING,
    )
    s3_key = models.CharField(
        max_length=500,
        blank=True,
        default='',
        help_text='Versioned private S3 key holding this revision.',
    )
    sha256 = models.CharField(max_length=64)
    size_bytes = models.BigIntegerField()
    expected_duration_seconds = models.FloatField(null=True, blank=True)
    verified_duration_seconds = models.FloatField(null=True, blank=True)
    previous_recording_s3_url = models.URLField(
        max_length=500,
        blank=True,
        default='',
        help_text='Served recording URL this revision replaced, if any.',
    )
    note = models.TextField(blank=True, default='')
    failure_reason = models.CharField(max_length=200, blank=True, default='')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='+',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    activated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'Recording revision #{self.pk} for event {self.event_id} ({self.status})'
