"""The daily completion transition checks both assets for new follow-ups."""

from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from events.models import Event
from events.tasks.complete_finished_events import complete_finished_events
from notifications.models import EventReminderLog


def _make_event(slug, **kwargs):
    now = timezone.now()
    defaults = {
        'title': f'Event {slug}',
        'start_datetime': now - timedelta(hours=3),
        'end_datetime': now - timedelta(hours=1),
        'status': 'upcoming',
        'published': True,
        'recap_notes': 'We reviewed the architecture and discussed batching.',
    }
    defaults.update(kwargs)
    return Event.objects.create(slug=slug, **defaults)


class CronEnqueuesFollowupWhenRecordingSetTest(TestCase):
    """Happy path: a just-flipped event with a recording URL enqueues."""

    @patch(
        'events.services.post_event_transitions.enqueue_post_event_followup',
    )
    def test_enqueues_followup_for_event_with_recording(self, mock_enq):
        event = _make_event(
            'flips-with-recording',
            recording_s3_url='https://recording.example.test/abc.mp4',
        )
        flipped = complete_finished_events()

        event.refresh_from_db()
        self.assertEqual(event.status, 'completed')
        self.assertEqual(flipped, 1)
        mock_enq.assert_called_once_with(event.pk)


class CronSkipsWhenNoRecordingTest(TestCase):
    """An event that flips with no recording URL does not enqueue."""

    @patch(
        'events.services.post_event_transitions.enqueue_post_event_followup',
    )
    def test_no_recording_no_enqueue(self, mock_enq):
        event = _make_event('no-recording')
        flipped = complete_finished_events()

        event.refresh_from_db()
        self.assertEqual(event.status, 'completed')
        self.assertEqual(flipped, 1)
        mock_enq.assert_not_called()
        # And no log rows are persisted (the per-user gate is the
        # row writer; the cron does not pre-populate them).
        self.assertFalse(
            EventReminderLog.objects.filter(
                event=event, interval='followup',
            ).exists(),
        )


class CronSkipsWhenNotesAreUnpublishedTest(TestCase):
    @patch('events.services.post_event_transitions.enqueue_post_event_followup')
    def test_recording_without_notes_does_not_enqueue(self, mock_enq):
        _make_event('notes-missing', recap_notes='', recording_s3_url='https://recording.example.test/only.mp4')
        self.assertEqual(complete_finished_events(), 1)
        mock_enq.assert_not_called()


class CronRerunIsIdempotentTest(TestCase):
    """A second cron tick after the first does not double-enqueue.

    The cron only inspects rows whose status is ``upcoming``; once a
    row is ``completed`` the second pass filters it out before the
    enqueue step. The dedup row would also gate, but the upstream
    filter is the primary protection.
    """

    @patch(
        'events.services.post_event_transitions.enqueue_post_event_followup',
    )
    def test_second_tick_no_op(self, mock_enq):
        _make_event(
            'tick-once',
            recording_s3_url='https://recording.example.test/tick-once.mp4',
        )

        complete_finished_events()
        complete_finished_events()

        self.assertEqual(mock_enq.call_count, 1)


class CronMixedBatchTest(TestCase):
    """The cron picks only the followup-eligible subset from a mixed batch."""

    @patch(
        'events.services.post_event_transitions.enqueue_post_event_followup',
    )
    def test_only_recording_events_get_enqueued(self, mock_enq):
        with_recording = _make_event(
            'mixed-with-rec',
            recording_s3_url='https://recording.example.test/mixed-rec.mp4',
        )
        _make_event('mixed-no-rec')  # No recording — should not enqueue.
        # An event that is not 'upcoming' must not be picked up at all.
        _make_event(
            'mixed-draft',
            status='draft',
            recording_s3_url='https://recording.example.test/mixed-draft',
        )

        complete_finished_events()

        mock_enq.assert_called_once_with(with_recording.pk)


class CronS3RecordingFieldTest(TestCase):
    """``recording_s3_url`` alone (without ``recording_url``) is enough."""

    @patch(
        'events.services.post_event_transitions.enqueue_post_event_followup',
    )
    def test_s3_only_is_eligible(self, mock_enq):
        event = _make_event(
            's3-only',
            recording_s3_url='https://cdn.example.test/event-recording.mp4',
        )

        complete_finished_events()
        mock_enq.assert_called_once_with(event.pk)
