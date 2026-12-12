"""Attach a staff-edited MP4 as an event's served recording (intake 8da15aed).

Two steps, both staff-only through the API:

1. ``start_edited_recording_upload`` records a ``pending``
   :class:`EventRecordingRevision` for a declared SHA-256 and size and
   returns a presigned PUT pinned to that digest. The bytes go straight
   from the operator's machine to the private recordings bucket under a
   versioned key, so the web worker never buffers the video.
2. ``complete_edited_recording_upload`` reads the object back from S3,
   verifies size, the S3-computed SHA-256, and the MP4 duration, and only
   then atomically points ``Event.recording_s3_url`` at the revision and
   sets ``Event.recording_edited_at``.

``recording_edited_at`` is the lock every Zoom upload path checks, so a
retry, reclaim, transcript sync, or already-queued Zoom task can never put
the unedited original back in front of viewers. The original is never
deleted: whatever URL the revision replaced is kept on the revision row,
and a Zoom original is also recorded on ``Event.recording_original_s3_url``.
Viewers only ever reach the file through the access-checked stream
endpoint, which mints a short-lived presigned GET per request.
"""

import base64
import re
import struct

from django.db import transaction
from django.utils import timezone

from events.models import (
    REVISION_STATUS_ACTIVE,
    REVISION_STATUS_FAILED,
    REVISION_STATUS_PENDING,
    REVISION_STATUS_SUPERSEDED,
    Event,
    EventRecordingRevision,
)
from jobs.tasks.recordings_s3 import (
    build_edited_recording_s3_key,
    build_recording_presigned_put,
    build_recording_s3_url,
    get_recordings_s3_config,
    head_recording_object,
    read_recording_range,
)

# Single-PUT S3 limit; an event recording is far below it.
MAX_EDITED_RECORDING_BYTES = 5 * 1024 ** 3
UPLOAD_URL_TTL_SECONDS = 3600
DURATION_TOLERANCE_SECONDS = 1.5
# A moov box beyond this is not a plausible event recording header.
MAX_MOOV_BYTES = 64 * 1024 * 1024

_SHA256_RE = re.compile(r'^[0-9a-f]{64}$')


class RecordingEditError(Exception):
    """A request the attach flow refuses; ``code`` maps to the API envelope."""

    def __init__(self, message, code, status=422):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


def recording_is_edited(event):
    """True once an edited recording owns the event's served file."""
    return event.recording_edited_at is not None


def sha256_hex_to_b64(sha256_hex):
    return base64.b64encode(bytes.fromhex(sha256_hex)).decode('ascii')


def _b64_to_sha256_hex(value):
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, TypeError):
        return ''
    return raw.hex() if len(raw) == 32 else ''


def validate_edit_request(sha256, size_bytes, expected_duration_seconds):
    """Normalize and validate the declared file facts."""
    sha = (sha256 or '').strip().lower() if isinstance(sha256, str) else ''
    if not _SHA256_RE.match(sha):
        raise RecordingEditError(
            'sha256 must be 64 lowercase hex characters.', 'invalid_sha256',
        )
    if isinstance(size_bytes, bool) or not isinstance(size_bytes, int):
        raise RecordingEditError('size_bytes must be an integer.', 'invalid_size')
    if size_bytes <= 0 or size_bytes > MAX_EDITED_RECORDING_BYTES:
        raise RecordingEditError(
            'size_bytes must be between 1 byte and 5 GiB.', 'invalid_size',
        )
    duration = None
    if expected_duration_seconds is not None:
        if isinstance(expected_duration_seconds, bool) or not isinstance(
            expected_duration_seconds, (int, float),
        ):
            raise RecordingEditError(
                'expected_duration_seconds must be a number.',
                'invalid_duration',
            )
        duration = float(expected_duration_seconds)
        if duration <= 0:
            raise RecordingEditError(
                'expected_duration_seconds must be positive.',
                'invalid_duration',
            )
    return sha, size_bytes, duration


def _require_bucket():
    config = get_recordings_s3_config()
    if not config.bucket:
        raise RecordingEditError(
            'Recordings bucket is not configured.',
            'recordings_bucket_missing',
            status=503,
        )
    return config


def start_edited_recording_upload(
    event, *, sha256, size_bytes, expected_duration_seconds=None, note='', user=None,
):
    """Create a pending revision and a checksum-pinned presigned PUT."""
    sha, size, duration = validate_edit_request(
        sha256, size_bytes, expected_duration_seconds,
    )
    config = _require_bucket()
    revision = EventRecordingRevision.objects.create(
        event=event,
        sha256=sha,
        size_bytes=size,
        expected_duration_seconds=duration,
        note=(note or '').strip(),
        created_by=user if getattr(user, 'is_authenticated', False) else None,
    )
    revision.s3_key = build_edited_recording_s3_key(event, revision.pk, sha)
    revision.save(update_fields=['s3_key'])
    url, headers = build_recording_presigned_put(
        revision.s3_key,
        sha256_hex_to_b64(sha),
        UPLOAD_URL_TTL_SECONDS,
        config,
    )
    return revision, {
        'method': 'PUT',
        'url': url,
        'headers': headers,
        'expires_in': UPLOAD_URL_TTL_SECONDS,
    }


def _fail(revision, reason, message):
    revision.status = REVISION_STATUS_FAILED
    revision.failure_reason = reason
    revision.save(update_fields=['status', 'failure_reason'])
    raise RecordingEditError(message, reason, status=422)


def complete_edited_recording_upload(event, revision_id):
    """Verify the uploaded object and make it the served recording.

    Idempotent: completing an already-active revision returns it unchanged.
    A missing object leaves the revision pending so the uploader can PUT
    again and retry. Any verification mismatch marks the revision failed and
    leaves the event's served recording untouched.
    """
    revision = EventRecordingRevision.objects.filter(
        pk=revision_id, event=event,
    ).first()
    if revision is None:
        raise RecordingEditError(
            'Recording revision not found for this event.',
            'unknown_revision',
            status=404,
        )
    if revision.status == REVISION_STATUS_ACTIVE:
        return revision
    if revision.status != REVISION_STATUS_PENDING:
        raise RecordingEditError(
            f'Recording revision is {revision.status}; start a new upload.',
            'revision_not_pending',
            status=409,
        )

    config = _require_bucket()
    head = head_recording_object(revision.s3_key, config)
    if head is None:
        raise RecordingEditError(
            'Uploaded file not found yet; PUT it to the upload URL first.',
            'upload_missing',
            status=409,
        )
    if int(head.get('ContentLength', -1)) != revision.size_bytes:
        _fail(revision, 'size_mismatch', 'Uploaded size does not match size_bytes.')
    stored_sha = _b64_to_sha256_hex(head.get('ChecksumSHA256') or '')
    if stored_sha != revision.sha256:
        _fail(
            revision,
            'checksum_mismatch',
            'S3 SHA-256 of the uploaded object does not match sha256.',
        )

    try:
        duration = read_mp4_duration_seconds(
            lambda start, length: read_recording_range(
                revision.s3_key, start, length, config,
            ),
            revision.size_bytes,
        )
    except Mp4ParseError as exc:
        _fail(revision, 'unreadable_mp4', f'Could not read MP4 duration: {exc}')
    if (
        revision.expected_duration_seconds is not None
        and abs(duration - revision.expected_duration_seconds)
        > DURATION_TOLERANCE_SECONDS
    ):
        revision.verified_duration_seconds = duration
        revision.save(update_fields=['verified_duration_seconds'])
        _fail(
            revision,
            'duration_mismatch',
            f'MP4 duration {duration:.1f}s does not match '
            f'expected {revision.expected_duration_seconds:.1f}s.',
        )

    served_url = build_recording_s3_url(config.bucket, config.region, revision.s3_key)
    with transaction.atomic():
        locked_event = Event.objects.select_for_update().get(pk=event.pk)
        locked = EventRecordingRevision.objects.select_for_update().get(pk=revision.pk)
        if locked.status == REVISION_STATUS_ACTIVE:
            return locked
        if locked.status != REVISION_STATUS_PENDING:
            raise RecordingEditError(
                f'Recording revision is {locked.status}; start a new upload.',
                'revision_not_pending',
                status=409,
            )
        now = timezone.now()
        previous_url = locked_event.recording_s3_url or ''
        was_edited = recording_is_edited(locked_event)
        EventRecordingRevision.objects.filter(
            event=locked_event, status=REVISION_STATUS_ACTIVE,
        ).update(status=REVISION_STATUS_SUPERSEDED)

        locked.status = REVISION_STATUS_ACTIVE
        locked.verified_duration_seconds = duration
        locked.previous_recording_s3_url = previous_url
        locked.activated_at = now
        locked.save(update_fields=[
            'status',
            'verified_duration_seconds',
            'previous_recording_s3_url',
            'activated_at',
        ])

        update_fields = ['recording_s3_url', 'recording_edited_at', 'updated_at']
        # A Zoom original that was serving before the first edit stays in
        # the bucket; remember where so it is preserved, never served.
        if previous_url and not was_edited and not locked_event.recording_original_s3_url:
            locked_event.recording_original_s3_url = previous_url
            update_fields.append('recording_original_s3_url')
        locked_event.recording_s3_url = served_url
        if locked_event.recording_edited_at is None:
            locked_event.recording_edited_at = now
        locked_event.save(update_fields=update_fields)
    return locked


def serialize_revision(revision):
    """Staff-facing revision summary. Carries no storage URL."""
    return {
        'id': revision.pk,
        'status': revision.status,
        'sha256': revision.sha256,
        'size_bytes': revision.size_bytes,
        'expected_duration_seconds': revision.expected_duration_seconds,
        'verified_duration_seconds': revision.verified_duration_seconds,
        'replaced_previous_recording': bool(revision.previous_recording_s3_url),
        'note': revision.note,
        'failure_reason': revision.failure_reason,
        'created_by': revision.created_by.email if revision.created_by_id else None,
        'created_at': revision.created_at.isoformat() if revision.created_at else None,
        'activated_at': revision.activated_at.isoformat() if revision.activated_at else None,
    }


class Mp4ParseError(Exception):
    """The object is not an MP4 whose movie duration can be read."""


def _iter_boxes(read, start, end):
    """Yield ``(type, payload_start, box_end)`` for boxes in ``[start, end)``."""
    offset = start
    while offset + 8 <= end:
        header = read(offset, min(16, end - offset))
        if len(header) < 8:
            raise Mp4ParseError('truncated box header')
        size, box_type = struct.unpack('>I4s', header[:8])
        header_len = 8
        if size == 1:
            if len(header) < 16:
                raise Mp4ParseError('truncated large box header')
            size = struct.unpack('>Q', header[8:16])[0]
            header_len = 16
        elif size == 0:
            size = end - offset
        if size < header_len or offset + size > end:
            raise Mp4ParseError('box size out of range')
        yield box_type, offset + header_len, offset + size
        offset += size


def _children(blob):
    def read_blob(start, length):
        return blob[start:start + length]
    for box_type, payload_start, box_end in _iter_boxes(read_blob, 0, len(blob)):
        yield box_type, blob[payload_start:box_end]


def _child(blob, wanted):
    for box_type, payload in _children(blob):
        if box_type == wanted:
            return payload
    return None


def _timed_duration(header, *, v0_offset, v1_offset):
    """Read ``(timescale, duration)`` from an mvhd/mdhd full-box payload."""
    if not header:
        raise Mp4ParseError('empty header box')
    version = header[0]
    if version == 1 and len(header) >= v1_offset + 12:
        timescale, duration = struct.unpack('>IQ', header[v1_offset:v1_offset + 12])
    elif version == 0 and len(header) >= v0_offset + 8:
        timescale, duration = struct.unpack('>II', header[v0_offset:v0_offset + 8])
    else:
        raise Mp4ParseError('unsupported header box version')
    if not timescale:
        raise Mp4ParseError('zero timescale')
    return duration / timescale


def _media_track_durations(moov):
    """Durations of audio/video tracks; data/timecode tracks are ignored."""
    durations = []
    for box_type, trak in _children(moov):
        if box_type != b'trak':
            continue
        mdia = _child(trak, b'mdia')
        if mdia is None:
            continue
        hdlr = _child(mdia, b'hdlr')
        mdhd = _child(mdia, b'mdhd')
        if hdlr is None or mdhd is None or len(hdlr) < 12:
            continue
        if hdlr[8:12] not in (b'vide', b'soun'):
            continue
        durations.append(_timed_duration(mdhd, v0_offset=12, v1_offset=20))
    return durations


def read_mp4_duration_seconds(read, size):
    """Return the playable duration of an MP4 using ranged reads.

    ``read(start, length)`` returns bytes. Only top-level box headers and the
    ``moov`` box are fetched, so this works whether ``moov`` is at the start
    (fast-start) or the end of the file. The playable length is the longest
    audio/video track: editors and Zoom can add data/timecode tracks that
    outlast the media and inflate ``mvhd``. ``mvhd`` is the fallback when no
    audio/video track is described.
    """
    for box_type, payload_start, box_end in _iter_boxes(read, 0, size):
        if box_type != b'moov':
            continue
        if box_end - payload_start > MAX_MOOV_BYTES:
            raise Mp4ParseError('moov box too large')
        moov = read(payload_start, box_end - payload_start)
        durations = _media_track_durations(moov)
        if durations:
            return max(durations)
        mvhd = _child(moov, b'mvhd')
        if mvhd is None:
            raise Mp4ParseError('moov has no media track or mvhd')
        return _timed_duration(mvhd, v0_offset=12, v1_offset=20)
    raise Mp4ParseError('no moov box')
