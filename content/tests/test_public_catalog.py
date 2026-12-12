from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from content.models import Course
from content.models.course import CourseExtension
from events.models import Event, EventSeries


class PublicCatalogTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        course = Course.objects.create(
            slug='catalog-course',
            title='Practical AI Engineering',
            description='Build an AI application from a working example.',
            status='published',
        )
        CourseExtension.objects.update_or_create(
            course=course,
            defaults={
                'access_mode': 'entitlement',
                'enroll_url': 'https://courses.example/practical-ai',
            },
        )
        Course.objects.create(slug='catalog-draft', title='Draft course', status='draft')
        start = timezone.now() + timedelta(days=1)
        series = EventSeries.objects.create(name='Private', slug='private-series', visibility='hidden')
        cls.event = Event.objects.create(
            slug='catalog-session',
            title='Project clinic',
            description='Bring a project to discuss. Staff note: private meeting details.',
            status='upcoming',
            published=True,
            required_level=0,
            start_datetime=start,
        )
        Event.objects.create(
            slug='catalog-hidden',
            title='Hidden session',
            status='upcoming',
            published=True,
            start_datetime=start,
            event_series=series,
        )

    def test_external_course_uses_published_signup_and_unknown_price(self):
        response = self.client.get('/api/catalog/courses.json')
        self.assertEqual(response['Content-Type'], 'application/json')
        items = {row['id']: row for row in response.json()['items']}
        self.assertEqual(
            items['catalog-course']['registration_url'], 'https://courses.example/practical-ai',
        )
        self.assertIsNone(items['catalog-course']['price'])
        self.assertNotIn('catalog-draft', items)

    def test_event_feed_excludes_hidden_series_and_staff_notes(self):
        response = self.client.get('/api/catalog/events.json')
        self.assertEqual(response['Content-Type'], 'application/json')
        items = response.json()['items']
        self.assertEqual([row['name'] for row in items], ['Project clinic'])
        self.assertEqual(items[0]['description'], 'Bring a project to discuss.')
        self.assertEqual(
            items[0]['registration_url'], f'http://testserver{self.event.get_absolute_url()}',
        )

    def test_guide_shows_course_and_discovery_links(self):
        response = self.client.get('/for-agents')
        self.assertContains(response, 'Find the right course')
        self.assertContains(response, 'Practical AI Engineering')
        self.assertContains(response, '/api/catalog/courses.json')
        self.assertContains(response, '/api/catalog/events.json')
