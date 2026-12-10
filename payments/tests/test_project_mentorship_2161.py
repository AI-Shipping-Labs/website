"""Tests for Project Mentorship tier, cap, checkout guards, and billing (#2161)."""

from datetime import timedelta
from io import StringIO
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from integrations.config import clear_config_cache
from integrations.models import IntegrationSetting
from payments.models import CheckoutAccountBinding, Tier, TierOverride
from payments.services.mentorship_cap import get_mentorship_cap_status
from payments.services.subscription_reconciliation import _PAID_TIER_SLUGS
from payments.services.tier_resolution import resolve_subscription_tier
from payments.stripe_links import get_stripe_payment_links
from tests.fixtures import TierSetupMixin, create_user_with_membership

User = get_user_model()

TEST_LINKS = {
    "main": {
        "monthly": "https://buy.stripe.com/test_main_m",
        "annual": "https://buy.stripe.com/test_main_y",
    },
    "premium": {
        "monthly": "https://buy.stripe.com/test_prem_m",
        "annual": "https://buy.stripe.com/test_prem_y",
    },
    "mentorship": {
        "monthly": "https://buy.stripe.com/test_mentorship_m",
    },
}


@override_settings(STRIPE_PAYMENT_LINKS=TEST_LINKS)
class ProjectMentorshipCapAndCheckoutTest(TierSetupMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.mentorship_tier = Tier.objects.get(slug="mentorship")

    def setUp(self):
        clear_config_cache()

    def tearDown(self):
        IntegrationSetting.objects.filter(
            key__in=["PROJECT_MENTORSHIP_CAP", "STRIPE_PAYMENT_LINKS"],
        ).delete()
        clear_config_cache()

    def test_cap_defaults_to_five_and_counts_memberships_and_overrides(self):
        status = get_mentorship_cap_status()
        self.assertEqual(status["capacity"], 5)
        self.assertEqual(status["active_count"], 0)
        self.assertEqual(status["remaining"], 5)
        self.assertFalse(status["is_full"])

        u1 = create_user_with_membership(
            email="m1@test.com",
            password="pw",
            tier=self.mentorship_tier,
            subscription_id="sub_m1",
        )
        u2 = User.objects.create_user(email="m2@test.com", password="pw")
        TierOverride.objects.create(
            user=u2,
            original_tier=self.free_tier,
            override_tier=self.mentorship_tier,
            expires_at=timezone.now() + timedelta(days=7),
            is_active=True,
        )
        # Same user with both membership and override is counted once.
        TierOverride.objects.create(
            user=u1,
            original_tier=self.free_tier,
            override_tier=self.mentorship_tier,
            expires_at=timezone.now() + timedelta(days=7),
            is_active=True,
        )

        status = get_mentorship_cap_status()
        self.assertEqual(status["active_count"], 2)
        self.assertEqual(status["remaining"], 3)
        self.assertFalse(status["is_full"])

    def test_configurable_cap_via_integration_setting(self):
        IntegrationSetting.objects.create(
            key="PROJECT_MENTORSHIP_CAP",
            value="2",
            group="stripe",
        )
        clear_config_cache()
        for idx in range(2):
            create_user_with_membership(
                email=f"cap-{idx}@test.com",
                password="pw",
                tier=self.mentorship_tier,
                subscription_id=f"sub_cap_{idx}",
            )

        status = get_mentorship_cap_status()
        self.assertEqual(status["capacity"], 2)
        self.assertEqual(status["remaining"], 0)
        self.assertTrue(status["is_full"])

    def test_rejects_basic_and_mentorship_annual_checkouts(self):
        free_user = User.objects.create_user(email="free@test.com", password="pw")
        self.client.force_login(free_user)

        for path, expected_code in (
            ("/payments/checkout/basic/monthly", "tier_unavailable"),
            ("/payments/checkout/basic/annual", "tier_unavailable"),
            ("/payments/checkout/mentorship/annual", "invalid_interval"),
        ):
            with self.subTest(path=path):
                response = self.client.post(path)
                self.assertEqual(response.status_code, 302)
                self.assertIn(f"checkout_error={expected_code}", response["Location"])
        self.assertFalse(CheckoutAccountBinding.objects.exists())

    def test_free_user_can_start_mentorship_monthly_checkout_under_cap(self):
        free_user = User.objects.create_user(email="free2@test.com", password="pw")
        self.client.force_login(free_user)

        response = self.client.post("/payments/checkout/mentorship/monthly")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            response["Location"].startswith("https://buy.stripe.com/test_mentorship_m"),
        )
        query = parse_qs(urlparse(response["Location"]).query)
        self.assertIn("client_reference_id", query)
        self.assertEqual(query["locked_prefilled_email"], ["free2@test.com"])
        binding = CheckoutAccountBinding.objects.get()
        self.assertEqual(binding.tier, self.mentorship_tier)
        self.assertEqual(binding.billing_period, "monthly")

    def test_rejects_mentorship_checkout_when_cap_is_full(self):
        for idx in range(5):
            create_user_with_membership(
                email=f"full-{idx}@test.com",
                password="pw",
                tier=self.mentorship_tier,
                subscription_id=f"sub_full_{idx}",
            )
        free_user = User.objects.create_user(email="late@test.com", password="pw")
        self.client.force_login(free_user)

        response = self.client.post("/payments/checkout/mentorship/monthly")
        self.assertEqual(response.status_code, 302)
        self.assertIn("checkout_error=mentorship_full", response["Location"])
        self.assertFalse(CheckoutAccountBinding.objects.exists())

        pricing = self.client.get("/membership")
        self.assertContains(pricing, "Full (5/5 places taken)")
        self.assertNotContains(pricing, "/payments/checkout/mentorship/monthly")

    def test_paid_member_cannot_double_checkout_and_sees_portal_upgrade(self):
        paid_user = create_user_with_membership(
            email="paid-main@test.com",
            password="pw",
            tier=self.main_tier,
            subscription_id="sub_main_active",
        )
        self.client.force_login(paid_user)

        pricing = self.client.get("/membership")
        mentorship_item = next(
            item
            for item in pricing.context["tiers_data"]
            if item["tier"].slug == "mentorship"
        )
        self.assertEqual(mentorship_item["state"]["action_kind"], "portal")
        self.assertEqual(
            mentorship_item["state"]["action_label"],
            "Manage Subscription",
        )

        response = self.client.post("/payments/checkout/mentorship/monthly")
        self.assertEqual(response.status_code, 302)
        self.assertIn("checkout_error=existing_subscription", response["Location"])
        self.assertFalse(CheckoutAccountBinding.objects.exists())

    def test_paid_member_sees_full_disabled_when_cap_is_reached(self):
        for idx in range(5):
            create_user_with_membership(
                email=f"cap-paid-{idx}@test.com",
                password="pw",
                tier=self.mentorship_tier,
                subscription_id=f"sub_cap_paid_{idx}",
            )
        paid_user = create_user_with_membership(
            email="main-blocked@test.com",
            password="pw",
            tier=self.main_tier,
            subscription_id="sub_main_blocked",
        )
        self.client.force_login(paid_user)

        pricing = self.client.get("/membership")
        mentorship_item = next(
            item
            for item in pricing.context["tiers_data"]
            if item["tier"].slug == "mentorship"
        )
        self.assertEqual(mentorship_item["state"]["action_kind"], "disabled")
        self.assertEqual(
            mentorship_item["state"]["action_label"],
            "Full (5/5 places taken)",
        )


class ProjectMentorshipResolutionAndSyncTest(TierSetupMixin, TestCase):
    def test_resolve_subscription_tier_supports_mentorship_and_basic(self):
        mentorship_tier = Tier.objects.get(slug="mentorship")
        sub_by_meta = {
            "items": {
                "data": [
                    {
                        "price": {
                            "id": "price_m_meta",
                            "unit_amount": 30000,
                            "recurring": {"interval": "month"},
                            "metadata": {"tier_slug": "mentorship"},
                        }
                    }
                ]
            }
        }
        self.assertEqual(
            resolve_subscription_tier(sub_by_meta, "price_m_meta", {}),
            mentorship_tier,
        )

        sub_by_amount = {
            "items": {
                "data": [
                    {
                        "price": {
                            "id": "price_m_amt",
                            "unit_amount": 30000,
                            "recurring": {"interval": "month"},
                            "metadata": {},
                        }
                    }
                ]
            }
        }
        self.assertEqual(
            resolve_subscription_tier(sub_by_amount, "price_m_amt", {}),
            mentorship_tier,
        )

        sub_basic = {
            "items": {
                "data": [
                    {
                        "price": {
                            "id": "price_basic_amt",
                            "unit_amount": 2000,
                            "recurring": {"interval": "month"},
                            "metadata": {},
                        }
                    }
                ]
            }
        }
        Tier.objects.filter(slug="basic").update(price_eur_month=20)
        self.assertEqual(
            resolve_subscription_tier(sub_basic, "price_basic_amt", {}),
            self.basic_tier,
        )

    def test_reconciliation_includes_mentorship_and_basic(self):
        self.assertIn("mentorship", _PAID_TIER_SLUGS)
        self.assertIn("basic", _PAID_TIER_SLUGS)

    def test_stripe_links_accepts_monthly_only_mentorship_and_optional_basic(self):
        clear_config_cache()
        with override_settings(STRIPE_PAYMENT_LINKS=TEST_LINKS):
            resolved = get_stripe_payment_links()
        self.assertEqual(resolved, TEST_LINKS)

    def test_stripe_create_products_skips_monthly_only_mentorship_when_done(self):
        Tier.objects.filter(slug="basic").update(
            stripe_price_id_monthly="price_b_m",
            stripe_price_id_yearly="price_b_y",
        )
        Tier.objects.filter(slug="main").update(
            stripe_price_id_monthly="price_m_m",
            stripe_price_id_yearly="price_m_y",
        )
        Tier.objects.filter(slug="premium").update(
            stripe_price_id_monthly="price_p_m",
            stripe_price_id_yearly="price_p_y",
        )
        Tier.objects.filter(slug="mentorship").update(
            stripe_price_id_monthly="price_ment_m",
            stripe_price_id_yearly="",
        )
        mock_client = MagicMock()
        with (
            patch(
                "payments.management.commands.stripe_create_products.get_config",
                return_value="sk_test_123",
            ),
            patch(
                "payments.management.commands.stripe_create_products.stripe.StripeClient",
                return_value=mock_client,
            ),
        ):
            out = StringIO()
            call_command("stripe_create_products", stdout=out)
        mock_client.products.create.assert_not_called()
        self.assertIn("Project Mentorship: already has price IDs, skipping", out.getvalue())
