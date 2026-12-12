from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from accounts.models import Token
from events.models import RecordingPreparation
from events.services.recording_pipeline_watch import poll_event_task
from events.services.recording_preparation import dispatch_preparation
from events.services.recording_transcript import attach_transcript_vtt, refresh_transcript_from_zoom
from events.tests.test_recording_pipeline_watch import make_event
from jobs.tasks.recording_transcript import transcribe_recording


class NoTranscriptRecordingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = get_user_model().objects.create_user(email='policy-fixture@example.com', is_staff=True)
        cls.token = Token.objects.create(user=user, name='policy-fixture')
        cls.event = make_event(recording_no_transcript=True, recording_zoom_uuid='fixture-uuid')

    def _zoom_listing(self):
        return {
            'start_time': self.event.start_datetime.isoformat(),
            'recording_files': [
                {'recording_type': 'audio_transcript', 'download_url': 'https://zoom.example/fixture.vtt'},
                {'file_type': 'MP4', 'download_url': 'https://zoom.example/fixture.mp4'},
            ],
        }

    @patch('jobs.tasks.async_task')
    @patch('integrations.services.zoom.get_meeting_recordings')
    def test_one_minute_poll_discovers_only_the_video(self, list_recordings, queue):
        list_recordings.return_value = self._zoom_listing()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(poll_event_task(self.event.pk), 'queued')
        self.event.refresh_from_db()
        self.assertEqual(self.event.recording_zoom_download_url, 'https://zoom.example/fixture.mp4')
        self.assertEqual(self.event.transcript_url, '')
        preparation = RecordingPreparation.objects.get(event=self.event)
        self.assertEqual(preparation.ready_at, self.event.recording_zoom_available_at)
        self.assertEqual(preparation.recording_uuid, 'fixture-uuid')
        self.assertEqual([call.args[0] for call in queue.call_args_list], [
            'jobs.tasks.recording_upload.upload_recording_to_s3',
        ])

    @patch('events.services.recording_transcript._extract_transcript_url')
    def test_refresh_rechecks_policy_even_for_a_stale_caller(self, extract):
        self.event.recording_no_transcript = False
        refresh_transcript_from_zoom(self.event, data={'recording_files': self._zoom_listing()['recording_files'][:1]})
        extract.assert_not_called()
        self.event.refresh_from_db()
        self.assertEqual(self.event.transcript_url, '')

    @patch('jobs.tasks.recording_transcript._download_vtt')
    @patch('jobs.tasks.recording_transcript._archive_vtt')
    def test_queued_worker_and_manual_attachment_cannot_archive_vtt(self, archive, download):
        self.event.transcript_url = 'https://zoom.example/old.vtt'
        self.event.save(update_fields=['transcript_url'])
        self.assertEqual(transcribe_recording(self.event.pk)['reason'], 'no_transcript')
        with self.assertRaisesMessage(ValueError, 'Transcripts are disabled'):
            attach_transcript_vtt(self.event, 'WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nHello')
        download.assert_not_called()
        archive.assert_not_called()

    @patch('api.views.recording_source.get_recordings_s3_client')
    def test_hub_source_excludes_even_previously_archived_transcript(self, storage):
        self.event.transcript_text = 'Historical material'
        self.event.transcript_s3_url = 's3://fixture/archive.vtt'
        self.event.save(update_fields=['transcript_text', 'transcript_s3_url'])
        response = self.client.get(
            f'/api/events/{self.event.slug}/preparation-source',
            HTTP_AUTHORIZATION=f'Token {self.token.key}',
        )
        self.assertTrue(response.json()['no_transcript'])
        self.assertNotIn('transcript_text', response.json())
        self.assertNotIn('transcript_vtt', response.json())
        storage.assert_not_called()

    @patch('events.services.recording_preparation.requests.post')
    @patch('events.services.recording_preparation._connection')
    def test_hub_launch_gets_policy_and_saved_instruction_references(self, connection, post):
        self.event.recording_task_id = 'no-send-fixture-task'
        self.event.recording_edit_instructions_path = '/Workshops/no-send.md'
        self.event.save(update_fields=['recording_task_id', 'recording_edit_instructions_path'])
        connection.return_value = 'https://hub.example/fixture', {}
        post.return_value.status_code = 202
        post.return_value.json.return_value = {'delivery_id': 'no-send-fixture-delivery'}
        RecordingPreparation.objects.create(event=self.event, ready_at=timezone.now(), recording_uuid='fixture-uuid')
        self.assertEqual(dispatch_preparation(self.event.pk), 'no-send-fixture-delivery')
        payload = post.call_args.kwargs['json']
        self.assertTrue(payload['no_transcript'])
        self.assertEqual(payload['task_id'], 'no-send-fixture-task')
        self.assertEqual(payload['edit_instructions_path'], '/Workshops/no-send.md')
        self.assertIn('recording_available_at', payload)
        self.assertNotIn('transcript_ready_at', payload)
