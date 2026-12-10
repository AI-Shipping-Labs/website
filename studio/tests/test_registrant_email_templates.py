"""AISL overrides of the community-base registrant-email Studio pages."""

import re
from datetime import timedelta

from community_base.mail.models import (
    EmailDelivery,
    ServiceAnnouncement,
    ServiceAnnouncementRecipient,
)
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from events.models import Event, EventRegistration, EventSeries, SeriesRegistration

User = get_user_model()


class RegistrantEmailTemplatesTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_user(
            email='registrant-staff@example.com', is_staff=True,
        )
        cls.event = Event.objects.create(
            title='Live Q&A', slug='live-qa-registrant',
            start_datetime=timezone.now() + timedelta(days=1), status='upcoming',
        )
        EventRegistration.objects.create(
            event=cls.event,
            user=User.objects.create_user(email='registrant@example.com'),
        )

    def setUp(self):
        self.client.force_login(self.staff)

    def test_never_used_history_shows_fresh_empty_state_without_table(self):
        response = self.client.get(reverse('community_base_mail_announcements'))

        content = response.content.decode()
        self.assertIn('data-testid="studio-empty-state-fresh"', content)
        self.assertNotIn('data-testid="announcement-filter-form"', content)
        self.assertIn('<title>Studio - Registrant emails |', content)

    def test_filter_without_matches_keeps_table_and_filter_empty_row(self):
        ServiceAnnouncement.objects.create(
            scope_type='event', scope_id=str(self.event.pk), scope_label='Live Q&A',
            audience_mode='confirmed', subject='Room change', body='Moved.',
            idempotency_key='sa-registrant-test',
        )

        response = self.client.get(
            reverse('community_base_mail_announcements'),
            {'scope_type': 'course_cohort'},
        )

        content = response.content.decode()
        self.assertIn('data-testid="studio-empty-state-filter"', content)
        self.assertIn('data-testid="announcement-filter-form"', content)
        self.assertNotIn('data-testid="announcement-history-row"', content)

    def test_composer_uses_registrant_naming_and_shared_select(self):
        response = self.client.get(reverse(
            'community_base_mail_announcement_compose',
            kwargs={'scope_type': 'event', 'scope_id': self.event.pk},
        ))

        content = response.content.decode()
        heading = re.search(r'<h1[^>]*>\s*(.*?)\s*</h1>', content, re.S).group(1)
        self.assertEqual(heading, 'Email registrants')
        select = re.search(r'<select id="announcement-audience"[^>]*>', content).group(0)
        self.assertIn('studio-select', select)
        count = re.search(
            r'data-testid="announcement-recipient-count">(\d+)<', content,
        ).group(1)
        self.assertEqual(count, '1')


class RegistrantEmailQueuedVersusSentTest(TestCase):
    """Relay holding a message is queued, never counted as sent."""

    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_user(
            email='queued-staff@example.com', is_staff=True,
        )
        cls.event = Event.objects.create(
            title='Office hours', slug='office-hours-queued',
            start_datetime=timezone.now() + timedelta(days=1), status='upcoming',
        )
        announcement = ServiceAnnouncement.objects.create(
            scope_type='event', scope_id=str(cls.event.pk), scope_label='Office hours',
            audience_mode='confirmed', subject='Link update', body='New link.',
            idempotency_key='sa-queued-test', queued_at=timezone.now(),
        )
        states = {
            'held-1@example.com': EmailDelivery.State.QUEUED,
            'held-2@example.com': EmailDelivery.State.LEASED,
            'sent@example.com': EmailDelivery.State.PROVIDER_ACCEPTED,
        }
        for email, state in states.items():
            delivery = EmailDelivery.objects.create(
                idempotency_key=f'sa-queued-test:{email}',
                purpose='service_announcement', template_key='service_announcement',
                recipient_email=email, context_hash='0' * 64, state=state,
            )
            ServiceAnnouncementRecipient.objects.create(
                announcement=announcement, recipient_email=email, delivery=delivery,
            )

    def setUp(self):
        self.client.force_login(self.staff)

    def _cell(self, content, testid):
        return re.search(rf'data-testid="{testid}">([^<]*)<', content).group(1)

    def test_history_list_shows_queued_apart_from_sent(self):
        content = self.client.get(
            reverse('community_base_mail_announcements'),
        ).content.decode()

        self.assertEqual(self._cell(content, 'announcement-list-sent'), '1/3')
        self.assertEqual(
            self._cell(content, 'announcement-list-queued'), '2 queued at Relay',
        )

    def test_composer_history_shows_queued_apart_from_sent(self):
        content = self.client.get(reverse(
            'community_base_mail_announcement_compose',
            kwargs={'scope_type': 'event', 'scope_id': self.event.pk},
        )).content.decode()

        self.assertEqual(self._cell(content, 'scope-announcement-history-sent'), '1/3')
        self.assertEqual(
            self._cell(content, 'scope-announcement-history-queued'), '2 queued at Relay',
        )


class SeriesRegistrantComposerTest(TestCase):
    """The event-series composer resolves the series' own registrants."""

    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_user(
            email='series-composer-staff@example.com', is_staff=True,
        )
        cls.series = EventSeries.objects.create(
            name='Buildcamp Cohort 4', slug='buildcamp-cohort-4-composer',
        )
        cls.empty_series = EventSeries.objects.create(
            name='Empty Series', slug='empty-series-composer',
        )
        other_series = EventSeries.objects.create(
            name='Other Series', slug='other-series-composer',
        )
        for email in ('learner-b@example.com', 'learner-a@example.com'):
            SeriesRegistration.objects.create(
                series=cls.series, user=User.objects.create_user(email=email),
            )
        SeriesRegistration.objects.create(
            series=cls.series,
            user=User.objects.create_user(email='inactive@example.com', is_active=False),
        )
        SeriesRegistration.objects.create(
            series=other_series,
            user=User.objects.create_user(email='elsewhere@example.com'),
        )

    def setUp(self):
        self.client.force_login(self.staff)

    def _compose(self, series):
        return self.client.get(reverse(
            'community_base_mail_announcement_compose',
            kwargs={'scope_type': 'event_series', 'scope_id': series.pk},
        ))

    def test_series_composer_targets_active_registrants_of_that_series(self):
        response = self._compose(self.series)

        self.assertContains(response, 'Buildcamp Cohort 4')
        resolved = response.context['resolved']
        self.assertEqual(
            [recipient.email for recipient in resolved.recipients],
            ['learner-a@example.com', 'learner-b@example.com'],
        )
        count = re.search(
            r'data-testid="announcement-recipient-count">(\d+)<',
            response.content.decode(),
        ).group(1)
        self.assertEqual(count, '2')

    def test_series_without_registrants_renders_an_empty_audience(self):
        response = self._compose(self.empty_series)

        self.assertContains(response, 'Empty Series')
        self.assertEqual(response.context['resolved'].recipients, ())
        count = re.search(
            r'data-testid="announcement-recipient-count">(\d+)<',
            response.content.decode(),
        ).group(1)
        self.assertEqual(count, '0')
