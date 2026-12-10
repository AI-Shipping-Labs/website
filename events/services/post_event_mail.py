"""Readiness and canonical links for the combined attendee follow-up."""

from urllib.parse import urlparse

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.urls import NoReverseMatch, reverse

from events.models.event import PUBLIC_EVENT_STATUSES
from integrations.config import site_base_url

_validate_url = URLValidator(schemes=["http", "https"])


class PostEventMailContextError(ValueError):
    """The persisted event is missing a required published asset."""

    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def canonical_event_url_for(event):
    path = event.get_absolute_url()
    if not path:
        return ""
    return f"{site_base_url().rstrip('/')}{path}"


def has_protected_recording(event):
    """An uploaded asset is served by the event's access-controlled player."""
    asset = event.recording_s3_url or ""
    if not asset:
        return False
    try:
        _validate_url(asset)
    except ValidationError:
        return False
    return urlparse(asset).path.lower().endswith(".mp4")


def published_event_has_protected_recording(event):
    return (
        event.published
        and event.status in PUBLIC_EVENT_STATUSES
        and event.is_past
        and has_protected_recording(event)
    )


def reserves_combined_attendee_mail(event):
    """Native events bound to Zoom or a protected asset use the combined flow."""
    return not event.is_external and bool(event.zoom_meeting_id or event.recording_s3_url)


def published_notes_path(event):
    workshop = getattr(event, "workshop", None)
    if event.kind == "workshop" or workshop is not None:
        if workshop is not None and workshop.slug and workshop.status == "published":
            return workshop.get_absolute_url()
        return ""
    if event.recap_is_published and event.recap_body_html.strip():
        return event.get_recap_url()
    return ""


def followup_readiness_error(event):
    if event.is_external:
        return "external_event"
    if event.status == "draft":
        return "event_draft"
    if event.status == "cancelled":
        return "event_cancelled"
    if not event.published or event.status not in PUBLIC_EVENT_STATUSES:
        return "event_unpublished"
    if not event.is_past:
        return "event_not_ended"
    if not has_protected_recording(event):
        return "no_recording_url"
    if not canonical_event_url_for(event):
        return "missing_event_url"
    if not published_notes_path(event):
        return "notes_unpublished"
    return None


def feedback_url_for(event):
    try:
        path = reverse("event_feedback_submit", kwargs={"slug": event.slug})
    except NoReverseMatch:
        return None
    return f"{site_base_url().rstrip('/')}{path}"


def build_followup_context(event):
    reason = followup_readiness_error(event)
    if reason:
        raise PostEventMailContextError(reason)

    event_url = canonical_event_url_for(event)
    context = {
        "event_title": event.title,
        "event_summary": "The recording and notes from this session are ready.",
        "event_url": event_url,
        # Keep the canonical alias for previously published Relay templates.
        "recording_url": event_url,
        "recap_url": f"{site_base_url().rstrip('/')}{published_notes_path(event)}",
    }
    feedback_url = feedback_url_for(event)
    if feedback_url:
        context["feedback_url"] = feedback_url
    return context
