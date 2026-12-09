"""App-settings probe: a shared registrant announcement reaches Relay as AISL.

Runs the site's real ``COMMUNITY_BASE`` (adapter, preference resolver,
context resolver, Relay scope) with only the Relay transport replaced by the
package FakeRelay and every socket connect forbidden, so no participant can
ever be emailed from this test.
"""

from datetime import timedelta
from unittest.mock import patch

from community_base.mail.announcements import (
    deliver_service_announcement,
    queue_service_announcement,
    save_announcement_draft,
)
from community_base.mail.models import EmailDelivery
from community_base.mail.relay import RelayMailClient
from community_base.testing.relay import FakeRelay
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from email_app.package_mail import relay_sender
from email_app.relay_scope import RELAY_AUDIENCE, RELAY_CLIENT
from events.models import Event, EventRegistration
from integrations.config import clear_config_cache

User = get_user_model()


class ServiceAnnouncementRelayProbeTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.event = Event.objects.create(
            title="Agents in production",
            slug="agents-in-production",
            start_datetime=timezone.now() + timedelta(days=2),
            status="upcoming",
        )
        # Newsletter-unsubscribed registrant: a registration is an explicit
        # sign-up, so the announcement still goes to them.
        cls.unsubscribed = User.objects.create_user(
            email="unsubscribed@example.com", unsubscribed=True,
        )
        cls.subscribed = User.objects.create_user(email="subscribed@example.com")
        cls.not_registered = User.objects.create_user(email="other@example.com")
        for user in (cls.unsubscribed, cls.subscribed):
            EventRegistration.objects.create(event=cls.event, user=user)

    def setUp(self):
        clear_config_cache()
        self.addCleanup(clear_config_cache)
        override = override_settings(
            COMMUNITY_BASE={**settings.COMMUNITY_BASE, "MAIL_BACKEND": "relay"},
        )
        override.enable()
        self.addCleanup(override.disable)

    def test_event_announcement_is_one_aisl_scoped_relay_batch(self):
        transport = FakeRelay()
        client = RelayMailClient(
            "https://relay.example", "relay-test-key", transport=transport,
        )
        announcement = save_announcement_draft(
            scope_type="event",
            scope_id=str(self.event.pk),
            scope_label=self.event.title,
            audience_mode="confirmed",
            subject="Room change",
            body="New **Zoom** link on the event page.",
        )
        with patch(
            "community_base.mail.backends.relay.configured_client",
            return_value=client,
        ), patch(
            "socket.socket.connect",
            side_effect=AssertionError("network forbidden"),
        ):
            queue_service_announcement(announcement.pk)
            deliver_service_announcement(announcement.pk)

        self.assertEqual(len(transport.batches), 1)
        batch = transport.batches[0]
        self.assertEqual(batch["audience"], RELAY_AUDIENCE)
        self.assertEqual(batch["client"], RELAY_CLIENT)
        self.assertEqual(batch["template_key"], "service_announcement")
        self.assertEqual(batch["from_email"], relay_sender("course_announcement"))
        self.assertEqual(batch["context"]["subject"], "Room change")
        self.assertEqual(
            sorted(member["email"] for member in batch["members"]),
            ["subscribed@example.com", "unsubscribed@example.com"],
        )
        states = set(
            EmailDelivery.objects.filter(
                purpose="service_announcement",
            ).values_list("state", flat=True)
        )
        self.assertEqual(states, {EmailDelivery.State.QUEUED})
        self.unsubscribed.refresh_from_db()
        self.assertTrue(self.unsubscribed.unsubscribed)
