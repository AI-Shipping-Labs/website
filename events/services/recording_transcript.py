"""Derived status, enqueue, and Zoom re-list helpers for transcripts.

Issue #1597. Mirrors :mod:`events.services.recording_upload`: the webhook
(or an operator surface) enqueues the django-q task through the helper here,
and the task itself lives in
:mod:`jobs.tasks.recording_transcript`. The VTT is independent of the MP4,
so the transcript task runs in parallel with the upload task.

Retry model: the transcript task counts failed fetch attempts on
``Event.transcript_fetch_attempts``. Zoom can deliver ``recording.completed``
before the VTT is processed, so not-ready fetches retry with backoff; once
``TRANSCRIPT_MAX_ATTEMPTS`` is reached without a transcript the event is
marked unavailable (``transcript_unavailable_at``) and recap drafting is
skipped. A later ``recording.transcript.completed`` webhook clears the
marker, so a transcript that shows up late is still captured.
"""

from django.db import transaction

from events.models import Event

TRANSCRIPT_STATUS_NONE = 'none'
TRANSCRIPT_STATUS_WAITING = 'waiting'
TRANSCRIPT_STATUS_STORED = 'stored'
TRANSCRIPT_STATUS_UNAVAILABLE = 'unavailable'

# 1 initial attempt + 3 django-q retries, mirroring the upload task's
# max_retries=3 contract (django-q2 max_attempts = max_retries + 1).
TRANSCRIPT_MAX_RETRIES = 3
TRANSCRIPT_MAX_ATTEMPTS = TRANSCRIPT_MAX_RETRIES + 1

# The VTT is small (tens of KB), so the task needs a fraction of the MP4
# upload's timeout budget. Same shape as the upload constants so the enqueue
# contract stays uniform.
TRANSCRIPT_TASK_TIMEOUT_SECONDS = 300
TRANSCRIPT_TASK_RETRY_SECONDS = 900


class RecordingTranscriptDisabled(ValueError):
    """The occurrence has an explicit instruction to omit transcripts."""


def transcript_status(event):
    """Return the derived operator status for transcript capture.

    - ``stored``: plain-text transcript is on the event.
    - ``unavailable``: Zoom has no transcript for this meeting (retries
      exhausted, or no transcript URL ever arrived and the task marked it).
    - ``waiting``: a transcript URL is stored but the text is not yet —
      the task is pending, retrying, or a run can be re-enqueued.
    - ``none``: nothing known about a transcript yet.
    """
    if event.transcript_text:
        return TRANSCRIPT_STATUS_STORED
    if event.transcript_unavailable_at is not None:
        return TRANSCRIPT_STATUS_UNAVAILABLE
    if event.transcript_url:
        return TRANSCRIPT_STATUS_WAITING
    return TRANSCRIPT_STATUS_NONE


def transcript_capture_needed(event):
    """True when the transcript task should run for this event.

    Idempotency guard shared by the webhook and the operator sync surfaces:
    a stored transcript URL with no parsed text yet, and not already
    marked unavailable.
    """
    return bool(
        not event.recording_no_transcript
        and event.transcript_url
        and not event.transcript_text
        and event.transcript_unavailable_at is None
    )


def mark_transcript_unavailable(event, *, attempts=None):
    """Record the terminal no-transcript-available state (idempotent)."""
    from django.utils import timezone

    update_fields = []
    if attempts is not None and event.transcript_fetch_attempts != attempts:
        event.transcript_fetch_attempts = attempts
        update_fields.append('transcript_fetch_attempts')
    if event.transcript_unavailable_at is None:
        event.transcript_unavailable_at = timezone.now()
        update_fields.append('transcript_unavailable_at')
    if update_fields:
        update_fields.append('updated_at')
        event.save(update_fields=update_fields)
    return event


def clear_transcript_unavailable(event):
    """Forget the unavailable marker so a late transcript can be captured."""
    if event.transcript_unavailable_at is not None:
        event.transcript_unavailable_at = None
        event.transcript_fetch_attempts = 0
        event.save(update_fields=[
            'transcript_unavailable_at',
            'transcript_fetch_attempts',
            'updated_at',
        ])
    return event


def enqueue_recording_transcript_task(event, *, source, redraft=False):
    """Enqueue ``transcribe_recording`` with transcript-specific timeouts.

    The VTT URL is read from ``event.transcript_url`` inside the task, so a
    re-enqueue never needs the original queue args. Returns the django-q
    task id.
    """
    if event.recording_no_transcript:
        return None

    from jobs.tasks import async_task, build_task_name
    from jobs.tasks.recording_transcript import (
        TRANSCRIPT_MAX_RETRIES,
        TRANSCRIPT_TASK_RETRY_SECONDS,
        TRANSCRIPT_TASK_TIMEOUT_SECONDS,
    )
    return async_task(
        'jobs.tasks.recording_transcript.transcribe_recording',
        event.id,
        redraft,
        max_retries=TRANSCRIPT_MAX_RETRIES,
        retry_backoff=TRANSCRIPT_TASK_RETRY_SECONDS,
        timeout=TRANSCRIPT_TASK_TIMEOUT_SECONDS,
        task_name=build_task_name(
            'Transcribe event recording',
            f'event #{event.id} {event.title}',
            source,
        ),
    )


@transaction.atomic
def attach_transcript_vtt(event, raw_vtt):
    """Archive an operator-supplied VTT and attach its parsed text to event.

    Both private S3 writes finish before the event row is updated. If either
    archive fails, callers can report the failure without leaving partially
    updated transcript state on the event.
    """
    from jobs.tasks.recording_transcript import (
        _archive_transcript_text,
        _archive_vtt,
        parse_vtt_to_text,
    )

    locked = Event.objects.select_for_update().get(pk=event.pk)
    if locked.recording_no_transcript:
        raise RecordingTranscriptDisabled('Transcripts are disabled for this recording occurrence.')
    transcript_text = parse_vtt_to_text(raw_vtt)
    if not transcript_text:
        raise ValueError('The supplied VTT parses to empty text.')

    transcript_s3_url = _archive_vtt(event, raw_vtt)
    transcript_txt_s3_url = _archive_transcript_text(event, transcript_text)

    event.transcript_text = transcript_text
    event.transcript_s3_url = transcript_s3_url
    event.transcript_fetch_attempts = 0
    event.transcript_unavailable_at = None
    event.save(update_fields=[
        'transcript_text',
        'transcript_s3_url',
        'transcript_fetch_attempts',
        'transcript_unavailable_at',
        'updated_at',
    ])

    return {
        'transcript_status': TRANSCRIPT_STATUS_STORED,
        'characters': len(transcript_text),
        'transcript_s3_url': transcript_s3_url,
        'transcript_txt_s3_url': transcript_txt_s3_url,
    }


def refresh_transcript_from_zoom(event, *, source='Transcript sync', data=None):
    """Store independent Zoom assets and claim the MP4 upload immediately."""
    from integrations.services.zoom import get_meeting_recordings

    if not event.zoom_meeting_id:
        return {'refreshed': False, 'reason': 'no_meeting_id'}
    if data is None:
        data = get_meeting_recordings(event)
    files = data.get('recording_files', [])
    transcript_changed = _refresh_transcript_url(event, files)
    video_changed, queued = _store_video_url(
        event, _extract_video_download_url(files), source,
    )
    return {
        'refreshed': True, 'transcript_url': transcript_changed,
        'recording_download_url': video_changed, 'upload_queued': queued,
    }


@transaction.atomic
def _refresh_transcript_url(event, files):
    locked = Event.objects.select_for_update().get(pk=event.pk)
    event.recording_no_transcript = locked.recording_no_transcript
    if locked.recording_no_transcript:
        return False
    changed = _store_transcript_url(locked, _extract_transcript_url(files))
    event.transcript_url = locked.transcript_url
    event.transcript_text = locked.transcript_text
    event.transcript_unavailable_at = locked.transcript_unavailable_at
    event.transcript_fetch_attempts = locked.transcript_fetch_attempts
    return changed


def _store_transcript_url(event, url):
    if not url or (event.transcript_text and event.transcript_s3_url):
        return False
    changed = url != event.transcript_url
    event.transcript_url = url
    event.transcript_unavailable_at = None
    event.transcript_fetch_attempts = 0
    event.save(update_fields=[
        'transcript_url', 'transcript_unavailable_at',
        'transcript_fetch_attempts', 'updated_at',
    ])
    return changed


def _store_video_url(event, url, source):
    from django.utils import timezone

    from events.services.recording_upload import claim_and_enqueue_recording_upload

    if not url or event.recording_s3_url or event.recording_edited_at is not None:
        return False, False
    with transaction.atomic():
        locked = Event.objects.select_for_update().get(pk=event.pk)
        changed = not locked.recording_zoom_download_url
        locked.recording_zoom_download_url = url
        if locked.recording_zoom_available_at is None:
            locked.recording_zoom_available_at = timezone.now()
        locked.save(update_fields=[
            'recording_zoom_download_url', 'recording_zoom_available_at', 'updated_at',
        ])
        claimed, result = claim_and_enqueue_recording_upload(event.pk, source=source)
    event.recording_zoom_download_url = url
    event.recording_zoom_available_at = locked.recording_zoom_available_at
    event.recording_upload_enqueued_at = claimed.recording_upload_enqueued_at
    return changed, result == 'queued'


def _extract_transcript_url(recording_files):
    """Return the ``audio_transcript`` download URL from recording files."""
    for rec_file in recording_files:
        if rec_file.get('recording_type') == 'audio_transcript':
            return (rec_file.get('download_url') or '').strip()
    return ''


def _extract_video_download_url(recording_files):
    """Prefer canonical views, then accept any completed MP4 layout."""
    preferred = (
        'shared_screen_with_speaker_view',
        'shared_screen',
        'active_speaker',
    )
    for recording_type in preferred:
        for rec_file in recording_files:
            if rec_file.get('recording_type') != recording_type:
                continue
            if not _recording_file_finished(rec_file):
                continue
            download_url = (rec_file.get('download_url') or '').strip()
            if download_url:
                return download_url
    for rec_file in recording_files:
        if str(rec_file.get('file_type') or '').upper() != 'MP4':
            continue
        if not _recording_file_finished(rec_file):
            continue
        download_url = (rec_file.get('download_url') or '').strip()
        if download_url:
            return download_url
    return ''


def _recording_file_finished(rec_file):
    """True unless Zoom reports the file as still processing.

    Zoom lists a file with ``status`` ``completed`` once it can be
    downloaded. Older payloads (and test fixtures) omit the field, so a
    missing status counts as finished.
    """
    status = str(rec_file.get('status') or '').strip().lower()
    return status in ('', 'completed')
