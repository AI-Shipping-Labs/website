"""
Django template tags for rendering video players.

Usage in templates:
    {% load video_tags %}
    {% video_player video_url="https://youtube.com/watch?v=xxx" %}
    {% video_player video_url=recording.youtube_url timestamps=recording.timestamps %}
"""

from django import template

from integrations.services.banner_generator.resolve import (
    BANNER_FIELD_ORDER,
    effective_banner_url,
)

from .video_utils import prepare_video_context

register = template.Library()


def resolve_poster_url(poster_url=None, poster_source=None):
    """Return a poster image URL from an explicit URL or banner-bearing object."""
    if poster_url:
        return str(poster_url).strip()
    if poster_source is None:
        return ''
    if isinstance(poster_source, dict):
        for field in BANNER_FIELD_ORDER:
            value = poster_source.get(field) or ''
            if value:
                return str(value).strip()
        return ''
    return effective_banner_url(poster_source)


@register.inclusion_tag('includes/video_player.html')
def video_player(
    video_url,
    timestamps=None,
    start_seconds=None,
    video_play_url=None,
    poster_url=None,
    poster_source=None,
):
    """
    Render a video player component.

    Args:
        video_url: URL of the video (YouTube, Loom, or self-hosted mp4/webm)
        timestamps: Optional list of dicts with 'time_seconds'/'label'
            (canonical) or 'time'/'title' (workshop YAML).
        start_seconds: Optional integer seconds to seek to on initial
            load. Used by the workshop video page when navigated to with
            a ``?t=MM:SS`` query string.
        video_play_url: Optional course-unit playback-report endpoint
            (``.../units/<id>/video-play``). When set, the player reports
            the first playback start per page view for learning analytics.
            Only the course reader passes this; Loom players never report.
        poster_url: Optional explicit poster image URL for self-hosted video.
        poster_source: Optional banner-bearing model or dict used as fallback
            when ``poster_url`` is empty.

    Returns:
        Context dict for the video_player.html template.
    """
    context = prepare_video_context(
        video_url,
        timestamps,
        start_seconds=start_seconds,
        video_play_url=video_play_url,
    )
    context['poster_url'] = resolve_poster_url(
        poster_url=poster_url,
        poster_source=poster_source,
    )
    return context
