import re

from django.db import transaction

from content.models import CourseProject, ProjectCriteriaSet
from content.services.project_criteria import CriteriaError, parse_criteria

_SLUG = re.compile(r'[a-z0-9][a-z0-9-]{0,99}\Z')


def parse_named_criteria(slug, title, raw_criteria):
    if not isinstance(slug, str) or not _SLUG.fullmatch(slug):
        raise CriteriaError('Use a lowercase criteria set slug with letters, numbers or hyphens.')
    if not isinstance(title, str) or not title.strip() or len(title.strip()) > 200:
        raise CriteriaError('A criteria set needs a title of up to 200 characters.')
    criteria = parse_criteria(raw_criteria, f'Criteria set {slug}')
    if not criteria:
        raise CriteriaError('Add at least one evaluation criterion.')
    return {'title': title.strip(), 'criteria': criteria}


def register_criteria_set(course, slug, definition):
    criteria_set, created = ProjectCriteriaSet.objects.get_or_create(
        course=course, slug=slug, defaults=definition,
    )
    if not created and (criteria_set.criteria != definition['criteria'] or criteria_set.title != definition['title']):
        raise CriteriaError('This criteria set slug is already in use. Choose a new slug for a revised set.')
    return criteria_set


def criteria_set_fields(project, course, criteria_set):
    """Keep the exact scoring options with the attempt once learners use it."""
    if criteria_set.course_id != course.pk:
        raise CriteriaError('Choose an evaluation criteria set from this course.')
    if project and project.evaluation_criteria != criteria_set.criteria and project.submissions.exists():
        raise CriteriaError('This attempt already has submissions. Choose a set for a new attempt.')
    return {'criteria_set': criteria_set, 'evaluation_criteria': criteria_set.criteria}


@transaction.atomic
def assign_criteria_set(course, project_id, criteria_set):
    project = CourseProject.objects.select_for_update().get(course=course, pk=project_id)
    fields = criteria_set_fields(project, course, criteria_set)
    CourseProject.objects.filter(pk=project.pk).update(criteria_set_operator_managed=True, **fields)
