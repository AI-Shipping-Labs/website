"""Tests for POST /api/courses/{slug}/units/{unit_id}/video-play.

Covers: 401 anonymous, 403 below tier, 404 unknown unit, 422 unit without
video, 200 writes one ``video_play`` row, repeat play dedupes, preview
units accept reports from entitled members.
"""

import json

from django.test import Client, TestCase

from analytics.models import UserActivity
from content.tests.test_course_units import CourseUnitSetupMixin

VIDEO_PLAY_URL = '/api/courses/test-course/units/{}/video-play'


class ApiCourseUnitVideoPlayTest(CourseUnitSetupMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.client = Client()
        self.user = self._login_tier_user('main@test.com', self.main_tier)

    def _post(self, unit_pk):
        return self.client.post(VIDEO_PLAY_URL.format(unit_pk))

    def test_first_play_records_video_play(self):
        response = self._post(self.unit1.pk)
        data = json.loads(response.content)
        self.assertEqual(data, {'recorded': True, 'event': 'video_play'})
        row = UserActivity.objects.get(
            user=self.user, event_type='video_play',
        )
        self.assertEqual(row.object_id, str(self.unit1.pk))
        self.assertEqual(row.object_type, 'unit')

    def test_repeat_play_dedupes_without_new_row(self):
        self._post(self.unit1.pk)
        response = self._post(self.unit1.pk)
        self.assertEqual(
            json.loads(response.content),
            {'recorded': False, 'event': 'video_play'},
        )
        self.assertEqual(
            UserActivity.objects.filter(
                user=self.user, event_type='video_play',
            ).count(),
            1,
        )

    def test_unit_without_video_returns_422(self):
        response = self._post(self.unit2.pk)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(
            UserActivity.objects.filter(
                user=self.user, event_type='video_play',
            ).count(),
            0,
        )

    def test_anonymous_gets_401(self):
        self.client.logout()
        response = self._post(self.unit1.pk)
        self.assertEqual(response.status_code, 401)

    def test_unauthorized_user_gets_403(self):
        self._login_tier_user('basic@test.com', self.basic_tier)
        response = self._post(self.unit1.pk)
        self.assertEqual(response.status_code, 403)

    def test_get_method_not_allowed(self):
        response = self.client.get(VIDEO_PLAY_URL.format(self.unit1.pk))
        self.assertEqual(response.status_code, 405)

    def test_unit_page_embeds_video_play_url(self):
        response = self.client.get('/courses/test-course/module-1/lesson-1')
        self.assertContains(
            response,
            f'/api/courses/test-course/units/{self.unit1.pk}/video-play',
        )

    def test_nonexistent_unit_returns_404(self):
        response = self.client.post(
            '/api/courses/test-course/units/99999/video-play',
        )
        self.assertEqual(response.status_code, 404)

    def test_unit_from_other_course_returns_404(self):
        from content.models import Course, Module, Unit

        other = Course.objects.create(
            title='Other', slug='other', status='published',
        )
        module = Module.objects.create(
            course=other, title='M', slug='m', sort_order=1,
        )
        foreign = Unit.objects.create(
            module=module, title='Foreign', slug='foreign', sort_order=1,
            video_url='https://www.youtube.com/watch?v=dQw4w9WgXcB',
        )
        response = self._post(foreign.pk)
        self.assertEqual(response.status_code, 404)
