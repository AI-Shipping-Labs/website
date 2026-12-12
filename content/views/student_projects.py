"""Public showcase pages for student capstone projects."""
from django.http import Http404
from django.shortcuts import render

from content.student_projects import (
    COHORT_NAME,
    COURSE_NAME,
    COURSE_URL,
    STUDENT_PROJECTS,
    get_student_project,
)

_COURSE_CONTEXT = {
    'course_name': COURSE_NAME,
    'cohort_name': COHORT_NAME,
    'course_url': COURSE_URL,
}


def student_projects_list(request):
    return render(request, 'content/student_projects_list.html', {
        'projects': STUDENT_PROJECTS,
        **_COURSE_CONTEXT,
    })


def student_project_detail(request, slug):
    project = get_student_project(slug)
    if project is None:
        raise Http404('Student project not found')
    others = [p for p in STUDENT_PROJECTS if p.slug != slug]
    return render(request, 'content/student_project_detail.html', {
        'project': project,
        'other_projects': others,
        **_COURSE_CONTEXT,
    })
