from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from urllib.parse import urlsplit

from community_base.config.crypto import encrypt
from community_base.config.models import Setting
from community_base.mail.jobs import deliver
from community_base.mail.models import EmailDelivery, SequenceEnrollment
from community_base.mail.relay import RelayMailClient
from community_base.testing import mail_outbox
from community_base.testing.relay import FakeRelay
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from freezegun import freeze_time

from accounts.utils.tokens import generate_user_action_token
from accounts.views.auth import _generate_verification_token
from content.models.course import Course, Module, Unit
from content.models.enrollment import Enrollment
from content.services.enrollment import ensure_enrollment
from email_app.services.aihero_sequence import PILOT_SETTING, PURPOSE, dispatch_due
from integrations.config import delete_package_override, set_package_override

START = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)
PILOT = "pilot@example.com"
ENROLL_URL = "/courses/aihero/enroll"
ENROLL_ANSWERS = {"aihero_call_consent": "not_now", "aihero_payer": "cannot_pay"}
PREFERENCES_URL = "/account/api/email-preferences"


class AiheroSequenceTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.pilot = users.create_user(email=PILOT, email_verified=True)
        cls.other = users.create_user(email="another@example.com", email_verified=True)
        cls.course = Course.objects.create(slug="aihero", title="AI Hero", status="published")
        cls.other_course = Course.objects.create(slug="other", title="Another course", status="published")
        module = Module.objects.create(course=cls.course, slug="day-1", title="Day 1")
        cls.preview = Unit.objects.create(
            module=module, slug="introduction", title="Introduction", is_preview=True,
        )

    def setUp(self):
        set_package_override(PILOT_SETTING, PILOT.upper(), "test:2175")

    def _enroll(self):
        with freeze_time(START):
            ensure_enrollment(self.pilot, self.course)
        return SequenceEnrollment.objects.get(user=self.pilot)

    def _queue_first_step(self):
        run = self._enroll()
        with freeze_time(START):
            self.assertEqual(dispatch_due(), 1)
        return run.steps.get(day=1).delivery

    def _send(self, delivery):
        deliver(None, {"delivery_id": str(delivery.pk)})
        delivery.refresh_from_db()

    def test_preview_other_course_and_other_member_do_not_start_sequence(self):
        self.client.force_login(self.pilot)
        preview = self.client.get("/courses/aihero/day-1/introduction")
        self.assertEqual(preview.context["unit"], self.preview)
        self.assertEqual(self.client.post("/courses/other/enroll").status_code, 302)
        self.client.force_login(self.other)
        self.assertEqual(self.client.post(ENROLL_URL, ENROLL_ANSWERS).status_code, 302)
        self.assertTrue(Enrollment.objects.filter(user=self.other, course=self.course).exists())
        self.assertFalse(SequenceEnrollment.objects.exists())

    def test_ordinary_enrollment_anchors_every_lesson_and_preserves_a_revisited_run(self):
        self.client.force_login(self.pilot)
        with freeze_time(START):
            self.assertRedirects(
                self.client.post(ENROLL_URL, ENROLL_ANSWERS), "/courses/aihero/day-1/introduction",
                fetch_redirect_response=False,
            )
        run = SequenceEnrollment.objects.get(user=self.pilot)
        course_enrollment = Enrollment.objects.get(user=self.pilot, course=self.course)
        self.assertEqual(run.started_at, course_enrollment.enrolled_at)
        self.assertEqual(
            list(run.steps.values_list("scheduled_at", flat=True)),
            [START + timedelta(days=offset) for offset in range(8)],
        )
        self._assert_approved_copy(run)
        with freeze_time(START + timedelta(hours=4)):
            home = self.client.get("/courses/aihero/home")
            self.assertEqual(home.context["course"], self.course)
            self.client.post(ENROLL_URL)
        self.assertEqual(SequenceEnrollment.objects.count(), 1)
        run.refresh_from_db()
        self.assertEqual(run.started_at, START)

    def _assert_approved_copy(self, run):
        steps = list(run.steps.all())
        for day, step in enumerate(steps[:7], 1):
            self.assertEqual(step.day, day)
            self.assertIn(f"/courses/aihero/day-{day}/introduction", step.context["body_markdown"])
        self.assertEqual(steps[7].context["subject"], "Your Next Step: AI Engineering Buildcamp")
        advertisement = steps[7].context["body_markdown"]
        self.assertIn("This is the last email of the sequence.", advertisement)
        self.assertIn("25 January 2027", advertisement)
        self.assertIn("15% off: AIHERO", advertisement)

    @freeze_time(START)
    def test_verification_without_enrollment_does_not_start_sequence(self):
        self.pilot.email_verified = False
        self.pilot.save(update_fields=["email_verified"])
        self.client.get("/api/verify-email", {"token": _generate_verification_token(self.pilot.pk)})
        self.pilot.refresh_from_db()
        self.assertTrue(self.pilot.email_verified)
        self.assertFalse(SequenceEnrollment.objects.exists())

    def test_unconfirmed_enrollment_waits_and_sends_only_one_step_after_confirmation(self):
        self.pilot.email_verified = False
        self.pilot.save(update_fields=["email_verified"])
        run = self._enroll()
        with freeze_time(START):
            self.assertEqual(dispatch_due(), 0)
        self.assertFalse(EmailDelivery.objects.filter(purpose=PURPOSE).exists())
        confirmed_at = START + timedelta(days=2)
        with freeze_time(confirmed_at):
            self.client.get("/api/verify-email", {"token": _generate_verification_token(self.pilot.pk)})
            self.assertEqual(dispatch_due(), 1)
            self.assertEqual(dispatch_due(), 0)
        run.refresh_from_db()
        self.assertEqual(run.next_at, confirmed_at + timedelta(days=1))
        self.assertEqual(list(run.steps.filter(delivery__isnull=False).values_list("day", flat=True)), [1])

    def test_disabled_invalid_and_multiple_configuration_values_never_start(self):
        for value in ("", "broken", f"{PILOT},another@example.com", f"{PILOT};another@example.com"):
            with self.subTest(value=value):
                Setting.objects.filter(key=PILOT_SETTING).update(value=encrypt(value))
                enrollment, created = ensure_enrollment(self.pilot, self.course)
                self.assertTrue(created)
                self.assertFalse(SequenceEnrollment.objects.exists())
                enrollment.delete()

    def test_unsubscribed_member_does_not_start_sequence(self):
        self.pilot.unsubscribed = True
        self.pilot.save(update_fields=["unsubscribed"])
        self.assertTrue(ensure_enrollment(self.pilot, self.course)[1])
        self.assertFalse(SequenceEnrollment.objects.exists())

    def test_paced_dispatch_and_worker_retries_use_the_same_delivery(self):
        delivery = self._queue_first_step()
        with mail_outbox() as outbox:
            self._send(delivery)
            self._send(delivery)
            self.assertEqual([message.delivery_id for message in outbox], [delivery.pk])
        with freeze_time(START + timedelta(days=1, seconds=-1)):
            self.assertEqual(dispatch_due(), 0)
        with freeze_time(START + timedelta(days=1)):
            self.assertEqual(dispatch_due(), 1)
            self.assertEqual(dispatch_due(), 0)
        self.assertEqual(EmailDelivery.objects.filter(purpose=PURPOSE).count(), 2)

    def test_relay_request_pins_template_and_carries_newsletter_scope_and_link(self):
        delivery = self._queue_first_step()
        relay = FakeRelay()
        relay.templates["campaign-broadcast"] = {
            "key": "campaign-broadcast",
            "latest_version": 2,
            "versions": [{"template_key": "campaign-broadcast", "version": 2, "status": "published"}],
        }
        client = RelayMailClient("https://relay.example", relay.api_key, transport=relay)
        with self.settings(COMMUNITY_BASE={**settings.COMMUNITY_BASE, "MAIL_BACKEND": "relay"}):
            with patch("community_base.mail.backends.relay.configured_client", return_value=client):
                self._send(delivery)
        request = relay.calls[-1]
        self.assertTrue(request.url.endswith("/api/transactional/send"))
        self.assertEqual(len(relay.messages), 1)
        self._assert_relay_payload(request.kwargs["json"], delivery)
        self.assertEqual(delivery.state, EmailDelivery.State.PROVIDER_ACCEPTED)
        self.assertEqual(delivery.external_message_id, relay.idempotency_keys[delivery.idempotency_key])

    def _assert_relay_payload(self, payload, delivery):
        self.assertEqual(payload["email"], self.pilot.email)
        self.assertEqual(payload["template_key"], "campaign-broadcast")
        self.assertEqual(payload["template_version"], 2)
        self.assertEqual(payload["idempotency_key"], delivery.idempotency_key)
        self.assertEqual(payload["category"], "newsletter")
        self.assertEqual(payload["category_tag"], "newsletter")
        self.assertEqual(payload["audience"], settings.COMMUNITY_BASE["RELAY_AUDIENCE"])
        self.assertEqual(payload["client"], settings.COMMUNITY_BASE["RELAY_CLIENT"])
        unsubscribe = payload["context"]["unsubscribe_url"]
        self.assertEqual(urlsplit(unsubscribe).path, "/api/unsubscribe")
        self.assertEqual(payload["headers"]["List-Unsubscribe"], f"<{unsubscribe}>")
        self.assertEqual(payload["headers"]["List-Unsubscribe-Post"], "List-Unsubscribe=One-Click")

    def _assert_stopped_and_suppressed(self, delivery):
        run = SequenceEnrollment.objects.get(user=self.pilot)
        self.assertIsNotNone(run.stopped_at)
        self.assertIsNone(run.next_at)
        with mail_outbox() as outbox:
            self._send(delivery)
            self.assertEqual(outbox, [])
        self.assertEqual(delivery.state, EmailDelivery.State.SUPPRESSED)

    def test_account_opt_out_stops_queued_mail_even_if_member_resubscribes(self):
        delivery = self._queue_first_step()
        self.client.force_login(self.pilot)
        for newsletter in (False, True):
            response = self.client.post(PREFERENCES_URL, {"newsletter": newsletter}, content_type="application/json")
            self.assertIs(response.json()["newsletter"], newsletter)
        self._assert_stopped_and_suppressed(delivery)
        self.assertEqual(dispatch_due(), 0)

    def test_one_click_unsubscribe_stops_sequence_and_keeps_course_enrollment(self):
        delivery = self._queue_first_step()
        token = generate_user_action_token(self.pilot.pk, "unsubscribe")
        response = self.client.post(f"/api/unsubscribe?token={token}", {"List-Unsubscribe": "One-Click"})
        self.assertEqual(response.content, b"Unsubscribed")
        self._assert_stopped_and_suppressed(delivery)
        self.assertTrue(Enrollment.objects.filter(
            user=self.pilot, course=self.course, unenrolled_at__isnull=True,
        ).exists())

    def test_clearing_override_disables_queued_send_even_with_fallback_config(self):
        delivery = self._queue_first_step()
        delete_package_override(PILOT_SETTING)
        with self.settings(AIHERO_SEQUENCE_PILOT_EMAIL=PILOT):
            with mail_outbox() as outbox:
                self._send(delivery)
                self.assertEqual(outbox, [])
        self.assertEqual(delivery.state, EmailDelivery.State.SUPPRESSED)

    def test_worker_stops_when_primary_email_changes_after_queueing(self):
        delivery = self._queue_first_step()
        self.pilot.email = "changed@example.com"
        self.pilot.save(update_fields=["email"])
        with mail_outbox() as outbox:
            self._send(delivery)
            self.assertEqual(outbox, [])
        self.assertEqual(delivery.state, EmailDelivery.State.SUPPRESSED)
