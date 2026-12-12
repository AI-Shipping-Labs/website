"""The recording notification intake is staff-only and independent of transcripts."""

from datetime import timedelta
from unittest.mock import ANY, patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from accounts.models import Token
from events.models import RecordingPreparation
from events.tests.test_recording_pipeline_watch import make_event
from integrations.shared_cache import reset_local_shared_cache_memo


class RecordingIntakeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = get_user_model().objects.create_user(email='staff@example.com', is_staff=True)
        cls.token = Token.objects.create(user=user, name='recording-intake-test')

    def setUp(self):
        self.event = make_event()
        self.available = timezone.now() - timedelta(minutes=2)
        self.payload = {
            'event': 'recording.completed', 'meeting_id': self.event.zoom_meeting_id,
            'recording_uuid': 'occurrence/one',
            'start_time': self.event.start_datetime.isoformat(),
            'available_at': self.available.isoformat(),
        }

    def post(self):
        return self.client.post(
            '/api/recording-intake', data=self.payload, content_type='application/json',
            HTTP_AUTHORIZATION=f'Token {self.token.key}',
        )

    def test_staff_authentication_required(self):
        response = self.client.post('/api/recording-intake', self.payload, content_type='application/json')
        self.assertEqual(response.status_code, 401)

    @patch('jobs.tasks.async_task')
    def test_video_receipt_starts_clock_and_enqueues_without_transcript(self, queue):
        response = self.post()
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json(), {
            'matched': True, 'event_id': self.event.pk, 'stage': 'recording.completed', 'no_transcript': False,
        })
        self.token.refresh_from_db()
        self.assertIsNotNone(self.token.last_used_at)
        self.event.refresh_from_db()
        self.assertEqual(self.event.recording_zoom_available_at, self.available)
        self.assertEqual(self.event.transcript_text, '')
        self.assertFalse(RecordingPreparation.objects.filter(event=self.event).exists())
        queue.assert_called_once_with(
            'events.services.recording_intake.process_recording', self.event.pk,
            'recording.completed', 'occurrence/one',
            task_name=f'Process Zoom recording intake: event #{self.event.pk} from recording.completed',
        )

    @patch('jobs.tasks.async_task')
    def test_transcript_replay_preserves_clock_and_durable_preparation_identity(self, queue):
        self.payload['event'] = 'recording.transcript_completed'
        self.assertEqual(self.post().status_code, 202)
        first = RecordingPreparation.objects.get(event=self.event)
        self.payload['available_at'] = timezone.now().isoformat()
        self.assertEqual(self.post().status_code, 202)
        second = RecordingPreparation.objects.get(event=self.event)
        self.assertEqual(second.pk, first.pk)
        self.assertEqual(second.ready_at, self.available)
        self.assertEqual(queue.call_count, 2)

    @patch('jobs.tasks.async_task')
    def test_unknown_meeting_is_noop(self, queue):
        self.payload['meeting_id'] = 'different-meeting'
        response = self.post()
        self.assertFalse(response.json()['matched'])
        queue.assert_not_called()

    @patch('jobs.tasks.async_task')
    def test_ambiguous_occurrence_is_rejected_instead_of_wrong_event_upload(self, queue):
        make_event()
        response = self.post()
        self.assertEqual(response.status_code, 409)
        queue.assert_not_called()

    @patch('events.services.recording_pipeline_alerts.deliver_pipeline_alert', return_value=True)
    @patch('jobs.tasks.async_task')
    def test_conflicting_uuid_alerts_and_preserves_canonical_recording(self, queue, alert):
        self.assertEqual(self.post().status_code, 202)
        queue.reset_mock()
        self.payload['recording_uuid'] = 'different-occurrence'
        self.payload['event'] = 'recording.transcript_completed'
        response = self.post()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['code'], 'conflicting_recording_identity')
        self.event.refresh_from_db()
        self.assertEqual(self.event.recording_zoom_uuid, 'occurrence/one')
        self.assertFalse(RecordingPreparation.objects.filter(event=self.event).exists())
        queue.assert_not_called()
        alert.assert_called_once_with(
            self.event, f'Conflicting recording identity (event {self.event.pk})', ANY,
        )

    @patch('jobs.tasks.async_task')
    def test_same_uuid_video_replay_preserves_original_deadline(self, queue):
        self.assertEqual(self.post().status_code, 202)
        self.payload['available_at'] = timezone.now().isoformat()
        self.assertEqual(self.post().status_code, 202)
        self.event.refresh_from_db()
        self.assertEqual(self.event.recording_zoom_available_at, self.available)
        queue.assert_called_once_with(
            'events.services.recording_intake.process_recording', self.event.pk,
            'recording.completed', 'occurrence/one',
            task_name=f'Process Zoom recording intake: event #{self.event.pk} from recording.completed',
        )

    @patch('events.services.recording_pipeline_alerts.deliver_pipeline_alert')
    @patch('jobs.tasks.async_task')
    @override_settings(CACHES={
        **settings.CACHES,
        'django_q': {
            'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
            'LOCATION': 'django_q_cache',
        },
    })
    def test_match_is_read_only_even_with_an_override(self, queue, alert):
        caches['django_q'].delete('active_redirects')
        caches['django_q'].set('integration_settings_stamp', 'expired', timeout=-1)
        reset_local_shared_cache_memo()
        self.addCleanup(reset_local_shared_cache_memo)
        session = self.client.session
        session['aslab_lt'] = {'campaign': 'fixture'}
        session.save()
        self.client.cookies['aslab_aid'] = 'fixture'
        self.payload.update(event='recording.match', no_transcript=True)
        with CaptureQueriesContext(connection) as queries:
            response = self.post()
        self.assertEqual(response.json(), {'matched': True, 'stage': 'recording.match', 'event_id': self.event.pk})
        for query in queries:
            self.assertTrue(query['sql'].lstrip().upper().startswith('SELECT'), query['sql'].split()[0])
        queue.assert_not_called()
        alert.assert_not_called()

    @patch('jobs.tasks.async_task')
    def test_no_transcript_sticks_through_both_phases(self, queue):
        self.payload.update(
            event='recording.transcript_completed', no_transcript=True, event_id=self.event.pk,
            task_id='dataops-fixture', edit_instructions_path='/Workshops/fixture.md',
        )
        self.assertEqual(self.post().json(), {
            'matched': True, 'event_id': self.event.pk, 'stage': 'recording.transcript_completed',
            'no_transcript': True,
        })
        queue.assert_not_called()
        self.assertFalse(RecordingPreparation.objects.filter(event=self.event).exists())
        self.payload.update(event='recording.completed', no_transcript=False)
        self.assertEqual(self.post().json(), {
            'matched': True, 'event_id': self.event.pk, 'stage': 'recording.completed', 'no_transcript': True,
        })
        self.event.refresh_from_db()
        self.assertTrue(self.event.recording_no_transcript)
        self.assertEqual(self.event.recording_task_id, 'dataops-fixture')
        self.assertEqual(self.event.recording_edit_instructions_path, '/Workshops/fixture.md')
        self.assertEqual(RecordingPreparation.objects.get(event=self.event).ready_at, self.available)
        self.assertTrue(self.post().json()['no_transcript'])
        self.assertEqual([call.args[0] for call in queue.call_args_list], [
            'events.services.recording_preparation.dispatch_preparation',
            'events.services.recording_intake.process_recording',
        ])

    @patch('jobs.tasks.async_task')
    def test_existing_event_editor_cannot_overwrite_saved_policy(self, queue):
        self.payload.update(no_transcript=True, task_id='fixture-task')
        self.assertTrue(self.post().json()['no_transcript'])
        self.event.title = 'Updated by an editor with an older event snapshot'
        self.event.save()
        self.event.refresh_from_db()
        self.assertEqual(self.event.title, 'Updated by an editor with an older event snapshot')
        self.assertTrue(self.event.recording_no_transcript)
        self.assertEqual(self.event.recording_zoom_uuid, 'occurrence/one')
        self.assertEqual(self.event.recording_task_id, 'fixture-task')
        self.assertEqual(queue.call_count, 2)

    @patch('jobs.tasks.async_task')
    def test_stale_explicit_event_id_cannot_process_another_event(self, queue):
        self.payload['event_id'] = self.event.pk + 1
        self.assertEqual(self.post().status_code, 409)
        queue.assert_not_called()

    @patch('jobs.tasks.async_task')
    def test_missing_provider_timestamp_cannot_start_a_receipt_time_deadline(self, queue):
        del self.payload['available_at']
        response = self.post()
        self.assertEqual(response.status_code, 422)
        self.event.refresh_from_db()
        self.assertIsNone(self.event.recording_zoom_available_at)
        queue.assert_not_called()

    @patch('jobs.tasks.async_task')
    def test_null_malformed_and_future_provider_timestamps_are_rejected(self, queue):
        future = (timezone.now() + timedelta(days=1)).isoformat()
        for value in (None, 'invalid-time', future):
            with self.subTest(available_at=value):
                self.payload['available_at'] = value
                self.assertEqual(self.post().status_code, 422)
        queue.assert_not_called()
