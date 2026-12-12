"""Periodic task that transitions finished events from `upcoming` to `completed`.

Runs daily at 04:00 UTC via Django-Q (registered in
`jobs.management.commands.setup_schedules`). Events keep `status` as the
source of truth for `is_upcoming` / `is_past` and all dependent surfaces
(listings, dashboard widgets, registration API, recap branching). When an
event's effective end is in the past but no human or webhook has flipped
its status, this job does it.

Effective end time:
- `end_datetime` when it is set.
- `start_datetime + 1 hour` when `end_datetime` is null. Mirrors the
  `.ics` fallback in `events/services/calendar_invite.py` so an event
  without an explicit end is treated as "ended" exactly 1 hour after it
  starts.

The job is idempotent: it only updates rows whose `status` is `upcoming`,
so a second pass over the same data is a no-op.

After the status flip, check the exact occurrences for post-event delivery.
"""

import logging

from django.utils import timezone

logger = logging.getLogger(__name__)


def complete_finished_events():
    """Flip `status` from `upcoming` to `completed` for finished events.

    Returns:
        int: number of rows updated.
    """
    from events.models import Event
    from events.models.event import ended_upcoming_events_q

    now = timezone.now()

    # Issue #712: DB-side mirror of ``Event.effective_end_datetime``.
    # Shared with the read surfaces (API status, Studio) via
    # ``ended_upcoming_events_q`` so cron and readers agree on when an
    # event ends.
    ended_filter = ended_upcoming_events_q(now)

    # Issue #680: capture the PKs of the rows that are about to flip
    # so we can enqueue post-event follow-ups for them. We resolve the
    # PKs BEFORE the .update() so the followup-eligible set matches the
    # rows we just transitioned (an .update() returns a count, not a
    # queryset of touched rows).
    pre_flip_pks = list(
        Event.objects.filter(ended_filter).values_list('pk', flat=True),
    )

    total = Event.objects.filter(pk__in=pre_flip_pks).filter(
        ended_filter,
    ).update(status='completed')

    if total:
        logger.info(
            'Flipped %d event(s) from upcoming to completed', total,
        )

    if pre_flip_pks:
        _maybe_enqueue_post_event_followups(pre_flip_pks)
        _maybe_enqueue_recap_auto_notify(pre_flip_pks)

    return total


def _maybe_enqueue_recap_auto_notify(event_pks):
    """Announce recaps that were written before their event ended.

    A recap saved while the event was still running only becomes ready once
    the event is over, with no save to trigger the notice. The just-ended
    events are exactly that transition; the helper's guards (toggle,
    readiness, already announced) still apply.
    """
    from events.models import Event
    from events.services.event_recap_notification import (
        maybe_enqueue_recap_auto_notify,
    )

    for event in Event.objects.filter(pk__in=event_pks):
        try:
            maybe_enqueue_recap_auto_notify(event, was_ready=False)
        except Exception:
            logger.exception(
                'Failed to enqueue automatic recap notice for event %s',
                event.pk,
            )


def _maybe_enqueue_post_event_followups(event_pks):
    """Check only the occurrences just completed by this job."""
    from events.services.post_event_transitions import maybe_enqueue_ready_followup

    for event_id in event_pks:
        try:
            maybe_enqueue_ready_followup(event_id)
        except Exception:
            logger.exception(
                'Failed to enqueue post-event follow-up for event %s',
                event_id,
            )
