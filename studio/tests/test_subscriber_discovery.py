import csv
import io

from django.test import TestCase
from django.urls import reverse

from accounts.models import User


class SubscriberDiscoveryTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.staff = User.objects.create_user(
            email='staff-discovery@example.com', is_staff=True, unsubscribed=True,
        )
        cls.subscriber = User.objects.create_user(
            email='subscriber-discovery@example.com',
            signup_source='newsletter',
            heard_from='other',
            heard_from_other='An engineering meetup',
        )
        cls.blank_subscriber = User.objects.create_user(email='blank-discovery@example.com')

    def setUp(self):
        self.client.force_login(self.staff)

    def test_subscriber_detail_shows_label_and_other_text(self):
        detail_url = reverse('studio_user_detail', args=[self.subscriber.pk])
        listing = self.client.get('/studio/users/?filter=subscribers')
        self.assertContains(listing, f'href="{detail_url}"')

        response = self.client.get(detail_url)
        self.assertContains(
            response, '<span data-testid="user-detail-heard-from">Other</span>', html=True,
        )
        self.assertContains(
            response,
            '<span class="block text-muted-foreground" data-testid="user-detail-heard-from-other">'
            'An engineering meetup</span>',
            html=True,
        )

    def test_detail_hides_unanswered_discovery(self):
        detail_url = reverse('studio_user_detail', args=[self.blank_subscriber.pk])
        response = self.client.get(detail_url)
        self.assertNotContains(response, 'data-testid="user-detail-heard-from"')

    def _export_rows(self):
        response = self.client.get('/studio/users/export?filter=subscribers')
        self.assertEqual(response['Content-Type'], 'text/csv')
        reader = csv.DictReader(io.StringIO(response.content.decode()))
        self.assertEqual(reader.fieldnames[-2:], ['heard_from', 'heard_from_other'])
        return {row['email']: row for row in reader}

    def test_subscriber_export_includes_raw_source_and_optional_text(self):
        rows = self._export_rows()
        answered = rows[self.subscriber.email]
        self.assertEqual(answered['heard_from'], 'other')
        self.assertEqual(answered['heard_from_other'], 'An engineering meetup')
        blank = rows[self.blank_subscriber.email]
        self.assertEqual(blank['heard_from'], '')
        self.assertEqual(blank['heard_from_other'], '')

    def test_subscriber_export_treats_other_as_spreadsheet_text(self):
        User.objects.filter(pk=self.subscriber.pk).update(heard_from_other='=2+2')
        row = self._export_rows()[self.subscriber.email]
        self.assertEqual(row['heard_from_other'], "'=2+2")
