"""Tests for the post-event follow-up background task (one Relay campaign submit)."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from email_app.models import EmailLog, SesEvent
from email_app.services.email_classification import (
    EMAIL_KIND_TRANSACTIONAL,
    classify_email_type,
)
from email_app.services.preview_contexts import PREVIEW_CONTEXTS
from events.models import Event, EventRegistration, EventSeries
from events.services.post_event_mail import build_followup_context
from events.tasks.send_post_event_followup import (
    enqueue_post_event_followup,
    send_post_event_followup_fanout,
)
from notifications.models import EventReminderLog

User = get_user_model()


class EnqueuePostEventFollowupTest(TestCase):
    """The enqueue helper defers via async_task with the dotted path."""

    @patch('jobs.tasks.helpers.q_async_task')
    def test_enqueue_calls_async_task_with_dotted_path(self, mock_q):
        mock_q.return_value = 'task-id'
        enqueue_post_event_followup(42)

        self.assertEqual(mock_q.call_count, 1)
        args = mock_q.call_args.args
        self.assertEqual(
            args[0],
            'events.tasks.send_post_event_followup.send_post_event_followup_fanout',
        )
        self.assertEqual(args[1], 42)


class PostEventFollowupCampaignSubmitTest(TestCase):
    """send_post_event_followup_fanout submits ONE Relay campaign for all registrants."""

    @classmethod
    def setUpTestData(cls):
        cls.event = Event.objects.create(
            title='Recap one-shot',
            slug='recap-one-shot',
            start_datetime=datetime(2026, 6, 8, 16, 0, tzinfo=UTC),
            end_datetime=datetime(2026, 6, 8, 17, 0, tzinfo=UTC),
            status='completed',
            recording_url='https://youtube.com/watch?v=recap-one',
            post_event_summary='Thanks for joining the recap test session.',
        )
        cls.user = User.objects.create_user(email='one@test.com')
        cls.unsub_user = User.objects.create_user(
            email='unsub@test.com', unsubscribed=True,
        )

    def setUp(self):
        EventRegistration.objects.create(event=self.event, user=self.user)
        EventRegistration.objects.create(event=self.event, user=self.unsub_user)

    @patch('events.tasks.send_post_event_followup.submit_event_notice_campaign', return_value={'created': True})
    def test_submits_one_campaign_writes_logs_and_dedups_rerun(self, mock_submit):
        result = send_post_event_followup_fanout(self.event.pk)

        self.assertEqual(result['status'], 'submitted')
        self.assertEqual(result['count'], 2)
        self.assertEqual(mock_submit.call_count, 1)
        kwargs = mock_submit.call_args.kwargs
        self.assertEqual(kwargs['external_key'], f'event-followup-{self.event.pk}')
        self.assertEqual(kwargs['template_key'], 'post_event_followup')
        emails = {r['email'] for r in kwargs['recipients']}
        self.assertEqual(emails, {'one@test.com', 'unsub@test.com'})
        self.assertEqual(
            EmailLog.objects.filter(event=self.event, email_type='post_event_followup').count(),
            2,
        )
        self.assertEqual(
            EventReminderLog.objects.filter(event=self.event, interval='followup').count(),
            2,
        )

        second = send_post_event_followup_fanout(self.event.pk)
        self.assertEqual(second['status'], 'skipped')
        self.assertEqual(second['reason'], 'no_recipients')
        self.assertEqual(mock_submit.call_count, 1)

    @patch('events.tasks.send_post_event_followup.submit_event_notice_campaign', return_value={'created': True})
    def test_render_uses_canonical_event_page_never_s3_or_external_url(self, mock_submit):
        s3_url = 'https://aisl-recordings.s3.eu-central-1.amazonaws.com/recordings/2026/recap-one-shot.mp4'
        zoom_dl = 'https://zoom.us/rec/download/secret-token'
        Event.objects.filter(pk=self.event.pk).update(
            recording_s3_url=s3_url,
            recording_zoom_download_url=zoom_dl,
        )
        send_post_event_followup_fanout(self.event.pk)
        expected_url = f'https://aishippinglabs.com{self.event.get_absolute_url()}'
        kwargs = mock_submit.call_args.kwargs
        context = kwargs['context']
        self.assertEqual(context['event_summary'], 'Thanks for joining the recap test session.')
        self.assertEqual(context['recording_url'], expected_url)
        self.assertEqual(context['event_url'], expected_url)
        self.assertTrue(context['notes_placeholder'])
        serialized = f"{context} {kwargs['recipients']}"
        self.assertNotIn(s3_url, serialized)
        self.assertNotIn('amazonaws.com', serialized)
        self.assertNotIn('youtube.com', serialized)
        self.assertNotIn(zoom_dl, serialized)

    @patch('events.tasks.send_post_event_followup.submit_event_notice_campaign', return_value={'created': True})
    def test_embed_only_recording_uses_canonical_event_page(self, mock_submit):
        embed_url = 'https://drive.google.com/file/d/abc123/preview'
        Event.objects.filter(pk=self.event.pk).update(
            recording_url='',
            recording_s3_url='',
            recording_embed_url=embed_url,
        )
        result = send_post_event_followup_fanout(self.event.pk)
        self.assertEqual(result['status'], 'submitted')
        expected_url = f'https://aishippinglabs.com{self.event.get_absolute_url()}'
        context = mock_submit.call_args.kwargs['context']
        self.assertEqual(context['recording_url'], expected_url)
        self.assertNotIn(embed_url, str(context))

    @patch('events.tasks.send_post_event_followup.submit_event_notice_campaign', return_value={'created': True})
    def test_published_recap_replaces_notes_placeholder(self, mock_submit):
        Event.objects.filter(pk=self.event.pk).update(
            recap_notes='## What we covered\n\nBatching.',
            recap_notes_html='<h2>What we covered</h2><p>Batching.</p>',
        )
        send_post_event_followup_fanout(self.event.pk)
        self.event.refresh_from_db()
        context = mock_submit.call_args.kwargs['context']
        self.assertEqual(
            context['recap_url'],
            f'https://aishippinglabs.com{self.event.get_recap_url()}',
        )
        self.assertNotIn('notes_placeholder', context)

    @patch('events.tasks.send_post_event_followup.submit_event_notice_campaign', return_value={'created': True})
    def test_blank_summary_uses_generic_fallback(self, mock_submit):
        Event.objects.filter(pk=self.event.pk).update(post_event_summary='')
        send_post_event_followup_fanout(self.event.pk)
        context = mock_submit.call_args.kwargs['context']
        self.assertEqual(
            context['event_summary'],
            'Thanks for joining us at Recap one-shot. The recording is now available below.',
        )

    @patch('events.tasks.send_post_event_followup.submit_event_notice_campaign')
    def test_event_without_recording_url_skips(self, mock_submit):
        Event.objects.filter(pk=self.event.pk).update(
            recording_url='',
            recording_s3_url='',
            recording_embed_url='',
        )
        result = send_post_event_followup_fanout(self.event.pk)
        self.assertEqual(result['status'], 'skipped')
        self.assertEqual(result['reason'], 'no_recording_url')
        mock_submit.assert_not_called()

    @patch('events.tasks.send_post_event_followup.submit_event_notice_campaign')
    def test_draft_cancelled_unpublished_and_future_events_skip(self, mock_submit):
        future = timezone.now() + timedelta(hours=3)
        cases = [
            ({'status': 'draft'}, 'event_draft'),
            ({'status': 'cancelled'}, 'event_cancelled'),
            ({'published': False}, 'event_unpublished'),
            ({'status': 'upcoming', 'start_datetime': future, 'end_datetime': future + timedelta(hours=1)}, 'event_not_ended'),
            ({'recording_url': 'not-a-valid-url', 'recording_s3_url': '', 'recording_embed_url': ''}, 'no_recording_url'),
        ]
        for updates, expected_reason in cases:
            with self.subTest(expected_reason=expected_reason):
                Event.objects.filter(pk=self.event.pk).update(
                    status='completed',
                    published=True,
                    start_datetime=datetime(2026, 6, 8, 16, 0, tzinfo=UTC),
                    end_datetime=datetime(2026, 6, 8, 17, 0, tzinfo=UTC),
                    recording_url='https://youtube.com/watch?v=recap-one',
                    recording_s3_url='',
                    recording_embed_url='',
                )
                Event.objects.filter(pk=self.event.pk).update(**updates)
                result = send_post_event_followup_fanout(self.event.pk)
                self.assertEqual(result['status'], 'skipped')
                self.assertEqual(result['reason'], expected_reason)
                mock_submit.assert_not_called()

    @patch('events.tasks.send_post_event_followup.submit_event_notice_campaign', return_value={'created': True})
    def test_respects_suppression_inactive_and_exact_occurrence_registrants(self, mock_submit):
        inactive = User.objects.create_user(email='inactive@test.com', is_active=False)
        complained = User.objects.create_user(email='complained@test.com')
        SesEvent.objects.create(
            user=complained,
            recipient_email=complained.email,
            event_type=SesEvent.EVENT_TYPE_COMPLAINT,
            raw_payload={},
        )
        sibling_user = User.objects.create_user(email='sibling@test.com')
        series = EventSeries.objects.create(name='Weekly Series', slug='weekly-series')
        Event.objects.filter(pk=self.event.pk).update(event_series=series)
        sibling = Event.objects.create(
            title='Sibling Occurrence',
            slug='sibling-occurrence',
            event_series=series,
            start_datetime=datetime(2026, 6, 15, 16, 0, tzinfo=UTC),
            end_datetime=datetime(2026, 6, 15, 17, 0, tzinfo=UTC),
            status='completed',
        )
        EventRegistration.objects.create(event=self.event, user=inactive)
        EventRegistration.objects.create(event=self.event, user=complained)
        EventRegistration.objects.create(event=sibling, user=sibling_user)

        result = send_post_event_followup_fanout(self.event.pk)
        self.assertEqual(result['status'], 'submitted')
        emails = {r['email'] for r in mock_submit.call_args.kwargs['recipients']}
        self.assertEqual(emails, {'one@test.com', 'unsub@test.com'})

    @patch('events.tasks.send_post_event_followup.submit_event_notice_campaign')
    def test_submit_failure_writes_no_logs_so_retry_succeeds(self, mock_submit):
        mock_submit.side_effect = [RuntimeError('relay timeout'), {'created': True}]
        with self.assertRaises(RuntimeError):
            send_post_event_followup_fanout(self.event.pk)

        self.assertFalse(
            EventReminderLog.objects.filter(event=self.event, interval='followup').exists(),
        )
        self.assertFalse(
            EmailLog.objects.filter(event=self.event, email_type='post_event_followup').exists(),
        )

        retry = send_post_event_followup_fanout(self.event.pk)
        self.assertEqual(retry['status'], 'submitted')
        self.assertEqual(retry['count'], 2)

    @patch('events.tasks.send_post_event_followup.submit_event_notice_campaign')
    def test_missing_event_returns_skipped(self, mock_submit):
        result = send_post_event_followup_fanout(999_999)
        self.assertEqual(result['status'], 'skipped')
        self.assertEqual(result['reason'], 'missing_event')
        mock_submit.assert_not_called()


class AutoEnqueueRecordingFollowupSignalTest(TestCase):
    """Attaching a playable recording triggers post_event_followup automatically once."""

    def _make_past_event(self, slug, **kwargs):
        now = timezone.now()
        defaults = {
            'title': f'Event {slug}',
            'start_datetime': now - timedelta(hours=3),
            'end_datetime': now - timedelta(hours=1),
            'status': 'upcoming',
            'published': True,
        }
        defaults.update(kwargs)
        return Event.objects.create(slug=slug, **defaults)

    @patch('events.tasks.send_post_event_followup.enqueue_post_event_followup')
    def test_s3_upload_save_enqueues_once_independent_of_transcript_or_recap(self, mock_enq):
        event = self._make_past_event('s3-auto-trigger')
        with self.captureOnCommitCallbacks(execute=True):
            event.recording_s3_url = 'https://aisl-recordings.s3.eu-central-1.amazonaws.com/recordings/2026/s3-auto-trigger.mp4'
            event.save(update_fields=['recording_s3_url', 'updated_at'])

        mock_enq.assert_called_once_with(event.pk)

        with self.captureOnCommitCallbacks(execute=True):
            event.transcript_text = 'Transcript added later'
            event.save(update_fields=['transcript_text', 'updated_at'])

        self.assertEqual(mock_enq.call_count, 1)

    @patch('events.tasks.send_post_event_followup.enqueue_post_event_followup')
    def test_manual_recording_url_and_publish_transition_enqueue_once(self, mock_enq):
        event = self._make_past_event('manual-unpublished', published=False)
        with self.captureOnCommitCallbacks(execute=True):
            event.recording_url = 'https://youtube.com/watch?v=manual-1'
            event.save(update_fields=['recording_url', 'updated_at'])

        mock_enq.assert_not_called()

        with self.captureOnCommitCallbacks(execute=True):
            event.published = True
            event.save(update_fields=['published', 'published_at', 'updated_at'])

        mock_enq.assert_called_once_with(event.pk)

    @patch('events.tasks.send_post_event_followup.enqueue_post_event_followup')
    def test_draft_cancelled_and_new_backfill_rows_do_not_auto_enqueue(self, mock_enq):
        with self.captureOnCommitCallbacks(execute=True):
            self._make_past_event(
                'backfill-created',
                status='completed',
                recording_s3_url='https://aisl-recordings.s3.eu-central-1.amazonaws.com/recordings/2026/backfill.mp4',
            )
            draft = self._make_past_event('draft-event', status='draft')
            draft.recording_s3_url = 'https://aisl-recordings.s3.eu-central-1.amazonaws.com/recordings/2026/draft.mp4'
            draft.save(update_fields=['recording_s3_url', 'updated_at'])
            cancelled = self._make_past_event('cancelled-event', status='cancelled')
            cancelled.recording_s3_url = 'https://aisl-recordings.s3.eu-central-1.amazonaws.com/recordings/2026/cancelled.mp4'
            cancelled.save(update_fields=['recording_s3_url', 'updated_at'])

        mock_enq.assert_not_called()


class FollowupPreviewAndContextContractTest(TestCase):
    """Preview context and build_followup_context never emit raw S3 or MP4 links."""

    def test_preview_context_uses_canonical_event_page(self):
        ctx = PREVIEW_CONTEXTS['post_event_followup']
        self.assertEqual(ctx['recording_url'], ctx['event_url'])
        self.assertNotIn('.mp4', ctx['recording_url'])
        self.assertNotIn('amazonaws.com', ctx['recording_url'])

    def test_build_followup_context_uses_canonical_event_page(self):
        event = Event.objects.create(
            title='Direct Context Check',
            slug='direct-context-check',
            start_datetime=datetime(2026, 6, 8, 16, 0, tzinfo=UTC),
            end_datetime=datetime(2026, 6, 8, 17, 0, tzinfo=UTC),
            status='completed',
            recording_s3_url='https://aisl-recordings.s3.eu-central-1.amazonaws.com/recordings/2026/direct.mp4',
        )
        ctx = build_followup_context(event)
        expected_url = f'https://aishippinglabs.com{event.get_absolute_url()}'
        self.assertEqual(ctx['recording_url'], expected_url)
        self.assertEqual(ctx['event_url'], expected_url)
        self.assertNotIn('amazonaws.com', str(ctx))


class TransactionalClassificationTest(TestCase):
    """classify_email_type reports post_event_followup as transactional."""

    def test_post_event_followup_is_transactional(self):
        self.assertEqual(
            classify_email_type('post_event_followup'),
            EMAIL_KIND_TRANSACTIONAL,
        )
