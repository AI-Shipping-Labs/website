"""AISL overrides of the community-base registrant-email Studio pages."""

import re
from datetime import timedelta

from community_base.mail.models import ServiceAnnouncement
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from events.models import Event, EventRegistration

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
