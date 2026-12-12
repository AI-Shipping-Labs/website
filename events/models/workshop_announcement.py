"""Exactly-once ledger for the publication-triggered workshop announcement.

One row per (event, kind). The row is claimed under the event's row lock
before anything is sent, so a retry, a resync, an edit or two workers racing
the same publication can never submit a second campaign. The Relay campaign
``external_key`` is derived from the row and Relay itself is idempotent on
it, so even a crash between submit and the ``sent`` write replays the same
campaign instead of creating a new one.
"""

from django.db import models

__all__ = ["WorkshopAnnouncement"]


class WorkshopAnnouncement(models.Model):
    KIND_WORKSHOP_ANNOUNCEMENT = 'workshop_announcement'
    KIND_CHOICES = [(KIND_WORKSHOP_ANNOUNCEMENT, 'Workshop announcement')]

    STATUS_HELD = 'held'
    STATUS_SENDING = 'sending'
    STATUS_SENT = 'sent'
    STATUS_FAILED = 'failed'
    STATUS_CHOICES = [
        (STATUS_HELD, 'Held by the release checklist'),
        (STATUS_SENDING, 'Sending'),
        (STATUS_SENT, 'Sent'),
        (STATUS_FAILED, 'Send failed'),
    ]

    event = models.ForeignKey(
        'events.Event', on_delete=models.CASCADE,
        related_name='workshop_announcements',
    )
    workshop = models.ForeignKey(
        'content.Workshop', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='announcements',
    )
    kind = models.CharField(
        max_length=40, choices=KIND_CHOICES, default=KIND_WORKSHOP_ANNOUNCEMENT,
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES)
    hold_reason = models.CharField(max_length=300, blank=True, default='')
    gate_detail = models.JSONField(default=dict, blank=True)
    alerted_reason = models.CharField(max_length=300, blank=True, default='')
    external_key = models.CharField(max_length=180, blank=True, default='')
    recipients_count = models.IntegerField(default=0)
    sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True, default='')
    attempts = models.IntegerField(default=0)
    dataops_task_id = models.CharField(max_length=80, blank=True, default='')
    dataops_evidence_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['event', 'kind'],
                name='unique_workshop_announcement_per_event_kind',
            ),
        ]

    def __str__(self):
        return f'{self.kind} for event {self.event_id}: {self.status}'
