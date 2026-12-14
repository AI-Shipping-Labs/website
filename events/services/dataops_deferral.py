"""One durable Django-Q schedule per blocked DataOps receipt."""

from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone
from django_q.models import Schedule

from events.models import Event
from events.services.recording_pipeline_alerts import deliver_pipeline_alert
from jobs.tasks.names import build_task_name

WORKER = 'events.services.dataops_completion.deliver_completion'
INTERVAL = timedelta(minutes=10)
WINDOW = timedelta(hours=48)


def _schedule(name):
    return Schedule.objects.filter(name=name, func=WORKER)


def is_current(name, scheduled_for):
    return _schedule(name).filter(next_run=scheduled_for, args__isnull=False).exists()


def completed(name):
    _schedule(name).delete()


@transaction.atomic
def defer_completion(event, name, args, deadline, scheduled_for):
    # Schedule.name is not unique. Serialize creation on the parent event,
    # then lock the schedule against the scheduler and duplicate deliveries.
    Event.objects.select_for_update().get(pk=event.pk)
    schedule = _schedule(name).select_for_update().first()
    now = timezone.now()
    if schedule is None:
        if scheduled_for:
            return
        schedule = Schedule(name=name, func=WORKER, schedule_type=Schedule.ONCE,
                            args=repr(args), intended_date_kwarg='scheduled_for')
        deadline = (now + WINDOW).isoformat()
        task_name = build_task_name('Retry DataOps completion', f'event #{event.pk}', args[1])
        schedule.kwargs = repr({'deadline': deadline, 'q_options': {'task_name': task_name}})
    elif not schedule.args or schedule.next_run.isoformat() != scheduled_for:
        return
    expires = datetime.fromisoformat(deadline)
    if now >= expires:
        _expire(schedule, event, args[1])
        return
    # Positive repeats retains the row (disabled) while the job is in flight.
    schedule.repeats = 1
    schedule.next_run = min(now + INTERVAL, expires)
    schedule.save()


def _expire(schedule, event, stage):
    # Keep a disabled marker so even a redelivered original cannot restart
    # the clock or issue another alert. Discard the evidence identifiers.
    schedule.repeats = 0
    schedule.args = None
    schedule.kwargs = None
    schedule.save()
    transaction.on_commit(lambda: deliver_pipeline_alert(
        event, f'DataOps completion blocked for event {event.pk} after 48 hours',
        f'Stage {stage}: prerequisites-incomplete. Check the prerequisite Tasks on the DataOps card.',
        slack_only=True,
    ))
