import json

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from content.models import Course, CourseProject, ProjectCriteriaSet
from content.services.project_criteria import CriteriaError
from content.services.project_criteria_sets import assign_criteria_set, parse_named_criteria, register_criteria_set
from studio.decorators import staff_required


@staff_required
@require_POST
def create_criteria_set(request, course_id):
    course = get_object_or_404(Course, pk=course_id)
    slug = request.POST.get('slug', '').strip()
    title = request.POST.get('title', '')
    try:
        raw_criteria = json.loads(request.POST.get('criteria', ''))
        definition = parse_named_criteria(slug, title, raw_criteria)
        criteria_set = register_criteria_set(course, slug, definition)
    except json.JSONDecodeError:
        messages.error(request, 'Enter the evaluation criteria as a JSON list.')
    except CriteriaError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f'Evaluation criteria set “{criteria_set.title}” is available.')
    return redirect('studio_peer_review_management', course_id=course.pk)


@staff_required
@require_POST
def select_criteria_set(request, course_id, project_id):
    course = get_object_or_404(Course, pk=course_id)
    project = get_object_or_404(CourseProject, pk=project_id, course=course)
    criteria_set = get_object_or_404(
        ProjectCriteriaSet, course=course, slug=request.POST.get('criteria_set', ''),
    )
    try:
        assign_criteria_set(course, project.pk, criteria_set)
    except CriteriaError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f'{project.title} uses the “{criteria_set.title}” evaluation criteria.')
    return redirect('studio_peer_review_management', course_id=course.pk)
