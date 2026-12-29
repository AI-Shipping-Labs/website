import hashlib
from unittest.mock import patch

from allauth.account.models import EmailAddress
from allauth.core.context import request_context
from allauth.socialaccount.internal.flows.login import complete_login
from allauth.socialaccount.models import SocialAccount, SocialApp, SocialLogin
from allauth.socialaccount.providers.google.provider import GoogleProvider
from django.contrib.auth.models import AnonymousUser
from django.contrib.messages.storage.fallback import FallbackStorage
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sites.models import Site
from django.core.signing import get_cookie_signer
from django.test import Client, RequestFactory, TestCase, override_settings
from django.utils import timezone

from accounts.models import User
from accounts.services.account_merge import merge_accounts
from accounts.views.auth import _generate_verification_token
from content.models import Course
from integrations.meta.config import INTERCEPT_COOKIE, INTERCEPT_SALT
from integrations.meta.privacy import suppress_email
from integrations.meta.registration import deliver_registration
from integrations.models import MetaAttribution, MetaRegistration

TEST_DATASET = "123456789012345"
FBC = "fb.1.1700000000000.Click_Ident"
FBP = "fb.1.1700000000000.1234567890"
HOST = {"HTTP_HOST": "aishippinglabs.com", "HTTP_USER_AGENT": "Synthetic test browser"}
FRAME = {
    **HOST,
    "HTTP_SEC_FETCH_DEST": "iframe",
    "HTTP_SEC_FETCH_SITE": "same-origin",
}


@override_settings(
    ALLOWED_HOSTS=["aishippinglabs.com", "testserver"],
    SITE_BASE_URL="https://aishippinglabs.com",
    META_CONVERSIONS_ENABLED=True,
    META_CONVERSIONS_MODE="live",
    META_POLICY_PUBLISHED=True,
    META_APPROVED_BASIS="legitimate-interests",
    META_DATASET_ID=TEST_DATASET,
    META_CAPI_ACCESS_TOKEN="synthetic-capi-token",
    META_TEST_EVENT_CODE="synthetic-test-code",
    PUBLIC_PAGE_CACHE_ENABLED=True,
)
class MetaRegistrationTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.oauth_app = SocialApp.objects.create(provider="google", client_id="synthetic", name="Synthetic")
        cls.oauth_app.sites.add(Site.objects.get_current())
        for slug in ("aihero", "ai-buildcamp", "other-test-course"):
            Course.objects.create(title=slug, slug=slug, status="published")

    def _get(self, path, **extra):
        return self.client.get(path, secure=True, **{**HOST, **extra})

    def _sign_up(self, email="   Visitor@Example.com  "):
        return self.client.post(
            "/api/register",
            {"email": email, "password": "Python-with-a-secure-password-52", "next": "/courses/aihero"},
            content_type="application/json", secure=True, **HOST,
        )

    def _verify(self, user):
        token = _generate_verification_token(user.pk, return_path="/courses/aihero")
        with patch("integrations.meta.registration.async_task") as queue:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.get(
                    "/api/verify-email", {"token": token}, secure=True, **HOST,
                )
        return response, queue

    @override_settings(META_CONVERSIONS_ENABLED=False)
    def test_disabled_first_visit_never_emits_a_frame_or_click_cookie(self):
        page = self._get("/courses/aihero?fbclid=SyntheticClick")
        self.assertNotContains(page, "/accounts/meta-measurement/")
        self.assertNotIn("_fbc", page.cookies)
        self.assertEqual(self._get("/accounts/meta-measurement/aihero", **FRAME).status_code, 404)
        self.assertEqual(self._sign_up().status_code, 201)
        self.assertFalse(MetaAttribution.objects.exists())

    def test_allowlisted_anon_landing_preserves_valid_click_behind_page_cache(self):
        with override_settings(META_CONVERSIONS_ENABLED=False):
            self._get("/courses/aihero")
        for path, slug in (
            ("/courses/aihero", "aihero"),
            ("/courses/ai-buildcamp", "ai-buildcamp"),
            ("/ai-buildcamp", "ai-buildcamp"),
        ):
            page = self._get(f"{path}?fbclid=SyntheticClick_2")
            self.assertContains(page, f'src="/accounts/meta-measurement/{slug}"')
            self.assertIn("no-store", page.headers["Cache-Control"])
            frame = self._get(f"/accounts/meta-measurement/{slug}", **FRAME)
            self.assertEqual(frame.context["meta_frame_config"]["slug"], slug)
            self.assertEqual(frame.headers["Referrer-Policy"], "no-referrer")
        self.assertTrue(self.client.cookies["_fbc"].value.endswith(".SyntheticClick_2"))
        same_click = self._get("/courses/aihero?fbclid=SyntheticClick_2")
        self.assertNotIn("_fbc", same_click.cookies)
        self._get("/courses/aihero?fbclid=NewClick_3")
        self.assertTrue(self.client.cookies["_fbc"].value.endswith(".NewClick_3"))
        self.assertNotContains(self._get("/courses/other-test-course"), "/accounts/meta-measurement/")
        self.assertNotContains(self._get("/blog"), "/accounts/meta-measurement/")

    def test_unpublished_allowlisted_course_does_not_render_measurement(self):
        Course.objects.filter(slug="aihero").update(status="draft")
        response = self._get("/courses/aihero?fbclid=SyntheticClick")
        self.assertNotContains(response, "/accounts/meta-measurement/", status_code=404)
        self.assertNotIn("_fbc", response.cookies)
        self.assertEqual(self._get("/accounts/meta-measurement/aihero", **FRAME).status_code, 404)

    def test_verification_emits_one_shared_event_and_retry_keeps_metadata(self):
        self._get("/courses/aihero")
        self.client.cookies["_fbc"] = FBC
        self.client.cookies["_fbp"] = FBP
        self.assertEqual(self._sign_up().status_code, 201)
        user = User.objects.get(email="visitor@example.com")
        self.assertFalse(MetaRegistration.objects.filter(user=user).exists())
        response, queue = self._verify(user)
        self.assertRedirects(response, "/courses/aihero", fetch_redirect_response=False)
        self.assertEqual(response.headers["Referrer-Policy"], "no-referrer")
        registration = MetaRegistration.objects.get(user=user)
        queue.assert_called_once_with(
            "integrations.meta.registration.deliver_registration",
            registration.pk, task_name="meta-complete-registration",
        )
        self.assertContains(self._get(response.url), "/accounts/meta-measurement/aihero")
        frame = self._get("/accounts/meta-measurement/aihero", **FRAME)
        pixel = frame.context["meta_frame_config"]
        self.assertEqual(pixel["registrationEvent"], "CompleteRegistration")
        self.assertEqual(pixel["registrationId"], str(registration.event_id))
        self.assertEqual(self._get("/accounts/meta-measurement/aihero", **FRAME)
                         .context["meta_frame_config"]["registrationId"], "")
        self._assert_retry_uses_identical_payload(registration, pixel)
        _, duplicate_queue = self._verify(user)
        duplicate_queue.assert_not_called()

    def _assert_retry_uses_identical_payload(self, registration, pixel):
        with patch("integrations.meta.transport.requests.post") as post:
            post.return_value.status_code = 502
            self.assertEqual(deliver_registration(registration.pk), "failed")
            failed = post.call_args
            post.return_value.status_code = 200
            post.return_value.json.return_value = {"events_received": 1}
            self.assertEqual(deliver_registration(registration.pk), "sent")
            self.assertEqual(failed, post.call_args)
        self.assertEqual(failed.args[0], f"https://graph.facebook.com/v25.0/{pixel['datasetId']}/events")
        self.assertEqual(failed.kwargs["headers"], {"Authorization": "Bearer synthetic-capi-token"})
        payload = failed.kwargs["json"]
        self.assertEqual(payload["test_event_code"], "synthetic-test-code")
        event = payload["data"][0]
        self.assertEqual(event["event_id"], pixel["registrationId"])
        self.assertEqual(event["event_name"], pixel["registrationEvent"])
        self.assertEqual(event["event_source_url"], "https://aishippinglabs.com/accounts/registration-complete")
        self.assertEqual(event["user_data"], {
            "em": [hashlib.sha256(b"visitor@example.com").hexdigest()],
            "fbc": FBC, "fbp": FBP, "client_user_agent": HOST["HTTP_USER_AGENT"],
        })
        self.assertEqual(event["action_source"], "website")

    def _oauth_login(self, email, uid, *, verified=True):
        request = RequestFactory().get("/accounts/google/login/callback/", secure=True, **HOST)
        request.session = SessionStore()
        request.user = AnonymousUser()
        request._messages = FallbackStorage(request)
        request.COOKIES.update({name: cookie.value for name, cookie in self.client.cookies.items()})
        provider = GoogleProvider(request, app=self.oauth_app)
        login = SocialLogin(
            provider=provider, user=User(email=email),
            account=SocialAccount(provider="google", uid=uid),
            email_addresses=[EmailAddress(email=email, verified=verified, primary=True)],
        )
        login.state["next"] = "/courses/aihero"
        with request_context(request):
            response = complete_login(request, login)
        return response

    def test_oauth_new_account_is_counted_but_sign_ins_and_linking_are_not(self):
        self._get("/courses/aihero")
        self.client.cookies["_fbc"] = FBC
        self.client.cookies["_fbp"] = FBP
        email = "oauth-new@example.com"
        start = self._oauth_login(email, "synthetic-oauth-new")
        self.assertRedirects(start, "/courses/aihero", fetch_redirect_response=False)
        user = User.objects.get(email=email)
        self.assertTrue(user.email_verified)
        self.assertEqual(MetaAttribution.objects.get(user=user).fbc, FBC)
        self.assertEqual(MetaRegistration.objects.filter(user=user).count(), 1)
        self._oauth_login(email, "synthetic-oauth-new")
        existing = User.objects.create_user(email="oauth-existing@example.com")
        self._oauth_login(existing.email, "synthetic-oauth-link")
        self.assertTrue(SocialAccount.objects.filter(user=existing, uid="synthetic-oauth-link").exists())
        self.assertFalse(MetaRegistration.objects.filter(user=existing).exists())
        self.assertEqual(MetaRegistration.objects.filter(user=user).count(), 1)
        self._oauth_login("unverified-oauth@example.com", "synthetic-oauth-pending", verified=False)
        self.assertFalse(MetaRegistration.objects.filter(user__email="unverified-oauth@example.com").exists())

    def test_account_merge_moves_matching_data_but_never_retargets_signup_events(self):
        canonical = User.objects.create_user(email="canonical@example.com")
        secondary = User.objects.create_user(email="secondary@example.com")
        MetaAttribution.objects.create(user=secondary, fbc=FBC, dataset_id=TEST_DATASET)
        MetaRegistration.objects.create(
            user=secondary, completed_at=timezone.now(), dataset_id=TEST_DATASET,
        )
        merge_accounts(canonical, secondary, actor_label="synthetic")
        self.assertEqual(MetaAttribution.objects.get(user=canonical).fbc, FBC)
        self.assertFalse(MetaRegistration.objects.filter(user__in=[canonical, secondary]).exists())

    def test_denial_and_objected_members_fail_closed(self):
        self.client.cookies["aslab_analytics_consent"] = "denied"
        page = self._get("/courses/aihero?fbclid=SyntheticClick")
        self.assertNotContains(page, "/accounts/meta-measurement/")
        self.assertNotIn("_fbc", page.cookies)
        self.assertEqual(self._sign_up().status_code, 201)
        user = User.objects.get(email="visitor@example.com")
        self._verify(user)[1].assert_not_called()
        self.assertFalse(MetaAttribution.objects.filter(user=user).exists())

    def test_unmatched_cookies_are_omitted_and_objection_cancels_pending_delivery(self):
        self._get("/courses/aihero")
        self.client.cookies["_fbc"] = "invalid!/cookie"
        self.client.cookies["_fbp"] = "wrong" * 100
        self.assertEqual(self._sign_up().status_code, 201)
        user = User.objects.get(email="visitor@example.com")
        attribution = MetaAttribution.objects.get(user=user)
        self.assertEqual((attribution.fbc, attribution.fbp), ("", ""))
        self._verify(user)
        registration = MetaRegistration.objects.get(user=user)
        suppress_email(user.email)
        with patch("integrations.meta.transport.requests.post") as post:
            self.assertEqual(deliver_registration(registration.pk), "finished")
        post.assert_not_called()
        self.assertFalse(MetaAttribution.objects.filter(user=user).exists())


@override_settings(
    SITE_BASE_URL="http://localhost:8000",
    META_CONVERSIONS_ENABLED=True,
    META_CONVERSIONS_MODE="intercepted",
    META_DATASET_ID=TEST_DATASET,
)
class MetaInterceptTest(TestCase):
    def test_intercept_frame_requires_a_signed_synthetic_session(self):
        Course.objects.create(title="AI Hero", slug="aihero", status="published")
        client = Client(HTTP_HOST="localhost")
        self.assertNotContains(client.get("/courses/aihero"), "/accounts/meta-measurement/")
        signer = get_cookie_signer(salt=INTERCEPT_COOKIE + INTERCEPT_SALT)
        client.cookies[INTERCEPT_COOKIE] = signer.sign("synthetic")
        response = client.get(
            "/accounts/meta-measurement/aihero",
            HTTP_SEC_FETCH_DEST="iframe", HTTP_SEC_FETCH_SITE="same-origin",
        )
        self.assertTrue(response.context["meta_frame_config"]["intercepted"])
