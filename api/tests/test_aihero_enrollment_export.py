"""Staff-only AI Hero reporting and the recorded first community checkout."""

import csv
import json
from datetime import datetime, timedelta, timezone

from django.contrib.auth import get_user_model
from django.test import RequestFactory, TestCase

from accounts.models import Token
from accounts.utils.tags import add_tag, remove_tag
from api.views.course_enrollment_list import _course_enrollment_list
from content.models import Course, Enrollment
from content.services.aihero_qualification import PENDING_CALL_TAG
from payments.models import ConversionAttribution, Tier

URL = '/api/courses/aihero/enrollments'
START = datetime(2026, 12, 1, tzinfo=timezone.utc)
PROJECT = '=2+2, then export "the dashboard"'
User = get_user_model()


class AIHeroEnrollmentExportTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_user(email='staff@example.com', is_staff=True)
        cls.member = User.objects.create_user(email='member@example.com', email_verified=True)
        cls.staff_token = Token.objects.create(user=cls.staff, name='staff export')
        cls.course = Course.objects.create(title='AI Hero', slug='aihero', status='published')
        cls.enrollment = Enrollment.objects.create(
            user=cls.member, course=cls.course, aihero_project=PROJECT, aihero_call_consent='yes',
            aihero_payer='self', aihero_segment='project',
        )
        cls.historical = Enrollment.objects.create(
            user=cls.member, course=cls.course, unenrolled_at=START,
        )
        add_tag(cls.member, PENDING_CALL_TAG)

    def _get(self, query=''):
        return self.client.get(URL + query, HTTP_AUTHORIZATION=f'Token {self.staff_token.key}')

    def _checkout(self, key, day=0, tier='main', amount=30, subscription='sub_test', user=True):
        user_id = None
        if user:
            user_id = self.member.pk
        row = ConversionAttribution.objects.create(
            user_id=user_id,
            stripe_session_id=key, stripe_subscription_id=subscription,
            tier=Tier.objects.get(slug=tier), amount_eur=amount,
        )
        ConversionAttribution.objects.filter(pk=row.pk).update(created_at=START + timedelta(days=day))

    def test_earliest_checkout_requires_link_positive_amount_subscription_and_community_tier(self):
        self._checkout('unlinked', user=False)
        self._checkout('free', tier='premium', amount=0)
        self._checkout('basic', tier='basic')
        self._checkout('one-off', subscription='')
        self._checkout('main', day=1)
        self._checkout('premium', day=2, tier='premium')

        rows = {row['enrollment_id']: row for row in self._get('?include_unenrolled=1').json()['enrollments']}
        observed = rows[self.enrollment.pk]
        self.assertEqual(observed['user_id'], self.member.pk)
        self.assertEqual(observed['first_paid_community_checkout_at'], (START + timedelta(days=1)).isoformat())
        self.assertEqual(observed['aihero_project'], PROJECT)
        self.assertEqual(observed['aihero_call_state'], 'pending')
        self.assertIsNone(rows[self.historical.pk]['aihero_project'])
        self.assertIsNone(rows[self.historical.pk]['aihero_call_state'])

        remove_tag(self.member, PENDING_CALL_TAG)
        observed = self._get().json()['enrollments'][0]
        self.assertEqual(observed['aihero_call_state'], 'cleared')
        self.assertFalse(observed['aihero_call_pending'])

    def test_staff_api_and_studio_csv_match_and_escape_formula(self):
        self.client.force_login(self.staff)
        response = self.client.get(f'/studio/courses/{self.course.pk}/enrollments/?status=all&format=csv')
        api_response = self._get('?include_unenrolled=1&format=csv')
        data = b''.join(response.streaming_content)
        self.assertEqual(data, b''.join(api_response.streaming_content))
        rows = {row['enrollment_id']: row for row in csv.DictReader(data.decode().splitlines())}
        self.assertEqual(rows[str(self.enrollment.pk)]['aihero_project'], "'" + PROJECT)
        self.assertEqual(rows[str(self.historical.pk)]['aihero_call_consent'], '')

    def test_member_scoped_serialization_omits_staff_fields(self):
        request = RequestFactory().get(URL)
        request.user = self.member
        response = _course_enrollment_list(request, self.course)
        row = json.loads(response.content)['enrollments'][0]
        self.assertEqual(set(row), {'user_email', 'enrolled_at', 'unenrolled_at', 'source'})

    def test_csv_requires_staff_credentials(self):
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(URL + '?format=csv').status_code, 401)
        response = self.client.get(f'/studio/courses/{self.course.pk}/enrollments/?format=csv')
        self.assertEqual(response.status_code, 403)
