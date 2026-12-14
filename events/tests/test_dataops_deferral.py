from datetime import timedelta
from unittest.mock import ANY, Mock, patch

from django.test import TestCase
from django.utils import timezone
from django.utils.module_loading import import_string
from django_q.models import Schedule
from django_q.scheduler import scheduler
from freezegun import freeze_time

from events.services.dataops_completion import RECORDING_READY, CompletionError, deliver_completion
from events.services.dataops_completion_client import DataOpsCompletionClient, RetryableCompletionError
from events.tests.test_dataops_completion import FakeDataOpsClient
from events.tests.test_recording_pipeline_watch import make_event

ALERTS = 'events.services.recording_pipeline_alerts'
WORKER = 'events.services.dataops_completion'


def response(status, payload):
    result = Mock(status_code=status)
    result.json.return_value = payload
    return result


class DeferredReceiptTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.event = make_event(kind='workshop')
        cls.args = (cls.event.pk, RECORDING_READY, 'delivery-1', 'a' * 40, 'b' * 64)

    def setUp(self):
        self.api = FakeDataOpsClient()
        self.api.card['cardLinks'][0]['url'] = f'https://site.invalid/events/{self.event.pk}/workshop'
        self.task = self.api.add_task('recording-ready-automated')
        client = DataOpsCompletionClient('https://ops.invalid', 'credential-canary')
        client.cards = self.api.cards
        client.card_tasks = self.api.card_tasks
        client.task = self.api.task
        self.enterContext(patch(f'{WORKER}.DataOpsCompletionClient', return_value=client))
        self.enterContext(patch(f'{WORKER}.get_config', return_value='fixture'))
        self.enterContext(patch(f'{WORKER}.site_base_url', return_value='https://site.invalid'))
        self.post = self.enterContext(patch(f'{ALERTS}._post_stall_alert_to_slack', return_value=False))
        self.mail = self.enterContext(patch(f'{ALERTS}.send_mail'))
        self.request = self.enterContext(patch('events.services.dataops_completion_client.requests.request'))
        self.request.return_value = response(409, {'code': 'prerequisites-incomplete', 'message': 'body-canary'})

    def dispatch(self):
        # The scheduler normally runs in its own process. Its connection
        # cleanup would close TestCase's transaction on file-backed SQLite.
        with (
            patch('django_q.scheduler.close_old_django_connections'),
            patch('django_q.scheduler.async_task', return_value='a' * 32) as enqueue,
        ):
            scheduler(broker=Mock())
        enqueue.assert_called_once_with(
            f'{WORKER}.deliver_completion', *self.args, deadline=ANY, scheduled_for=ANY, q_options=ANY,
        )
        self.assertEqual(Schedule.objects.get().repeats, 0)
        worker, *args = enqueue.call_args.args
        kwargs = enqueue.call_args.kwargs
        kwargs.pop('q_options')
        return lambda: import_string(worker)(*args, **kwargs)

    def test_deferral_then_success_preserves_evidence_and_marker(self):
        with freeze_time('2026-12-14 10:00:00') as clock:
            deliver_completion(*self.args)
            self.request.assert_called_once_with(
                'PUT', f'https://ops.invalid/api/tasks/{self.task["id"]}',
                headers=ANY, timeout=ANY, allow_redirects=False,
                json={'expectedVersion': 7, 'status': 'done', 'comment': ANY},
            )
            self.assertEqual(Schedule.objects.get().next_run, timezone.now() + timedelta(minutes=10))
            clock.tick(timedelta(minutes=11))
            retry = self.dispatch()
            self.request.return_value = response(200, {})
            self.assertEqual(retry()['task_id'], self.task['id'])
            self.assertFalse(Schedule.objects.exists())
            self.task['notesLog'].append({'text': self.request.call_args.kwargs['json']['comment']})
            deliver_completion(*self.args)
            retry()
            self.assertEqual(self.request.call_count, 2)
            self.post.assert_not_called()
            self.mail.assert_not_called()

    def test_duplicate_jobs_cannot_fork_or_extend_deadline_or_alert_twice(self):
        with freeze_time('2026-12-14 10:00:00') as clock:
            deadline = timezone.now() + timedelta(hours=48)
            deliver_completion(*self.args)
            clock.tick(timedelta(minutes=3))
            deliver_completion(*self.args)
            clock.tick(timedelta(minutes=8))
            retry = self.dispatch()
            retry()
            retry()
            self.assertEqual(Schedule.objects.get().next_run, timezone.now() + timedelta(minutes=10))
            clock.move_to(deadline - timedelta(minutes=2))
            self.dispatch()()
            self.assertEqual(Schedule.objects.get().next_run, deadline)
            self.post.assert_not_called()
            clock.move_to(deadline + timedelta(seconds=1))
            final = self.dispatch()
            with self.captureOnCommitCallbacks(execute=True):
                final()
                final()
                deliver_completion(*self.args)
            self.post.assert_called_once_with(
                self.event, f'DataOps completion blocked for event {self.event.pk} after 48 hours', ANY,
            )
            self.assertIn(RECORDING_READY, self.post.call_args.args[2])
            self.mail.assert_not_called()
            self.assertFalse(Schedule.objects.exclude(repeats=0).exists())

    def test_version_conflict_immediately_reads_new_version(self):
        def conflict(*args, **kwargs):
            self.task['version'] += 1
            self.request.side_effect = None
            self.request.return_value = response(200, {})
            return response(409, {'code': 'task_version_conflict'})

        self.request.side_effect = conflict
        deliver_completion(*self.args)
        versions = [call.kwargs['json']['expectedVersion'] for call in self.request.call_args_list]
        self.assertEqual(versions, [7, 8])
        self.assertFalse(Schedule.objects.exists())
        self.post.assert_not_called()

    def test_unknown_conflict_never_exposes_untrusted_code_body_or_credentials(self):
        self.request.return_value = response(409, {'code': 'untrusted-canary', 'message': 'body-canary'})
        self.post.return_value = True
        with self.assertLogs(WORKER, level='ERROR') as logs:
            with self.assertRaises(CompletionError) as raised:
                deliver_completion(*self.args)
        self.assertEqual(self.request.call_count, 3)
        self.assertIn('HTTP 409', str(raised.exception))
        self.assertNotIn('canary', str((logs.output, raised.exception, self.post.call_args)))

    def test_malformed_conflict_keeps_generic_retry(self):
        client = DataOpsCompletionClient('https://ops.invalid', 'credential-canary')
        for payload in ([], {'code': []}, ValueError('body-canary')):
            with self.subTest(payload=payload):
                self.request.return_value = response(409, payload)
                if isinstance(payload, ValueError):
                    self.request.return_value.json.side_effect = payload
                with self.assertRaisesRegex(RetryableCompletionError, '^DataOps PUT returned HTTP 409$'):
                    client.write(self.task, 'receipt', mark_done=True)
