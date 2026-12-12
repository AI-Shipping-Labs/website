"""CMP-style submitter audiences for course announcements (intake 585b36ff).

The single owner of "people who submitted project X / homework Y":
resolving a staff-supplied project/homework reference, listing the
submitter user ids, and building the CMP-style recipient-list key
``{course.slug}:@e:@project:{slug}`` /
``{course.slug}:@e:@homework:{slug}`` from
DataTalksClub/course-management-platform
``course_management/datamailer/keys.py`` section 2.
"""

from __future__ import annotations

from content.models.cohort import CohortEnrollment
from content.models.enrollment import Enrollment


def recipient_list_key_for(course_slug, *, project=None, homework=None):
    """CMP-style key for an announcement audience."""
    base = f'{course_slug}:@e'
    if homework is not None:
        return f'{base}:@homework:{homework.slug}'
    if project is not None:
        return f'{base}:@project:{project.slug}'
    return base


def resolve_course_project(course, *, slug=None, project_id=None):
    """Return ``course``'s CourseProject for a slug or id, or None."""
    from content.models.peer_review import CourseProject

    if slug is not None:
        return CourseProject.objects.filter(
            course=course, slug__iexact=str(slug).strip(),
        ).first()
    if project_id is not None:
        return CourseProject.objects.filter(
            pk=project_id, course=course,
        ).first()
    return None


def resolve_homework(course, *, slug=None, homework_id=None):
    """Return ``course``'s Homework for a slug or id, or None."""
    from content.models.homework import Homework

    if slug is not None:
        return Homework.objects.filter(
            cohort__course=course, slug__iexact=str(slug).strip(),
        ).select_related('cohort').first()
    if homework_id is not None:
        return Homework.objects.filter(
            pk=homework_id, cohort__course=course,
        ).select_related('cohort').first()
    return None


def project_submitter_user_ids(course_project):
    """Active-user ids with a ProjectSubmission for ``course_project``."""
    from content.models.peer_review import ProjectSubmission

    return list(
        ProjectSubmission.objects.filter(
            course_project=course_project,
            user__is_active=True,
        ).values_list('user_id', flat=True).distinct()
    )


def homework_submitter_user_ids(homework):
    """Active-user ids with a Submission for ``homework``."""
    from content.models.homework import Submission

    return list(
        Submission.objects.filter(
            homework=homework,
            student__is_active=True,
        ).values_list('student_id', flat=True).distinct()
    )


def submitter_enrollments(cohort, *, project=None, homework=None):
    """Active cohort enrollments narrowed to project/homework submitters."""
    base = Enrollment.objects.filter(
        course_id=cohort.course_id,
        unenrolled_at__isnull=True,
        user__is_active=True,
        user__cohort_enrollments__cohort=cohort,
    )
    if project is not None:
        ids = project_submitter_user_ids(project)
        return base.filter(user_id__in=ids).distinct()
    if homework is not None:
        ids = homework_submitter_user_ids(homework)
        return base.filter(user_id__in=ids).distinct()
    return base.distinct()


def submitter_emails(cohort, *, project=None, homework=None, limit=1000):
    """Sorted recipient emails for the narrowed audience, plus truncation."""
    from django.contrib.auth import get_user_model

    User = get_user_model()
    if project is not None:
        ids = project_submitter_user_ids(project)
    elif homework is not None:
        ids = homework_submitter_user_ids(homework)
    else:
        ids = None
    members = User.objects.filter(
        is_active=True,
        enrollments__course_id=cohort.course_id,
        enrollments__unenrolled_at__isnull=True,
        cohort_enrollments__cohort=cohort,
    )
    if ids is not None:
        members = members.filter(pk__in=ids)
    emails = sorted(
        members.values_list('email', flat=True).distinct()[:limit + 1]
    )
    if len(emails) > limit:
        return emails[:limit], True
    return emails, False


def user_submitted_project(user, project):
    """True when ``user`` submitted ``project``."""
    from content.models.peer_review import ProjectSubmission

    return ProjectSubmission.objects.filter(
        course_project=project, user=user,
    ).exists()


def user_submitted_homework(user, homework):
    """True when ``user`` submitted ``homework``."""
    from content.models.homework import Submission

    return Submission.objects.filter(
        homework=homework, student=user,
    ).exists()


def announcement_visible_to_learner(announcement, user):
    """True when ``user`` belongs to the narrowed submitter audience."""
    if announcement.homework_id is not None:
        return user_submitted_homework(user, announcement.homework)
    if announcement.course_project_id is not None:
        return user_submitted_project(user, announcement.course_project)
    return True


def learner_announcement_ids_for_submitter(user, course, *, project=None,
                                           homework=None):
    """Announcement ids of ``course`` whose submitter filter ``user`` meets."""
    from content.models.course_announcement import CourseAnnouncement

    rows = CourseAnnouncement.objects.filter(
        course=course, status=CourseAnnouncement.STATUS_PUBLISHED,
    )
    if project is not None:
        wanted = user_submitted_project(user, project)
        rows = rows.filter(course_project=project)
        if not wanted:
            return []
        return list(rows.values_list('pk', flat=True))
    if homework is not None:
        wanted = user_submitted_homework(user, homework)
        rows = rows.filter(homework=homework)
        if not wanted:
            return []
        return list(rows.values_list('pk', flat=True))
    return list(
        rows.filter(
            course_project__isnull=True, homework__isnull=True,
        ).values_list('pk', flat=True)
    )


def cohort_enrollment_user_ids(cohort):
    """User ids enrolled in ``cohort`` (helper for queryset narrowing)."""
    return CohortEnrollment.objects.filter(
        cohort=cohort,
    ).values('user_id')
