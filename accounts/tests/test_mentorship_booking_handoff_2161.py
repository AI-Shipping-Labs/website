"""Tests for Project Mentorship booking handoff and Basic retention (#2161)."""

from django.contrib.auth import get_user_model
from django.test import TestCase

from booking.models import BookingHost
from payments.models import Tier
from questionnaires.models import Response
from questionnaires.onboarding import get_generic_onboarding_questionnaire
from tests.fixtures import TierSetupMixin, create_user_with_membership

User = get_user_model()


class MentorshipBookingHandoffAndBasicRetentionTest(TierSetupMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.mentorship_tier = Tier.objects.get(slug="mentorship")
        cls.alexey_host, _ = BookingHost.objects.get_or_create(
            slug="alexey",
            defaults={"name": "Alexey Grigorev", "is_active": True},
        )

    def test_account_shows_mentorship_review_email_link(self):
        member = create_user_with_membership(
            email="mentorship-acct@test.com",
            password="pw",
            tier=self.mentorship_tier,
            subscription_id="sub_ment_acct",
        )
        self.client.force_login(member)

        response = self.client.get("/account/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-testid="mentorship-review-callout"')
        self.assertContains(
            response,
            'data-testid="mentorship-review-email-cta" href="mailto:team@aishippinglabs.com"',
        )
        self.assertContains(response, "one example artifact and one blocker")
        self.assertContains(response, "45-minute call with Alexey")
        self.assertNotContains(response, 'href="/book/alexey"')
        self.assertNotContains(response, 'data-testid="highest-tier-note"')

    def test_account_retains_basic_plan_display_and_portal_management(self):
        basic_member = create_user_with_membership(
            email="legacy-basic@test.com",
            password="pw",
            tier=self.basic_tier,
            subscription_id="sub_basic_legacy",
        )
        self.client.force_login(basic_member)

        response = self.client.get("/account/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Basic")
        self.assertContains(response, "Manage Subscription")
        self.assertNotContains(response, 'data-testid="mentorship-review-callout"')

    def test_onboarding_complete_shows_mentorship_review_callout(self):
        member = create_user_with_membership(
            email="mentorship-onboard@test.com",
            password="pw",
            tier=self.mentorship_tier,
            subscription_id="sub_ment_onb",
        )
        questionnaire = get_generic_onboarding_questionnaire()
        Response.objects.create(
            questionnaire=questionnaire,
            respondent=member,
            status="submitted",
        )
        self.client.force_login(member)

        response = self.client.get("/onboarding/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response,
            'data-testid="onboarding-complete-mentorship-block"',
        )
        self.assertContains(
            response,
            'data-testid="mentorship-review-email-cta" href="mailto:team@aishippinglabs.com"',
        )
        self.assertContains(response, "one example artifact and one blocker")
        self.assertContains(response, "45-minute call with Alexey")
        self.assertNotContains(response, 'href="/book/alexey"')
