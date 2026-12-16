"""The course's Evaluation criteria page, generated from course.yaml."""

from django.http import Http404
from django.shortcuts import get_object_or_404, render

from content.models import Course
from content.services.project_criteria_page import criteria_page_context
from content.services.project_reader import project_reader_context
from content.views.course_project_attempts import _attempt
from content.views.peer_review import _require_course_access


def course_project_criteria(request, slug, attempt_slug=None):
    """Criteria, intro/outro prose and the open-attempt pointer in the reader shell."""
    if attempt_slug is None:
        course = get_object_or_404(Course, slug=slug, status='published')
        project = None
        guard = _require_course_access(request, course)
    else:
        course, project, guard = _attempt(request, slug, attempt_slug)
    if guard:
        return guard
    page = criteria_page_context(request.user, course, project)
    if page is None:
        raise Http404
    return render(request, 'content/peer_review/criteria_page.html', {
        **project_reader_context(
            request, course, page['criteria_project'], criteria_current=True,
        ),
        **page,
        'course': course,
    })
