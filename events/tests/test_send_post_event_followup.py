"""Tests for the post-event follow-up background task (one Relay campaign submit)."""

from datetime import UTC, datetime
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from email_app.models import EmailLog
from email_app.services.email_classification import (
    EMAIL_KIND_TRANSACTIONAL,
    classify_email_type,
)
from events.models import Event, EventRegistration
from events.tasks.send_post_event_followup import (
    enqueue_post_event_followup,
    send_post_event_followup_fanout,
)
from notifications.models import EventReminderLog

User = get_user_model()


def accepted_batch(**submission):
    return {
        "idempotency_key": submission["idempotency_key"],
        "template_key": submission["template_key"],
        "created_count": len(submission["members"]),
        "idempotent_replay_count": 0,
        "skipped": [],
    }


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
            published=True,
            required_level=0,
            recording_s3_url='https://recording.example.test/archive/benign.mp4',
            recap_notes='## What we covered\n\nBatching.',
            post_event_summary='[Download](https://media.example.test/private.mp4)',

        )
        cls.user = User.objects.create_user(email='one@test.com')
        cls.unsub_user = User.objects.create_user(
            email='unsub@test.com', unsubscribed=True,
        )

    def setUp(self):
        EventRegistration.objects.create(event=self.event, user=self.user)
        EventRegistration.objects.create(event=self.event, user=self.unsub_user)
        self.s3 = self.enterContext(patch('jobs.tasks.recordings_s3.get_recordings_s3_client'))
        self.s3.return_value.head_object.return_value = {'ContentLength': 42}

    @patch('events.tasks.send_post_event_followup.submit_transient_list', side_effect=accepted_batch)
    def test_submits_one_campaign_writes_logs_and_dedups_rerun(self, mock_submit):
        result = send_post_event_followup_fanout(self.event.pk)

        self.assertEqual(result['status'], 'submitted')
        self.assertEqual(result['count'], 2)
        self.assertEqual(mock_submit.call_count, 1)
        kwargs = mock_submit.call_args.kwargs
        self.assertEqual(kwargs['idempotency_key'], f'event-followup-{self.event.pk}-combined')
        self.assertEqual(kwargs['template_key'], 'post_event_followup')
        self.assertEqual(kwargs['category'], 'transactional')
        emails = {r['email'] for r in kwargs['members']}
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

    @patch('events.tasks.send_post_event_followup.submit_transient_list', side_effect=accepted_batch)
    def test_context_contains_only_canonical_recording_and_published_recap_links(self, mock_submit):
        send_post_event_followup_fanout(self.event.pk)
        kwargs = mock_submit.call_args.kwargs
        context = kwargs['context']
        canonical = f'https://aishippinglabs.com{self.event.get_absolute_url()}'
        self.assertEqual(context['event_url'], canonical)
        self.assertEqual(context['recording_url'], canonical)
        self.assertEqual(context['recap_url'], f'https://aishippinglabs.com{self.event.get_recap_url()}')
        self.assertNotIn('notes_placeholder', context)
        self.assertNotIn('private.mp4', str(kwargs))
        self.assertNotIn(self.event.recording_s3_url, str(kwargs))

    @patch('events.tasks.send_post_event_followup.submit_transient_list')
    def test_relay_replay_excludes_provider_suppressed_recipients_from_audit(self, mock_submit):
        def replay(**submission):
            receipt = accepted_batch(**submission)
            receipt.update(created_count=0, idempotent_replay_count=2, skipped=[
                {'source_object_key': f'user-{self.unsub_user.pk}'},
            ])
            return receipt

        mock_submit.side_effect = replay
        result = send_post_event_followup_fanout(self.event.pk)
        self.assertEqual(result['count'], 1)
        self.assertEqual(
            list(EmailLog.objects.filter(event=self.event).values_list('user_id', flat=True)),
            [self.user.pk],
        )

    @patch('events.tasks.send_post_event_followup.submit_transient_list')
    def test_video_only_skips_until_real_notes_are_published(self, mock_submit):
        Event.objects.filter(pk=self.event.pk).update(recap_notes='', recap_notes_html='')
        result = send_post_event_followup_fanout(self.event.pk)
        self.assertEqual(result['reason'], 'notes_unpublished')
        mock_submit.assert_not_called()

    @patch('events.tasks.send_post_event_followup.submit_transient_list')
    def test_legacy_recap_and_workshop_email_history_prevents_duplicate_delivery(self, mock_submit):
        EventReminderLog.objects.create(event=self.event, user=self.user, interval='recap_email')
        EmailLog.objects.create(
            event=self.event, email_type='event_workshop_ready',
            recipient_email=self.unsub_user.email.upper(),
        )
        result = send_post_event_followup_fanout(self.event.pk)
        self.assertEqual(result['reason'], 'no_recipients')
        mock_submit.assert_not_called()

    @patch('events.tasks.send_post_event_followup.submit_transient_list')
    def test_event_without_recording_url_skips(self, mock_submit):
        Event.objects.filter(pk=self.event.pk).update(recording_url='', recording_s3_url='')
        result = send_post_event_followup_fanout(self.event.pk)
        self.assertEqual(result['status'], 'skipped')
        self.assertEqual(result['reason'], 'no_recording_url')
        mock_submit.assert_not_called()

    @patch('events.tasks.send_post_event_followup.submit_transient_list', side_effect=accepted_batch)
    def test_empty_protected_asset_fails_before_submit_and_worker_can_retry(self, mock_submit):
        head = self.s3.return_value.head_object
        head.return_value = {'ContentLength': 0}
        with self.assertRaisesRegex(ValueError, 'has no content'):
            send_post_event_followup_fanout(self.event.pk)
        mock_submit.assert_not_called()
        self.assertEqual(head.call_count, 1)
        self.assertEqual(head.call_args.kwargs['Key'], 'archive/benign.mp4')
        head.return_value = {'ContentLength': 42}
        self.assertEqual(send_post_event_followup_fanout(self.event.pk)['count'], 2)
        self.assertEqual(mock_submit.call_count, 1)
        self.assertEqual(mock_submit.call_args.kwargs['idempotency_key'], f'event-followup-{self.event.pk}-combined')

    @patch('events.tasks.send_post_event_followup.submit_transient_list')
    def test_missing_event_returns_skipped(self, mock_submit):
        result = send_post_event_followup_fanout(999_999)
        self.assertEqual(result['status'], 'skipped')
        self.assertEqual(result['reason'], 'missing_event')
        mock_submit.assert_not_called()


class TransactionalClassificationTest(TestCase):
    """classify_email_type reports post_event_followup as transactional."""

    def test_post_event_followup_is_transactional(self):
        self.assertEqual(
            classify_email_type('post_event_followup'),
            EMAIL_KIND_TRANSACTIONAL,
        )
