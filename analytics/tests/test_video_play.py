"""Video playback-start recording for course learning analytics.

Covers ``record_video_play``: one ``video_play`` row per playback start,
30-minute dedupe, anonymous users skipped, never raises into the caller.
"""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from django.utils import timezone

from analytics.models import UserActivity
from analytics.video_activity import record_video_play

User = get_user_model()


class RecordVideoPlayTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        from content.models import Course, Module, Unit

        cls.user = User.objects.create_user(
            email='watcher@test.com', password='pw',
        )
        cls.course = Course.objects.create(
            title='Buildcamp', slug='buildcamp', status='published',
        )
        cls.module = Module.objects.create(
            course=cls.course, title='Module 1', slug='m1', sort_order=1,
        )
        cls.unit = Unit.objects.create(
            module=cls.module, title='Intro', slug='intro', sort_order=1,
        )

    def setUp(self):
        UserActivity.objects.all().delete()

    def test_records_video_play(self):
        row = record_video_play(self.user, unit=self.unit)
        self.assertIsNotNone(row)
        self.assertEqual(row.event_type, UserActivity.EVENT_VIDEO_PLAY)
        self.assertEqual(row.event_type, 'video_play')
        self.assertIn('Intro', row.label)
        self.assertEqual(row.object_type, 'unit')
        self.assertEqual(row.object_id, str(self.unit.pk))

    def test_dedupes_within_window(self):
        record_video_play(self.user, unit=self.unit)
        second = record_video_play(self.user, unit=self.unit)
        self.assertIsNone(second)
        self.assertEqual(
            UserActivity.objects.filter(
                user=self.user,
                event_type=UserActivity.EVENT_VIDEO_PLAY,
            ).count(),
            1,
        )

    def test_records_again_after_window(self):
        first = record_video_play(self.user, unit=self.unit)
        UserActivity.objects.filter(pk=first.pk).update(
            occurred_at=timezone.now() - timedelta(minutes=45),
        )
        second = record_video_play(self.user, unit=self.unit)
        self.assertIsNotNone(second)
        self.assertEqual(
            UserActivity.objects.filter(
                user=self.user,
                event_type=UserActivity.EVENT_VIDEO_PLAY,
            ).count(),
            2,
        )

    def test_lesson_open_does_not_dedupe_video_play(self):
        from analytics.activity import record_lesson_open

        record_lesson_open(self.user, unit=self.unit)
        row = record_video_play(self.user, unit=self.unit)
        self.assertIsNotNone(row)

    def test_skips_anonymous_user(self):
        result = record_video_play(AnonymousUser(), unit=self.unit)
        self.assertIsNone(result)
        self.assertEqual(UserActivity.objects.count(), 0)

    def test_never_raises_into_caller(self):
        with patch(
            'analytics.video_activity.UserActivity.objects.filter',
            side_effect=ValueError('boom'),
        ):
            result = record_video_play(self.user, unit=self.unit)
        self.assertIsNone(result)
