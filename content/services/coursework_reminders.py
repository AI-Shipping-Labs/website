"""AISL dated coursework reminders backed by the shared deadline scheduler."""

from datetime import timedelta
from urllib.parse import urljoin

from community_base.coursework.deadline_reminders import ReminderCheckpoint, ReminderTarget
from community_base.coursework.deadlines import DeadlineStage
from django.db.models import F, Min, Q
from django.urls import reverse
from django.utils import timezone

from content.models import CourseProject, PeerReview, ProjectSubmission
from content.models.cohort import COHORT_MODE_COHORT, CohortEnrollment
from content.models.homework import Homework, HomeworkState, Submission
from content.models.peer_review import ProjectState
from content.services.deadline_notices import send_notice_batch
from content.services.project_criteria import settle_completion
from content.services.submissions_on_behalf import homework_page_path
from integrations.config import site_base_url
from integrations.services.maven_preferences import maven_email_preference

REMINDER_CATEGORY = 'deadline-reminders'
_ACTIVE_COHORT = {'cohort__is_active': True, 'cohort__mode': COHORT_MODE_COHORT}


def _active_homework():
    return Homework.objects.filter(state=HomeworkState.OPEN, cohort__course__status='published', **_ACTIVE_COHORT)


def _active_projects(stage):
    state = ProjectState.COLLECTING_SUBMISSIONS
    if stage == DeadlineStage.PROJECT_REVIEW:
        state = ProjectState.PEER_REVIEWING
    return CourseProject.objects.filter(
        state=state, course__status='published', cohort__course_id=F('course_id'), **_ACTIVE_COHORT,
    )


def _day_before_targets(query, field, now):
    period = (now, now + timedelta(days=1))
    rows = query.filter(**{f'{field}__range': period}).exclude(**{field: now})
    for pk, deadline in rows.values_list('pk', field).iterator():
        yield ReminderTarget(pk, deadline)


def candidates(stage, now):
    if stage == DeadlineStage.HOMEWORK:
        return _day_before_targets(_active_homework(), 'due_date', now)
    projects = _active_projects(stage)
    if stage == DeadlineStage.PROJECT_SUBMISSION:
        return _day_before_targets(projects, 'submission_due_at', now)
    active = projects.filter(review_due_at__gt=now).annotate(
        opened_at=Min('submissions__reviews__assigned_at', filter=Q(submissions__cohort_id=F('cohort_id'))),
    )
    return (ReminderTarget(pk, due, opened) for pk, due, opened in active.values_list(
        'pk', 'review_due_at', 'opened_at',
    ).iterator())


def _missing_members(cohort, submissions):
    enrollments = CohortEnrollment.objects.filter(cohort=cohort, user__is_active=True).exclude(
        user_id__in=submissions,
    ).select_related('user').order_by('user_id')
    return (enrollment.user for enrollment in enrollments)


def _pending_reviewers(project):
    reviews = PeerReview.objects.filter(
        submission__course_project=project,
        submission__cohort=project.cohort,
        reviewer__is_active=True,
        reviewer__cohort_enrollments__cohort=project.cohort,
    ).select_related('reviewer').order_by('pk')
    pending = {}
    for review in settle_completion(reviews, project.evaluation_criteria):
        if not review.is_complete:
            pending[review.reviewer_id] = review.reviewer
    return pending.values()


def _deadline_text(deadline):
    return deadline.strftime('%d %B %Y at %H:%M %Z')


def _send(reference, course, subject, text, path, users):
    if course.maven_course_key:
        users = (user for user in users if maven_email_preference(user))
    send_notice_batch(reference, subject, text, urljoin(site_base_url(), path), users, category=REMINDER_CATEGORY)


def _homework_reminder(target_id, deadline, reference):
    homework = _active_homework().filter(pk=target_id, due_date=deadline).select_related('cohort__course').first()
    if homework is None:
        return
    submissions = Submission.objects.filter(homework=homework).values('student_id')
    _send(
        reference, homework.cohort.course, f'Homework reminder: {homework.title}',
        f'Your submission for {homework.title} is due {_deadline_text(deadline)}.',
        homework_page_path(homework), _missing_members(homework.cohort, submissions),
    )


def _project_reminder(stage, target_id, deadline, checkpoint, reference):
    projects = _active_projects(stage).filter(pk=target_id).select_related('course', 'cohort')
    if stage == DeadlineStage.PROJECT_REVIEW:
        project = projects.filter(review_due_at=deadline).first()
        if project is not None:
            _review_reminder(project, deadline, checkpoint, reference)
        return
    project = projects.filter(submission_due_at=deadline).first()
    if project is None:
        return
    submissions = ProjectSubmission.objects.filter(course_project=project, cohort=project.cohort).values('user_id')
    _send(
        reference, project.course, f'Project reminder: {project.title}',
        f'Your submission for {project.title} is due {_deadline_text(deadline)}.',
        _project_path(project, 'course_project_submit'), _missing_members(project.cohort, submissions),
    )


def _project_path(project, route):
    return reverse(route, kwargs={'slug': project.course.slug, 'attempt_slug': project.slug})


def _review_reminder(project, deadline, checkpoint, reference):
    text = f'Your remaining reviews for {project.title} are due {_deadline_text(deadline)}.'
    if checkpoint == ReminderCheckpoint.MIDPOINT:
        text = f'The review window is open. {text}'
    _send(
        reference, project.course, f'Peer review reminder: {project.title}', text,
        _project_path(project, 'course_project_reviews'), _pending_reviewers(project),
    )


def send_reminder(stage, target_id, deadline, checkpoint, reference):
    if timezone.now() >= deadline:
        return
    if stage == DeadlineStage.HOMEWORK:
        _homework_reminder(target_id, deadline, reference)
        return
    _project_reminder(stage, target_id, deadline, checkpoint, reference)
