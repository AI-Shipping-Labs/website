from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from payments.models import Tier, TierOverride
from tests.fixtures import set_membership


@override_settings(
    STRIPE_CUSTOMER_PORTAL_URL="https://billing.example.test/portal",
)
class PricingAccountPlanStateTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.User = get_user_model()
        cls.free = Tier.objects.get(slug="free")
        cls.basic = Tier.objects.get(slug="basic")
        cls.main = Tier.objects.get(slug="main")
        cls.premium = Tier.objects.get(slug="premium")
        cls.mentorship = Tier.objects.get(slug="mentorship")

    def _user(self, email, tier=None, subscription_id="", pending_tier=None):
        user = self.User.objects.create_user(email=email, password="testpass123")
        set_membership(
            user,
            tier=tier if tier is not None else self.free,
            subscription_id=subscription_id,
            pending_tier=pending_tier,
        )
        return user

    def _pricing_states(self, user=None):
        if user is not None:
            self.client.force_login(user)
        response = self.client.get("/membership")
        self.assertEqual(response.status_code, 200)
        return {
            item["tier"].slug: item["state"]
            for item in response.context["tiers_data"]
        }, response

    def test_anonymous_visitors_keep_public_join_actions(self):
        states, response = self._pricing_states()

        self.assertEqual(states["free"]["action_label"], "Create an account")
        self.assertEqual(states["free"]["action_kind"], "signup")
        self.assertNotIn("basic", states)
        for slug in ("main", "premium", "mentorship"):
            self.assertEqual(states[slug]["action_label"], "Join")
            self.assertEqual(states[slug]["action_kind"], "checkout")
        self.assertContains(response, 'data-link-monthly')
        self.assertContains(response, 'data-link-annual')
        self.assertNotContains(response, "Newsletter and open resources")

    def test_free_member_sees_free_current_and_paid_upgrades(self):
        user = self._user("free-pricing@test.com", self.free)
        states, response = self._pricing_states(user)

        self.assertEqual(states["free"]["badge"], "")
        self.assertEqual(states["free"]["note"], "")
        self.assertEqual(states["free"]["action_label"], "Current plan")
        self.assertEqual(states["free"]["action_kind"], "disabled")
        self.assertNotIn("basic", states)
        for slug in ("main", "premium", "mentorship"):
            self.assertEqual(states[slug]["action_label"], "Upgrade")
            self.assertEqual(states[slug]["action_kind"], "checkout")
        self.assertNotContains(response, "Current free plan")
        self.assertNotContains(response, "You are on the free membership.")

    def test_basic_member_sees_portal_upgrades_and_free_downgrade(self):
        user = self._user("basic-pricing@test.com", self.basic, "sub_basic")
        states, _response = self._pricing_states(user)

        self.assertNotIn("basic", states)
        self.assertEqual(states["free"]["badge"], "")
        self.assertEqual(states["free"]["note"], "")
        self.assertEqual(states["free"]["action_label"], "Downgrade")
        self.assertEqual(states["free"]["action_kind"], "portal")
        self.assertEqual(states["main"]["action_label"], "Manage Subscription")
        self.assertEqual(states["main"]["action_kind"], "portal")
        self.assertEqual(states["premium"]["action_label"], "Manage Subscription")
        self.assertEqual(states["premium"]["action_kind"], "portal")
        self.assertEqual(states["mentorship"]["action_label"], "Manage Subscription")
        self.assertEqual(states["mentorship"]["action_kind"], "portal")
        self.assertIn("after your current term ends", states["mentorship"]["note"])

    def test_main_member_sees_lower_tier_as_downgrade_not_join(self):
        user = self._user("main-pricing@test.com", self.main, "sub_main")
        states, _response = self._pricing_states(user)

        self.assertEqual(states["main"]["badge"], "Current plan")
        self.assertEqual(states["main"]["action_kind"], "disabled")
        self.assertEqual(states["free"]["action_label"], "Downgrade")
        self.assertEqual(states["free"]["action_kind"], "portal")
        self.assertEqual(states["premium"]["action_label"], "Manage Subscription")
        self.assertEqual(states["premium"]["action_kind"], "portal")
        self.assertEqual(states["premium"]["note"], "")
        self.assertEqual(states["mentorship"]["action_label"], "Manage Subscription")
        self.assertEqual(states["mentorship"]["action_kind"], "portal")
        self.assertIn("after your current term ends", states["mentorship"]["note"])

    def test_premium_member_sees_lower_paid_tiers_as_management(self):
        user = self._user("premium-pricing@test.com", self.premium, "sub_premium")
        states, _response = self._pricing_states(user)

        self.assertEqual(states["premium"]["badge"], "Current plan")
        self.assertEqual(states["premium"]["action_kind"], "disabled")
        self.assertEqual(states["main"]["action_label"], "Downgrade")
        self.assertEqual(states["main"]["action_kind"], "portal")
        self.assertEqual(states["main"]["note"], "")
        self.assertEqual(states["mentorship"]["action_label"], "Manage Subscription")
        self.assertEqual(states["mentorship"]["action_kind"], "portal")
        self.assertIn("after your current term ends", states["mentorship"]["note"])

    def test_pending_cancellation_shows_access_ending_without_join_prompts(self):
        user = self._user(
            "canceling-pricing@test.com",
            self.main,
            "sub_canceling",
            self.free,
        )
        set_membership(
            user,
            billing_period_end=datetime(2026, 6, 15, 12, 0, tzinfo=dt_timezone.utc),
        )
        states, response = self._pricing_states(user)

        self.assertEqual(states["main"]["badge"], "Access ending")
        self.assertIn("Access ends on June 15, 2026", states["main"]["note"])
        self.assertEqual(states["free"]["badge"], "Included")
        for slug in ("main", "premium", "mentorship"):
            self.assertEqual(states[slug]["action_kind"], "portal")
            self.assertNotEqual(states[slug]["action_label"], "Join")
        self.assertContains(response, "Access ending")
        # Issue #968: no dead paid-downgrade UI for a cancelling member.
        self.assertNotContains(response, "Scheduled change")

    def test_temporary_override_distinguishes_base_from_override(self):
        user = self._user("override-pricing@test.com", self.main, "sub_main_ov")
        TierOverride.objects.create(
            user=user,
            original_tier=self.main,
            override_tier=self.premium,
            expires_at=timezone.now() + timedelta(days=14),
        )

        states, response = self._pricing_states(user)

        self.assertEqual(states["main"]["badge"], "Current plan")
        self.assertIn("Base subscription", states["main"]["note"])
        self.assertEqual(states["premium"]["badge"], "Temporary access")
        self.assertEqual(states["premium"]["action_kind"], "portal")
        self.assertEqual(states["mentorship"]["action_kind"], "portal")
        self.assertTrue(response.context["is_paid_member"])
        self.assertContains(response, "Temporary access")

    def test_free_member_with_override_is_not_paid_for_subscription_state(self):
        user = self._user("free-override-pricing@test.com", self.free)
        TierOverride.objects.create(
            user=user,
            original_tier=self.free,
            override_tier=self.premium,
            expires_at=timezone.now() + timedelta(days=14),
        )

        states, response = self._pricing_states(user)

        self.assertFalse(response.context["is_paid_member"])
        self.assertEqual(states["free"]["badge"], "")
        self.assertEqual(states["free"]["note"], "")
        self.assertEqual(states["premium"]["badge"], "Temporary access")

    def test_stale_subscription_uses_safe_management_for_paid_tiers(self):
        user = self._user("stale-pricing@test.com", self.free, "sub_stale")
        set_membership(user, tier=None)

        states, response = self._pricing_states(user)

        for slug in ("main", "premium", "mentorship"):
            self.assertEqual(states[slug]["action_label"], "Manage Subscription")
            self.assertEqual(states[slug]["action_kind"], "portal")
        self.assertNotContains(response, ">Join</a>")
        self.assertContains(response, "Your subscription needs review")
