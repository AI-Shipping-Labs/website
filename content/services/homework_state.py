"""Atomic homework state updates shared by scheduled and staff workflows."""

from community_base.coursework.deadlines import DeadlineStage, queue_deadline_followups
from community_base.coursework.homework_state import parse_homework_state
from django.db import transaction

from content.models.homework import Homework, HomeworkState
from content.services.deadline_scope import is_live_cohort


@transaction.atomic
def set_homework_state(homework, state, *, queue_notices=True):
    target = parse_homework_state(state).value
    locked = Homework.objects.select_for_update(of=('self',)).select_related('cohort__course').get(pk=homework.pk)
    previous = locked.state
    if previous != target:
        locked.state = target
        locked.save(update_fields=['state'])
        if queue_notices and target == HomeworkState.SCORED and is_live_cohort(locked.cohort):
            queue_deadline_followups(DeadlineStage.HOMEWORK, homework.pk)
    homework.state = target
    return previous, target
