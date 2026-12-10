"""Studio add-occurrence links course sessions through the shared series policy.

The series link and position of an appended occurrence come from
``community_base.events.series_sync.reconcile_events_into_series`` (the
policy DataTalks.Club uses for course series), while AISL keeps its own
title, slug, draft visibility and the ad-hoc attach semantics of #1358.
"""

from datetime import date, time, timedelta
from unittest.mock import patch

from community_base.events.series_sync import (
    SeriesReconcileReport,
    reconcile_events_into_series,
)
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from content.models import Course
from content.models.cohort import Cohort
from events.models import Event, EventSeries

User = get_user_model()
HELPER_PATH = 'studio.views.event_series.reconcile_events_into_series'


class AddOccurrenceSharedSeriesPolicyTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        User.objects.create_user(
            email='series-staff@test.com', password='pass', is_staff=True,
        )
        cls.series = EventSeries.objects.create(
            name='Buildcamp Live', slug='buildcamp-live', start_time=time(17, 0),
            timezone='Europe/Berlin',
        )
        for position in (1, 2, 3):
            Event.objects.create(
                title=f'Buildcamp Live — Session {position}',
                slug=f'buildcamp-live-session-{position}',
                start_datetime=timezone.now() + timedelta(days=7 * position),
                event_series=cls.series, series_position=position, origin='studio',
            )
        course = Course.objects.create(title='Buildcamp', slug='buildcamp-shared-series')
        cls.cohort = Cohort.objects.create(
            course=course, name='Spring', start_date=date.today(),
            end_date=date.today() + timedelta(days=60),
            event_series=cls.series,
        )

    def setUp(self):
        self.client.login(email='series-staff@test.com', password='pass')

    def _add(self):
        start = (date.today() + timedelta(days=40)).strftime('%d/%m/%Y')
        return self.client.post(
            f'/studio/event-series/{self.series.pk}/add-occurrence',
            {'start_date': start, 'duration_hours': '1'},
        )

    def test_appended_session_is_linked_by_the_shared_policy(self):
        with patch(HELPER_PATH, wraps=reconcile_events_into_series) as helper:
            response = self._add()

        self.assertRedirects(
            response, f'/studio/event-series/{self.series.pk}/',
            fetch_redirect_response=False,
        )
        new_event = Event.objects.get(slug='buildcamp-live-session-4')
        kwargs = helper.call_args.kwargs
        self.assertEqual(
            (kwargs['series_model'], kwargs['event_model'], kwargs['existing_series']),
            (EventSeries, Event, self.series),
        )
        self.assertEqual([event.pk for event in kwargs['events']], [new_event.pk])
        # The cohort's series now carries the session at the next position,
        # as a draft with the auto title, exactly as before the adoption.
        self.assertEqual(
            (new_event.event_series_id, new_event.series_position),
            (self.cohort.event_series_id, 4),
        )
        self.assertEqual(
            (new_event.status, new_event.title),
            ('draft', 'Buildcamp Live — Session 4'),
        )

    def test_refused_link_creates_no_session(self):
        refused = SeriesReconcileReport(
            series_id=self.series.pk, series_slug=self.series.slug,
            series_created=False,
        )
        with patch(HELPER_PATH, return_value=refused), self.assertRaises(RuntimeError):
            self._add()

        self.assertFalse(Event.objects.filter(slug='buildcamp-live-session-4').exists())
        self.assertEqual(self.series.events.count(), 3)
