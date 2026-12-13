"""Tests for the reusable 3-day challenge landing template and email registration."""

import json
from html.parser import HTMLParser

from community_base.mail.models import EmailDelivery
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from content.challenge_defaults import (
    PRODUCT_SHIPPING_CHALLENGE_SLUG,
    PRODUCT_SHIPPING_PREVIEW_TOKEN,
)
from content.models import MarketingPage
from integrations.config import clear_config_cache
from integrations.models import IntegrationSetting

User = get_user_model()

PUBLIC_URL = f"/challenges/{PRODUCT_SHIPPING_CHALLENGE_SLUG}"
REGISTER_URL = f"/challenges/{PRODUCT_SHIPPING_CHALLENGE_SLUG}/register"
PREVIEW_URL = f"/challenges/preview/{PRODUCT_SHIPPING_PREVIEW_TOKEN}"
PREVIEW_REGISTER_URL = f"/challenges/preview/{PRODUCT_SHIPPING_PREVIEW_TOKEN}/register"
SECRET_PROMO_CODES = ("COHORT1-1599", "COHORT1-799", "COHORT1-100")


class _HeadParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta = {}
        self.canonicals = []

    def handle_starttag(self, tag, attrs):
        data = dict(attrs)
        if tag == "link" and data.get("rel") == "canonical":
            self.canonicals.append(data.get("href", ""))
        if tag == "meta":
            key = data.get("name") or data.get("property")
            if key:
                self.meta[key] = data.get("content", "")


def _parse_head(response):
    parser = _HeadParser()
    parser.feed(response.content.decode("utf-8"))
    return parser


@override_settings(SITE_BASE_URL="https://aishippinglabs.com")
class ChallengeLandingAndPreviewTest(TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        clear_config_cache()

    def tearDown(self):
        cache.clear()
        clear_config_cache()
        super().tearDown()

    def test_default_product_shipping_challenge_stays_unpublished_on_public_url(self):
        public_resp = self.client.get(PUBLIC_URL)
        self.assertEqual(public_resp.status_code, 404)

        post_resp = self.client.post(REGISTER_URL, {"email": "visitor@example.com"})
        self.assertEqual(post_resp.status_code, 404)

        sitemap_resp = self.client.get("/sitemap.xml")
        self.assertNotContains(sitemap_resp, PUBLIC_URL)

    def test_preview_renders_dates_faq_routes_and_noindex_headers(self):
        response = self.client.get(PREVIEW_URL)
        self.assertContains(response, 'data-testid="draft-preview-banner"')
        self.assertContains(response, "Monday 4 to Wednesday 6 January 2027")
        self.assertContains(response, "Tuesday 5 January 2027")
        self.assertContains(response, "17:00 Europe/Berlin")
        self.assertContains(response, "$1,599")
        self.assertContains(response, "$799")
        self.assertContains(response, "5%")
        self.assertContains(response, "$100")
        self.assertContains(response, "10%")
        self.assertContains(response, "$3,000")
        self.assertContains(response, "20 places")
        self.assertContains(response, "does not guarantee a place")
        self.assertContains(response, "never published or shared publicly")

        html = response.content.decode("utf-8")
        for code in SECRET_PROMO_CODES:
            self.assertNotIn(code, html)

        head = _parse_head(response)
        self.assertEqual(head.meta.get("robots"), "noindex,nofollow,noarchive")
        self.assertEqual(head.canonicals, [])
        self.assertIn("noindex", response["X-Robots-Tag"])
        self.assertIn("no-store", response["Cache-Control"])

    def test_preview_registration_stores_signup_tags_and_sends_no_email(self):
        response = self.client.post(
            PREVIEW_REGISTER_URL,
            {"email": "Builder@Example.com"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("registered=1", response["Location"])

        user = User.objects.get(email="builder@example.com")
        self.assertIn("challenge-product-shipping-2027-01", user.tags)
        self.assertIn("product-shipping-challenge", user.tags)
        self.assertNotIn("test", user.tags)
        self.assertIsNone(user.verification_expires_at)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(EmailDelivery.objects.count(), 0)

        followed = self.client.get(response["Location"])
        self.assertContains(followed, 'data-testid="challenge-registration-success"')

    def test_test_marked_registration_adds_test_exclusion_tags(self):
        response = self.client.post(
            PREVIEW_REGISTER_URL,
            {"email": "qa-probe@example.com", "is_test": "1"},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("test=1", response["Location"])

        user = User.objects.get(email="qa-probe@example.com")
        self.assertIn("challenge-product-shipping-2027-01", user.tags)
        self.assertIn("test", user.tags)
        self.assertIn("challenge-test", user.tags)
        self.assertEqual(EmailDelivery.objects.count(), 0)

    def test_anonymous_test_flag_cannot_tag_existing_real_member_as_test(self):
        member = User.objects.create_user(
            email="real-member@example.com",
            signup_source="signup",
            email_verified=True,
        )
        self.client.post(
            PREVIEW_REGISTER_URL,
            {"email": "real-member@example.com", "is_test": "1"},
        )
        member.refresh_from_db()
        self.assertIn("challenge-product-shipping-2027-01", member.tags)
        self.assertNotIn("test", member.tags)
        self.assertNotIn("challenge-test", member.tags)

    def test_invalid_email_returns_400_with_inline_alert(self):
        response = self.client.post(
            PREVIEW_REGISTER_URL,
            {"email": "not-an-email"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertContains(response, 'data-testid="challenge-registration-error"', status_code=400)
        self.assertIn("noindex", response["X-Robots-Tag"])

    def test_json_registration_payload_supported(self):
        response = self.client.post(
            PREVIEW_REGISTER_URL,
            data=json.dumps({"email": "api-signup@example.com", "is_test": True}),
            content_type="application/json",
        )
        payload = response.json()
        self.assertEqual(payload["status"], "ok")
        self.assertTrue(payload["marked_as_test"])
        user = User.objects.get(email="api-signup@example.com")
        self.assertIn("test", user.tags)

    def test_runtime_config_publishes_overrides_copy_and_adds_reusable_slug(self):
        override = {
            "product-shipping": {
                "status": "published",
                "hero": {"title": "Mira final copy: Ship in 3 days"},
            },
            "ai-buildcamp": {
                "status": "draft",
                "preview_token": "8f29e041-1b9c-4c32-8a45-77c3e91a0442",
                "signup_tags": ["challenge-buildcamp-2027-01"],
                "hero": {"title": "AI Engineering Buildcamp: 3-Day Agents Challenge"},
            },
        }
        IntegrationSetting.objects.update_or_create(
            key="CHALLENGES_CONFIG_JSON",
            defaults={"value": json.dumps(override)},
        )
        clear_config_cache()

        live_resp = self.client.get(PUBLIC_URL)
        self.assertContains(live_resp, "Mira final copy: Ship in 3 days")
        self.assertNotContains(live_resp, 'data-testid="draft-preview-banner"')
        head = _parse_head(live_resp)
        self.assertEqual(head.canonicals, [f"https://aishippinglabs.com{PUBLIC_URL}"])

        preview_redirect = self.client.get(PREVIEW_URL)
        self.assertEqual(preview_redirect.status_code, 302)
        self.assertEqual(preview_redirect["Location"], PUBLIC_URL)

        sitemap_resp = self.client.get("/sitemap.xml")
        self.assertContains(sitemap_resp, f"https://aishippinglabs.com{PUBLIC_URL}")

        second_resp = self.client.get("/challenges/preview/8f29e041-1b9c-4c32-8a45-77c3e91a0442")
        self.assertContains(second_resp, "AI Engineering Buildcamp: 3-Day Agents Challenge")

    def test_challenges_prefix_is_reserved_against_marketing_page_shadowing(self):
        page = MarketingPage(title="Collision", public_path="/challenges/product-shipping")
        with self.assertRaises(ValidationError):
            page.clean()
