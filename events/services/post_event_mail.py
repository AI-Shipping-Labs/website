"""Worker-side render context for the post-event follow-up email.

Issue #1613: the follow-up delivery persists no render data; the worker
builds the whole context from the saved ``Event`` at delivery time, so
event, recording, recap and feedback links never sit in a durable row.

Recording links always point to the canonical AI Shipping Labs event page
where eligible registrants watch through the in-app player; raw S3,
presigned, or external video URLs are never placed in email context.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.urls import NoReverseMatch, reverse

from events.models.event import PUBLIC_EVENT_STATUSES
from integrations.config import site_base_url

FALLBACK_SUMMARY_TEMPLATE = (
    "Thanks for joining us at {event_title}. The recording is now "
    "available below."
)

_HTTP_URL_VALIDATOR = URLValidator(schemes=["http", "https"])


class PostEventMailContextError(ValueError):
    """Raised when the saved event cannot yield a sendable context."""

    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)


def _is_valid_http_url(raw_url):
    candidate = (raw_url or "").strip()
    if not candidate:
        return False
    try:
        _HTTP_URL_VALIDATOR(candidate)
    except ValidationError:
        return False
    return True


def has_playable_recording_source(event):
    """Return True when the event has a valid playable recording URL."""
    for field_name in ("recording_s3_url", "recording_url", "recording_embed_url"):
        if _is_valid_http_url(getattr(event, field_name, "")):
            return True
    return False


def canonical_event_url_for(event):
    """Return the canonical absolute AI Shipping Labs event page URL."""
    if event.pk is None:
        return ""
    path = event.get_absolute_url()
    if not path:
        return ""
    return f"{site_base_url().rstrip('/')}{path}"


def followup_readiness_error(event):
    """Return a skip reason code if the event cannot send a recording notice."""
    if event.status == "draft":
        return "event_draft"
    if event.status == "cancelled":
        return "event_cancelled"
    if not event.published:
        return "event_unpublished"
    if event.status not in PUBLIC_EVENT_STATUSES:
        return "event_not_public"
    if not event.is_past:
        return "event_not_ended"
    if not has_playable_recording_source(event):
        return "no_recording_url"
    if not canonical_event_url_for(event):
        return "missing_event_url"
    return None


def is_recording_followup_ready(event):
    """Return True when the event page is live and has a playable recording."""
    return followup_readiness_error(event) is None


def recording_url_for(event):
    """Return the canonical event page URL when a recording is playable."""
    if not is_recording_followup_ready(event):
        return ""
    return canonical_event_url_for(event)


def feedback_url_for(event):
    """Return the public feedback submit URL or ``None`` when unavailable.

    The CTA is wired conditionally on issue #679 having shipped: the
    ``events.EventFeedback`` model must be importable and the submit
    route must resolve. When either is unmet the template's
    ``{% if feedback_url %}`` block stays empty.
    """

    try:
        from events.models import EventFeedback  # noqa: F401
    except ImportError:
        return None

    try:
        path = reverse("event_feedback_submit", kwargs={"slug": event.slug})
    except NoReverseMatch:
        return None

    return f"{site_base_url().rstrip('/')}{path}"


def build_followup_context(event):
    """Return the full in-memory render context from the saved event."""

    reason = followup_readiness_error(event)
    if reason is not None:
        raise PostEventMailContextError(reason)

    site_url = site_base_url().rstrip("/")
    event_url = canonical_event_url_for(event)
    summary = event.post_event_summary
    if not summary:
        summary = FALLBACK_SUMMARY_TEMPLATE.format(event_title=event.title)
    context = {
        "event_title": event.title,
        "event_summary": summary,
        "recording_url": event_url,
        "event_url": event_url,
    }

    # Issue #1458: link the real recap when one is published. Only fall back
    # to the "notes are still being put together" line when there is nothing
    # to link.
    if event.recap_is_published:
        context["recap_url"] = f"{site_url}{event.get_recap_url()}"
    else:
        context["notes_placeholder"] = True

    feedback_url = feedback_url_for(event)
    if feedback_url:
        context["feedback_url"] = feedback_url
    return context
