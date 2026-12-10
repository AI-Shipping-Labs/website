"""Tests for Project Mentorship shared cap, VAT-inclusive intervals, and gated flows (#2161)."""

from datetime import timedelta
from io import StringIO
from unittest.mock import MagicMock, patch

import stripe
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from integrations.config import clear_config_cache
from integrations.models import IntegrationSetting
from payments.models import CheckoutAccountBinding, Membership, Tier, TierOverride
from payments.services import handle_checkout_expired
from payments.services.mentorship_cap import get_mentorship_cap_status
from payments.services.mentorship_checkout import create_mentorship_checkout_session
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
}


@override_settings(STRIPE_PAYMENT_LINKS=TEST_LINKS)
class ProjectMentorshipCapAndCheckoutTest(TierSetupMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.mentorship_tier = Tier.objects.get(slug="mentorship")
        Tier.objects.filter(pk=cls.mentorship_tier.pk).update(
            price_eur_month=300,
            price_eur_year=3000,
            stripe_price_id_monthly="price_ment_m_live",
            stripe_price_id_yearly="price_ment_y_live",
        )
        cls.mentorship_tier.refresh_from_db()

    def setUp(self):
        clear_config_cache()
        IntegrationSetting.objects.update_or_create(
            key="STRIPE_SECRET_KEY",
            defaults={"value": "sk_test_mentorship", "group": "stripe"},
        )
        clear_config_cache()

    def tearDown(self):
        IntegrationSetting.objects.filter(
            key__in=[
                "PROJECT_MENTORSHIP_CAP",
                "STRIPE_PAYMENT_LINKS",
                "STRIPE_SECRET_KEY",
                "STRIPE_DASHBOARD_ACCOUNT_ID",
            ],
        ).delete()
        clear_config_cache()

    def test_cap_defaults_to_five_and_counts_memberships_overrides_and_holds(self):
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
        u3 = User.objects.create_user(email="m3@test.com", password="pw")
        CheckoutAccountBinding.issue(
            user=u3,
            tier=self.mentorship_tier,
            billing_period="annual",
            expires_at=timezone.now() + timedelta(minutes=25),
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
        self.assertEqual(status["active_count"], 3)
        self.assertEqual(status["active_hold_count"], 1)
        self.assertEqual(status["remaining"], 2)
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

    def test_rejects_basic_checkouts(self):
        free_user = User.objects.create_user(email="free@test.com", password="pw")
        self.client.force_login(free_user)

        for path in (
            "/payments/checkout/basic/monthly",
            "/payments/checkout/basic/annual",
        ):
            with self.subTest(path=path):
                response = self.client.post(path)
                self.assertEqual(response.status_code, 302)
                self.assertIn("checkout_error=tier_unavailable", response["Location"])
        self.assertFalse(CheckoutAccountBinding.objects.exists())

    def test_free_user_starts_gated_checkout_session_for_monthly_and_annual(self):
        for period, expected_price in (
            ("monthly", "price_ment_m_live"),
            ("annual", "price_ment_y_live"),
        ):
            with self.subTest(period=period):
                user = User.objects.create_user(
                    email=f"free-{period}@test.com",
                    password="pw",
                )
                self.client.force_login(user)
                mock_client = MagicMock()
                mock_client.checkout.sessions.create.return_value = {
                    "id": f"cs_test_{period}",
                    "url": f"https://checkout.stripe.com/c/pay/cs_test_{period}",
                }
                with patch(
                    "payments.services.mentorship_checkout._get_stripe_client",
                    return_value=mock_client,
                ):
                    response = self.client.post(
                        f"/payments/checkout/mentorship/{period}",
                    )
                self.assertEqual(response.status_code, 302)
                self.assertEqual(
                    response["Location"],
                    f"https://checkout.stripe.com/c/pay/cs_test_{period}",
                )
                stripe_call = mock_client.checkout.sessions.create.call_args.kwargs
                self.assertEqual(stripe_call["options"]["stripe_version"], "2026-11-18.endive")
                params = stripe_call["params"]
                self.assertEqual(params["mode"], "subscription")
                self.assertEqual(
                    params["line_items"],
                    [{"price": expected_price, "quantity": 1}],
                )
                self.assertEqual(params["automatic_tax"], {"enabled": True})
                self.assertEqual(params["tax_id_collection"], {"enabled": True})
                self.assertEqual(params["billing_address_collection"], "required")
                self.assertEqual(params["adaptive_pricing"], {"enabled": False})
                self.assertEqual(params["allowed_payment_method_types"], ["card"])
                self.assertFalse(params["allow_promotion_codes"])
                self.assertEqual(params["customer_email"], f"free-{period}@test.com")
                self.assertTrue(params["client_reference_id"].startswith("aisl_cb_"))
                binding = CheckoutAccountBinding.objects.get(user=user)
                self.assertEqual(params["expires_at"], binding.expires_at.timestamp())
                self.assertGreaterEqual(
                    binding.expires_at - binding.created_at,
                    timedelta(minutes=34),
                )

        # Both monthly and annual holds count against one shared cap.
        cap = get_mentorship_cap_status()
        self.assertEqual(cap["active_count"], 2)
        self.assertEqual(cap["remaining"], 3)

    def test_checkout_can_update_existing_stripe_customers_business_details(self):
        user = create_user_with_membership(
            email="returning-member@test.com",
            password="pw",
            tier=self.free_tier,
            stripe_customer_id="cus_mentorship_returning",
        )
        self.client.force_login(user)

        with patch("payments.services.mentorship_checkout._get_stripe_client") as get_client:
            create_session = get_client.return_value.checkout.sessions.create
            create_session.return_value = {
                "id": "cs_test_returning",
                "url": "https://checkout.stripe.com/c/pay/cs_test_returning",
            }
            response = self.client.post("/payments/checkout/mentorship/monthly")

        self.assertRedirects(
            response,
            "https://checkout.stripe.com/c/pay/cs_test_returning",
            fetch_redirect_response=False,
        )
        params = create_session.call_args.kwargs["params"]
        self.assertEqual(params["customer"], "cus_mentorship_returning")
        self.assertEqual(params["customer_update"], {"address": "auto", "name": "auto"})
        self.assertEqual(params["tax_id_collection"], {"enabled": True})
        self.assertNotIn("customer_email", params)

    @patch("payments.services.mentorship_checkout._get_stripe_client")
    def test_open_monthly_checkout_blocks_a_second_checkout(self, get_client):
        user = User.objects.create_user(email="already-started@test.com", password="pw")
        binding, _reference = CheckoutAccountBinding.issue(
            user=user,
            tier=self.mentorship_tier,
            billing_period=CheckoutAccountBinding.PERIOD_MONTHLY,
            expires_at=timezone.now() + timedelta(minutes=25),
        )
        self.client.force_login(user)

        for interval in ("monthly", "annual"):
            with self.subTest(interval=interval):
                response = self.client.post(
                    f"/payments/checkout/mentorship/{interval}",
                    follow=True,
                )
                self.assertContains(
                    response,
                    "Complete it in the original Stripe window",
                )

        get_client.assert_not_called()
        binding.refresh_from_db()
        self.assertIsNone(binding.revoked_at)
        self.assertEqual(CheckoutAccountBinding.objects.filter(user=user).count(), 1)
        self.assertEqual(get_mentorship_cap_status()["active_count"], 1)

    @patch("payments.services.mentorship_checkout._get_stripe_client")
    def test_checkout_rechecks_membership_after_the_view_loaded_it(self, get_client):
        user = User.objects.create_user(email="just-subscribed@test.com", password="pw")
        stale_membership = Membership.for_user(user)
        Membership.objects.filter(pk=stale_membership.pk).update(
            tier=self.mentorship_tier,
            subscription_id="sub_recently_fulfilled",
        )

        result = create_mentorship_checkout_session(
            user=user,
            membership=stale_membership,
            billing_period=CheckoutAccountBinding.PERIOD_ANNUAL,
            success_url="https://aishippinglabs.com/account/",
            cancel_url="https://aishippinglabs.com/membership",
        )

        self.assertEqual(result.error_code, "existing_subscription")
        get_client.assert_not_called()
        self.assertFalse(CheckoutAccountBinding.objects.filter(user=user).exists())

    def test_shared_cap_blocks_annual_when_monthly_holds_fill_cap(self):
        for idx in range(4):
            create_user_with_membership(
                email=f"m-member-{idx}@test.com",
                password="pw",
                tier=self.mentorship_tier,
                subscription_id=f"sub_m_member_{idx}",
            )
        holder = User.objects.create_user(email="holder@test.com", password="pw")
        CheckoutAccountBinding.issue(
            user=holder,
            tier=self.mentorship_tier,
            billing_period="monthly",
            expires_at=timezone.now() + timedelta(minutes=20),
        )

        late_annual_user = User.objects.create_user(
            email="late-annual@test.com",
            password="pw",
        )
        self.client.force_login(late_annual_user)
        response = self.client.post("/payments/checkout/mentorship/annual")
        self.assertEqual(response.status_code, 302)
        self.assertIn("checkout_error=mentorship_full", response["Location"])

    def test_checkout_expired_webhook_releases_hold(self):
        holder = User.objects.create_user(email="expiring@test.com", password="pw")
        binding, reference = CheckoutAccountBinding.issue(
            user=holder,
            tier=self.mentorship_tier,
            billing_period="monthly",
            expires_at=timezone.now() + timedelta(minutes=25),
        )
        self.assertEqual(get_mentorship_cap_status()["active_count"], 1)

        handle_checkout_expired({"client_reference_id": reference})
        binding.refresh_from_db()
        self.assertIsNotNone(binding.revoked_at)
        self.assertEqual(get_mentorship_cap_status()["active_count"], 0)

    def test_stripe_error_rolls_back_hold(self):
        free_user = User.objects.create_user(email="err@test.com", password="pw")
        self.client.force_login(free_user)
        mock_client = MagicMock()
        mock_client.checkout.sessions.create.side_effect = stripe.APIConnectionError(
            "network down"
        )
        with patch(
            "payments.services.mentorship_checkout._get_stripe_client",
            return_value=mock_client,
        ):
            response = self.client.post("/payments/checkout/mentorship/monthly")
        self.assertEqual(response.status_code, 302)
        self.assertIn("checkout_error=temporarily_unavailable", response["Location"])
        self.assertFalse(CheckoutAccountBinding.objects.exists())

    def test_anonymous_visitor_never_receives_static_stripe_link_for_mentorship(self):
        pricing = self.client.get("/membership")
        mentorship_item = next(
            item
            for item in pricing.context["tiers_data"]
            if item["tier"].slug == "mentorship"
        )
        self.assertNotIn("buy.stripe.com", mentorship_item["payment_link_monthly"])
        self.assertNotIn("buy.stripe.com", mentorship_item["payment_link_annual"])
        self.assertContains(pricing, "VAT included")

    def test_paid_member_sees_portal_and_is_blocked_from_duplicate_checkout(self):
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
        self.assertIn(
            "after your current term ends",
            mentorship_item["state"]["note"],
        )

        # Direct new-checkout POST is blocked for both intervals to keep one active contract.
        for period in ("monthly", "annual"):
            response = self.client.post(f"/payments/checkout/mentorship/{period}")
            self.assertEqual(response.status_code, 302)
            self.assertIn("checkout_error=existing_subscription", response["Location"])

        # In-place upgrade route does not exist and never mutates the subscription.
        self.assertEqual(
            self.client.get("/payments/mentorship/upgrade/annual").status_code,
            404,
        )
        self.assertEqual(
            self.client.post("/payments/mentorship/upgrade/annual").status_code,
            404,
        )
        paid_user.membership.refresh_from_db()
        self.assertEqual(paid_user.membership.tier, self.main_tier)

    def test_paid_member_sees_full_when_cap_is_reached(self):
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

        resp = self.client.post("/payments/checkout/mentorship/monthly")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("checkout_error=existing_subscription", resp["Location"])


class ProjectMentorshipResolutionAndSyncTest(TierSetupMixin, TestCase):
    def tearDown(self):
        IntegrationSetting.objects.filter(
            key__in=["STRIPE_SECRET_KEY", "STRIPE_DASHBOARD_ACCOUNT_ID"],
        ).delete()
        clear_config_cache()

    def test_resolve_subscription_tier_supports_mentorship_monthly_annual_and_basic(self):
        mentorship_tier = Tier.objects.get(slug="mentorship")
        Tier.objects.filter(pk=mentorship_tier.pk).update(
            price_eur_month=300,
            price_eur_year=3000,
        )
        sub_monthly = {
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
            resolve_subscription_tier(sub_monthly, "price_m_amt", {}),
            mentorship_tier,
        )

        sub_yearly = {
            "items": {
                "data": [
                    {
                        "price": {
                            "id": "price_y_amt",
                            "unit_amount": 300000,
                            "recurring": {"interval": "year"},
                            "metadata": {},
                        }
                    }
                ]
            }
        }
        self.assertEqual(
            resolve_subscription_tier(sub_yearly, "price_y_amt", {}),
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

    def test_stripe_links_does_not_require_mentorship_or_basic(self):
        clear_config_cache()
        with override_settings(STRIPE_PAYMENT_LINKS=TEST_LINKS):
            resolved = get_stripe_payment_links()
        self.assertEqual(resolved, TEST_LINKS)

    def test_stripe_create_products_sets_inclusive_tax_and_verifies_account(self):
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
            price_eur_month=300,
            price_eur_year=3000,
            stripe_price_id_monthly="",
            stripe_price_id_yearly="",
        )
        mock_client = MagicMock()
        mock_client.accounts.retrieve.return_value = {"id": "acct_aisl_live"}
        mock_client.products.create.return_value = MagicMock(id="prod_ment_live")
        mock_client.prices.create.side_effect = [
            MagicMock(id="price_ment_m"),
            MagicMock(id="price_ment_y"),
        ]

        def fake_config(key, default=""):
            if key == "STRIPE_SECRET_KEY":
                return "sk_test_123"
            if key == "STRIPE_DASHBOARD_ACCOUNT_ID":
                return "acct_aisl_live"
            return default

        with (
            patch(
                "payments.management.commands.stripe_create_products.get_config",
                side_effect=fake_config,
            ),
            patch(
                "payments.management.commands.stripe_create_products.stripe.StripeClient",
                return_value=mock_client,
            ),
        ):
            out = StringIO()
            call_command("stripe_create_products", stdout=out)

        self.assertEqual(mock_client.prices.create.call_count, 2)
        monthly_params = mock_client.prices.create.call_args_list[0].kwargs["params"]
        yearly_params = mock_client.prices.create.call_args_list[1].kwargs["params"]
        self.assertEqual(monthly_params["unit_amount"], 30000)
        self.assertEqual(monthly_params["tax_behavior"], "inclusive")
        self.assertEqual(yearly_params["unit_amount"], 300000)
        self.assertEqual(yearly_params["tax_behavior"], "inclusive")

    def test_verify_mentorship_stripe_validates_account_and_tax_inclusive_preview(self):
        Tier.objects.filter(slug="mentorship").update(
            price_eur_month=300,
            price_eur_year=3000,
            stripe_price_id_monthly="price_ment_m",
            stripe_price_id_yearly="price_ment_y",
        )
        mock_client = MagicMock()
        mock_client.accounts.retrieve.return_value = {"id": "acct_aisl_live"}
        mock_client.prices.retrieve.side_effect = [
            {
                "id": "price_ment_m",
                "active": True,
                "currency": "eur",
                "unit_amount": 30000,
                "recurring": {"interval": "month"},
                "tax_behavior": "inclusive",
                "metadata": {"tier_slug": "mentorship"},
            },
            {
                "id": "price_ment_y",
                "active": True,
                "currency": "eur",
                "unit_amount": 300000,
                "recurring": {"interval": "year"},
                "tax_behavior": "inclusive",
                "metadata": {"tier_slug": "mentorship"},
            },
        ]
        mock_client.invoices.create_preview.side_effect = [
            {"total": 30000},
            {"total": 300000},
        ]

        def fake_config(key, default=""):
            if key == "STRIPE_SECRET_KEY":
                return "sk_test_123"
            if key == "STRIPE_DASHBOARD_ACCOUNT_ID":
                return "acct_aisl_live"
            return default

        with (
            patch(
                "payments.management.commands.verify_mentorship_stripe.get_config",
                side_effect=fake_config,
            ),
            patch(
                "payments.management.commands.verify_mentorship_stripe.stripe.StripeClient",
                return_value=mock_client,
            ),
        ):
            out = StringIO()
            call_command("verify_mentorship_stripe", stdout=out)
        self.assertIn("All Project Mentorship Stripe checks passed.", out.getvalue())

    def test_verify_mentorship_stripe_fails_when_vat_added_on_top(self):
        Tier.objects.filter(slug="mentorship").update(
            price_eur_month=300,
            price_eur_year=3000,
            stripe_price_id_monthly="price_ment_m",
            stripe_price_id_yearly="price_ment_y",
        )
        mock_client = MagicMock()
        mock_client.accounts.retrieve.return_value = {"id": "acct_aisl_live"}
        mock_client.prices.retrieve.return_value = {
            "id": "price_ment_m",
            "active": True,
            "currency": "eur",
            "unit_amount": 30000,
            "recurring": {"interval": "month"},
            "tax_behavior": "inclusive",
            "metadata": {"tier_slug": "mentorship"},
        }
        mock_client.invoices.create_preview.return_value = {"total": 35700}

        def fake_config(key, default=""):
            if key == "STRIPE_SECRET_KEY":
                return "sk_test_123"
            if key == "STRIPE_DASHBOARD_ACCOUNT_ID":
                return "acct_aisl_live"
            return default

        with (
            patch(
                "payments.management.commands.verify_mentorship_stripe.get_config",
                side_effect=fake_config,
            ),
            patch(
                "payments.management.commands.verify_mentorship_stripe.stripe.StripeClient",
                return_value=mock_client,
            ),
            self.assertRaises(CommandError),
        ):
            call_command("verify_mentorship_stripe")
