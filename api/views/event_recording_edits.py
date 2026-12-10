"""Staff API for attaching an edited MP4 to an event recording (intake 8da15aed).

``/api/events/<slug>/recording-edits`` lists the audited revisions (GET) or
starts a checksum-pinned private upload (POST). ``.../<id>/complete``
verifies the uploaded object and makes it the served recording. Responses
never carry the recording's storage URL; the only URL returned is the
short-lived presigned PUT handed to the staff uploader.
"""

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from accounts.auth import token_required
from api.openapi import openapi_spec
from api.safety import error_response
from api.utils import body_must_be_object_response, parse_json_body, require_methods
from events.models import Event
from events.services.recording_edit import (
    RecordingEditError,
    complete_edited_recording_upload,
    serialize_revision,
    start_edited_recording_upload,
)
from events.services.recording_upload import recording_upload_status

_REVISION_SCHEMA = {
    "type": "object",
    "properties": {
        "id": {"type": "integer"},
        "status": {"type": "string"},
        "sha256": {"type": "string"},
        "size_bytes": {"type": "integer"},
        "expected_duration_seconds": {"type": "number"},
        "verified_duration_seconds": {"type": "number"},
        "replaced_previous_recording": {"type": "boolean"},
        "note": {"type": "string"},
        "failure_reason": {"type": "string"},
        "created_by": {"type": "string"},
        "created_at": {"type": "string"},
        "activated_at": {"type": "string"},
    },
}


def _event_or_404(slug):
    event = Event.objects.filter(slug=slug).first()
    if event is None:
        return None, error_response("Event not found", "unknown_event", status=404)
    return event, None


def _edit_error(exc):
    return error_response(exc.message, exc.code, status=exc.status)


def _event_state(event):
    return {
        "id": event.pk,
        "slug": event.slug,
        "recording_upload_status": recording_upload_status(event),
        "recording_edited": event.recording_edited_at is not None,
        "recording_edited_at": (
            event.recording_edited_at.isoformat() if event.recording_edited_at else None
        ),
        "original_recording_archived": bool(event.recording_original_s3_url),
        "required_level": event.required_level,
    }


@csrf_exempt
@token_required
@require_methods("GET", "POST")
@openapi_spec(
    tag="Events",
    summary="Edited recording revisions",
    methods={
        "GET": {
            "summary": "List edited recording revisions",
            "description": (
                "Audit trail of staff-attached edited recordings for the "
                "event, newest first. No storage URLs are returned."
            ),
            "responses": {
                200: {"description": "Event recording state and revisions."},
                401: {"description": "Missing, invalid, or non-staff token."},
                404: {"description": "Event not found."},
            },
        },
        "POST": {
            "summary": "Start an edited recording upload",
            "description": (
                "Records a pending revision for the declared SHA-256 and size "
                "and returns a presigned PUT to a new versioned key in the "
                "private recordings bucket. The PUT must send the returned "
                "headers; S3 rejects bytes whose SHA-256 differs. Call "
                "complete afterwards. The served recording is unchanged "
                "until completion verifies the file."
            ),
            "request_body": {
                "body_required": True,
                "properties": {
                    "sha256": {"type": "string", "description": "Hex SHA-256 of the MP4."},
                    "size_bytes": {"type": "integer"},
                    "expected_duration_seconds": {
                        "type": "number",
                        "description": "Optional; completion fails if the MP4 differs by more than 1.5 s.",
                    },
                    "note": {"type": "string"},
                },
                "example": {
                    "sha256": "0" * 64,
                    "size_bytes": 142087022,
                    "expected_duration_seconds": 2352.9,
                    "note": "Removed waiting segment",
                },
            },
            "responses": {
                201: {"description": "Pending revision and upload instructions."},
                400: {"description": "Malformed JSON body."},
                401: {"description": "Missing, invalid, or non-staff token."},
                404: {"description": "Event not found."},
                422: {"description": "Invalid sha256, size, or duration."},
                503: {"description": "Recordings bucket not configured."},
            },
        },
    },
)
def event_recording_edits(request, slug):
    """GET/POST ``/api/events/<slug>/recording-edits``."""
    event, error = _event_or_404(slug)
    if error:
        return error

    if request.method == "GET":
        revisions = event.recording_revisions.select_related("created_by")
        return JsonResponse({
            "event": _event_state(event),
            "revisions": [serialize_revision(r) for r in revisions],
        })

    data, error = parse_json_body(request)
    if error:
        return error
    if not isinstance(data, dict):
        return body_must_be_object_response()
    try:
        revision, upload = start_edited_recording_upload(
            event,
            sha256=data.get("sha256"),
            size_bytes=data.get("size_bytes"),
            expected_duration_seconds=data.get("expected_duration_seconds"),
            note=data.get("note") if isinstance(data.get("note"), str) else "",
            user=request.user,
        )
    except RecordingEditError as exc:
        return _edit_error(exc)
    return JsonResponse(
        {
            "event": _event_state(event),
            "revision": serialize_revision(revision),
            "upload": upload,
        },
        status=201,
    )


@csrf_exempt
@token_required
@require_methods("POST")
@openapi_spec(
    tag="Events",
    summary="Complete an edited recording upload",
    methods={
        "POST": {
            "summary": "Verify and activate an edited recording",
            "description": (
                "Reads the uploaded object back from the private bucket, "
                "verifies size, the S3-stored SHA-256, and the MP4 duration, "
                "then atomically makes it the served recording and locks the "
                "event against every Zoom upload path so retries cannot "
                "restore the original. Idempotent for an active revision. "
                "Sends no email and queues no transcript."
            ),
            "responses": {
                200: {
                    "description": "Activated revision and event state.",
                    "schema": {
                        "type": "object",
                        "properties": {"revision": _REVISION_SCHEMA},
                    },
                },
                401: {"description": "Missing, invalid, or non-staff token."},
                404: {"description": "Event or revision not found."},
                409: {"description": "Upload missing or revision not pending."},
                422: {"description": "Verification failed; revision marked failed."},
            },
        },
    },
)
def event_recording_edit_complete(request, slug, revision_id):
    """POST ``/api/events/<slug>/recording-edits/<revision_id>/complete``."""
    event, error = _event_or_404(slug)
    if error:
        return error
    try:
        revision = complete_edited_recording_upload(event, revision_id)
    except RecordingEditError as exc:
        return _edit_error(exc)
    event.refresh_from_db()
    return JsonResponse({
        "event": _event_state(event),
        "revision": serialize_revision(revision),
    })
