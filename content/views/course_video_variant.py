"""Public direct links and consented outbound campaign handoffs."""

from functools import wraps

from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from content.models import Course
from content.services.course_video_variant import (
    BUILDCAMP_VIDEO_CAMPAIGN,
    campaign_url,
    maven_enrollment_url,
)
from content.views.courses import course_detail


@require_safe
@wraps(course_detail)
def course_video_variant(request, slug):
    response = course_detail(request, slug, video_variant=True)
    response['X-Robots-Tag'] = 'noindex'
    return response


@never_cache
@require_safe
def buildcamp_video_maven(request, *, editorial=False):
    course = get_object_or_404(Course, slug='ai-buildcamp', status='published')
    destination = maven_enrollment_url(course, editorial=editorial)
    if not destination:
        raise Http404
    response = redirect(campaign_url(destination, BUILDCAMP_VIDEO_CAMPAIGN))
    response['X-Robots-Tag'] = 'noindex'
    return response
