"""Studio authoring for course announcements (issue #1942).

Each announcement targets one cohort of the course; the cohort can change
only while the announcement is a draft, and publishing requires one.
An optional project attempt or homework narrows the audience to its
submitters (CMP-style ``:@project:`` / ``:@homework:`` targeting).
"""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from content.models import Course
from content.models.cohort import Cohort
from content.models.course_announcement import CourseAnnouncement
from content.services.course_announcement_audiences import (
    resolve_course_project,
    resolve_homework,
)
from content.services.course_announcements import (
    apply_publish_transition,
    publish_confirm_message,
    save_announcement,
)
from content.services.course_cohorts import ordered_course_cohorts
from studio.decorators import staff_required
from studio.utils import studio_pagination_context

MSG_DRAFT = 'Announcement saved as a draft.'
MSG_PUBLISHED = (
    'Announcement published. Emails are being sent to enrolled learners '
    'of the cohort.'
)
MSG_COHORT_REQUIRED = 'Choose the cohort this announcement is for.'
MSG_AUDIENCE_CONFLICT = 'Choose a project or a homework, not both.'
MSG_UPDATED = 'Announcement updated.'


def _course(course_id):
    return get_object_or_404(Course, pk=course_id)


def _announcement(course, announcement_id):
    return get_object_or_404(
        CourseAnnouncement, pk=announcement_id, course=course,
    )


def _wants_publish(request):
    if request.POST.get('publish'):
        return True
    return request.GET.get('publish') == '1'


def _default_cohort_id(cohorts):
    """Preselect the first current-or-upcoming dated cohort, if any."""
    if cohorts and cohorts[0].mode == 'cohort':
        return str(cohorts[0].pk)
    return ''


def _course_projects(course):
    from content.models.peer_review import CourseProject

    return list(
        CourseProject.objects.filter(course=course).order_by('slug', 'pk')
    )


def _course_homeworks(course):
    from content.models.homework import Homework

    return list(
        Homework.objects.filter(cohort__course=course)
        .select_related('cohort')
        .order_by('cohort__external_key', 'slug', 'pk')
    )


def _form_values(request, announcement=None, cohorts=()):
    locked = announcement is not None and (
        announcement.status == CourseAnnouncement.STATUS_PUBLISHED
    )
    if request.method == 'POST':
        cohort_id = (request.POST.get('cohort_id') or '').strip()
        project_id = (request.POST.get('course_project_id') or '').strip()
        homework_id = (request.POST.get('homework_id') or '').strip()
        if locked:
            cohort_id = str(announcement.cohort_id or '')
            project_id = str(announcement.course_project_id or '')
            homework_id = str(announcement.homework_id or '')
        return {
            'title': (request.POST.get('title') or '').strip(),
            'body': request.POST.get('body') or '',
            'cohort_id': cohort_id,
            'course_project_id': project_id,
            'homework_id': homework_id,
        }
    if announcement is None:
        return {
            'title': '',
            'body': '',
            'cohort_id': _default_cohort_id(cohorts),
            'course_project_id': '',
            'homework_id': '',
        }
    return {
        'title': announcement.title,
        'body': announcement.body,
        'cohort_id': str(announcement.cohort_id or ''),
        'course_project_id': str(announcement.course_project_id or ''),
        'homework_id': str(announcement.homework_id or ''),
    }


def _resolve_cohort(course, raw_cohort_id):
    """Return ``course``'s cohort for a posted ``cohort_id``, or None."""
    try:
        cohort_id = int(raw_cohort_id)
    except (TypeError, ValueError):
        return None
    return Cohort.objects.filter(pk=cohort_id, course=course).first()


def _resolve_audience_ids(course, raw_project_id, raw_homework_id):
    project = _resolve_optional_id(
        resolve_course_project, course, raw_project_id,
    )
    homework = _resolve_optional_id(
        resolve_homework, course, raw_homework_id,
    )
    return project, homework


def _resolve_optional_id(resolver, course, raw_id):
    if not (raw_id or '').strip():
        return None
    try:
        object_id = int(raw_id)
    except (TypeError, ValueError):
        return 'invalid'
    found = resolver(course, project_id=object_id) if (
        resolver is resolve_course_project
    ) else resolver(course, homework_id=object_id)
    if found is None:
        return 'invalid'
    return found


def _validate(values, course, cohort=None):
    errors = {}
    if not values['title']:
        errors['title'] = 'Title is required.'
    elif len(values['title']) > 200:
        errors['title'] = 'Title must be 200 characters or fewer.'
    cohort = cohort or _resolve_cohort(course, values['cohort_id'])
    if cohort is None:
        errors['cohort'] = MSG_COHORT_REQUIRED
    project, homework = _resolve_audience_ids(
        course, values.get('course_project_id'), values.get('homework_id'),
    )
    if project == 'invalid' or homework == 'invalid':
        errors['audience'] = 'Unknown project or homework for this course.'
    elif project is not None and homework is not None:
        errors['audience'] = MSG_AUDIENCE_CONFLICT
    else:
        audience_error = _check_audience_scope(cohort, project, homework)
        if audience_error is not None:
            errors['audience'] = audience_error
    if errors.get('audience') is not None:
        project, homework = None, None
    return errors, cohort, project, homework


def _check_audience_scope(cohort, project, homework):
    if cohort is None:
        return None
    if homework is not None and homework != 'invalid':
        if homework.cohort_id != cohort.pk:
            return 'Homework must belong to the selected cohort.'
    if project is not None and project != 'invalid':
        if project.cohort_id is not None and project.cohort_id != cohort.pk:
            return 'Project must belong to the selected cohort.'
    return None


def _form_context(
    course, announcement, values, errors, cohorts, *, is_create,
):
    projects = _course_projects(course)
    homeworks = _course_homeworks(course)
    audience_project = None
    audience_homework = None
    if announcement is not None:
        audience_project = announcement.course_project
        audience_homework = announcement.homework
    return {
        'course': course,
        'announcement': announcement,
        'values': values,
        'errors': errors,
        'cohorts': cohorts,
        'course_projects': projects,
        'homeworks': homeworks,
        'audience_locked': (
            announcement is not None
            and announcement.status == CourseAnnouncement.STATUS_PUBLISHED
        ),
        'cohort_locked': (
            announcement is not None
            and announcement.status == CourseAnnouncement.STATUS_PUBLISHED
        ),
        'publish_confirm': publish_confirm_message(
            announcement.cohort if announcement is not None else None,
            course_project=audience_project,
            homework=audience_homework,
        ),
        'is_create': is_create,
    }


@staff_required
def announcement_list(request, course_id):
    course = _course(course_id)
    status = (request.GET.get('status') or '').strip()
    rows = CourseAnnouncement.objects.filter(course=course).select_related(
        'author', 'cohort', 'course_project', 'homework',
    ).order_by('-created_at')
    if status in {
        CourseAnnouncement.STATUS_DRAFT,
        CourseAnnouncement.STATUS_PUBLISHED,
    }:
        rows = rows.filter(status=status)
    pager = studio_pagination_context(request, rows)
    for announcement in pager['page'].object_list:
        if announcement.status == CourseAnnouncement.STATUS_DRAFT:
            announcement.publish_confirm = publish_confirm_message(
                announcement.cohort,
                course_project=announcement.course_project,
                homework=announcement.homework,
            )
    return render(request, 'studio/courses/announcements_list.html', {
        'course': course,
        # Each cohort opens the shared registrant-email composer
        # (community-base service announcements) for that cohort only.
        'cohorts': ordered_course_cohorts(course),
        'status': status,
        'page': pager['page'],
        **pager,
    })


@staff_required
def announcement_create(request, course_id):
    course = _course(course_id)
    cohorts = ordered_course_cohorts(course)
    values = _form_values(request, cohorts=cohorts)
    errors = {}
    if request.method == 'POST':
        errors, cohort, project, homework = _validate(values, course)
        if not errors:
            announcement = CourseAnnouncement(course=course)
            publish = _wants_publish(request)
            queued = save_announcement(
                announcement,
                title=values['title'],
                body=values['body'],
                status=(
                    CourseAnnouncement.STATUS_PUBLISHED
                    if publish
                    else CourseAnnouncement.STATUS_DRAFT
                ),
                author=request.user,
                cohort=cohort,
                course_project=project,
                homework=homework,
            )
            if queued:
                messages.success(request, MSG_PUBLISHED)
            else:
                messages.success(request, MSG_DRAFT)
            return redirect(
                'studio_course_announcement_list', course_id=course.pk,
            )
    return render(
        request, 'studio/courses/announcement_form.html',
        _form_context(course, None, values, errors, cohorts, is_create=True),
    )


@staff_required
def announcement_edit(request, course_id, announcement_id):
    course = _course(course_id)
    announcement = _announcement(course, announcement_id)
    cohorts = ordered_course_cohorts(course)
    values = _form_values(request, announcement, cohorts)
    errors = {}
    if request.method == 'POST':
        if request.POST.get('unpublish'):
            announcement.status = CourseAnnouncement.STATUS_DRAFT
            announcement.save(update_fields=['status', 'updated_at'])
            messages.success(request, MSG_UPDATED)
            return redirect(
                'studio_course_announcement_list', course_id=course.pk,
            )
        errors, cohort, project, homework = _validate(values, course)
        if not errors:
            queued = save_announcement(
                announcement,
                title=values['title'],
                body=values['body'],
                status=announcement.status,
                author=request.user,
                cohort=cohort,
                course_project=project,
                homework=homework,
            )
            if queued:
                messages.success(request, MSG_PUBLISHED)
            else:
                messages.success(request, MSG_UPDATED)
            return redirect(
                'studio_course_announcement_list', course_id=course.pk,
            )
    return render(
        request, 'studio/courses/announcement_form.html',
        _form_context(
            course, announcement, values, errors, cohorts, is_create=False,
        ),
    )


def _publish_audience(request, course, cohort, announcement):
    """Resolve draft publish audience from POST; fall back to stored."""
    raw_project = request.POST.get('course_project_id')
    raw_homework = request.POST.get('homework_id')
    if raw_project is None and raw_homework is None:
        return announcement.course_project, announcement.homework
    project, homework = _resolve_audience_ids(
        course, raw_project or '', raw_homework or '',
    )
    if project == 'invalid' or homework == 'invalid':
        return 'invalid', 'invalid'
    if project is not None and homework is not None:
        return 'invalid', 'invalid'
    if project is None and homework is None:
        if not (raw_project or '').strip():
            if not (raw_homework or '').strip():
                return None, None
        return announcement.course_project, announcement.homework
    checked = _check_audience_scope(cohort, project, homework)
    if checked is not None:
        return 'invalid', 'invalid'
    return project, homework


@staff_required
@require_POST
def announcement_publish(request, course_id, announcement_id):
    course = _course(course_id)
    announcement = _announcement(course, announcement_id)
    title = (request.POST.get('title') or announcement.title).strip()
    body = request.POST.get('body')
    if body is None:
        body = announcement.body
    if not title:
        messages.error(request, 'Title is required.')
        return redirect(
            'studio_course_announcement_edit',
            course_id=course.pk,
            announcement_id=announcement.pk,
        )
    if len(title) > 200:
        messages.error(request, 'Title must be 200 characters or fewer.')
        return redirect(
            'studio_course_announcement_edit',
            course_id=course.pk,
            announcement_id=announcement.pk,
        )
    cohort = announcement.cohort
    raw_cohort_id = request.POST.get('cohort_id')
    is_draft = announcement.status == CourseAnnouncement.STATUS_DRAFT
    if raw_cohort_id and is_draft:
        cohort = _resolve_cohort(course, raw_cohort_id)
    if cohort is None:
        messages.error(request, MSG_COHORT_REQUIRED)
        return redirect(
            'studio_course_announcement_edit',
            course_id=course.pk,
            announcement_id=announcement.pk,
        )
    project = announcement.course_project
    homework = announcement.homework
    if is_draft:
        project, homework = _publish_audience(
            request, course, cohort, announcement,
        )
        if project == 'invalid' or homework == 'invalid':
            messages.error(request, 'Unknown project or homework.')
            return redirect(
                'studio_course_announcement_edit',
                course_id=course.pk,
                announcement_id=announcement.pk,
            )
    previous_status = announcement.status
    announcement.title = title
    announcement.body = body
    announcement.cohort = cohort
    if is_draft:
        announcement.course_project = project
        announcement.homework = homework
    queued = apply_publish_transition(
        announcement, previous_status=previous_status,
    )
    if queued:
        messages.success(request, MSG_PUBLISHED)
    else:
        messages.success(request, MSG_UPDATED)
    return redirect('studio_course_announcement_list', course_id=course.pk)
