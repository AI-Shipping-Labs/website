"""Staff-driven project state changes, mirroring CMP's admin actions."""

import logging

from community_base.coursework.deadlines import DeadlineStage, queue_deadline_followups
from django.db import transaction

from content.models.peer_review import CourseProject, ProjectState
from content.services.deadline_scope import is_live_cohort
from content.services.peer_review_service import PeerReviewService

logger = logging.getLogger(__name__)


class ProjectStateError(ValueError):
    """The requested state change is not allowed."""


def parse_state(value):
    """A ProjectState from its code ('PR'), name ('peer_reviewing') or label."""
    text = str(value).strip().lower().replace('-', '_').replace(' ', '_')
    for state in ProjectState:
        if text in (state.value.lower(), state.name.lower(), state.label.lower().replace(' ', '_')):
            return state
    raise ProjectStateError(
        'Unknown state "%s". Use one of: %s.' % (value, ', '.join(s.name.lower() for s in ProjectState)),
    )


@transaction.atomic
def set_project_state(project, state, *, actor=None, queue_notices=True):
    """Move ``project`` to ``state``; returns the previous state."""
    state = ProjectState(state)
    locked = CourseProject.objects.select_for_update(of=('self',)).select_related('course', 'cohort__course').get(pk=project.pk)
    previous = locked.state
    validate_project_state_change(locked, previous, state)
    project.state = previous
    if previous == state:
        return previous
    if queue_notices and is_live_cohort(locked.cohort):
        _apply_manual_followups(locked, previous, state)
    locked.state = state
    locked.save(update_fields=['state'])
    project.state = state
    project.review_due_at = locked.review_due_at
    logger.info(
        'Project state changed: course=%s project=%s %s -> %s by %s',
        project.course_id, project.slug, previous, state.value,
        getattr(actor, 'email', None) or 'system',
    )
    return previous


def validate_project_state_change(project, previous, target):
    if project.is_self_paced:
        raise ProjectStateError('Self-paced attempts have no project state.')
    if target == ProjectState.COMPLETED and previous not in (ProjectState.PEER_REVIEWING, ProjectState.COMPLETED):
        raise ProjectStateError(
            'Only a project in Peer reviewing can be completed (it is %s).'
            % ProjectState(previous).label,
        )


def _apply_manual_followups(project, previous, target):
    if target == ProjectState.COMPLETED:
        queue_deadline_followups(DeadlineStage.PROJECT_REVIEW, project.pk)
    if target != ProjectState.PEER_REVIEWING or previous != ProjectState.COLLECTING_SUBMISSIONS:
        return
    if project.course.peer_review_enabled:
        PeerReviewService.form_batches_for_project(project, send_email=False, allow_early=True)
    queue_deadline_followups(DeadlineStage.PROJECT_SUBMISSION, project.pk)
