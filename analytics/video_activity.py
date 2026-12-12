"""Record actual video playback starts on course units.

Lesson opens (``record_lesson_open``) prove a member loaded a unit page, not
that a video played. This module owns the ``video_play`` event: the browser
player reports the first playback start per page view, and the server
re-checks authentication and unit access before writing. Loom embeds have no
playback API, so only YouTube and self-hosted players report.
"""

import logging

from django.utils import timezone

from accounts.utils.user_checks import is_authenticated_user
from analytics.activity import public_unit_activity_url, record_activity
from analytics.models import UserActivity

logger = logging.getLogger(__name__)


def record_video_play(user, *, unit, dedupe_minutes=30):
    """Record a ``video_play`` when playback starts on an accessible unit.

    Dedupes like ``record_lesson_open``: no new row when the same user
    started the same unit video within ``dedupe_minutes``. Defensive —
    never raises into the request.
    """
    try:
        if not is_authenticated_user(user):
            return None
        if getattr(user, 'pk', None) is None:
            return None
        cutoff = timezone.now() - timezone.timedelta(minutes=dedupe_minutes)
        recent_exists = UserActivity.objects.filter(
            user=user,
            event_type=UserActivity.EVENT_VIDEO_PLAY,
            object_id=str(unit.pk),
            occurred_at__gte=cutoff,
        ).exists()
        if recent_exists:
            return None
        module = unit.module
        label = f'Played video: {module.title} / {unit.title}'
        return record_activity(
            user,
            UserActivity.EVENT_VIDEO_PLAY,
            label=label,
            object_type='unit',
            object_id=str(unit.pk),
            target_url=public_unit_activity_url(unit),
        )
    except Exception:
        logger.exception(
            'Failed to record video_play for user=%s unit=%s',
            getattr(user, 'pk', None),
            getattr(unit, 'pk', None),
        )
        return None


__all__ = ['record_video_play']
