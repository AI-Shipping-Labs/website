"""Durable receipt and deadlines for the draft-only Hub preparation stage."""

from django.db import models


class RecordingPreparation(models.Model):
    event = models.OneToOneField(
        'events.Event', on_delete=models.CASCADE, related_name='recording_preparation',
    )
    recording_uuid = models.CharField(max_length=255, blank=True, default='')
    ready_at = models.DateTimeField()
    delivery_id = models.CharField(max_length=255, blank=True, default='')
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=30, default='pending')
    error_code = models.CharField(max_length=100, blank=True, default='')
    artifacts = models.JSONField(default=list, blank=True)
    alerted_at = models.DateTimeField(null=True, blank=True)
    start_alerted_at = models.DateTimeField(null=True, blank=True)
    finish_alerted_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    # Review-draft outputs and durable step evidence reported by the Hetzner
    # preparation job. Nothing here is member-facing until an operator
    # publishes the linked workshop draft.
    steps = models.JSONField(
        default=list, db_default=[], blank=True,
        help_text='Step evidence from the preparation job: [{step, status, at, detail}].',
    )
    chapters = models.JSONField(
        default=list, db_default=[], blank=True,
        help_text='Review-draft video chapters: ordered [{time, title}].',
    )
    summary_markdown = models.TextField(
        blank=True, default='', db_default='',
        help_text='Review-draft workshop summary in Markdown; untrusted until reviewed.',
    )
    review_notes = models.TextField(
        blank=True, default='', db_default='',
        help_text='Missing sources and publication prerequisites listed by the job.',
    )
    code_state = models.CharField(
        max_length=30, default='not_requested', db_default='not_requested',
        help_text='Workshop code state: not_requested, missing_source, unsafe, staged or released.',
    )
    code_repo_url = models.CharField(max_length=500, blank=True, default='', db_default='')
    code_commit_sha = models.CharField(max_length=64, blank=True, default='', db_default='')
