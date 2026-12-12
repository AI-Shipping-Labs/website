"""Studio submitter-audience authoring (intake 585b36ff)."""

import datetime

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from content.models import Cohort, Course
from content.models.course_announcement import CourseAnnouncement
from content.models.homework import Homework
from content.models.peer_review import CourseProject

User = get_user_model()


class StudioAnnouncementAudienceTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_user(
            email='studio-audience@test.com', password='pw',
            is_staff=True, is_superuser=True,
        )
        cls.course = Course.objects.create(
            title='Audience course', slug='audience-course-585b',
            status='published',
        )
        today = timezone.localdate()
        cls.cohort = Cohort.objects.create(
            course=cls.course, name='Cohort 4', external_key='4',
            start_date=today, end_date=today + datetime.timedelta(days=60),
        )
        cls.project = CourseProject.objects.create(
            course=cls.course, slug='attempt-1', title='Attempt 1',
        )
        cls.homework = Homework.objects.create(
            cohort=cls.cohort, slug='intro', title='Intro',
        )

    def setUp(self):
        self.client.force_login(self.staff)

    def test_create_draft_with_project_audience(self):
        create_url = reverse(
            'studio_course_announcement_create',
            kwargs={'course_id': self.course.pk},
        )
        response = self.client.post(create_url, {
            'title': 'Reviewers only', 'body': 'x',
            'cohort_id': str(self.cohort.pk),
            'course_project_id': str(self.project.pk),
            'homework_id': '',
        })

        self.assertRedirects(
            response,
            reverse(
                'studio_course_announcement_list',
                kwargs={'course_id': self.course.pk},
            ),
        )
        row = CourseAnnouncement.objects.get(course=self.course)
        self.assertEqual(row.course_project_id, self.project.pk)
        self.assertIsNone(row.homework_id)

    def test_create_with_both_project_and_homework_shows_error(self):
        create_url = reverse(
            'studio_course_announcement_create',
            kwargs={'course_id': self.course.pk},
        )
        response = self.client.post(create_url, {
            'title': 'Bad', 'body': 'x',
            'cohort_id': str(self.cohort.pk),
            'course_project_id': str(self.project.pk),
            'homework_id': str(self.homework.pk),
        })

        self.assertContains(response, 'not both')
        self.assertFalse(CourseAnnouncement.objects.exists())

    def test_list_shows_audience_label(self):
        CourseAnnouncement.objects.create(
            course=self.course, cohort=self.cohort,
            course_project=self.project,
            title='Reviewers only', body='x', author=self.staff,
        )
        response = self.client.get(reverse(
            'studio_course_announcement_list',
            kwargs={'course_id': self.course.pk},
        ))

        self.assertContains(response, 'project attempt-1')
