"""Studio enrollments management — issue #236, refactored for #293.

Each Studio course now exposes its enrollments under
``/studio/courses/<course_id>/enrollments/`` instead of a top-level tab. The
queryset, status filter, and admin-source manual-enroll behaviour are
unchanged; only the surface (URL + scoping) moves.
"""

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from content.models import Cohort, CohortEnrollment, Course, Enrollment
from content.models.enrollment import SOURCE_ADMIN
from content.services.aihero_certificates import AI_HERO_SLUG
from content.services.aihero_enrollment_export import aihero_call_state, with_aihero_qualification
from content.services.aihero_qualification import PENDING_CALL_TAG
from content.services.course_cohorts import (
    assign_cohort_enrollment,
    ordered_course_cohorts,
)
from content.services.enrollment import (
    UNENROLL_CAUSE_STAFF,
    ensure_enrollment,
    unenroll,
)
from content.views.aihero_enrollment_export import aihero_enrollments_csv
from studio.decorators import staff_required
from studio.utils import studio_pagination_context

User = get_user_model()


def _enrollment_list_rows(course, status, is_aihero):
    rows = Enrollment.objects.filter(course=course).select_related('user').order_by('-enrolled_at')
    if status == 'active':
        rows = rows.filter(unenrolled_at__isnull=True)
    if is_aihero:
        rows = with_aihero_qualification(rows)
    return rows


@staff_required
def enrollment_list(request, course_id):
    """List course enrollments and expose AI Hero qualification to staff."""
    course = get_object_or_404(Course, pk=course_id)
    is_aihero = course.slug == AI_HERO_SLUG
    status = request.GET.get('status', 'active')
    rows = _enrollment_list_rows(course, status, is_aihero)
    if is_aihero and request.GET.get('format') == 'csv':
        return aihero_enrollments_csv(rows)
    pagination = {}
    if is_aihero:
        pagination = studio_pagination_context(request, rows)
        rows = pagination['page'].object_list
    enrollments = list(rows)
    cohorts = ordered_course_cohorts(course)
    _attach_cohorts(course, enrollments, cohorts)
    if is_aihero:
        for enrollment in enrollments:
            enrollment.aihero_call_state = aihero_call_state(enrollment)
    context = {
        'course': course,
        'enrollments': enrollments,
        'status': status,
        'cohorts': cohorts,
        'is_aihero': is_aihero,
        'aihero_call_queue_url': f"{reverse('studio_crm_list')}?filter=all&tag={PENDING_CALL_TAG}",
        'enrollments_colspan': 6 + int(is_aihero),
        **pagination,
    }
    return render(request, 'studio/courses/enrollments_list.html', context)


def _attach_cohorts(course, enrollments, cohorts):
    cohort_rank = {cohort.pk: index for index, cohort in enumerate(cohorts)}
    user_cohorts = {}
    for row in (
        CohortEnrollment.objects
        .filter(cohort__course=course, user__in=[e.user_id for e in enrollments])
        .select_related('cohort')
    ):
        user_cohorts.setdefault(row.user_id, []).append(row.cohort)
    for enrollment in enrollments:
        # Dated cohorts sort ahead of self-paced, matching which cohort
        # course Home shows the learner.
        enrollment.cohorts = sorted(
            user_cohorts.get(enrollment.user_id, []),
            key=lambda cohort: cohort_rank.get(cohort.pk, len(cohorts)),
        )


def _selected_cohort(request, course):
    """Return ``(cohort, error)`` for the optional POSTed ``cohort_id``."""
    raw = request.POST.get('cohort_id', '').strip()
    if not raw:
        return None, None
    try:
        return Cohort.objects.get(pk=int(raw), course=course), None
    except (ValueError, Cohort.DoesNotExist):
        return None, 'Selected cohort does not belong to this course.'


@staff_required
@require_POST
def enrollment_create(request, course_id):
    """Manually enroll a user in this course (source='admin').

    The course is taken from the URL path. Either ``user_id`` (autocomplete
    selection) or ``email`` (keyboard-fast path) comes from POST.
    ``user_id`` wins when both are present. Idempotent: if an active
    enrollment already exists, surface an info message and don't create a
    duplicate.
    """
    course = get_object_or_404(Course, pk=course_id)
    user_id_raw = request.POST.get('user_id', '').strip()
    email = request.POST.get('email', '').strip()

    user = None
    if user_id_raw:
        try:
            user = User.objects.get(pk=int(user_id_raw))
        except (ValueError, User.DoesNotExist):
            messages.error(request, 'Selected user no longer exists.')
            return redirect('studio_course_enrollment_list', course_id=course.pk)
    elif email:
        try:
            user = User.objects.get(email__iexact=email)
        except User.DoesNotExist:
            messages.error(request, f'No user found with email "{email}".')
            return redirect('studio_course_enrollment_list', course_id=course.pk)
    else:
        messages.error(request, 'Email is required.')
        return redirect('studio_course_enrollment_list', course_id=course.pk)

    cohort, cohort_error = _selected_cohort(request, course)
    if cohort_error:
        messages.error(request, cohort_error)
        return redirect('studio_course_enrollment_list', course_id=course.pk)

    _, created = ensure_enrollment(user, course, source=SOURCE_ADMIN)
    if cohort is not None:
        assign_cohort_enrollment(user, cohort)
    cohort_note = f' ({cohort.name})' if cohort is not None else ''
    if created:
        messages.success(
            request, f'Enrolled {user.email} in "{course.title}"{cohort_note}.',
        )
    elif cohort is not None:
        messages.success(
            request, f'{user.email} is already enrolled; added to {cohort.name}.',
        )
    else:
        messages.info(request, f'{user.email} is already enrolled in "{course.title}".')
    return redirect('studio_course_enrollment_list', course_id=course.pk)


@staff_required
@require_POST
def enrollment_set_cohort(request, course_id, enrollment_id):
    """Move an enrolled user into the selected cohort of this course.

    Replaces the user's other dated cohorts in the course (a self-paced
    membership is kept). The enrollment must belong to the course in the
    URL, and so must the cohort.
    """
    enrollment = get_object_or_404(
        Enrollment.objects.select_related('user', 'course'),
        pk=enrollment_id, course_id=course_id,
    )
    cohort, cohort_error = _selected_cohort(request, enrollment.course)
    if cohort is None:
        messages.error(request, cohort_error or 'Choose a cohort.')
        return redirect('studio_course_enrollment_list', course_id=course_id)
    assign_cohort_enrollment(enrollment.user, cohort, replace_dated=True)
    messages.success(request, f'Moved {enrollment.user.email} to {cohort.name}.')
    return redirect('studio_course_enrollment_list', course_id=course_id)


@staff_required
@require_POST
def enrollment_unenroll(request, course_id, enrollment_id):
    """Soft-delete (unenroll) an enrollment row.

    Cross-course safety: the enrollment must belong to the course in the URL.
    A mismatched ``enrollment_id`` returns 404 instead of unenrolling someone
    on the wrong course.
    """
    enrollment = get_object_or_404(
        Enrollment, pk=enrollment_id, course_id=course_id,
    )
    if enrollment.unenrolled_at is None and unenroll(
        enrollment.user, enrollment.course,
        cause=UNENROLL_CAUSE_STAFF, actor=request.user,
    ):
        messages.success(
            request,
            f'Unenrolled {enrollment.user.email} from "{enrollment.course.title}".',
        )
    return redirect('studio_course_enrollment_list', course_id=course_id)
