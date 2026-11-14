"""Staff token API for Studio-origin events (issue #627).

Source-of-truth contract:
- GitHub-origin/synced events are inspectable through this API but read-only.
- Studio/API-origin events can be created and patched.
- Event deletion is intentionally unavailable through the API; operators must
  use Studio for manual deletion so ownership and sync rules stay explicit.
"""

import logging
from datetime import timedelta

from community_base.api.public_urls import public_url
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator, validate_email
from django.db import IntegrityError, transaction
from django.db.models import Prefetch, Q
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.text import slugify
from django.views.decorators.csrf import csrf_exempt

from accounts.auth import token_required
from accounts.services.timezones import is_valid_timezone
from api.openapi import openapi_spec
from api.safety import error_response, read_only_field_response
from api.serializers.datetime import isoformat_or_none
from api.utils import (
    body_must_be_object_response,
    coerce_optional_text,
    delete_not_available_response,
    parse_json_body,
    require_methods,
    validation_response,
)
from content.access import VISIBILITY_CHOICES
from events.models import Event, EventHost, Host
from events.models.event import (
    EVENT_KIND_CHOICES,
    EVENT_ORIGIN_CHOICES,
    EVENT_PLATFORM_CHOICES,
    EVENT_STATUS_CHOICES,
    EXTERNAL_HOST_CHOICES,
    PUBLIC_EVENT_STATUSES,
    ended_upcoming_events_q,
)
from events.services.calendar_lifecycle import (
    enqueue_cancellation_update,
    enqueue_schedule_update,
    should_notify_cancellation,
)
from events.services.display_time import resolve_event_creation_timezone
from events.services.event_recap_notification import (
    EventRecapNotReady,
    notify_recap_ready,
    preview_recap_audience,
)
from events.services.event_series_lookup import (
    EventSeriesLookupStatus,
    resolve_event_series,
)
from events.services.occurrence_publication import (
    run_occurrence_publication_lifecycle,
)
from events.services.recording_transcript import (
    RecordingTranscriptDisabled,
    attach_transcript_vtt,
    enqueue_recording_transcript_task,
    refresh_transcript_from_zoom,
    transcript_status,
)
from events.services.recording_upload import (
    RECORDING_UPLOAD_STATUS_EDITED,
    RECORDING_UPLOAD_STATUS_IDLE,
    RECORDING_UPLOAD_STATUS_IN_PROGRESS,
    RECORDING_UPLOAD_STATUS_UPLOADED,
    claim_and_enqueue_recording_upload,
    recording_upload_status,
)
from events.services.series_registration import (
    promote_event_registrations_to_series,
)
from events.services.timestamps import validate_event_timestamps_for_api
from events.services.workshop_ready_notification import (
    WorkshopReadyNotReady,
    notify_workshop_ready,
)
from events.services.zoom_lifecycle import (
    force_sync_zoom_meeting,
    sync_or_delete_zoom_meeting,
)
from integrations.services.banner_generator import (
    is_enabled as banner_generator_is_enabled,
)
from integrations.services.banner_generator.dispatch import enqueue_force
from integrations.services.banner_generator.resolve import effective_banner_url
from integrations.services.llm import is_enabled as llm_is_enabled
from integrations.services.zoom import ZoomAPIError, create_meeting
from studio.services.banner_status import get_last_banner_task
from studio.utils import is_synced

logger = logging.getLogger(__name__)

DELETE_NOT_AVAILABLE_MESSAGE = (
    "Event deletion is not available through the API. "
    "Go to Studio to delete this event manually."
)

READ_ONLY_FIELDS = {
    "origin",
    "source_repo",
    "source_path",
    "source_commit",
    "content_id",
    "transcript_s3_url",
}

WRITABLE_FIELDS = {
    "title",
    "slug",
    "description",
    "kind",
    "platform",
    "start_datetime",
    "end_datetime",
    "timezone",
    "zoom_join_url",
    # Operator-bound existing Zoom meeting: a meeting provisioned outside the
    # platform (no create_zoom) still needs its id on the event for the
    # recording pipeline (dapier-triggered sync-transcript intake,
    # transcript sync, S3 upload) to engage. Numeric id; empty string clears it.
    "zoom_meeting_id",
    "location",
    "tags",
    "required_level",
    "status",
    "external_host",
    "published",
    "host_email",
    "recording_url",
    "timestamps",
    "materials",
    # Issue #1358: attach/detach an existing event to a series (pk/slug/null).
    "event_series",
    # Issue #1458: Studio/API-authored recap notes (Markdown). Empty string
    # clears them; a synced content-repo recap, when present, resurfaces.
    "recap_notes",
}

VALID_KINDS = {value for value, _label in EVENT_KIND_CHOICES}
VALID_PLATFORMS = {value for value, _label in EVENT_PLATFORM_CHOICES}
VALID_STATUSES = {value for value, _label in EVENT_STATUS_CHOICES}
VALID_ORIGINS = {value for value, _label in EVENT_ORIGIN_CHOICES}
VALID_EXTERNAL_HOSTS = {value for value, _label in EXTERNAL_HOST_CHOICES}
VALID_REQUIRED_LEVELS = {value for value, _label in VISIBILITY_CHOICES}

_VALID_STATUSES_ENUM = sorted(VALID_STATUSES)
_VALID_ORIGINS_ENUM = sorted(VALID_ORIGINS)

_TIMESTAMPS_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "time_seconds": {
                "oneOf": [{"type": "integer"}, {"type": "string"}],
                "description": (
                    "Canonical seconds value. Integer-like strings are "
                    "accepted and normalized to integers."
                ),
            },
            "time": {
                "type": "string",
                "description": "Import-friendly MM:SS or H:MM:SS timestamp.",
            },
            "label": {
                "type": "string",
                "description": "Canonical chapter label.",
            },
            "title": {
                "type": "string",
                "description": "Import-friendly chapter title.",
            },
        },
        "additionalProperties": False,
        "description": (
            "Provide either time_seconds or time, and either label or title. "
            "Stored responses always return canonical time_seconds/label rows."
        ),
    },
    "description": (
        "Recording chapters. Empty array clears chapters on PATCH; omitted "
        "PATCH values preserve existing chapters."
    ),
}

_EVENT_SERIES_REQUEST_SCHEMA = {
    "oneOf": [
        {"type": "integer"},
        {"type": "string"},
        {"type": "null"},
    ],
    "description": (
        "Attach this event to an event series by pk (integer) or slug "
        "(string); JSON null detaches it. An unknown pk/slug returns 422 with "
        "an event_series field error. Attaching an existing event is ad-hoc: "
        "it does not renumber the series (series_position stays null) or "
        "rewrite the event's title, and it does not change the event's "
        "required_level (no series-level enforcement on ad-hoc attach in v1)."
    ),
}

_RECAP_NOTES_REQUEST_SCHEMA = {
    "type": "string",
    "description": (
        "Studio/API-authored recap notes for this event (Markdown). Rendered "
        "on the event's own recap page at /events/<id>/<slug>/recap once the "
        "event has ended. Empty string clears the notes; a synced "
        "content-repo recap, when present, then resurfaces. Never written or "
        "overwritten by content sync."
    ),
}

_RECAP_AUDIENCE_REASON_SCHEMA = {
    "type": "object",
    "properties": {
        "source": {
            "type": "string",
            "enum": ["attended", "registered", "cohort", "book_club"],
        },
        "label": {
            "type": "string",
            "description": "Cohort (course - cohort name) or book title; empty for registrants.",
        },
    },
    "required": ["source", "label"],
    "additionalProperties": False,
}
_RECAP_NOTIFICATION_OUTCOME_SCHEMA = {
    "type": "object",
    "properties": {
        "user_id": {"type": "integer"},
        "reasons": {"type": "array", "items": _RECAP_AUDIENCE_REASON_SCHEMA},
        "email_status": {"type": "string"},
        "in_app_status": {"type": "string"},
        "email_log_id": {"type": ["integer", "null"]},
        "notification_id": {"type": ["integer", "null"]},
    },
    "required": ["user_id", "reasons", "email_status", "in_app_status"],
    "additionalProperties": False,
    "description": (
        "Per-recipient channel outcomes. No email address, recap body, "
        "secret, or provider payload is returned."
    ),
}
_RECAP_PREVIEW_RECIPIENT_SCHEMA = {
    "type": "object",
    "properties": {
        "user_id": {"type": "integer"},
        "email": {"type": "string"},
        "name": {"type": "string"},
        "reasons": {"type": "array", "items": _RECAP_AUDIENCE_REASON_SCHEMA},
        "email_status": {
            "type": "string",
            "description": (
                "would_send, already_sent, or a skipped_* reason "
                "(complaint, permanent_bounce, invalid_address, unsubscribed)."
            ),
        },
        "in_app_status": {"type": "string"},
    },
    "required": ["user_id", "email", "reasons", "email_status", "in_app_status"],
    "additionalProperties": False,
    "description": "Dry-run recipient: who would be notified and why.",
}
_ERROR_RESPONSE_SCHEMA = {"$ref": "#/components/schemas/ErrorResponse"}

_EVENT_EXAMPLE = {
    "id": 42,
    "slug": "office-hours-2026-05-05",
    "title": "Office Hours: May 5",
    "description": "Open Q&A.",
    "kind": "standard",
    "platform": "zoom",
    "start_datetime": "2026-05-05T17:00:00+02:00",
    "end_datetime": "2026-05-05T18:00:00+02:00",
    "timezone": "Europe/Berlin",
    "zoom_join_url": "https://zoom.us/j/123",
    "zoom_meeting_id": "123",
    "location": "",
    "tags": ["sprint:may-2026"],
    "required_level": 0,
    "status": "scheduled",
    "public_url": "https://aishippinglabs.com/events/42/office-hours-2026-05-05",
    "event_series": None,
    "external_host": "",
    "published": True,
    "host_email": "host@example.com",
    "recording_url": "https://www.youtube.com/watch?v=16EUIZQTiAo",
    "recording_s3_url": "",
    "recording_upload_enqueued_at": None,
    "recording_upload_status": "idle",
    "recording_edited_at": None,
    "transcript_url": "",
    "transcript_text": "",
    "transcript_s3_url": "",
    "transcript_status": "none",
    "timestamps": [
        {
            "time_seconds": 960,
            "label": "Setup",
        },
        {
            "time_seconds": 125,
            "label": "Build",
        },
    ],
    "materials": [
        {
            "title": "Workshop notes",
            "url": "https://docs.example.com/workshop-notes",
            "type": "doc",
        },
        {
            "title": "Code repository",
            "url": "https://github.com/AI-Shipping-Labs/example",
        },
    ],
    "hosts": [
        {
            "id": 1,
            "name": "Alexey Grigorev",
            "slug": "alexey-grigorev",
            "title": "Chief Agent Officer at AI Shipping Labs",
            "photo_url": "/static/alexey.png",
            "email": "alexey@aishippinglabs.com",
        }
    ],
    "banner_url": "https://cdn.aishippinglabs.com/banners/event/office-hours.jpg",
    "banner_status": None,
    "recap_notes": "## What we covered\n\nBatching and KV cache.",
    "has_recap": True,
    "recap_published": True,
    "recap_url": "/events/42/office-hours-2026-05-05/recap",
    "origin": "studio",
    "source_repo": "",
    "source_path": "",
    "editable": True,
    "created_at": "2026-04-15T12:00:00+00:00",
    "updated_at": "2026-04-15T12:00:00+00:00",
}

_url_validator = URLValidator(schemes=["http", "https"])


def _host_prefetch():
    return Prefetch(
        "event_host_links",
        queryset=EventHost.objects.select_related("host").order_by("position"),
    )


def _serialize_host(host):
    return {
        "id": host.id,
        "name": host.name,
        "slug": host.slug,
        "title": host.title,
        "photo_url": host.display_photo_url,
        "email": host.email,
    }


def _serialize_event_series_ref(event):
    """Return the compact series reference for ``serialize_event`` (issue #1358).

    ``null`` when the event is unattached, otherwise ``{id, slug, name}`` for
    the parent series so an attach/detach is verifiable through the API.
    """
    series = event.event_series
    if series is None:
        return None
    return {"id": series.id, "slug": series.slug, "name": series.name}


def serialize_event(event, banner_status=None):
    """Return the canonical event object for list/detail/create/update.

    ``banner_status`` is the trimmed banner-render task state computed by
    the caller; detail GET populates it, list/create/update leave it
    ``None`` so the collection endpoint never pays the per-row task lookup.
    """
    return {
        "id": event.id,
        "slug": event.slug,
        "title": event.title,
        "description": event.description,
        "kind": event.kind,
        "platform": event.platform,
        "start_datetime": isoformat_or_none(event.start_datetime),
        "end_datetime": isoformat_or_none(event.end_datetime),
        "timezone": event.timezone,
        "zoom_join_url": event.zoom_join_url,
        "zoom_meeting_id": event.zoom_meeting_id or "",
        "location": event.location,
        "tags": event.tags or [],
        "required_level": event.required_level,
        # Time-derived: a finished event reports ``completed`` before the
        # daily completion task flips the stored field.
        "status": event.effective_status,
        "public_url": public_url(
            event,
            is_public=event.published and event.status in PUBLIC_EVENT_STATUSES,
        ),
        "series_position": event.series_position,
        "event_series": _serialize_event_series_ref(event),
        "external_host": event.external_host,
        "published": event.published,
        "host_email": event.host_email,
        "recording_url": event.recording_url or "",
        "recording_s3_url": event.recording_s3_url or "",
        "recording_upload_enqueued_at": isoformat_or_none(event.recording_upload_enqueued_at),
        "recording_upload_status": recording_upload_status(event),
        "recording_edited_at": isoformat_or_none(event.recording_edited_at),
        # Issue #1597: transcript ingestion state. ``transcript_status`` is
        # derived: stored / waiting / unavailable / none.
        "transcript_url": event.transcript_url or "",
        "transcript_text": event.transcript_text or "",
        "transcript_s3_url": event.transcript_s3_url or "",
        "transcript_status": transcript_status(event),
        "timestamps": event.timestamps or [],
        "materials": event.materials or [],
        "hosts": [_serialize_host(host) for host in event.ordered_hosts],
        "banner_url": effective_banner_url(event),
        "banner_status": banner_status,
        # Issue #1458: Studio/API-authored recap notes plus the derived
        # publication state. ``has_recap`` is true for a synced content-repo
        # recap too, even though ``recap_notes`` is empty in that case.
        "recap_notes": event.recap_notes or "",
        "has_recap": event.has_recap,
        "recap_published": event.recap_is_published,
        "recap_url": event.get_recap_url(),
        "origin": event.origin,
        "source_repo": event.source_repo or "",
        "source_path": event.source_path or "",
        "editable": not is_synced(event),
        "created_at": isoformat_or_none(event.created_at),
        "updated_at": isoformat_or_none(event.updated_at),
    }


def _event_banner_status(event):
    """Return the trimmed banner-render status for the event detail API.

    Shares the Studio panel's task lookup so ``asl events get`` reports the
    same failed/success/in-progress state. Returns ``None`` when the
    generator is disabled. ``task_detail_url`` is a Studio-internal URL and
    is dropped from the API payload.
    """
    if not banner_generator_is_enabled():
        return None
    status = get_last_banner_task("event", event.pk)
    status.pop("task_detail_url", None)
    return status


def _parse_iso_datetime(value):
    if value in (None, ""):
        return None, None
    if not isinstance(value, str):
        return None, "Must be an ISO 8601 datetime."
    parsed = parse_datetime(value)
    if parsed is None:
        return None, "Must be an ISO 8601 datetime."
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed, None


def _validate_optional_url(value, *, field):
    if value is None:
        value = ""
    if not isinstance(value, str):
        return "", "Must be a string."
    value = value.strip()
    if value == "":
        return "", None
    try:
        _url_validator(value)
    except ValidationError:
        return value, "Must be a valid http or https URL."
    return value, None


def _validate_materials(value):
    if not isinstance(value, list):
        return None, "Must be an array of objects."

    materials = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            return None, f"Item {index} must be an object."

        unexpected_keys = sorted(set(item) - {"title", "url", "type"})
        if unexpected_keys:
            return None, (
                f"Item {index} has unsupported field"
                f"{'s' if len(unexpected_keys) != 1 else ''}: "
                f"{', '.join(unexpected_keys)}."
            )

        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            return None, f"Item {index} title must be a non-empty string."

        url, url_error = _validate_optional_url(item.get("url"), field="materials")
        if url_error is not None or not url:
            return None, f"Item {index} url must be a valid http or https URL."

        material = {
            "title": title.strip(),
            "url": url,
        }
        if "type" in item:
            material_type = item["type"]
            if not isinstance(material_type, str):
                return None, f"Item {index} type must be a string."
            material["type"] = material_type.strip()
        materials.append(material)

    return materials, None


def _collect_event_values(data, *, existing=None, require_description=True):
    """Validate API payload and return model field values or error details.

    ``require_description`` enforces the "no bare event card" rule on standalone
    event create/update. The series-occurrence generator passes ``False``: an
    occurrence inherits its parent series' description (which may itself be
    blank) rather than demanding a hand-typed one per occurrence.
    """
    errors = {}
    values = {}

    if "title" in data:
        title = coerce_optional_text(data["title"])
        if not title:
            errors["title"] = "Title is required."
        values["title"] = title
    elif existing is None:
        errors["title"] = "Title is required."

    if "slug" in data:
        raw_slug = coerce_optional_text(data["slug"])
        values["slug"] = raw_slug
    elif existing is None:
        values["slug"] = ""

    # Description is required: an event without one renders a bare card and
    # reads as unfinished. Enforced on create, and on any update that would
    # blank it.
    if "description" in data:
        description = coerce_optional_text(data["description"])
        if require_description and not description:
            errors["description"] = "Description is required."
        values["description"] = description
    elif existing is None and require_description:
        errors["description"] = "Description is required."

    for field in ("timezone", "zoom_join_url", "location", "recap_notes"):
        if field in data:
            values[field] = coerce_optional_text(data[field])
    if "timezone" in values and not is_valid_timezone(values["timezone"]):
        errors["timezone"] = "Unknown timezone."

    if "host_email" in data:
        host_email = coerce_optional_text(data["host_email"])
        if host_email:
            try:
                validate_email(host_email)
            except ValidationError:
                errors["host_email"] = "Must be a valid email address."
        values["host_email"] = host_email

    if "recording_url" in data:
        recording_url, error = _validate_optional_url(
            data["recording_url"],
            field="recording_url",
        )
        if error:
            errors["recording_url"] = error
        values["recording_url"] = recording_url

    if "materials" in data:
        materials, error = _validate_materials(data["materials"])
        if error:
            errors["materials"] = error
        else:
            values["materials"] = materials

    if "timestamps" in data:
        timestamps, error = validate_event_timestamps_for_api(data["timestamps"])
        if error:
            errors["timestamps"] = error
        else:
            values["timestamps"] = timestamps
    elif existing is None:
        values["timestamps"] = []

    for field, valid_values in (
        ("kind", VALID_KINDS),
        ("platform", VALID_PLATFORMS),
        ("status", VALID_STATUSES),
        ("external_host", VALID_EXTERNAL_HOSTS),
    ):
        if field in data:
            value = coerce_optional_text(data[field])
            if value not in valid_values:
                errors[field] = "Unknown choice."
            values[field] = value

    # Operator-bound existing Zoom meeting (see WRITABLE_FIELDS). The numeric
    # meeting id of a Zoom meeting created outside the platform; empty clears.
    # Rejected for non-zoom platforms so a stray id can never silence the
    # custom-platform recording flow.
    if "zoom_meeting_id" in data:
        zoom_meeting_id = coerce_optional_text(data["zoom_meeting_id"])
        if zoom_meeting_id and (
            not zoom_meeting_id.isascii()
            or not zoom_meeting_id.isdigit()
            or len(zoom_meeting_id) > 32
        ):
            errors["zoom_meeting_id"] = (
                "Must be an empty string or a numeric Zoom meeting id."
            )
        else:
            candidate_platform = values.get(
                "platform",
                existing.platform if existing is not None else "zoom",
            )
            if zoom_meeting_id and candidate_platform != "zoom":
                errors["zoom_meeting_id"] = (
                    "Only zoom-platform events can carry a Zoom meeting id."
                )
            else:
                values["zoom_meeting_id"] = zoom_meeting_id

    if "required_level" in data:
        try:
            required_level = int(data["required_level"])
        except (TypeError, ValueError):
            required_level = None
        if required_level not in VALID_REQUIRED_LEVELS:
            errors["required_level"] = "Unknown tier level."
        values["required_level"] = required_level

    if "tags" in data:
        tags = data["tags"]
        if not isinstance(tags, list) or not all(
            isinstance(tag, str) for tag in tags
        ):
            errors["tags"] = "Must be an array of strings."
        else:
            values["tags"] = tags

    if "published" in data:
        if not isinstance(data["published"], bool):
            errors["published"] = "Must be a boolean."
        values["published"] = data["published"]

    # Issue #1358: attach/detach a series by pk or slug (null detaches). An
    # unknown series is a field-level 422, never a 404 on the event. Resolving
    # here (before ``_apply_event_values``) leaves ``series_position`` /
    # ``title_is_auto`` / the title untouched — an ad-hoc attach never
    # renumbers or renames.
    if "event_series" in data:
        raw_event_series = data["event_series"]
        lookup_value = (
            raw_event_series.strip()
            if isinstance(raw_event_series, str)
            else raw_event_series
        )
        series_result = resolve_event_series(lookup_value)
        resolved = (
            series_result.status is EventSeriesLookupStatus.FOUND
            or (
                series_result.status is EventSeriesLookupStatus.BLANK
                and raw_event_series is None
            )
        )
        if not resolved:
            errors["event_series"] = "Unknown event series."
        else:
            values["event_series"] = series_result.event_series

    start_supplied = "start_datetime" in data
    end_supplied = "end_datetime" in data

    if start_supplied:
        start_datetime, error = _parse_iso_datetime(data["start_datetime"])
        if error:
            errors["start_datetime"] = error
        values["start_datetime"] = start_datetime
    elif existing is None:
        errors["start_datetime"] = "Start datetime is required."

    if end_supplied:
        end_datetime, error = _parse_iso_datetime(data["end_datetime"])
        if error:
            errors["end_datetime"] = error
        values["end_datetime"] = end_datetime

    candidate_start = values.get(
        "start_datetime",
        existing.start_datetime if existing is not None else None,
    )
    if existing is None and not end_supplied and candidate_start is not None:
        values["end_datetime"] = candidate_start + timedelta(hours=1)
    candidate_end = values.get(
        "end_datetime",
        existing.end_datetime if existing is not None else None,
    )
    if candidate_start is not None and candidate_end is not None:
        if candidate_end <= candidate_start:
            errors["end_datetime"] = "Must be after start_datetime."

    title_for_slug = values.get(
        "title",
        existing.title if existing is not None else "",
    )
    if "slug" in values and not values["slug"]:
        values["slug"] = slugify(title_for_slug)
    if existing is None and not values.get("slug") and title_for_slug:
        values["slug"] = slugify(title_for_slug)

    if "slug" in values and values["slug"]:
        duplicate_qs = Event.objects.filter(slug=values["slug"])
        if existing is not None:
            duplicate_qs = duplicate_qs.exclude(pk=existing.pk)
        if duplicate_qs.exists():
            errors["slug"] = "Slug already in use."

    return values, errors


def _validate_host_ids(data):
    """Return ``(host_ids_or_None, errors)`` for an optional host_ids payload."""
    if "host_ids" not in data:
        return None, {}

    raw_host_ids = data["host_ids"]
    if not isinstance(raw_host_ids, list):
        return None, {"host_ids": "Must be an array of host ids."}

    host_ids = []
    for value in raw_host_ids:
        if isinstance(value, bool) or not isinstance(value, int):
            return None, {"host_ids": "Must be an array of integer host ids."}
        host_ids.append(value)

    if len(set(host_ids)) != len(host_ids):
        return None, {"host_ids": "Duplicate host ids are not allowed."}

    existing_ids = set(
        Host.objects.filter(id__in=host_ids).values_list("id", flat=True)
    )
    unknown_ids = [host_id for host_id in host_ids if host_id not in existing_ids]
    if unknown_ids:
        return None, {
            "host_ids": (
                "Unknown host id"
                if len(unknown_ids) == 1
                else "Unknown host ids"
            )
            + f": {', '.join(str(host_id) for host_id in unknown_ids)}."
        }
    return host_ids, {}


def _set_event_hosts(event, host_ids):
    """Replace event hosts with the supplied ids, preserving list order."""
    if host_ids is None:
        return
    EventHost.objects.filter(event=event).delete()
    EventHost.objects.bulk_create([
        EventHost(event=event, host_id=host_id, position=position)
        for position, host_id in enumerate(host_ids)
    ])
    event._prefetched_objects_cache = {}


def _apply_event_values(event, values):
    for field, value in values.items():
        if field in WRITABLE_FIELDS:
            setattr(event, field, value)
    if event.platform == "custom":
        event.zoom_meeting_id = ""


def _save_event_or_error(event):
    try:
        event.save()
    except ValidationError as exc:
        message = "; ".join(exc.messages) if hasattr(exc, "messages") else str(exc)
        return validation_response({"event": message})
    except IntegrityError:
        return validation_response({"slug": "Slug already in use."})
    return None


def _validate_create_zoom(data, *, platform):
    """Validate the write-only ``create_zoom`` action trigger.

    Returns ``(create_zoom_bool, error_response_or_None)``. The boolean is the
    parsed flag (defaulting to ``False`` when absent); the second item is a
    pre-save validation error response that must abort the request before any
    row is created/updated, or ``None`` when the request may proceed.
    """
    if "create_zoom" not in data:
        return False, None
    value = data["create_zoom"]
    if not isinstance(value, bool):
        return False, validation_response({"create_zoom": "Must be a boolean."})
    if value and platform != "zoom":
        return value, validation_response(
            {"create_zoom": "create_zoom is only valid when platform is 'zoom'."}
        )
    return value, None


def _maybe_create_zoom_meeting(event, create_zoom):
    """Provision a Zoom meeting after the event row is saved (fail-soft).

    Idempotent: a no-op when the event already carries a ``zoom_meeting_id``.
    On any failure the event is kept and a non-fatal message string is
    returned so the caller can surface it as ``zoom_error``.
    """
    if not create_zoom:
        return None
    if event.zoom_meeting_id:
        return None
    try:
        result = create_meeting(event)
    except ZoomAPIError as exc:
        logger.exception("create_zoom: Zoom meeting creation failed for %s", event.slug)
        return str(exc)
    except Exception as exc:  # noqa: BLE001 - fail soft, never roll back the event
        logger.exception(
            "create_zoom: unexpected error creating Zoom meeting for %s", event.slug
        )
        return str(exc) or "Failed to create Zoom meeting."
    event.zoom_meeting_id = result["meeting_id"]
    event.zoom_join_url = result["join_url"]
    event.save(update_fields=["zoom_meeting_id", "zoom_join_url"])
    return None


BANNER_DISABLED_MESSAGE = (
    "Banner generator is not configured; no banner was generated."
)


def _validate_generate_banner(data, *, default):
    """Validate the write-only ``generate_banner`` action trigger (issue #995).

    ``generate_banner`` is an action trigger, never a stored model field. It is
    not in ``WRITABLE_FIELDS`` and never appears in ``serialize_event`` output.

    Returns ``(generate_banner_bool, error_response_or_None)``. The boolean is
    the parsed flag — ``default`` when the key is absent (``True`` on create so
    the API auto-generates the social image; ``False`` on update so an unrelated
    edit never silently re-renders). The second item is a pre-save validation
    error response that must abort the request before any row is mutated, or
    ``None`` when the request may proceed.
    """
    if "generate_banner" not in data:
        return default, None
    value = data["generate_banner"]
    if not isinstance(value, bool):
        return default, validation_response(
            {"generate_banner": "Must be a boolean."}
        )
    return value, None


def _maybe_enqueue_banner(event, generate_banner):
    """Force-enqueue a banner render after the event row is saved (fail-soft).

    When ``generate_banner`` is true and the generator is configured, calls
    ``enqueue_force('event', event.pk)`` exactly once and returns
    ``(task_id, None)``. When the generator is not configured, returns
    ``(None, BANNER_DISABLED_MESSAGE)`` so the caller can surface a non-fatal
    ``banner_error`` key without rolling back the event. A no-op (``(None,
    None)``) when ``generate_banner`` is false.
    """
    if not generate_banner:
        return None, None
    if not banner_generator_is_enabled():
        return None, BANNER_DISABLED_MESSAGE
    task_id = enqueue_force("event", event.pk)
    return task_id, None


@token_required
@csrf_exempt
@require_methods("GET", "POST", "DELETE")
@openapi_spec(
    tag="Events",
    summary="List, create, or attempt to delete events",
    methods={
        "GET": {
            "summary": "List events",
            "query": {
                "status": {
                    "type": "string",
                    "enum": _VALID_STATUSES_ENUM,
                    "required": False,
                },
                "origin": {
                    "type": "string",
                    "enum": _VALID_ORIGINS_ENUM,
                    "required": False,
                },
                "q": {
                    "type": "string",
                    "required": False,
                    "description": "icontains match on title.",
                },
            },
            "responses": {
                200: {
                    "description": "List of events.",
                    "example": {"events": [_EVENT_EXAMPLE]},
                },
                422: {"description": "Unknown filter value."},
            },
        },
        "POST": {
            "summary": "Create a Studio-origin event",
            "description": (
                "Studio/API-origin events can be created through this "
                "endpoint. GitHub-origin events are read-only here."
            ),
            "request_body": {
                "required": ["title", "start_datetime"],
                "properties": {
                    "title": {"type": "string"},
                    "slug": {"type": "string"},
                    "description": {"type": "string"},
                    "kind": {"type": "string"},
                    "platform": {"type": "string"},
                    "start_datetime": {
                        "type": "string",
                        "format": "date-time",
                    },
                    "end_datetime": {
                        "type": "string",
                        "format": "date-time",
                    },
                    "timezone": {"type": "string"},
                    "zoom_join_url": {"type": "string"},
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "required_level": {"type": "integer"},
                    "status": {"type": "string"},
                    "event_series": _EVENT_SERIES_REQUEST_SCHEMA,
                    "external_host": {"type": "string"},
                    "published": {"type": "boolean"},
                    "host_email": {
                        "type": "string",
                        "format": "email",
                        "description": (
                            "Optional. Email address of a platform user who "
                            "should receive an ordinary attendee registration "
                            "for the event. This field grants no event "
                            "administration capability. Blank or non-resolvable "
                            "emails do not create a registration."
                        ),
                    },
                    "recording_url": {
                        "type": "string",
                        "format": "uri",
                        "description": (
                            "Optional primary recording URL. Empty string "
                            "clears the field."
                        ),
                    },
                    "recap_notes": _RECAP_NOTES_REQUEST_SCHEMA,
                    "materials": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "url": {"type": "string", "format": "uri"},
                                "type": {"type": "string"},
                            },
                            "required": ["title", "url"],
                        },
                        "description": (
                            "Ordered recording materials. Each item needs a "
                            "title and URL; type is optional. Empty array "
                            "clears materials."
                        ),
                    },
                    "timestamps": _TIMESTAMPS_SCHEMA,
                    "host_ids": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": (
                            "Optional. Ordered event host ids. Empty array "
                            "clears all hosts."
                        ),
                    },
                    "zoom_meeting_id": {
                        "type": "string",
                        "description": (
                            "Optional. Numeric id of a Zoom meeting created "
                            "outside the platform (empty string clears it). "
                            "Binding it engages the recording pipeline "
                            "(dapier-triggered sync-transcript intake, "
                            "transcript sync, S3 upload) for meetings "
                            "create_zoom did not provision. Rejected on "
                            "non-zoom platforms."
                        ),
                    },
                    "create_zoom": {
                        "type": "boolean",
                        "writeOnly": True,
                        "description": (
                            "Write-only action trigger. When true and "
                            "platform is 'zoom', provisions a real Zoom "
                            "meeting and populates zoom_join_url / "
                            "zoom_meeting_id. Idempotent; never stored or "
                            "returned. On Zoom failure the event still "
                            "persists and the body carries a non-fatal "
                            "zoom_error key."
                        ),
                    },
                    "generate_banner": {
                        "type": "boolean",
                        "writeOnly": True,
                        "description": (
                            "Write-only action trigger. Defaults to true on "
                            "create: the API auto-renders the 1200x630 "
                            "social/banner image in the background. Set false "
                            "to skip. Never stored or returned. When enqueued "
                            "the response carries banner_task_id (poll "
                            "/api/worker/tasks/<id>); when the generator is "
                            "unconfigured the event still persists and the "
                            "body carries a non-fatal banner_error key."
                        ),
                    },
                },
                "example": {
                    "title": "Office Hours: May 5",
                    "start_datetime": "2026-05-05T17:00:00+02:00",
                    "host_email": "host@example.com",
                    "host_ids": [1],
                    "timestamps": [
                        {
                            "time": "16:00",
                            "title": "Setup",
                        }
                    ],
                },
            },
            "responses": {
                201: {
                    "description": "Event created.",
                    "example": _EVENT_EXAMPLE,
                },
                400: {"description": "Invalid JSON body."},
                422: {
                    "description": (
                        "Validation error or attempt to write a "
                        "read-only origin field."
                    ),
                },
            },
        },
        "DELETE": {
            "summary": "DELETE is not available on this route",
            "description": (
                "Event deletion is intentionally unavailable through "
                "the API; operators must use Studio so ownership and "
                "sync rules stay explicit."
            ),
            "responses": {
                405: {
                    "description": "Event deletion is not available.",
                    "example": {
                        "error": DELETE_NOT_AVAILABLE_MESSAGE,
                        "code": "event_delete_not_available",
                    },
                },
            },
        },
    },
)
def events_collection(request):
    """GET/POST/DELETE ``/api/events``."""
    if request.method == "DELETE":
        return delete_not_available_response(
            DELETE_NOT_AVAILABLE_MESSAGE,
            "event_delete_not_available",
        )

    if request.method == "GET":
        qs = (
            Event.objects
            .select_related("event_series")
            .prefetch_related(_host_prefetch())
            .all()
        )
        status_filter = request.GET.get("status")
        if status_filter:
            if status_filter not in VALID_STATUSES:
                return validation_response({"status": "Unknown status."})
            if status_filter == "upcoming":
                qs = qs.filter(status="upcoming").exclude(
                    ended_upcoming_events_q(),
                )
            elif status_filter == "completed":
                qs = qs.filter(Q(status="completed") | ended_upcoming_events_q())
            else:
                qs = qs.filter(status=status_filter)

        origin_filter = request.GET.get("origin")
        if origin_filter:
            if origin_filter not in VALID_ORIGINS:
                return validation_response({"origin": "Unknown origin."})
            qs = qs.filter(origin=origin_filter)

        query = request.GET.get("q")
        if query:
            qs = qs.filter(title__icontains=query)

        return JsonResponse(
            {"events": [serialize_event(event) for event in qs]},
            status=200,
        )

    data, parse_error = parse_json_body(request)
    if parse_error is not None:
        return parse_error
    if not isinstance(data, dict):
        return body_must_be_object_response()

    for field in sorted(READ_ONLY_FIELDS):
        if field in data:
            return read_only_field_response(field)

    values, errors = _collect_event_values(data, existing=None)
    host_ids, host_errors = _validate_host_ids(data)
    errors.update(host_errors)
    if errors:
        return validation_response(errors)

    effective_platform = values.get("platform", "zoom")
    create_zoom, zoom_error_response = _validate_create_zoom(
        data, platform=effective_platform
    )
    if zoom_error_response is not None:
        return zoom_error_response

    # ``generate_banner`` defaults ON for create — a missing social image is a
    # visible defect, so the API auto-renders unless the caller opts out.
    generate_banner, banner_error_response = _validate_generate_banner(
        data, default=True
    )
    if banner_error_response is not None:
        return banner_error_response

    with transaction.atomic():
        event = Event(
            kind="standard",
            platform="zoom",
            timezone=resolve_event_creation_timezone(request.user),
            status="draft",
            required_level=0,
            published=True,
            tags=[],
            location="",
            external_host="",
            origin="studio",
            source_repo="",
        )
        _apply_event_values(event, values)
        save_error = _save_event_or_error(event)
        if save_error is not None:
            return save_error
        _set_event_hosts(event, host_ids)

    zoom_error = _maybe_create_zoom_meeting(event, create_zoom)
    # Run the shared occurrence lifecycle after the save transaction and
    # create_zoom step. Series enrollment stays best-effort/idempotent, while
    # the host receives the ordinary attendee registration lifecycle.
    run_occurrence_publication_lifecycle(event)
    # Banner enqueue runs LAST in the compose-time chain (zoom -> host
    # registration -> banner) so any populated state is current. Soft-fails
    # independently with a ``banner_error`` key; never rolls back the event.
    banner_task_id, banner_error = _maybe_enqueue_banner(event, generate_banner)
    body = serialize_event(event)
    if zoom_error is not None:
        body["zoom_error"] = zoom_error
    if banner_error is not None:
        body["banner_error"] = banner_error
    elif generate_banner:
        body["banner_task_id"] = banner_task_id
    return JsonResponse(body, status=201)


@token_required
@csrf_exempt
@require_methods("GET", "PATCH", "DELETE")
@openapi_spec(
    tag="Events",
    summary="Retrieve, update, or attempt to delete an event",
    methods={
        "GET": {
            "summary": "Retrieve an event",
            "description": (
                "Detail responses populate ``banner_status`` with the most "
                "recent banner-render task state (none / in_progress / "
                "success / failed plus a ``result_excerpt`` on failure). "
                "Collection, create, and update responses leave it null."
            ),
            "responses": {
                200: {
                    "description": "Event detail.",
                    "example": _EVENT_EXAMPLE,
                },
                404: {
                    "description": "Event not found.",
                    "example": {
                        "error": "Event not found",
                        "code": "unknown_event",
                    },
                },
            },
        },
        "PATCH": {
            "summary": "Update an event",
            "description": (
                "Synced GitHub events are read-only through this API "
                "and return 409 ``synced_event_read_only``."
            ),
            "request_body": {
                "properties": {
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "status": {"type": "string"},
                    "event_series": _EVENT_SERIES_REQUEST_SCHEMA,
                    "published": {"type": "boolean"},
                    "host_email": {
                        "type": "string",
                        "format": "email",
                        "description": (
                            "Optional. Email address of a platform user who "
                            "should receive an ordinary attendee registration "
                            "for the event. This field grants no event "
                            "administration capability. Adding a resolvable "
                            "user to a published upcoming event sends the "
                            "ordinary registration confirmation. Empty string "
                            "clears the field."
                        ),
                    },
                    "recording_url": {
                        "type": "string",
                        "format": "uri",
                        "description": (
                            "Optional primary recording URL. Empty string "
                            "clears the field."
                        ),
                    },
                    "recap_notes": _RECAP_NOTES_REQUEST_SCHEMA,
                    "materials": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "url": {"type": "string", "format": "uri"},
                                "type": {"type": "string"},
                            },
                            "required": ["title", "url"],
                        },
                        "description": (
                            "Ordered recording materials. Each item needs a "
                            "title and URL; type is optional. Empty array "
                            "clears materials."
                        ),
                    },
                    "timestamps": _TIMESTAMPS_SCHEMA,
                    "host_ids": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": (
                            "Optional. Ordered event host ids. Empty array "
                            "clears all hosts."
                        ),
                    },
                    "zoom_meeting_id": {
                        "type": "string",
                        "description": (
                            "Optional. Numeric id of a Zoom meeting created "
                            "outside the platform (empty string clears it). "
                            "Binding it engages the recording pipeline "
                            "(dapier-triggered sync-transcript intake, "
                            "transcript sync, S3 upload) for meetings "
                            "create_zoom did not provision. Rejected on "
                            "non-zoom platforms."
                        ),
                    },
                    "create_zoom": {
                        "type": "boolean",
                        "writeOnly": True,
                        "description": (
                            "Write-only action trigger. When true and the "
                            "event's platform is 'zoom' with no existing "
                            "meeting, provisions a Zoom meeting and populates "
                            "zoom_join_url / zoom_meeting_id. Idempotent; "
                            "never stored or returned. On Zoom failure the "
                            "event still persists and the body carries a "
                            "non-fatal zoom_error key."
                        ),
                    },
                    "generate_banner": {
                        "type": "boolean",
                        "writeOnly": True,
                        "description": (
                            "Write-only action trigger. Explicit-only on "
                            "PATCH (default off): only an explicit true "
                            "re-enqueues a forced banner render after the "
                            "update is saved, so an unrelated edit never "
                            "silently re-renders. Never stored or returned."
                        ),
                    },
                },
                "example": {
                    "status": "completed",
                    "published": True,
                    "recording_url": "https://www.youtube.com/watch?v=16EUIZQTiAo",
                    "materials": [
                        {
                            "title": "Workshop notes",
                            "url": "https://docs.example.com/workshop-notes",
                            "type": "doc",
                        }
                    ],
                    "timestamps": [
                        {
                            "time_seconds": 960,
                            "label": "Setup",
                        }
                    ],
                },
            },
            "responses": {
                200: {
                    "description": "Event updated.",
                    "example": _EVENT_EXAMPLE,
                },
                400: {"description": "Invalid JSON body."},
                404: {"description": "Event not found."},
                409: {
                    "description": "Synced GitHub event cannot be edited.",
                    "example": {
                        "error": "Synced GitHub events are read-only through this API",
                        "code": "synced_event_read_only",
                    },
                },
                422: {
                    "description": (
                        "Validation error or attempt to write a "
                        "read-only origin field."
                    ),
                },
            },
        },
        "DELETE": {
            "summary": "DELETE is not available on this route",
            "responses": {
                405: {
                    "description": "Event deletion is not available.",
                    "example": {
                        "error": DELETE_NOT_AVAILABLE_MESSAGE,
                        "code": "event_delete_not_available",
                    },
                },
            },
        },
    },
)
def event_detail(request, slug):
    """GET/PATCH/DELETE ``/api/events/<slug>``."""
    if request.method == "DELETE":
        return delete_not_available_response(
            DELETE_NOT_AVAILABLE_MESSAGE,
            "event_delete_not_available",
        )

    event = (
        Event.objects
        .select_related("event_series")
        .prefetch_related(_host_prefetch())
        .filter(slug=slug)
        .first()
    )
    if event is None:
        return error_response(
            "Event not found",
            "unknown_event",
            status=404,
        )

    if request.method == "GET":
        return JsonResponse(
            serialize_event(event, banner_status=_event_banner_status(event)),
            status=200,
        )

    if event.origin == "github" or is_synced(event):
        return error_response(
            "Synced GitHub events are read-only through this API",
            "synced_event_read_only",
            status=409,
        )

    data, parse_error = parse_json_body(request)
    if parse_error is not None:
        return parse_error
    if not isinstance(data, dict):
        return body_must_be_object_response()

    for field in sorted(READ_ONLY_FIELDS):
        if field in data:
            return read_only_field_response(field)

    values, errors = _collect_event_values(data, existing=event)
    host_ids, host_errors = _validate_host_ids(data)
    errors.update(host_errors)
    if errors:
        return validation_response(errors)

    effective_platform = values.get("platform", event.platform)
    create_zoom, zoom_error_response = _validate_create_zoom(
        data, platform=effective_platform
    )
    if zoom_error_response is not None:
        return zoom_error_response

    # On PATCH ``generate_banner`` is explicit-only (default off): an unrelated
    # edit must not silently re-render. Only an explicit ``true`` re-enqueues.
    generate_banner, banner_error_response = _validate_generate_banner(
        data, default=False
    )
    if banner_error_response is not None:
        return banner_error_response

    old_event = Event.objects.get(pk=event.pk)
    old_start = old_event.start_datetime
    old_end = old_event.end_datetime
    old_status = old_event.status

    with transaction.atomic():
        _apply_event_values(event, values)
        save_error = _save_event_or_error(event)
        if save_error is not None:
            return save_error
        _set_event_hosts(event, host_ids)

    if should_notify_cancellation(event, old_status):
        enqueue_cancellation_update(event, old_status)
    else:
        enqueue_schedule_update(event, old_start, old_end)

    zoom_error = sync_or_delete_zoom_meeting(event, old_event)
    create_zoom_error = _maybe_create_zoom_meeting(event, create_zoom)
    if zoom_error is None:
        zoom_error = create_zoom_error
    # Run the same shared occurrence lifecycle as Studio. This enrolls standing
    # series registrants when the resulting event is eligible, and preserves
    # best-effort host registration for publish/host-email updates.
    run_occurrence_publication_lifecycle(event)
    # Banner enqueue runs after the save + zoom + host-registration steps so a
    # forced re-render reflects any populated state. Explicit-only here.
    banner_task_id, banner_error = _maybe_enqueue_banner(event, generate_banner)
    body = serialize_event(event)
    if zoom_error is not None:
        body["zoom_error"] = zoom_error
    if banner_error is not None:
        body["banner_error"] = banner_error
    elif generate_banner:
        body["banner_task_id"] = banner_task_id
    return JsonResponse(body, status=200)


@csrf_exempt
@token_required
@require_methods("POST")
@openapi_spec(
    tag="Events",
    summary="Promote an event's registrations to its series",
    methods={
        "POST": {
            "summary": "Promote registrations to the series",
            "description": (
                "For every user registered for this event, creates the standing "
                "series-registration flag on the event's series and fans it out "
                "into per-event registrations across the series' eligible "
                "upcoming occurrences. The event's own registrations are left "
                "intact. Idempotent: users already series-registered are "
                "counted, not duplicated. Requires the event to be linked to a "
                "series."
            ),
            "responses": {
                200: {
                    "description": "Promotion summary.",
                    "example": {
                        "series_slug": "inference-engineering-book-club",
                        "registrants": 12,
                        "new_series_flags": 10,
                        "already_series": 2,
                        "fanned_out": 9,
                    },
                },
                401: {"description": "Missing, invalid, or non-staff token."},
                404: {"description": "Event not found."},
                422: {"description": "Event is not linked to a series."},
            },
        },
    },
)
def event_promote_registrations_to_series(request, slug):
    """POST ``/api/events/<slug>/promote-registrations-to-series``.

    Widens each of the event's signups into a standing series registration and
    fans it out across the series' upcoming occurrences. The event's own
    registrations stay intact; sibling occurrences gain the audience.
    """
    event = Event.objects.filter(slug=slug).first()
    if event is None:
        return error_response("Event not found", "unknown_event", status=404)
    if event.event_series_id is None:
        return error_response(
            "Event is not linked to a series",
            "event_not_in_series",
            status=422,
        )
    summary = promote_event_registrations_to_series(event)
    return JsonResponse(summary)


@csrf_exempt
@token_required
@require_methods("POST")
@openapi_spec(
    tag="Events",
    summary="Force-sync an event's stored state to its Zoom meeting",
    methods={
        "POST": {
            "summary": "Force-sync an existing Zoom meeting",
            "description": (
                "PATCHes the same stored Zoom meeting from the event's current "
                "title, start/end datetimes, timezone, and canonical meeting "
                "settings. This action does not save the event, notify "
                "attendees, regenerate a banner, create a meeting, or change "
                "the stored meeting ID/join URL. Repeating it is safe and "
                "convergent. Only future, non-cancelled, Studio/API-origin "
                "Zoom events with an existing meeting ID are eligible."
            ),
            "responses": {
                200: {
                    "description": "Zoom accepted the meeting PATCH.",
                    "example": {
                        "zoom_sync_status": "synced",
                        "zoom_meeting_id": "83220656366",
                    },
                },
                401: {
                    "description": "Missing, invalid, or non-staff token.",
                },
                404: {
                    "description": "Event not found.",
                    "example": {
                        "error": "Event not found",
                        "code": "unknown_event",
                    },
                },
                409: {
                    "description": "Synced/content-owned event is read-only.",
                    "example": {
                        "error": (
                            "Synced GitHub events cannot be force-synced "
                            "through this action"
                        ),
                        "code": "synced_event_read_only",
                    },
                },
                422: {
                    "description": (
                        "Event is not an eligible active Zoom meeting."
                    ),
                    "example": {
                        "error": "Event is not eligible for Zoom sync",
                        "code": "zoom_sync_ineligible",
                        "details": {"reason": "missing_meeting_id"},
                    },
                },
                502: {
                    "description": (
                        "Zoom/auth/network sync failed; local event unchanged."
                    ),
                    "example": {
                        "error": (
                            "Zoom meeting sync failed. The local event was "
                            "not changed."
                        ),
                        "code": "zoom_sync_failed",
                        "details": {
                            "operation": "update_meeting",
                            "zoom_meeting_id": "83220656366",
                            "http_status": 400,
                            "provider_code": 300,
                            "provider_message": "Invalid parameter.",
                        },
                    },
                },
            },
        },
    },
)
def event_sync_zoom(request, slug):
    """POST ``/api/events/<slug>/sync-zoom`` deliberate idempotent retry."""
    event = Event.objects.filter(slug=slug).first()
    if event is None:
        return error_response(
            "Event not found",
            "unknown_event",
            status=404,
        )

    if event.origin == "github" or is_synced(event):
        return error_response(
            "Synced GitHub events cannot be force-synced through this action",
            "synced_event_read_only",
            status=409,
        )

    ineligible_reason = None
    if event.platform != "zoom":
        ineligible_reason = "custom_platform"
    elif not event.zoom_meeting_id:
        ineligible_reason = "missing_meeting_id"
    elif event.status == "cancelled":
        ineligible_reason = "cancelled"
    elif (
        event.status == "completed"
        or event.effective_end_datetime <= timezone.now()
    ):
        ineligible_reason = "ended"

    if ineligible_reason is not None:
        return error_response(
            "Event is not eligible for Zoom sync",
            "zoom_sync_ineligible",
            status=422,
            details={"reason": ineligible_reason},
        )

    zoom_failure = force_sync_zoom_meeting(event)
    if zoom_failure is not None:
        details = {
            key: value
            for key, value in zoom_failure.items()
            if key != "message"
        }
        details["zoom_meeting_id"] = event.zoom_meeting_id
        return error_response(
            zoom_failure["message"],
            "zoom_sync_failed",
            status=502,
            details=details,
        )

    return JsonResponse(
        {
            "zoom_sync_status": "synced",
            "zoom_meeting_id": event.zoom_meeting_id,
        },
        status=200,
    )


@csrf_exempt
@token_required
@require_methods("POST")
@openapi_spec(
    tag="Events",
    summary="Retry a stuck Zoom recording S3 upload",
    methods={
        "POST": {
            "summary": "Retry a stuck Zoom recording S3 upload",
            "description": (
                "Claims an expired or missing Zoom-to-S3 upload lease and "
                "enqueues download/upload again. Allowed for GitHub-synced "
                "events because the recording file is operational state. "
                "Does not return the Zoom download URL."
            ),
            "responses": {
                200: {
                    "description": "Upload queued.",
                    "example": {"recording_upload_status": "in_progress"},
                },
                401: {"description": "Missing, invalid, or non-staff token."},
                404: {"description": "Event not found."},
                409: {
                    "description": (
                        "Already uploaded, upload already running, or an "
                        "edited recording is attached."
                    ),
                },
                422: {"description": "No stored Zoom download URL."},
            },
        },
    },
)
def event_retry_recording_upload(request, slug):
    """POST ``/api/events/<slug>/retry-recording-upload``."""
    event = Event.objects.filter(slug=slug).first()
    if event is None:
        return error_response(
            "Event not found",
            "unknown_event",
            status=404,
        )

    _event, result = claim_and_enqueue_recording_upload(
        event.pk,
        source="API retry",
    )
    if result == "queued":
        return JsonResponse(
            {"recording_upload_status": RECORDING_UPLOAD_STATUS_IN_PROGRESS},
            status=200,
        )
    if result == RECORDING_UPLOAD_STATUS_EDITED:
        return error_response(
            "An edited recording is attached; the Zoom original is not re-uploaded.",
            "recording_edited",
            status=409,
        )
    if result == RECORDING_UPLOAD_STATUS_UPLOADED:
        return error_response(
            "Recording is already on S3.",
            "recording_already_uploaded",
            status=409,
        )
    if result == RECORDING_UPLOAD_STATUS_IN_PROGRESS:
        return error_response(
            "Recording upload is already in progress.",
            "recording_upload_in_progress",
            status=409,
        )
    if result == RECORDING_UPLOAD_STATUS_IDLE:
        return error_response(
            "No Zoom download URL yet.",
            "recording_download_url_missing",
            status=422,
        )
    return error_response(
        "Event not found",
        "unknown_event",
        status=404,
    )


@token_required
@csrf_exempt
@require_methods("POST")
@openapi_spec(
    tag="Events",
    summary="Force-regenerate an event's social/banner image",
    methods={
        "POST": {
            "summary": "Force-regenerate an event banner",
            "description": (
                "Force-enqueues a banner-generator render for an existing "
                "event and returns the django-q task id. The render runs as a "
                "background task; the resolved banner_url stays empty until the "
                "worker finishes, so poll GET /api/worker/tasks/<task_id> (or "
                "re-GET the event: banner_status reports the render outcome, "
                "including a failed state with result_excerpt when the Lambda "
                "render errored). Regeneration is ALLOWED for "
                "synced/GitHub-origin events: the PATCH read-only rule protects "
                "content fields owned by the source repo, but the auto-banner is "
                "derived presentation state the platform owns regardless of "
                "origin (the sync pipeline itself enqueues renders for synced "
                "records), so there is no 409 here. Returns 422 "
                "banner_generator_not_configured (no enqueue) when the generator "
                "is not configured."
            ),
            "responses": {
                202: {
                    "description": "Render queued.",
                    "example": {
                        "status": "queued",
                        "event_id": 42,
                        "slug": "office-hours-2026-05-05",
                        "task_id": "a1b2c3d4e5f6",
                    },
                },
                404: {
                    "description": "Event not found.",
                    "example": {
                        "error": "Event not found",
                        "code": "unknown_event",
                    },
                },
                422: {
                    "description": "Banner generator is not configured.",
                    "example": {
                        "error": (
                            "Banner generator is not configured. Add the "
                            "function URL and bearer token under Studio "
                            "Settings first."
                        ),
                        "code": "banner_generator_not_configured",
                    },
                },
            },
        },
    },
)
def event_regenerate_banner(request, slug):
    """POST ``/api/events/<slug>/regenerate-banner`` (issue #995)."""
    event = Event.objects.filter(slug=slug).first()
    if event is None:
        return error_response(
            "Event not found",
            "unknown_event",
            status=404,
        )

    if not banner_generator_is_enabled():
        return error_response(
            "Banner generator is not configured. Add the function URL and "
            "bearer token under Studio Settings first.",
            "banner_generator_not_configured",
            status=422,
        )

    # ``enqueue_force`` may return ``None`` even when enabled (e.g. a race where
    # the row vanished). That is a swallowed enqueue, not a server error: still
    # return 202 with ``task_id: null`` so the operator can re-check via Studio.
    task_id = enqueue_force("event", event.pk)
    return JsonResponse(
        {
            "status": "queued",
            "event_id": event.pk,
            "slug": event.slug,
            "task_id": task_id,
        },
        status=202,
    )


@token_required
@csrf_exempt
@require_methods("POST")
@openapi_spec(
    tag="Events",
    summary="Notify event registrants that the linked workshop is ready",
    methods={
        "POST": {
            "summary": "Send workshop-ready broadcast",
            "description": (
                "Sends the event-level workshop-ready transactional email to "
                "active event registrants plus host recipients, creates in-app "
                "notifications for platform users, and skips recipients already "
                "sent via the per-recipient idempotency key. The event must have "
                "a linked published workshop."
            ),
            "responses": {
                200: {
                    "description": "Broadcast attempted.",
                    "example": {
                        "event": {
                            "id": 42,
                            "slug": "ai-agents-live",
                            "title": "AI Agents Live",
                        },
                        "workshop": {
                            "id": 9,
                            "slug": "ai-agents",
                            "title": "AI Agents",
                            "url": "/workshops/ai-agents",
                        },
                        "emailed": 3,
                        "notified": 2,
                        "already_sent": 1,
                        "failed": 0,
                        "results": [],
                    },
                },
                401: {
                    "description": "Missing or invalid staff token.",
                    "example": {
                        "error": "Authentication required",
                        "code": "authentication_required",
                    },
                },
                404: {
                    "description": "Event not found.",
                    "example": {
                        "error": "Event not found",
                        "code": "unknown_event",
                    },
                },
                422: {
                    "description": "The event has no linked published workshop.",
                    "example": {
                        "error": "A linked published workshop is required.",
                        "code": "workshop_not_ready",
                    },
                },
            },
        },
    },
)
def event_notify_workshop_ready(request, slug):
    """POST ``/api/events/<slug>/notify-workshop-ready``."""
    event = Event.objects.filter(slug=slug).first()
    if event is None:
        return error_response(
            "Event not found",
            "unknown_event",
            status=404,
        )

    try:
        result = notify_workshop_ready(event)
    except WorkshopReadyNotReady as exc:
        return error_response(
            str(exc),
            "workshop_not_ready",
            status=422,
        )
    return JsonResponse(result, status=200)


@token_required(structured_errors=True)
@csrf_exempt
@require_methods("POST")
@openapi_spec(
    tag="Events",
    summary="Notify everyone interested in an event that its recap is ready",
    methods={
        "POST": {
            "summary": "Send recap-ready notification",
            "description": (
                "After an operator verifies the anonymous public recap page, "
                "send one transactional email and one in-app notification to "
                "everyone interested in this event occurrence: its "
                "registrants/attendees, members of cohorts linked to its "
                "series, and readers of a linked book club. The action is "
                "explicit and idempotent per channel. Same service as "
                "POST /api/events/{event_id}/notify-recap."
            ),
            "request_body": {"body_required": False},
            "responses": {
                200: {
                    "description": (
                        "Delivery attempted. Partial channel failures are "
                        "reported and can be retried safely."
                    ),
                    "schema": {
                        "type": "object",
                        "properties": {
                            "event": {"type": "object"},
                            "recap_url": {"type": "string", "format": "uri"},
                            "eligible": {"type": "integer"},
                            "emailed": {"type": "integer"},
                            "notified": {"type": "integer"},
                            "already_emailed": {"type": "integer"},
                            "already_notified": {"type": "integer"},
                            "already_sent": {"type": "integer"},
                            "skipped_inactive": {"type": "integer"},
                            "skipped": {"type": "integer"},
                            "failed": {"type": "integer"},
                            "results": {
                                "type": "array",
                                "items": _RECAP_NOTIFICATION_OUTCOME_SCHEMA,
                            },
                        },
                    },
                    "example": {
                        "event": {
                            "id": 42,
                            "slug": "ai-shipping-live",
                            "title": "AI Shipping Live",
                        },
                        "recap_url": (
                            "https://aishippinglabs.com/events/42/"
                            "ai-shipping-live/recap"
                        ),
                        "eligible": 1,
                        "emailed": 1,
                        "notified": 1,
                        "already_emailed": 0,
                        "already_notified": 0,
                        "already_sent": 0,
                        "skipped_inactive": 0,
                        "skipped": 0,
                        "failed": 0,
                        "results": [
                            {
                                "user_id": 7,
                                "reasons": [{"source": "registered", "label": ""}],
                                "email_status": "sent",
                                "in_app_status": "sent",
                                "email_log_id": 101,
                                "notification_id": 202,
                            },
                        ],
                    },
                },
                401: {
                    "description": "Missing or invalid staff token.",
                    "schema": _ERROR_RESPONSE_SCHEMA,
                    "example": {
                        "error": "Authentication token required",
                        "code": "authentication_required",
                    },
                },
                404: {
                    "description": "Event not found.",
                    "schema": _ERROR_RESPONSE_SCHEMA,
                },
                422: {
                    "description": (
                        "The public recap-ready guard failed. The stable code "
                        "is recap_not_ready and details.reason identifies why."
                    ),
                    "schema": _ERROR_RESPONSE_SCHEMA,
                    "example": {
                        "error": "Add non-empty recap content first.",
                        "code": "recap_not_ready",
                        "details": {"reason": "missing_recap"},
                    },
                },
                502: {
                    "description": (
                        "Relay campaign submission or delivery failed. "
                        "``error`` carries the failure message and ``details`` "
                        "contains the full delivery summary."
                    ),
                    "schema": _ERROR_RESPONSE_SCHEMA,
                },
            },
        },
    },
)
def event_notify_recap_ready(request, slug):
    """POST ``/api/events/<slug>/notify-recap-ready``."""
    event = Event.objects.filter(slug=slug).first()
    if event is None:
        return error_response(
            "Event not found",
            "unknown_event",
            status=404,
        )

    try:
        result = notify_recap_ready(event, actor=request.user)
    except EventRecapNotReady as exc:
        return error_response(
            str(exc),
            "recap_not_ready",
            status=422,
            details={"reason": exc.reason},
        )
    return _recap_notify_response(result)


def _recap_notify_response(result):
    if result.get("email_error") or result.get("failed", 0) > 0:
        message = (
            result.get("email_error")
            or result.get("in_app_error")
            or f"{result['failed']} recipient(s) failed."
        )
        return error_response(
            message,
            "recap_notification_failed",
            status=502,
            details=result,
        )
    return JsonResponse(result, status=200)


_DRY_RUN_TRUE = {"1", "true", "yes"}
_DRY_RUN_FALSE = {"", "0", "false", "no"}


@token_required(structured_errors=True)
@csrf_exempt
@require_methods("POST")
@openapi_spec(
    tag="Events",
    summary="Notify everyone interested in an event that its recap is ready",
    methods={
        "POST": {
            "summary": "Send or preview the recap-ready notification",
            "description": (
                "Resolve the recap audience for the event by id: its "
                "registrants/attendees, members of cohorts whose event "
                "series is the event's series, and readers of a book club "
                "linked to the event (series or chapter link). Each person "
                "is emailed once (plus one in-app notification) with the "
                "recap link and, when the event has a recording, the watch "
                "link. Sends are idempotent per event and user: re-running "
                "only reaches people not yet emailed. Complaints, permanent "
                "bounces and invalid addresses are skipped; a newsletter "
                "unsubscribe only suppresses recipients with no explicit "
                "sign-up (book-club readers). With dry_run=true nothing is "
                "sent or written: the response lists every recipient with "
                "the reasons they are included and the predicted status, "
                "and reports the readiness guard instead of failing on it."
            ),
            "path_params": {
                "event_id": {"type": "integer", "description": "Event id."},
            },
            "query": {
                "dry_run": {
                    "type": "boolean",
                    "required": False,
                    "description": "true to preview the audience without sending.",
                },
            },
            "request_body": {"body_required": False},
            "responses": {
                200: {
                    "description": (
                        "Send summary (same shape as notify-recap-ready, "
                        "plus by_reason counts), or the dry-run preview when "
                        "dry_run=true."
                    ),
                    "schema": {
                        "type": "object",
                        "properties": {
                            "dry_run": {"type": "boolean"},
                            "event": {"type": "object"},
                            "ready": {"type": "boolean"},
                            "reason": {"type": "string"},
                            "reason_code": {"type": "string"},
                            "recap_url": {"type": "string"},
                            "eligible": {"type": "integer"},
                            "would_email": {"type": "integer"},
                            "emailed": {"type": "integer"},
                            "notified": {"type": "integer"},
                            "already_emailed": {"type": "integer"},
                            "already_sent": {"type": "integer"},
                            "skipped": {"type": "integer"},
                            "failed": {"type": "integer"},
                            "by_reason": {
                                "type": "object",
                                "additionalProperties": {"type": "integer"},
                            },
                            "results": {
                                "type": "array",
                                "items": {
                                    "oneOf": [
                                        _RECAP_PREVIEW_RECIPIENT_SCHEMA,
                                        _RECAP_NOTIFICATION_OUTCOME_SCHEMA,
                                    ],
                                },
                            },
                        },
                    },
                    "example": {
                        "dry_run": True,
                        "event": {
                            "id": 58,
                            "slug": "office-hours-session-2",
                            "title": "Office Hours: Session 2",
                        },
                        "ready": True,
                        "reason": "",
                        "reason_code": "",
                        "recap_url": (
                            "https://aishippinglabs.com/events/58/"
                            "office-hours-session-2/recap"
                        ),
                        "eligible": 1,
                        "would_email": 1,
                        "already_emailed": 0,
                        "skipped": 0,
                        "by_reason": {"cohort": 1, "registered": 1},
                        "results": [
                            {
                                "user_id": 7,
                                "email": "member@example.com",
                                "name": "Ada Lovelace",
                                "reasons": [
                                    {"source": "registered", "label": ""},
                                    {
                                        "source": "cohort",
                                        "label": "AI Engineering Buildcamp - Cohort 4",
                                    },
                                ],
                                "email_status": "would_send",
                                "in_app_status": "would_notify",
                            },
                        ],
                    },
                },
                400: {
                    "description": "dry_run is not a boolean (code invalid_dry_run).",
                    "schema": _ERROR_RESPONSE_SCHEMA,
                },
                401: {
                    "description": "Missing or invalid staff token.",
                    "schema": _ERROR_RESPONSE_SCHEMA,
                },
                404: {
                    "description": "Event not found.",
                    "schema": _ERROR_RESPONSE_SCHEMA,
                },
                422: {
                    "description": (
                        "Send only: the public recap-ready guard failed. The "
                        "stable code is recap_not_ready and details.reason "
                        "identifies why."
                    ),
                    "schema": _ERROR_RESPONSE_SCHEMA,
                },
                502: {
                    "description": (
                        "Relay campaign submission or delivery failed. "
                        "``error`` carries the failure message and ``details`` "
                        "contains the full delivery summary."
                    ),
                    "schema": _ERROR_RESPONSE_SCHEMA,
                },
            },
        },
    },
)
def event_notify_recap(request, event_id):
    """POST ``/api/events/<event_id>/notify-recap[?dry_run=true]``."""
    raw_dry_run = request.GET.get("dry_run", "").strip().lower()
    if raw_dry_run not in _DRY_RUN_TRUE | _DRY_RUN_FALSE:
        return error_response(
            "dry_run must be true or false.",
            "invalid_dry_run",
            status=400,
        )
    event = Event.objects.filter(pk=event_id).first()
    if event is None:
        return error_response("Event not found", "unknown_event", status=404)

    if raw_dry_run in _DRY_RUN_TRUE:
        return JsonResponse(preview_recap_audience(event), status=200)
    try:
        result = notify_recap_ready(event, actor=request.user)
    except EventRecapNotReady as exc:
        return error_response(
            str(exc),
            "recap_not_ready",
            status=422,
            details={"reason": exc.reason},
        )
    return _recap_notify_response(result)


@token_required
@csrf_exempt
@require_methods("POST")
@openapi_spec(
    tag="Events",
    summary="Sync an event's transcript and recap draft",
    methods={
        "POST": {
            "summary": "Sync transcript and recap draft",
            "description": (
                "Operator recovery path for the transcript pipeline (issue "
                "#1597). Re-lists the meeting's recordings via the Zoom API "
                "to pick up a transcript VTT (and MP4 download URL) the "
                "webhook missed, then re-enqueues the transcript task, "
                "which archives the raw VTT, stores transcript_text and "
                "transcript_s3_url, and chains the LLM recap draft (written "
                "to recap_notes only "
                "when recap_notes is empty). This endpoint is never gated by "
                "RECORDING_TRANSCRIPT_INGEST_ENABLED — it exists so a "
                "transcript can be backfilled by hand with automation off. "
                "Optional body {\"redraft\": true} regenerates the recap "
                "draft even when recap_notes is non-empty (explicit opt-in; "
                "422 llm_not_configured when the LLM provider is missing). "
                "Allowed for synced GitHub events: the transcript and recap "
                "draft are operational state, not content owned by the "
                "source repo."
            ),
            "request_body": {
                "body_required": False,
                "properties": {
                    "redraft": {
                        "type": "boolean",
                        "description": (
                            "Explicitly replace existing recap_notes with a "
                            "new transcript-based draft. Defaults to false."
                        ),
                        "default": False,
                    },
                },
                "example": {"redraft": True},
            },
            "responses": {
                200: {
                    "description": (
                        "Sync state after the refresh + enqueue attempt."
                    ),
                    "schema": {
                        "type": "object",
                        "properties": {
                            "transcript_status": {
                                "type": "string",
                                "enum": [
                                    "none",
                                    "waiting",
                                    "stored",
                                    "unavailable",
                                ],
                            },
                            "transcript_queued": {"type": "boolean"},
                            "task_id": {
                                "type": ["string", "null"],
                                "description": (
                                    "django-q task id when the transcript "
                                    "task was enqueued; poll GET "
                                    "/api/worker/tasks/<id>."
                                ),
                            },
                            "recap_queued": {
                                "type": ["boolean", "null"],
                                "description": (
                                    "Whether a recap (re)draft will run "
                                    "after the transcript lands; null when "
                                    "redraft was not requested."
                                ),
                            },
                            "zoom_refresh": {
                                "type": "string",
                                "enum": [
                                    "skipped",
                                    "ok",
                                    "transcript_found",
                                    "failed",
                                ],
                            },
                            "redraft": {"type": "boolean"},
                        },
                    },
                    "example": {
                        "transcript_status": "waiting",
                        "transcript_queued": True,
                        "task_id": "a1b2c3d4e5f6",
                        "recap_queued": None,
                        "zoom_refresh": "transcript_found",
                        "redraft": False,
                    },
                },
                400: {
                    "description": "Malformed JSON body.",
                    "schema": _ERROR_RESPONSE_SCHEMA,
                },
                401: {
                    "description": "Missing, invalid, or non-staff token.",
                    "schema": _ERROR_RESPONSE_SCHEMA,
                },
                404: {
                    "description": "Event not found.",
                    "schema": _ERROR_RESPONSE_SCHEMA,
                },
                422: {
                    "description": (
                        "Invalid redraft value, or redraft requested while "
                        "the LLM provider is not configured."
                    ),
                    "schema": _ERROR_RESPONSE_SCHEMA,
                    "example": {
                        "error": (
                            "Recap redraft requested but the LLM provider is "
                            "not configured."
                        ),
                        "code": "llm_not_configured",
                    },
                },
            },
        },
    },
)
def event_sync_transcript(request, slug):
    """POST ``/api/events/<slug>/sync-transcript`` (issue #1597)."""
    event = Event.objects.filter(slug=slug).first()
    if event is None:
        return error_response(
            "Event not found",
            "unknown_event",
            status=404,
        )

    # Body is optional: treat an empty body as {} so operators can POST
    # without a payload.
    if request.body in (None, b''):
        data = {}
    else:
        data, parse_error = parse_json_body(request)
        if parse_error is not None:
            return parse_error
        if not isinstance(data, dict):
            return body_must_be_object_response()

    redraft = data.get("redraft", False)
    if not isinstance(redraft, bool):
        return validation_response({"redraft": "Must be a boolean."})
    if redraft and not llm_is_enabled():
        return error_response(
            "Recap redraft requested but the LLM provider is not configured.",
            "llm_not_configured",
            status=422,
        )

    zoom_refresh = "skipped"
    if event.zoom_meeting_id:
        try:
            refreshed = refresh_transcript_from_zoom(event)
            zoom_refresh = (
                "transcript_found"
                if refreshed.get("transcript_url")
                else "ok"
            )
        except ZoomAPIError:
            logger.warning(
                "Zoom recordings re-list failed for event %s during "
                "sync-transcript",
                event.slug,
            )
            zoom_refresh = "failed"

    transcript_queued = False
    task_id = None
    recap_queued = None
    needs_transcript = (
        (not event.transcript_text or not event.transcript_s3_url)
        and event.transcript_unavailable_at is None
    )
    if needs_transcript or redraft:
        task_id = enqueue_recording_transcript_task(
            event, source="API sync", redraft=redraft,
        )
        transcript_queued = task_id is not None
        if redraft:
            recap_queued = transcript_queued

    return JsonResponse(
        {
            "transcript_status": transcript_status(event),
            "transcript_queued": transcript_queued,
            "task_id": task_id,
            "recap_queued": recap_queued,
            "zoom_refresh": zoom_refresh,
            "redraft": redraft,
        },
        status=200,
    )


@token_required
@csrf_exempt
@require_methods("POST")
@openapi_spec(
    tag="Events",
    summary="Attach an operator-supplied event transcript",
    methods={
        "POST": {
            "summary": "Attach transcript VTT",
            "description": (
                "Parse a supplied WebVTT transcript, archive both the exact "
                "VTT and parsed text in the private recordings bucket, and "
                "store the transcript on the event. A staff token is "
                "required. Set redraft=true to queue a fresh recap draft."
            ),
            "request_body": {
                "body_required": True,
                "properties": {
                    "vtt": {
                        "type": "string",
                        "description": "Complete WebVTT document.",
                    },
                    "redraft": {
                        "type": "boolean",
                        "default": False,
                    },
                },
                "example": {
                    "vtt": (
                        "WEBVTT\\n\\n00:00:01.000 --> 00:00:02.000\\n"
                        "Welcome to the session.\\n"
                    ),
                    "redraft": False,
                },
            },
            "responses": {
                200: {
                    "description": "Transcript archive and event state.",
                    "schema": {
                        "type": "object",
                        "properties": {
                            "transcript_status": {"type": "string"},
                            "characters": {"type": "integer"},
                            "transcript_s3_url": {"type": "string"},
                            "transcript_txt_s3_url": {"type": "string"},
                            "recap_queued": {"type": "boolean"},
                        },
                    },
                },
                400: {"description": "Malformed JSON body."},
                401: {"description": "Missing, invalid, or non-staff token."},
                404: {"description": "Event not found."},
                422: {"description": "Invalid transcript or archive failure."},
            },
        },
    },
)
def event_attach_transcript(request, slug):
    """POST ``/api/events/<slug>/attach-transcript``."""
    from events.services.recap_draft import enqueue_recap_draft_task
    from jobs.tasks.recording_transcript import TranscriptArchiveError

    event = Event.objects.filter(slug=slug).first()
    if event is None:
        return error_response(
            "Event not found",
            "unknown_event",
            status=404,
        )

    data, parse_error = parse_json_body(request)
    if parse_error is not None:
        return parse_error
    if not isinstance(data, dict):
        return body_must_be_object_response()

    vtt = data.get("vtt")
    if not isinstance(vtt, str) or not vtt.strip():
        return validation_response({"vtt": "A WebVTT document is required."})

    redraft = data.get("redraft", False)
    if not isinstance(redraft, bool):
        return validation_response({"redraft": "Must be a boolean."})
    if redraft and not llm_is_enabled():
        return error_response(
            "Recap redraft requested but the LLM provider is not configured.",
            "llm_not_configured",
            status=422,
        )

    try:
        attached = attach_transcript_vtt(event, vtt)
    except RecordingTranscriptDisabled as exc:
        return error_response(str(exc), 'no_transcript', status=422)
    except ValueError:
        return error_response(
            "The supplied VTT parses to empty text.",
            "empty_transcript",
            status=422,
        )
    except TranscriptArchiveError:
        return error_response(
            "Transcript archival failed.",
            "transcript_archive_failed",
            status=422,
        )

    recap_queued = False
    if redraft:
        recap_queued = enqueue_recap_draft_task(
            event,
            source="API attach-transcript",
            force=True,
        ) is not None

    return JsonResponse(
        {
            **attached,
            "recap_queued": recap_queued,
        },
        status=200,
    )
