"""CMP-style submitter audiences for course announcements (intake 585b36ff).

Covers AC1/AC2: an announcement can target people who submitted a given
project attempt or a given homework (``{slug}:@e:@project:{slug}`` /
``{slug}:@e:@homework:{slug}``), the staff API preview returns exactly
those submitter emails (not the whole cohort), and publish emails only
them. Learner visibility narrows the same way.
"""

import datetime
import json
from unittest.mock import patch

from community_base.mail.models import EmailDelivery
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Token
from content.models import Cohort, CohortEnrollment, Course, Enrollment
from content.models.course_announcement import CourseAnnouncement
from content.models.homework import Homework, Submission
from content.models.peer_review import CourseProject, ProjectSubmission
from content.services.course_announcements import (
    EMAIL_TYPE,
    published_queryset,
    recipient_preview,
    send_course_announcement_email,
)

User = get_user_model()

ENQUEUE = 'content.services.course_announcements.enqueue_course_announcement_email'


def _member(email, course, cohort, *, active=True):
    user = User.objects.create_user(
        email=email, password='pw', is_active=active,
    )
    Enrollment.objects.create(user=user, course=course)
    CohortEnrollment.objects.create(user=user, cohort=cohort)
    return user


class AnnouncementSubmitterAudienceTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_user(
            email='audience-staff@test.com', password='pw', is_staff=True,
        )
        cls.token = Token.objects.create(user=cls.staff, name='audience')
        cls.course = Course.objects.create(
            title='AI Buildcamp', slug='ai-buildcamp-audience',
            status='published',
        )
        start = datetime.date(2026, 9, 21)
        cls.cohort3 = Cohort.objects.create(
            course=cls.course, name='Cohort 3', external_key='3',
            start_date=start - datetime.timedelta(days=160),
            end_date=start - datetime.timedelta(days=100),
        )
        cls.cohort4 = Cohort.objects.create(
            course=cls.course, name='Cohort 4', external_key='4',
            start_date=start, end_date=start + datetime.timedelta(days=60),
        )
        cls.attempt1 = CourseProject.objects.create(
            course=cls.course, slug='attempt-1', title='Attempt 1',
        )
        cls.homework = Homework.objects.create(
            cohort=cls.cohort4, slug='intro', title='Intro homework',
        )
        cls.submitter_a = _member('a-submit@test.com', cls.course, cls.cohort4)
        cls.submitter_b = _member('b-submit@test.com', cls.course, cls.cohort4)
        cls.non_submitter = _member(
            'c-cohort4@test.com', cls.course, cls.cohort4,
        )
        cls.other_cohort_submitter = _member(
            'd-cohort3@test.com', cls.course, cls.cohort3,
        )
        for user in (cls.submitter_a, cls.submitter_b):
            ProjectSubmission.objects.create(
                user=user, course=cls.course,
                course_project=cls.attempt1, cohort=cls.cohort4,
                project_url='https://github.com/example/repo',
            )
        ProjectSubmission.objects.create(
            user=cls.other_cohort_submitter, course=cls.course,
            course_project=cls.attempt1, cohort=cls.cohort3,
            project_url='https://github.com/example/other',
        )
        enrollment_a = CohortEnrollment.objects.get(
            user=cls.submitter_a, cohort=cls.cohort4,
        )
        Submission.objects.create(
            homework=cls.homework, student=cls.submitter_a,
            enrollment=enrollment_a,
        )

    def _auth(self):
        return {'HTTP_AUTHORIZATION': f'Token {self.token.key}'}

    def _draft(self, **kwargs):
        defaults = {
            'course': self.course, 'cohort': self.cohort4,
            'title': 'Review reminder', 'body': 'Please review.',
        }
        defaults.update(kwargs)
        return CourseAnnouncement.objects.create(**defaults)

    def _preview(self, announcement, **query):
        return self.client.get(
            reverse('api_course_announcement_recipients', kwargs={
                'slug': self.course.slug,
                'announcement_id': announcement.pk,
            }),
            data=query,
            **self._auth(),
        )

    def test_project_preview_returns_submitters_only_with_emails_and_key(self):
        draft = self._draft(course_project=self.attempt1)

        data = self._preview(draft).json()

        self.assertEqual(data['recipient_count'], 2)
        self.assertEqual(
            sorted(data['recipient_emails']),
            ['a-submit@test.com', 'b-submit@test.com'],
        )
        self.assertFalse(data['recipient_emails_truncated'])
        self.assertEqual(data['audience']['kind'], 'project_submitters')
        self.assertEqual(data['audience']['project']['slug'], 'attempt-1')
        self.assertEqual(
            data['recipient_list_key'],
            f'{self.course.slug}:@e:@project:attempt-1',
        )
        self.assertTrue(data['will_email'])

    def test_project_preview_override_without_storing(self):
        draft = self._draft()

        data = self._preview(draft, project='attempt-1').json()

        self.assertEqual(data['recipient_count'], 2)
        self.assertEqual(data['audience']['kind'], 'project_submitters')
        draft.refresh_from_db()
        self.assertIsNone(draft.course_project_id)

    def test_homework_preview_returns_homework_submitters_only(self):
        draft = self._draft(homework=self.homework)

        data = self._preview(draft).json()

        self.assertEqual(data['recipient_count'], 1)
        self.assertEqual(data['recipient_emails'], ['a-submit@test.com'])
        self.assertEqual(data['audience']['kind'], 'homework_submitters')
        self.assertEqual(
            data['recipient_list_key'],
            f'{self.course.slug}:@e:@homework:intro',
        )

    def test_whole_cohort_preview_still_counts_everyone(self):
        draft = self._draft()

        data = self._preview(draft).json()

        self.assertEqual(data['recipient_count'], 3)
        self.assertEqual(data['audience']['kind'], 'cohort')
        self.assertEqual(
            data['recipient_list_key'], f'{self.course.slug}:@e',
        )

    def test_publish_to_project_submitters_emails_only_them(self):
        draft = self._draft(course_project=self.attempt1)
        with self.captureOnCommitCallbacks(execute=False):
            response = self.client.patch(
                reverse('api_course_announcement_detail', kwargs={
                    'slug': self.course.slug,
                    'announcement_id': draft.pk,
                }),
                data=json.dumps({
                    'status': 'published', 'expected_recipient_count': 2,
                }),
                content_type='application/json',
                **self._auth(),
            )
        self.assertEqual(response.json()['status'], 'published')
        result = send_course_announcement_email(draft.pk)

        self.assertEqual(result['sent'], 2)
        keys = set(
            EmailDelivery.objects.filter(purpose=EMAIL_TYPE)
            .values_list('idempotency_key', flat=True)
        )
        self.assertEqual(keys, {
            f'course-announcement:{draft.pk}:{self.submitter_a.pk}',
            f'course-announcement:{draft.pk}:{self.submitter_b.pk}',
        })

    def test_learner_visibility_narrows_to_submitters(self):
        self._draft(
            course_project=self.attempt1,
            status=CourseAnnouncement.STATUS_PUBLISHED,
        )
        self.assertEqual(
            [row.title for row in published_queryset(
                self.course, user=self.submitter_a,
            )],
            ['Review reminder'],
        )
        self.assertEqual(
            list(published_queryset(self.course, user=self.non_submitter)),
            [],
        )

    def test_api_create_with_project_slug_and_stale_count_refused(self):
        response = self.client.post(
            reverse('api_course_announcements_collection', kwargs={
                'slug': self.course.slug,
            }),
            data=json.dumps({
                'title': 'Review now', 'body': 'x',
                'cohort': '4', 'project': 'attempt-1',
                'status': 'draft',
            }),
            content_type='application/json',
            **self._auth(),
        )
        self.assertEqual(response.status_code, 201)
        announcement_id = response.json()['id']
        self.assertEqual(
            response.json()['audience']['kind'], 'project_submitters',
        )
        with patch(ENQUEUE):
            with self.captureOnCommitCallbacks(execute=True):
                stale = self.client.patch(
                    reverse('api_course_announcement_detail', kwargs={
                        'slug': self.course.slug,
                        'announcement_id': announcement_id,
                    }),
                    data=json.dumps({
                        'status': 'published',
                        'expected_recipient_count': 52,
                    }),
                    content_type='application/json',
                    **self._auth(),
                )
        self.assertEqual(stale.status_code, 409)

    def test_project_and_homework_together_is_rejected(self):
        response = self.client.post(
            reverse('api_course_announcements_collection', kwargs={
                'slug': self.course.slug,
            }),
            data=json.dumps({
                'title': 'Bad', 'body': 'x', 'cohort': '4',
                'project': 'attempt-1', 'homework': 'intro',
            }),
            content_type='application/json',
            **self._auth(),
        )
        self.assertEqual(response.status_code, 422)

    def test_recipient_preview_helper_matches_api(self):
        draft = self._draft(course_project=self.attempt1)
        preview = recipient_preview(draft)

        self.assertEqual(preview['recipient_count'], 2)
        self.assertIn('a-submit@test.com', preview['recipient_emails'])
