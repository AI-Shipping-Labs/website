from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

from community_base.mail.models import EmailDelivery, SequenceEnrollment
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.views.auth import _generate_verification_token
from content.models.course import Course
from content.models.enrollment import SOURCE_ADMIN, Enrollment
from content.services.enrollment import ensure_enrollment
from email_app.models import CampaignDelivery, EmailCampaign
from email_app.services.aihero_reactivation import reactivation_base_url, reactivation_url
from email_app.services.aihero_sequence import dispatch_due
from email_app.services.relay_campaigns import _native_members

COURSE_URL = "/courses/aihero"
REACTIVATION_PATH = f"{COURSE_URL}/reactivate"
ANSWERS = {"aihero_call_consent": "not_now", "aihero_payer": "cannot_pay"}


@override_settings(AIHERO_SEQUENCE_ROLLOUT_ENABLED=True)
class AiheroRolloutTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.course = Course.objects.create(slug="aihero", title="AI Hero", status="published")

    @patch("accounts.views.auth._probe_slack_membership_on_signup")
    def test_new_course_signup_replaces_free_welcome_and_queues_day_one(self, _probe):
        email = "new-learner@example.com"
        registration = self.client.post("/api/register", {
            "email": email, "password": "unrelated strong password", "next": f"{COURSE_URL}?utm_source=test",
        }, content_type="application/json")
        self.assertEqual(registration.status_code, 201)
        learner = get_user_model().objects.get(email=email)
        # A verification resend can omit the return path.
        self.client.get("/api/verify-email", {"token": _generate_verification_token(learner.pk)})
        self.assertFalse(EmailDelivery.objects.filter(recipient_user=learner, purpose="free_welcome").exists())
        self.assertFalse(SequenceEnrollment.objects.filter(user=learner).exists())
        self.client.post(f"{COURSE_URL}/enroll", ANSWERS)
        course_enrollment = Enrollment.objects.get(user=learner, course=self.course)
        self.assertEqual(course_enrollment.aihero_call_consent, "not_now")
        self.assertEqual(course_enrollment.aihero_payer, "cannot_pay")
        run = SequenceEnrollment.objects.get(user=learner, key="aihero")
        self.assertEqual(run.started_at, course_enrollment.enrolled_at)
        self.assertEqual(run.steps.count(), 8)
        self.assertEqual(dispatch_due(), 1)
        first = run.steps.get(day=1)
        self.assertEqual(first.scheduled_at, run.started_at)
        self.assertEqual(first.delivery.recipient_email, email)
        self.assertEqual(run.steps.filter(delivery__isnull=False).count(), 1)

    def test_staff_enrollment_does_not_start_the_rollout_sequence(self):
        learner = get_user_model().objects.create_user(email="staff-enrolled@example.com", email_verified=True)
        ensure_enrollment(learner, self.course, source=SOURCE_ADMIN)
        self.assertFalse(SequenceEnrollment.objects.filter(user=learner).exists())


@override_settings(AIHERO_SEQUENCE_ROLLOUT_ENABLED=True)
class AiheroReactivationTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.learner = get_user_model().objects.create_user(email="past@example.com", email_verified=True)
        cls.course = Course.objects.create(slug="aihero", title="AI Hero", status="published")
        cls.course_enrollment = Enrollment.objects.create(user=cls.learner, course=cls.course)

    def setUp(self):
        self.token = parse_qs(urlsplit(reactivation_url(self.learner)).query)["token"][0]

    def _confirm(self, token):
        self.client.get(REACTIVATION_PATH, {"token": token})
        return self.client.post(REACTIVATION_PATH)

    def test_get_is_safe_and_repeat_post_keeps_the_same_run(self):
        landing = self.client.get(REACTIVATION_PATH, {"token": self.token}, follow=True)
        self.assertContains(landing, "Start from Day 1")
        self.assertNotContains(landing, self.token)
        self.assertFalse(SequenceEnrollment.objects.exists())
        self.client.post(REACTIVATION_PATH)
        run = SequenceEnrollment.objects.get(user=self.learner, key="aihero")
        self.assertGreater(run.started_at, self.course_enrollment.enrolled_at)
        first = run.steps.get(day=1)
        self.assertEqual(first.scheduled_at, run.started_at)
        self._confirm(self.token)
        self.assertEqual(SequenceEnrollment.objects.get(), run)
        self.assertEqual(run.steps.get(day=1).scheduled_at, first.scheduled_at)

    def test_existing_run_remains_stopped_and_ineligible_requests_look_the_same(self):
        stopped_at = timezone.now()
        run = SequenceEnrollment.objects.create(
            user=self.learner, key="aihero", started_at=stopped_at, stopped_at=stopped_at,
        )
        already_ran = self._confirm(self.token)
        bad_signature = self._confirm(f"{self.token}x")
        for response in (already_ran, bad_signature):
            self.assertContains(response, "If you’re eligible, you’ll receive the AI Hero course emails")
        run.refresh_from_db()
        self.assertEqual(run.stopped_at, stopped_at)
        self.assertIsNone(run.next_at)
        self.assertFalse(run.steps.exists())

    def test_consent_enrollment_and_address_are_rechecked(self):
        self.learner.unsubscribed = True
        self.learner.save(update_fields=["unsubscribed"])
        self._confirm(self.token)
        self.assertFalse(SequenceEnrollment.objects.exists())
        self.learner.unsubscribed = False
        self.learner.email = "different@example.com"
        self.learner.save(update_fields=["email", "unsubscribed"])
        self._confirm(self.token)
        self.assertFalse(SequenceEnrollment.objects.exists())
        self.course_enrollment.delete()
        current_token = parse_qs(urlsplit(reactivation_url(self.learner)).query)["token"][0]
        self._confirm(current_token)
        self.assertFalse(SequenceEnrollment.objects.exists())

    def test_native_broadcast_link_redeems_for_its_recipient_only(self):
        other = get_user_model().objects.create_user(email="other@example.com", email_verified=True)
        Enrollment.objects.create(user=other, course=self.course)
        campaign = EmailCampaign.objects.create(
            subject="Reactivate", body=f"[Start from Day 1]({reactivation_base_url()})",
        )
        for user in (self.learner, other):
            CampaignDelivery.objects.create(
                campaign=campaign, user=user, recipient_user_pk=user.pk, recipient_email=user.email,
            )
        members, _ = _native_members(campaign, CampaignDelivery.objects.filter(campaign=campaign))
        first_body = members[0]["metadata"]["relay_campaign_context"]["body_markdown"]
        second_body = members[1]["metadata"]["relay_campaign_context"]["body_markdown"]
        self.assertNotEqual(first_body, second_body)
        self.assertIn(f"{reactivation_base_url()}?token=", first_body)
        token = unquote(first_body.split("?token=", 1)[1].split(")", 1)[0])
        self._confirm(token)
        self.assertEqual(SequenceEnrollment.objects.get().user, self.learner)
