"""Tests for Project Mentorship Payment Links, shared cap, and webhook fulfillment (#2161)."""

import json
from datetime import timedelta
from io import StringIO
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings
from django.utils import timezone

from integrations.config import clear_config_cache
from integrations.models import IntegrationSetting
from payments.models import (
    CHECKOUT_BINDING_PREFIX,
    CheckoutAccountBinding,
    CheckoutFulfillment,
    PaymentAccountMismatch,
    Tier,
    TierOverride,
)
from payments.services import (
    handle_checkout_async_payment_succeeded,
    handle_checkout_completed,
)
from payments.services.mentorship_cap import get_mentorship_cap_status
from payments.services.subscription_reconciliation import _PAID_TIER_SLUGS
from payments.services.tier_resolution import resolve_subscription_tier
from payments.stripe_links import get_stripe_payment_links
from tests.fixtures import TierSetupMixin, create_user_with_membership

User = get_user_model()

BASE_LINKS = {
    "main": {
        "monthly": "https://buy.stripe.com/test_main_m",
        "annual": "https://buy.stripe.com/test_main_y",
    },
    "premium": {
        "monthly": "https://buy.stripe.com/test_prem_m",
        "annual": "https://buy.stripe.com/test_prem_y",
    },
}
RUNTIME_LINKS_WITH_MENTORSHIP = {
    **BASE_LINKS,
    "mentorship": {
        "monthly": "https://buy.stripe.com/test_ment_m",
        "annual": "https://buy.stripe.com/test_ment_y",
    },
}


def _find_tier_entry(items, slug):
    for item in items:
        tier_obj = item.get("tier")
        if tier_obj is not None and tier_obj.slug == slug:
            return item
        if item.get("stripe_key") == slug:
            return item
    raise AssertionError(f"Tier {slug!r} not found")


@override_settings(STRIPE_PAYMENT_LINKS=BASE_LINKS)
class ProjectMentorshipCapAndPaymentLinkTest(TierSetupMixin, TestCase):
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
            key="STRIPE_PAYMENT_LINKS",
            defaults={
                "value": json.dumps(RUNTIME_LINKS_WITH_MENTORSHIP),
                "group": "stripe",
            },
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

    def test_cap_defaults_to_five_and_ignores_open_bindings(self):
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
        # Unfulfilled binding from an open Payment Link does not consume a place.
        u3 = User.objects.create_user(email="m3@test.com", password="pw")
        CheckoutAccountBinding.issue(
            user=u3,
            tier=self.mentorship_tier,
            billing_period="annual",
            expires_at=timezone.now() + timedelta(minutes=120),
        )

        status = get_mentorship_cap_status()
        self.assertEqual(status["capacity"], 5)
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

    def test_missing_mentorship_payment_link_returns_tier_unavailable(self):
        IntegrationSetting.objects.filter(key="STRIPE_PAYMENT_LINKS").delete()
        clear_config_cache()
        free_user = User.objects.create_user(email="nolink@test.com", password="pw")
        self.client.force_login(free_user)

        for period in ("monthly", "annual"):
            with self.subTest(period=period):
                response = self.client.post(f"/payments/checkout/mentorship/{period}")
                self.assertEqual(response.status_code, 302)
                self.assertIn("checkout_error=tier_unavailable", response["Location"])
        self.assertFalse(CheckoutAccountBinding.objects.exists())

    def test_free_user_redirects_to_signed_payment_link_for_each_interval_and_can_retry(self):
        user = User.objects.create_user(email="free-mentorship@test.com", password="pw")
        self.client.force_login(user)

        for period, expected_base in (
            ("monthly", "https://buy.stripe.com/test_ment_m"),
            ("annual", "https://buy.stripe.com/test_ment_y"),
            ("monthly", "https://buy.stripe.com/test_ment_m"),
        ):
            response = self.client.post(f"/payments/checkout/mentorship/{period}")
            self.assertEqual(response.status_code, 302)
            parsed = urlparse(response["Location"])
            self.assertEqual(f"{parsed.scheme}://{parsed.netloc}{parsed.path}", expected_base)
            query = parse_qs(parsed.query)
            reference = query["client_reference_id"][0]
            self.assertTrue(reference.startswith(CHECKOUT_BINDING_PREFIX))
            self.assertEqual(query["locked_prefilled_email"], [user.email])
            binding = CheckoutAccountBinding.from_reference(reference)
            self.assertIsNotNone(binding)
            self.assertEqual(binding.user, user)
            self.assertEqual(binding.tier, self.mentorship_tier)
            self.assertEqual(binding.billing_period, period)

        self.assertEqual(CheckoutAccountBinding.objects.filter(user=user).count(), 3)
        self.assertEqual(get_mentorship_cap_status()["active_count"], 0)

    def test_shared_cap_blocks_monthly_and_annual_when_five_places_taken(self):
        for idx in range(4):
            create_user_with_membership(
                email=f"m-member-{idx}@test.com",
                password="pw",
                tier=self.mentorship_tier,
                subscription_id=f"sub_m_member_{idx}",
            )
        override_holder = User.objects.create_user(email="override5@test.com", password="pw")
        TierOverride.objects.create(
            user=override_holder,
            original_tier=self.free_tier,
            override_tier=self.mentorship_tier,
            expires_at=timezone.now() + timedelta(days=14),
            is_active=True,
        )

        sixth_user = User.objects.create_user(email="sixth@test.com", password="pw")
        self.client.force_login(sixth_user)
        for period in ("monthly", "annual"):
            with self.subTest(period=period):
                response = self.client.post(f"/payments/checkout/mentorship/{period}")
                self.assertEqual(response.status_code, 302)
                self.assertIn("checkout_error=mentorship_full", response["Location"])
        self.assertFalse(CheckoutAccountBinding.objects.filter(user=sixth_user).exists())

        # The courtesy-override holder already occupies place 5 and is not self-blocked.
        self.client.force_login(override_holder)
        own_resp = self.client.post("/payments/checkout/mentorship/annual")
        self.assertEqual(own_resp.status_code, 302)
        self.assertTrue(
            own_resp["Location"].startswith("https://buy.stripe.com/test_ment_y?")
        )

    def test_anonymous_public_cta_preserves_registration_vat_and_prices(self):
        pricing = self.client.get("/membership")
        mentorship_item = _find_tier_entry(pricing.context["tiers_data"], "mentorship")
        self.assertNotIn("buy.stripe.com", mentorship_item["payment_link_monthly"])
        self.assertNotIn("buy.stripe.com", mentorship_item["payment_link_annual"])
        self.assertIn("/accounts/register/", mentorship_item["payment_link_monthly"])
        self.assertIn("/accounts/register/", mentorship_item["payment_link_annual"])
        self.assertContains(pricing, "VAT included")
        self.assertContains(pricing, "&euro;300")
        self.assertContains(pricing, 'data-annual="3000"')

        home = self.client.get("/")
        home_mentorship = _find_tier_entry(home.context["tiers"], "mentorship")
        self.assertNotIn("buy.stripe.com", home_mentorship["payment_link_monthly"])
        self.assertNotIn("buy.stripe.com", home_mentorship["payment_link_annual"])

    def test_paid_member_sees_portal_and_is_blocked_from_duplicate_checkout(self):
        paid_user = create_user_with_membership(
            email="paid-main@test.com",
            password="pw",
            tier=self.main_tier,
            subscription_id="sub_main_active",
        )
        self.client.force_login(paid_user)

        pricing = self.client.get("/membership")
        mentorship_item = _find_tier_entry(pricing.context["tiers_data"], "mentorship")
        self.assertEqual(mentorship_item["state"]["action_kind"], "portal")
        self.assertEqual(mentorship_item["state"]["action_label"], "Manage Subscription")
        self.assertIn("after your current term ends", mentorship_item["state"]["note"])

        for period in ("monthly", "annual"):
            response = self.client.post(f"/payments/checkout/mentorship/{period}")
            self.assertEqual(response.status_code, 302)
            self.assertIn("checkout_error=existing_subscription", response["Location"])
        self.assertFalse(CheckoutAccountBinding.objects.filter(user=paid_user).exists())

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
        mentorship_item = _find_tier_entry(pricing.context["tiers_data"], "mentorship")
        self.assertEqual(mentorship_item["state"]["action_kind"], "disabled")
        self.assertEqual(
            mentorship_item["state"]["action_label"],
            "Full (5/5 places taken)",
        )
        resp = self.client.post("/payments/checkout/mentorship/monthly")
        self.assertEqual(resp.status_code, 302)
        self.assertIn("checkout_error=existing_subscription", resp["Location"])


@override_settings(STRIPE_SECRET_KEY="sk_test_mentorship_wh")
class ProjectMentorshipWebhookFulfillmentTest(TierSetupMixin, TestCase):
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
        for patcher in (
            patch("payments.services._get_subscription_period_end", return_value=None),
            patch("payments.services._record_conversion_attribution"),
            patch("payments.services._community_invite"),
            patch("payments.services.send_mail"),
            patch("community.services.staff_notifications.notify_paid_signup"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _mock_stripe_sub(self, price_id, unit_amount, interval):
        client = MagicMock()
        client.subscriptions.retrieve.return_value = {
            "id": f"sub_for_{price_id}",
            "items": {
                "data": [
                    {
                        "price": {
                            "id": price_id,
                            "unit_amount": unit_amount,
                            "recurring": {"interval": interval},
                            "metadata": {},
                        }
                    }
                ]
            },
        }
        return client

    def _payment_link_session(self, *, session_id, reference, email, sub_id, created, payment_status="paid"):
        return {
            "id": session_id,
            "customer": f"cus_{session_id}",
            "customer_details": {"email": email},
            "subscription": sub_id,
            "client_reference_id": reference,
            "metadata": {},
            "payment_status": payment_status,
            "status": "complete",
            "livemode": False,
            "created": int(created.timestamp()),
        }

    def test_payment_link_webhook_fulfills_monthly_and_annual_bindings(self):
        cases = (
            ("monthly", "price_ment_m_live", 30000, "month"),
            ("annual", "price_ment_y_live", 300000, "year"),
        )
        for period, price_id, cents, interval in cases:
            user = User.objects.create_user(email=f"wh-{period}@test.com", password="pw")
            now = timezone.now()
            _binding, reference = CheckoutAccountBinding.issue(
                user=user,
                tier=self.mentorship_tier,
                billing_period=period,
                expires_at=now + timedelta(minutes=120),
            )
            payload = self._payment_link_session(
                session_id=f"cs_ment_{period}",
                reference=reference,
                email=user.email,
                sub_id=f"sub_ment_{period}",
                created=now + timedelta(minutes=1),
            )
            client = self._mock_stripe_sub(price_id, cents, interval)
            with patch("payments.services._get_stripe_client", return_value=client):
                handle_checkout_completed(payload)

            user.membership.refresh_from_db()
            self.assertEqual(user.membership.tier, self.mentorship_tier)
            self.assertEqual(user.membership.subscription_id, f"sub_ment_{period}")
            row = CheckoutFulfillment.objects.get(stripe_session_id=f"cs_ment_{period}")
            self.assertEqual(row.status, CheckoutFulfillment.STATUS_FULFILLED)
        self.assertEqual(get_mentorship_cap_status()["active_count"], 2)

    def test_late_webhook_honors_session_created_inside_binding_window(self):
        issued_at = timezone.now() - timedelta(hours=5)
        for mode, session_id in (("paid_direct", "cs_late_paid"), ("delayed", "cs_late_delayed")):
            user = User.objects.create_user(email=f"{mode}@test.com", password="pw")
            binding, reference = CheckoutAccountBinding.issue(
                user=user,
                tier=self.mentorship_tier,
                billing_period="annual",
                expires_at=issued_at + timedelta(minutes=120),
            )
            CheckoutAccountBinding.objects.filter(pk=binding.pk).update(created_at=issued_at)
            initial_status = "paid"
            if mode == "delayed":
                initial_status = "unpaid"
            payload = self._payment_link_session(
                session_id=session_id,
                reference=reference,
                email=user.email,
                sub_id=f"sub_{session_id}",
                created=issued_at + timedelta(minutes=10),
                payment_status=initial_status,
            )
            client = self._mock_stripe_sub("price_ment_y_live", 300000, "year")
            with patch("payments.services._get_stripe_client", return_value=client):
                handle_checkout_completed(payload)
                if mode == "delayed":
                    handle_checkout_async_payment_succeeded(dict(payload, payment_status="paid"))

            user.membership.refresh_from_db()
            self.assertEqual(user.membership.tier, self.mentorship_tier)
            row = CheckoutFulfillment.objects.get(stripe_session_id=session_id)
            self.assertEqual(row.status, CheckoutFulfillment.STATUS_FULFILLED)

    def test_session_created_after_binding_expiry_quarantines(self):
        issued_at = timezone.now() - timedelta(hours=4)
        user = User.objects.create_user(email="quarantine-exp@test.com", password="pw")
        expired_binding, expired_ref = CheckoutAccountBinding.issue(
            user=user,
            tier=self.mentorship_tier,
            billing_period="monthly",
            expires_at=issued_at + timedelta(minutes=120),
        )
        CheckoutAccountBinding.objects.filter(pk=expired_binding.pk).update(created_at=issued_at)
        late_session = self._payment_link_session(
            session_id="cs_created_too_late",
            reference=expired_ref,
            email=user.email,
            sub_id="sub_too_late",
            created=issued_at + timedelta(minutes=121),
        )
        client = self._mock_stripe_sub("price_ment_m_live", 30000, "month")
        with patch("payments.services._get_stripe_client", return_value=client):
            handle_checkout_completed(late_session)
        self.assertEqual(
            CheckoutFulfillment.objects.get(stripe_session_id="cs_created_too_late").reason,
            PaymentAccountMismatch.REASON_EXPIRED_BINDING,
        )
        user.membership.refresh_from_db()
        self.assertEqual(user.membership.tier, self.free_tier)

    def test_wrong_interval_price_quarantines(self):
        now = timezone.now()
        user = User.objects.create_user(email="quarantine-price@test.com", password="pw")
        _valid_binding, valid_ref = CheckoutAccountBinding.issue(
            user=user,
            tier=self.mentorship_tier,
            billing_period="monthly",
            expires_at=now + timedelta(minutes=120),
        )
        wrong_interval_session = self._payment_link_session(
            session_id="cs_wrong_interval",
            reference=valid_ref,
            email=user.email,
            sub_id="sub_wrong_interval",
            created=now + timedelta(minutes=1),
        )
        annual_client = self._mock_stripe_sub("price_ment_y_live", 300000, "year")
        with patch("payments.services._get_stripe_client", return_value=annual_client):
            handle_checkout_completed(wrong_interval_session)
        self.assertEqual(
            CheckoutFulfillment.objects.get(stripe_session_id="cs_wrong_interval").reason,
            PaymentAccountMismatch.REASON_TIER_MISMATCH,
        )
        user.membership.refresh_from_db()
        self.assertEqual(user.membership.tier, self.free_tier)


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
        for price_id, cents, interval, expected in (
            ("price_m_amt", 30000, "month", mentorship_tier),
            ("price_y_amt", 300000, "year", mentorship_tier),
        ):
            sub = {
                "items": {
                    "data": [{
                        "price": {
                            "id": price_id,
                            "unit_amount": cents,
                            "recurring": {"interval": interval},
                            "metadata": {},
                        }
                    }]
                }
            }
            self.assertEqual(resolve_subscription_tier(sub, price_id, {}), expected)

        Tier.objects.filter(slug="basic").update(price_eur_month=20)
        sub_basic = {
            "items": {
                "data": [{
                    "price": {
                        "id": "price_basic_amt",
                        "unit_amount": 2000,
                        "recurring": {"interval": "month"},
                        "metadata": {},
                    }
                }]
            }
        }
        self.assertEqual(
            resolve_subscription_tier(sub_basic, "price_basic_amt", {}),
            self.basic_tier,
        )

    def test_reconciliation_includes_mentorship_and_basic(self):
        self.assertIn("mentorship", _PAID_TIER_SLUGS)
        self.assertIn("basic", _PAID_TIER_SLUGS)

    def test_stripe_links_does_not_require_mentorship_or_basic(self):
        clear_config_cache()
        with override_settings(STRIPE_PAYMENT_LINKS=BASE_LINKS):
            resolved = get_stripe_payment_links()
        self.assertEqual(resolved, BASE_LINKS)

    def test_stripe_create_products_sets_inclusive_tax_and_verifies_account(self):
        for slug, prefix in (("basic", "b"), ("main", "m"), ("premium", "p")):
            Tier.objects.filter(slug=slug).update(
                stripe_price_id_monthly=f"price_{prefix}_m",
                stripe_price_id_yearly=f"price_{prefix}_y",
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
            call_command("stripe_create_products", stdout=StringIO())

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
