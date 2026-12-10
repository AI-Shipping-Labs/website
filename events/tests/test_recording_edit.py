"""Edited-MP4 attach for event recordings (intake 8da15aed).

Fixtures are synthetic: a few-KB MP4 whose ``moov`` sits after ``mdat`` and
carries a data track that outlasts the media, like the real edited export.
S3 is a small in-memory fake behind ``get_recordings_s3_client``; presigned
PUT URLs are minted by real boto3 with dummy credentials (no network).
"""

import base64
import hashlib
import struct
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from botocore.exceptions import ClientError
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import Token
from events.models import (
    REVISION_STATUS_ACTIVE,
    REVISION_STATUS_FAILED,
    REVISION_STATUS_PENDING,
    REVISION_STATUS_SUPERSEDED,
    Event,
    EventRecordingRevision,
)
from events.services.recording_edit import Mp4ParseError, read_mp4_duration_seconds
from events.services.recording_upload import (
    RECORDING_UPLOAD_STATUS_EDITED,
    claim_and_enqueue_recording_upload,
    retry_stuck_recording_uploads,
)
from integrations.config import clear_config_cache

User = get_user_model()

S3_CLIENT_PATH = 'jobs.tasks.recordings_s3.get_recordings_s3_client'
BUCKET_HOST = 'https://rec-bucket.s3.eu-central-1.amazonaws.com/'


def _box(box_type, payload):
    return struct.pack('>I4s', 8 + len(payload), box_type) + payload


def _full_header(timescale, duration):
    # version 0, flags, creation, modification, timescale, duration
    return struct.pack('>IIIII', 0, 0, 0, timescale, duration)


def _trak(handler, timescale, duration):
    hdlr = struct.pack('>II4s', 0, 0, handler) + b'\0' * 12
    mdia = _box(b'mdia', _box(b'mdhd', _full_header(timescale, duration)) + _box(b'hdlr', hdlr))
    return _box(b'trak', mdia)


def make_mp4(media_ms=2352900, data_ms=2364440, payload=b'benign-fixture'):
    moov = _box(
        b'moov',
        _box(b'mvhd', _full_header(1000, data_ms))
        + _trak(b'vide', 1000, media_ms - 20)
        + _trak(b'soun', 48000, media_ms * 48)
        + _trak(b'text', 1000, data_ms),
    )
    return _box(b'ftyp', b'isom\0\0\0\0') + _box(b'mdat', payload * 64) + moov


def _sha(data):
    return hashlib.sha256(data).hexdigest()


class FakeS3:
    """Minimal private-bucket fake: stores objects with their SHA-256."""

    def __init__(self):
        self.objects = {}
        self.uploads = []

    def put(self, key, data, *, checksum=True):
        self.objects[key] = (
            data,
            base64.b64encode(hashlib.sha256(data).digest()).decode() if checksum else None,
        )

    def head_object(self, Bucket, Key, ChecksumMode=None):
        if Key not in self.objects:
            raise ClientError({'Error': {'Code': '404'}}, 'HeadObject')
        data, checksum = self.objects[Key]
        head = {'ContentLength': len(data)}
        if checksum:
            head['ChecksumSHA256'] = checksum
        return head

    def get_object(self, Bucket, Key, Range):
        start, end = (int(v) for v in Range.removeprefix('bytes=').split('-'))
        data = self.objects[Key][0][start:end + 1]

        class Body:
            def read(self_inner):
                return data

            def close(self_inner):
                pass

        return {'Body': Body()}

    def upload_file(self, path, bucket, key, ExtraArgs=None):
        self.uploads.append(key)
        with open(path, 'rb') as handle:
            self.put(key, handle.read())

    def generate_presigned_url(self, op, Params, ExpiresIn):
        return f"{BUCKET_HOST}{Params['Key']}?X-Amz-Signature=fake"


@override_settings(
    AWS_S3_RECORDINGS_BUCKET='rec-bucket',
    AWS_S3_RECORDINGS_REGION='eu-central-1',
    AWS_ACCESS_KEY_ID='AKIAFAKEFIXTURE',
    AWS_SECRET_ACCESS_KEY='fixture-secret',
)
class EditedRecordingTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_user(
            email='staff-edit@test.com', password='pw', is_staff=True,
        )
        cls.token = Token.objects.create(user=cls.staff, name='edit-test')
        # Tokens can only be minted for staff; demote afterwards to prove
        # the staff gate is checked per request.
        cls.member = User.objects.create_user(
            email='member-edit@test.com', password='pw', is_staff=True,
        )
        cls.member_token = Token.objects.create(user=cls.member, name='member')
        User.objects.filter(pk=cls.member.pk).update(is_staff=False)

    def setUp(self):
        clear_config_cache()
        self.event = Event.objects.create(
            title='Freestyle fixture',
            slug='freestyle-fixture',
            start_datetime=timezone.now() - timedelta(days=1),
            status='completed',
            published=True,
            required_level=0,
        )
        self.s3 = FakeS3()
        patcher = patch(S3_CLIENT_PATH, return_value=self.s3)
        patcher.start()
        self.addCleanup(patcher.stop)

    def auth(self, token=None):
        return {'HTTP_AUTHORIZATION': f'Token {(token or self.token).key}'}

    def start(self, data, **body):
        payload = {'sha256': _sha(data), 'size_bytes': len(data), **body}
        return self.client.post(
            f'/api/events/{self.event.slug}/recording-edits',
            data=payload, content_type='application/json', **self.auth(),
        )

    def complete(self, revision_id):
        return self.client.post(
            f'/api/events/{self.event.slug}/recording-edits/{revision_id}/complete',
            **self.auth(),
        )

    def attach(self, data, **body):
        started = self.start(data, **body).json()
        revision = EventRecordingRevision.objects.get(pk=started['revision']['id'])
        self.s3.put(revision.s3_key, data)
        return revision, self.complete(revision.pk)


class Mp4DurationTest(TestCase):
    def _read(self, data):
        return lambda start, length: data[start:start + length]

    def test_uses_longest_media_track_not_data_track_or_mvhd(self):
        data = make_mp4(media_ms=2352900, data_ms=2364440)
        self.assertAlmostEqual(read_mp4_duration_seconds(self._read(data), len(data)), 2352.9, places=2)

    def test_falls_back_to_mvhd_without_media_tracks(self):
        moov = _box(b'moov', _box(b'mvhd', _full_header(600, 600 * 90)))
        data = _box(b'ftyp', b'isom') + moov
        self.assertEqual(read_mp4_duration_seconds(self._read(data), len(data)), 90.0)

    def test_non_mp4_is_rejected(self):
        data = b'not an mp4 at all, just text bytes'
        with self.assertRaises(Mp4ParseError):
            read_mp4_duration_seconds(self._read(data), len(data))


class StartEditedUploadApiTest(EditedRecordingTestBase):
    def test_non_staff_token_is_rejected_and_creates_nothing(self):
        data = make_mp4()
        response = self.client.post(
            f'/api/events/{self.event.slug}/recording-edits',
            data={'sha256': _sha(data), 'size_bytes': len(data)},
            content_type='application/json', **self.auth(self.member_token),
        )
        self.assertEqual(response.status_code, 401)
        self.assertFalse(EventRecordingRevision.objects.exists())

    def test_start_returns_checksum_pinned_put_to_versioned_private_key(self):
        data = make_mp4()
        response = self.start(data, expected_duration_seconds=2352.9, note='cut waiting room')
        self.assertEqual(response.status_code, 201)
        body = response.json()
        revision = EventRecordingRevision.objects.get(pk=body['revision']['id'])
        self.assertEqual(revision.status, REVISION_STATUS_PENDING)
        self.assertEqual(revision.created_by, self.staff)
        year = self.event.start_datetime.year
        self.assertTrue(revision.s3_key.startswith(f'recordings/{year}/freestyle-fixture.edited-r'))
        self.assertNotEqual(revision.s3_key, f'recordings/{year}/freestyle-fixture.mp4')

        upload = body['upload']
        url = urlparse(upload['url'])
        self.assertEqual(url.netloc, 'rec-bucket.s3.eu-central-1.amazonaws.com')
        signed = parse_qs(url.query)['X-Amz-SignedHeaders'][0].split(';')
        self.assertIn('x-amz-checksum-sha256', signed)
        self.assertIn('content-type', signed)
        self.assertEqual(
            upload['headers']['x-amz-checksum-sha256'],
            base64.b64encode(hashlib.sha256(data).digest()).decode(),
        )
        # The served recording is untouched until completion.
        self.event.refresh_from_db()
        self.assertEqual(self.event.recording_s3_url, '')
        self.assertIsNone(self.event.recording_edited_at)

    def test_invalid_sha_is_rejected(self):
        response = self.client.post(
            f'/api/events/{self.event.slug}/recording-edits',
            data={'sha256': 'abc', 'size_bytes': 10},
            content_type='application/json', **self.auth(),
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['code'], 'invalid_sha256')


class CompleteEditedUploadApiTest(EditedRecordingTestBase):
    def test_complete_verifies_and_serves_edited_file_without_storage_url(self):
        data = make_mp4()
        revision, response = self.attach(data, expected_duration_seconds=2352.9)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body['revision']['status'], REVISION_STATUS_ACTIVE)
        self.assertAlmostEqual(body['revision']['verified_duration_seconds'], 2352.9, places=2)
        self.assertTrue(body['event']['recording_edited'])
        self.assertNotIn('amazonaws', response.content.decode())

        self.event.refresh_from_db()
        self.assertEqual(self.event.recording_s3_url, BUCKET_HOST + revision.s3_key)
        self.assertIsNotNone(self.event.recording_edited_at)

    def test_zoom_original_is_preserved_and_recorded(self):
        original = BUCKET_HOST + 'recordings/2026/freestyle-fixture.mp4'
        Event.objects.filter(pk=self.event.pk).update(recording_s3_url=original)
        revision, response = self.attach(make_mp4())
        self.assertEqual(response.status_code, 200)
        revision.refresh_from_db()
        self.event.refresh_from_db()
        self.assertEqual(revision.previous_recording_s3_url, original)
        self.assertEqual(self.event.recording_original_s3_url, original)
        self.assertNotEqual(self.event.recording_s3_url, original)

    def test_second_edit_supersedes_first_and_keeps_audit_trail(self):
        first, _ = self.attach(make_mp4(payload=b'first'))
        second, response = self.attach(make_mp4(payload=b'second'))
        self.assertEqual(response.status_code, 200)
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.status, REVISION_STATUS_SUPERSEDED)
        self.assertEqual(second.previous_recording_s3_url, BUCKET_HOST + first.s3_key)
        self.event.refresh_from_db()
        self.assertEqual(self.event.recording_original_s3_url, '')
        listing = self.client.get(
            f'/api/events/{self.event.slug}/recording-edits', **self.auth(),
        ).json()
        self.assertEqual([r['id'] for r in listing['revisions']], [second.pk, first.pk])

    def test_complete_is_idempotent(self):
        revision, _ = self.attach(make_mp4())
        again = self.complete(revision.pk)
        self.assertEqual(again.status_code, 200)
        self.assertEqual(again.json()['revision']['status'], REVISION_STATUS_ACTIVE)
        self.assertEqual(EventRecordingRevision.objects.filter(status=REVISION_STATUS_ACTIVE).count(), 1)

    def test_missing_upload_keeps_revision_pending(self):
        started = self.start(make_mp4()).json()
        response = self.complete(started['revision']['id'])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['code'], 'upload_missing')
        revision = EventRecordingRevision.objects.get(pk=started['revision']['id'])
        self.assertEqual(revision.status, REVISION_STATUS_PENDING)

    def test_checksum_mismatch_fails_and_leaves_event_untouched(self):
        data = make_mp4()
        started = self.start(data).json()
        revision = EventRecordingRevision.objects.get(pk=started['revision']['id'])
        tampered = data[:-1] + b'X'
        self.s3.put(revision.s3_key, tampered)
        response = self.complete(revision.pk)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['code'], 'checksum_mismatch')
        revision.refresh_from_db()
        self.assertEqual(revision.status, REVISION_STATUS_FAILED)
        self.event.refresh_from_db()
        self.assertEqual(self.event.recording_s3_url, '')
        self.assertIsNone(self.event.recording_edited_at)

    def test_object_without_s3_checksum_is_not_trusted(self):
        data = make_mp4()
        started = self.start(data).json()
        revision = EventRecordingRevision.objects.get(pk=started['revision']['id'])
        self.s3.put(revision.s3_key, data, checksum=False)
        response = self.complete(revision.pk)
        self.assertEqual(response.json()['code'], 'checksum_mismatch')

    def test_duration_mismatch_fails(self):
        revision, response = self.attach(make_mp4(), expected_duration_seconds=2364.4)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()['code'], 'duration_mismatch')
        self.event.refresh_from_db()
        self.assertEqual(self.event.recording_s3_url, '')


class EditedLockBlocksZoomPathsTest(EditedRecordingTestBase):
    def setUp(self):
        super().setUp()
        self.revision, _ = self.attach(make_mp4())
        Event.objects.filter(pk=self.event.pk).update(
            recording_zoom_download_url='https://zoom.example/rec/download/abc',
        )
        self.event.refresh_from_db()
        self.edited_url = self.event.recording_s3_url

    def test_retry_api_refuses(self):
        with patch('events.services.recording_upload.enqueue_recording_upload_task') as enqueue:
            response = self.client.post(
                f'/api/events/{self.event.slug}/retry-recording-upload', **self.auth(),
            )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['code'], 'recording_edited')
        enqueue.assert_not_called()

    def test_claim_refuses_even_if_served_url_was_cleared(self):
        Event.objects.filter(pk=self.event.pk).update(recording_s3_url='')
        with patch('events.services.recording_upload.enqueue_recording_upload_task') as enqueue:
            _event, result = claim_and_enqueue_recording_upload(self.event.pk, source='test')
            summary = retry_stuck_recording_uploads()
        self.assertEqual(result, RECORDING_UPLOAD_STATUS_EDITED)
        self.assertEqual(summary['examined'], 0)
        enqueue.assert_not_called()

    def test_queued_zoom_task_archives_original_privately_without_serving_it(self):
        from jobs.tasks.recording_upload import upload_recording_to_s3

        def fake_download(url, dest):
            with open(dest, 'wb') as handle:
                handle.write(b'unedited-original')
            return 17

        with (
            patch('jobs.tasks.recording_upload._build_authenticated_download_url', side_effect=lambda u: u),
            patch('jobs.tasks.recording_upload._download_from_zoom', side_effect=fake_download),
            patch('events.services.recording_ready_notification.notify_recording_ready') as notify,
        ):
            result = upload_recording_to_s3(self.event.pk, '')
        self.assertEqual(result['status'], 'skipped')
        notify.assert_not_called()
        year = self.event.start_datetime.year
        self.assertEqual(self.s3.uploads, [f'recordings/{year}/freestyle-fixture.original.mp4'])
        self.event.refresh_from_db()
        self.assertEqual(self.event.recording_s3_url, self.edited_url)
        self.assertEqual(
            self.event.recording_original_s3_url,
            BUCKET_HOST + f'recordings/{year}/freestyle-fixture.original.mp4',
        )

    def test_lock_landing_mid_upload_never_serves_original(self):
        """A Zoom task that started before the edit only archives the original."""
        from jobs.tasks.recording_upload import upload_recording_to_s3

        Event.objects.filter(pk=self.event.pk).update(
            recording_edited_at=None, recording_s3_url='',
        )

        def download_then_edit_lands(url, dest):
            Event.objects.filter(pk=self.event.pk).update(
                recording_edited_at=timezone.now(), recording_s3_url=self.edited_url,
            )
            with open(dest, 'wb') as handle:
                handle.write(b'unedited-original')
            return 17

        with (
            patch('jobs.tasks.recording_upload._build_authenticated_download_url', side_effect=lambda u: u),
            patch('jobs.tasks.recording_upload._download_from_zoom', side_effect=download_then_edit_lands),
            patch('events.services.recording_ready_notification.notify_recording_ready') as notify,
        ):
            result = upload_recording_to_s3(self.event.pk, '')
        self.assertEqual(result['status'], 'skipped')
        notify.assert_not_called()
        self.event.refresh_from_db()
        self.assertEqual(self.event.recording_s3_url, self.edited_url)
        self.assertTrue(self.event.recording_original_s3_url.endswith('freestyle-fixture.mp4'))

    def test_transcript_sync_does_not_queue_zoom_upload(self):
        from events.services.recording_transcript import refresh_transcript_from_zoom

        Event.objects.filter(pk=self.event.pk).update(
            recording_zoom_download_url='', zoom_meeting_id='123',
        )
        self.event.refresh_from_db()
        listing = {'recording_files': [{
            'file_type': 'MP4', 'recording_type': 'shared_screen_with_speaker_view',
            'download_url': 'https://zoom.example/rec/new',
            'status': 'completed',
        }]}
        with (
            patch('integrations.services.zoom.get_meeting_recordings', return_value=listing),
            patch('events.services.recording_upload.enqueue_recording_upload_task') as enqueue,
        ):
            refreshed = refresh_transcript_from_zoom(self.event)
        self.assertFalse(refreshed['upload_queued'])
        enqueue.assert_not_called()


class EditedRecordingViewerOutputTest(EditedRecordingTestBase):
    def test_public_page_and_stream_never_expose_storage_url(self):
        revision, _ = self.attach(make_mp4())
        page = self.client.get(self.event.get_absolute_url())
        self.assertEqual(page.status_code, 200)
        html = page.content.decode()
        self.assertNotIn('amazonaws', html)
        self.assertNotIn(revision.s3_key, html)
        stream_path = f'/events/{self.event.pk}/{self.event.slug}/recording.mp4'
        self.assertIn(stream_path, html)

        stream = self.client.get(stream_path)
        self.assertEqual(stream.status_code, 302)
        self.assertIn(revision.s3_key, stream['Location'])
