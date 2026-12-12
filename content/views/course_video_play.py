"""POST /api/courses/{slug}/units/{unit_id}/video-play.

Browser-reported video playback start for course units. Session-authenticated
like the completion toggle (same-origin fetch with CSRF): 401 for anonymous,
404 for an unknown course/unit pairing, 403 without unit access, 422 when the
unit has no video. Recording dedupes within 30 minutes, so replaying or
re-seeking within one viewing session reports ``recorded: false``.
"""

from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_POST

from analytics.video_activity import record_video_play
from content.access import can_access
from content.models.course import Course, Unit


@require_POST
def api_course_unit_video_play(request, slug, unit_id):
    """Record that playback started on an accessible unit video."""
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required'}, status=401)
    course = get_object_or_404(Course, slug=slug, status='published')
    unit = get_object_or_404(Unit, pk=unit_id, module__course=course)
    has_access = unit.is_preview or can_access(request.user, unit)
    if not has_access:
        return JsonResponse({'error': 'Access denied'}, status=403)
    if not (unit.video_url or '').strip():
        return JsonResponse({'error': 'Unit has no video'}, status=422)
    row = record_video_play(request.user, unit=unit)
    return JsonResponse({'recorded': row is not None, 'event': 'video_play'})
