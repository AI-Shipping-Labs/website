"""AISL adapters for the shared coursework deadline lifecycle."""

from community_base.coursework.deadlines import (
    DeadlineAction,
    DeadlineStage,
    deadline_is_due,
    review_deadline_after_assignment,
)
from community_base.coursework.project_results_notifications import ProjectResultsNotificationError

from content.models import CourseProject
from content.models.cohort import COHORT_MODE_COHORT
from content.models.homework import Homework, HomeworkState
from content.models.peer_review import ProjectState
from content.services.attempt_certificates import generate_attempt_certificates, preview_attempt_certificates
from content.services.certificate_emails import queue_automatic_certificate_emails
from content.services.deadline_notices import send_homework_results, send_peer_assignments, send_relay_project_results
from content.services.peer_review_service import PeerReviewService
from content.services.project_state import set_project_state
from integrations.services.banner_generator.certificates import course_certificate_template


def _project_stage(stage):
    if stage == DeadlineStage.PROJECT_SUBMISSION:
        return 'submission_due_at', ProjectState.COLLECTING_SUBMISSIONS
    return 'review_due_at', ProjectState.PEER_REVIEWING


def candidates(stage, earliest, cutoff):
    if stage == DeadlineStage.HOMEWORK:
        rows = Homework.objects.filter(
            state=HomeworkState.OPEN, cohort__mode=COHORT_MODE_COHORT, cohort__is_active=True,
            cohort__course__status='published', due_date__range=(earliest, cutoff),
        )
    else:
        field, state = _project_stage(stage)
        rows = CourseProject.objects.filter(
            state=state, cohort__mode=COHORT_MODE_COHORT, cohort__is_active=True,
            course__status='published', **{f'{field}__range': (earliest, cutoff)},
        )
    return rows.order_by('pk').values_list('pk', flat=True)


def _score_homework(homework_id, now):
    homework = Homework.objects.select_for_update(of=('self',)).filter(
        pk=homework_id, cohort__mode=COHORT_MODE_COHORT, cohort__is_active=True,
        cohort__course__status='published',
    ).first()
    if homework is None or homework.state != HomeworkState.OPEN:
        return False
    if not deadline_is_due(homework.due_date, now):
        return False
    # AISL persists the calculated score with every accepted submission.
    homework.state = HomeworkState.SCORED
    homework.save(update_fields=['state'])
    return True


def transition(stage, object_id, now):
    if stage == DeadlineStage.HOMEWORK:
        return _score_homework(object_id, now)
    project = CourseProject.objects.select_for_update(of=('self',)).select_related('course', 'cohort').filter(
        pk=object_id, cohort__mode=COHORT_MODE_COHORT, cohort__is_active=True, course__status='published',
    ).first()
    field, original_state = _project_stage(stage)
    if project is None or project.state != original_state:
        return False
    if not deadline_is_due(getattr(project, field), now):
        return False
    if stage == DeadlineStage.PROJECT_SUBMISSION:
        _open_peer_review(project, now)
    else:
        set_project_state(project, ProjectState.COMPLETED)
    return True


def _open_peer_review(project, now):
    if project.course.peer_review_enabled:
        previous_deadline = project.review_due_at
        review_due_override = review_deadline_after_assignment(
            previous_deadline, now, review_days=project.course.peer_review_deadline_days,
        )
        summary = PeerReviewService.form_batches_for_project(
            project, send_email=False, now=now, review_due_override=review_due_override,
        )
        if summary['reviews_assigned'] and review_due_override != previous_deadline:
            project.review_due_at = review_due_override
            project.review_deadline_rescheduled_from = previous_deadline
            project.save(update_fields=['review_due_at', 'review_deadline_rescheduled_from'])
    set_project_state(project, ProjectState.PEER_REVIEWING)


def _issue_certificates(project):
    preview = preview_attempt_certificates(project.course, project)
    if not preview.missing_count:
        return
    course_certificate_template(project.course)
    result = generate_attempt_certificates(project.course, project)
    if result.failed_count:
        first_error = next(outcome.error for outcome in result.outcomes if outcome.action == 'failed')
        raise RuntimeError(f'Certificate generation for project {project.pk}: {first_error}')
    if preview_attempt_certificates(project.course, project).missing_count:
        raise RuntimeError(f'Certificate generation remains incomplete for project {project.pk}.')


def _send_project_results(project):
    try:
        send_relay_project_results(project)
    except ProjectResultsNotificationError as error:
        if error.code != 'no_eligible_recipients':
            raise


def run_action(action, object_id):
    if action == DeadlineAction.HOMEWORK_RESULTS:
        send_homework_results(object_id)
        return
    project = CourseProject.objects.select_related('course', 'cohort').get(pk=object_id)
    if project.course.status != 'published' or not project.cohort_id or not project.cohort.is_active:
        return False
    if action == DeadlineAction.PEER_ASSIGNMENTS:
        send_peer_assignments(project)
    elif action == DeadlineAction.PROJECT_RESULTS:
        _send_project_results(project)
    elif action == DeadlineAction.ISSUE_CERTIFICATES:
        _issue_certificates(project)
    elif action == DeadlineAction.CERTIFICATE_NOTICES:
        queue_automatic_certificate_emails(project)
