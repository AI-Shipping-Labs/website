from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.db import connections
from django.test import TransactionTestCase, skipUnlessDBFeature
from django.utils import timezone
from django_q.models import OrmQ
from django_q.tasks import async_task

from events.models import RecordingIntakeReceipt
from events.services.recording_intake import VIDEO_PHASE, receive_recording
from events.tests.test_recording_pipeline_watch import make_event


class RecordingIntakeCommitTests(TransactionTestCase):
    def test_queue_failure_rolls_back_receipt_and_policy_for_retry(self):
        event = make_event()
        payload = dict(phase=VIDEO_PHASE, recording_uuid='fixture-rollback', available_at=timezone.now(), no_transcript=True)
        def enqueue_first_then_fail(func, *args, **kwargs):
            if func.endswith('.dispatch_preparation'):
                return async_task(func, *args, **kwargs)
            raise RuntimeError('broker unavailable')

        with patch('jobs.tasks.helpers.q_async_task', side_effect=enqueue_first_then_fail):
            with self.assertRaisesMessage(RuntimeError, 'broker unavailable'):
                receive_recording(event, **payload)
        event.refresh_from_db()
        self.assertFalse(event.recording_no_transcript)
        self.assertEqual(event.recording_zoom_uuid, '')
        self.assertFalse(RecordingIntakeReceipt.objects.filter(event=event).exists())
        self.assertFalse(OrmQ.objects.exists())
        self.assertTrue(receive_recording(event, **payload)['no_transcript'])
        self.assertEqual(OrmQ.objects.count(), 2)

    @skipUnlessDBFeature('has_select_for_update')
    def test_concurrent_deliveries_share_one_durable_queue_launch(self):
        event = make_event()
        available = timezone.now()
        barrier = Barrier(2, timeout=10)

        def deliver():
            try:
                barrier.wait()
                return receive_recording(event, phase=VIDEO_PHASE, recording_uuid='fixture-concurrent', available_at=available)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(2) as workers:
            first = workers.submit(deliver)
            second = workers.submit(deliver)
            self.assertEqual(first.result(timeout=15), second.result(timeout=15))
        self.assertEqual(RecordingIntakeReceipt.objects.filter(event=event).count(), 1)
        self.assertEqual(OrmQ.objects.count(), 1)
