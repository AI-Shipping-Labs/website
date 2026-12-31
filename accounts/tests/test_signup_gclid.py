"""Exercise click attribution through the public landing and signup routes."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.contrib.sessions.backends.db import SessionStore
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings

from accounts.adapters import SocialAccountAdapter
from accounts.models import SignupGoogleClick, Token, User
from accounts.services.account_merge import merge_accounts
from content.models import Course

BUILDCAMP_PATH = "/courses/ai-buildcamp"
CLICK_ID = "test-2026-12-31"
CLICK_TIME = datetime(2026, 12, 31, 11, 0, tzinfo=timezone.utc)
CLICK_SECONDS = str(int(CLICK_TIME.timestamp()))
COOKIE_NAMES = ("asl_gclid", "asl_gclid_ts")
COOKIE_MAX_AGE = 90 * 24 * 60 * 60


class SignupGclidTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        Course.objects.create(slug="ai-buildcamp", title="Buildcamp", status="published")
        Course.objects.create(slug="aihero", title="AI Hero", status="published")
        staff = User.objects.create_user(email="attribution-staff@example.com", is_staff=True)
        cls.staff_token = Token.objects.create(user=staff, name="crm-gclid-test")
        cls.member = User.objects.create_user(email="existing-hero@example.com", email_verified=True)

    def _land(self, *, click=CLICK_ID, path=BUILDCAMP_PATH, timestamp=CLICK_TIME, follow=False):
        with patch("accounts.services.signup_gclid.now", return_value=timestamp):
            return self.client.get(path, {"gclid": click}, secure=True, follow=follow)

    def _register(self, email, *, next_path=""):
        with (
            patch("accounts.services.signup_gclid.now", return_value=CLICK_TIME),
            patch("accounts.views.auth._send_verification_email"),
            patch("accounts.views.auth._probe_slack_membership_on_signup"),
        ):
            return self.client.post(
                "/api/register", {"email": email, "password": "secure1234", "next": next_path},
                content_type="application/json", secure=True,
            )

    @override_settings(PUBLIC_PAGE_CACHE_ENABLED=True)
    def test_buildcamp_landing_survives_organic_visit_and_reaches_crm_export(self):
        cache.clear()
        self.addCleanup(cache.clear)
        warmup = self.client.get(BUILDCAMP_PATH, secure=True)
        self.assertContains(warmup, "Buildcamp")
        landing = self._land()
        self.assertIn("no-store", landing["Cache-Control"])
        self.assertEqual(landing.cookies["asl_gclid"].value, CLICK_ID)
        self.assertEqual(landing.cookies["asl_gclid_ts"].value, CLICK_SECONDS)
        for name in COOKIE_NAMES:
            cookie = landing.cookies[name]
            self.assertEqual(cookie["max-age"], COOKIE_MAX_AGE)
            self.assertEqual(cookie["samesite"], "Lax")
            self.assertTrue(cookie["secure"] and cookie["httponly"])
            self.assertEqual(cookie["domain"], "")

        organic = self.client.get("/courses/aihero", secure=True)
        self.assertContains(organic, "<title>AI Hero | AI Shipping Labs</title>", html=True)
        self.assertTrue(organic.cookies.keys().isdisjoint(COOKIE_NAMES))
        email = "new-hero@example.com"
        signup = self._register(email, next_path="/courses/aihero")
        self.assertEqual(signup.status_code, 201)
        self.assertTrue(User.objects.get(email=email).signed_up_for_aihero)
        crm = self.client.get(
            "/api/crm/export", {"email": email, "scope": "all"}, secure=True,
            HTTP_AUTHORIZATION=f"Token {self.staff_token.key}",
        )
        record, = crm.json()["members"]
        self.assertEqual(
            (record["email"], record["signup_gclid"], record["signup_gclid_ts"]),
            (email, CLICK_ID, CLICK_TIME.isoformat()),
        )

    def test_repeat_click_and_new_click_after_a_canonical_redirect(self):
        self._land()
        again = self._land(timestamp=CLICK_TIME + timedelta(minutes=5))
        self.assertTrue(again.cookies.keys().isdisjoint(COOKIE_NAMES))
        self.assertIn("no-store", again["Cache-Control"])

        later = CLICK_TIME + timedelta(minutes=10)
        new = self._land(click="test-new-click", path=f"{BUILDCAMP_PATH}/", timestamp=later, follow=True)
        self.assertEqual(new.redirect_chain, [(f"{BUILDCAMP_PATH}?gclid=test-new-click", 301)])
        self.assertEqual(new.cookies["asl_gclid"].value, "test-new-click")
        self.assertEqual(new.cookies["asl_gclid_ts"].value, str(int(later.timestamp())))
        invalid = self._land(click="invalid gclid")
        self.assertTrue(invalid.cookies.keys().isdisjoint(COOKIE_NAMES))

    def test_expired_cookie_cannot_attribute_general_signup(self):
        self._land(timestamp=CLICK_TIME - timedelta(days=90))
        email = "organic-signup@example.com"
        signup = self._register(email)
        self.assertEqual(signup.status_code, 201)
        self.assertFalse(SignupGoogleClick.objects.filter(user__email=email).exists())

    def test_new_social_member_preserves_gclid_at_oauth_signup(self):
        self._land()
        request = RequestFactory().get("/accounts/google/login/callback/")
        request.session = SessionStore()
        for name in COOKIE_NAMES:
            request.COOKIES[name] = self.client.cookies[name].value
        email = "new-oauth@example.com"
        sociallogin = SocialLogin(
            user=User(email=email), account=SocialAccount(provider="google", uid="test-google-uid"),
        )
        with patch("accounts.services.signup_gclid.now", return_value=CLICK_TIME):
            SocialAccountAdapter().save_user(request, sociallogin)
        click = SignupGoogleClick.objects.get(user__email=email)
        self.assertEqual((click.signup_gclid, click.signup_gclid_ts), (CLICK_ID, CLICK_TIME))

    def test_existing_members_first_aihero_enrollment_can_record_the_click(self):
        self.client.force_login(self.member)
        self._land()
        path = "/courses/aihero/enroll"
        with patch("accounts.services.signup_gclid.now", return_value=CLICK_TIME):
            invalid = self.client.post(path, {}, secure=True)
            self.assertContains(invalid, "Choose Yes or Not now.")
            self.assertFalse(SignupGoogleClick.objects.filter(user=self.member).exists())
            enroll = self.client.post(path, {"aihero_call_consent": "not_now", "aihero_payer": "self"}, secure=True)
        self.assertRedirects(enroll, "/courses/aihero/home", fetch_redirect_response=False)
        click = SignupGoogleClick.objects.get(user=self.member)
        self.assertEqual((click.signup_gclid, click.signup_gclid_ts), (CLICK_ID, CLICK_TIME))


class SignupGclidMergeTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.canonical = User.objects.create_user(email="canonical-click@example.com")
        cls.secondary = User.objects.create_user(email="secondary-click@example.com")
        cls.secondary_click = SignupGoogleClick.objects.create(
            user=cls.secondary, signup_gclid=CLICK_ID, signup_gclid_ts=CLICK_TIME,
        )

    def test_move_the_only_captured_click_to_the_surviving_account(self):
        merge_accounts(self.canonical, self.secondary, actor_label="test")
        self.secondary_click.refresh_from_db()
        self.assertEqual(self.secondary_click.user_id, self.canonical.pk)

    def test_preserve_the_surviving_accounts_own_click_on_collision(self):
        original = SignupGoogleClick.objects.create(
            user=self.canonical, signup_gclid="test-canonical", signup_gclid_ts=CLICK_TIME,
        )
        merge_accounts(self.canonical, self.secondary, actor_label="test")
        remaining = SignupGoogleClick.objects.get(user=self.canonical)
        self.assertEqual(remaining.pk, original.pk)
        self.assertFalse(SignupGoogleClick.objects.filter(user=self.secondary).exists())
