"""Tests for newsletter subscribe, verify-email (with lead magnet), and unsubscribe flows.

Covers:
- POST /api/subscribe: new user creation, idempotent for existing, no info leak
- POST /api/subscribe with redirect_to: lead magnet flow
- GET /api/verify-email?token=: email verification, redirect_to support
- GET /api/unsubscribe?token=: unsubscribe via JWT
- GET /subscribe: subscribe page renders
- Subscribe form appears in footer, subscribe page, article CTAs
- Admin subscriber list, filter, CSV export
- JWT token generation and validation
- Edge cases: invalid email, missing fields, expired/invalid tokens
- Issue #513: subscribe sets verification_expires_at, response/email
  copy disclose account creation, ttl_days flows into the template.
"""

import csv
import datetime
import io
import json
from unittest.mock import patch

import jwt
from community_base.jobs.models import JobIntent
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from email_app.testing import StubRelayClient, deliver_pending_mail

User = get_user_model()

JWT_ALGORITHM = "HS256"


@tag('core')
class SubscribeAPITest(TestCase):
    """Test POST /api/subscribe endpoint."""

    @patch("email_app.views.newsletter._send_subscribe_verification_email")
    def test_subscribe_new_email_creates_user(self, mock_send):
        response = self.client.post(
            "/api/subscribe",
            data=json.dumps({"email": "new@example.com"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        # Issue #513: success copy mentions "account" so the on-site
        # message matches the verification email's "we created an
        # account for you" disclosure.
        self.assertIn("account", data["message"].lower())

        # User should be created
        user = User.objects.get(email="new@example.com")
        self.assertFalse(user.email_verified)
        self.assertFalse(user.unsubscribed)

        # A6.2 step 4: the verification message moves to Relay. The site
        # keeps intake and user creation and dispatches the verification
        # request through a durable job instead of sending site mail.
        mock_send.assert_not_called()
        self.assertTrue(
            JobIntent.objects.filter(
                handler="email_app.relay_sync.request_contact_verification"
            ).exists()
        )

    @patch("email_app.views.newsletter._send_subscribe_verification_email")
    def test_subscribe_existing_email_returns_200(self, mock_send):
        """Existing email returns same message (no information leak)."""
        User.objects.create_user(email="existing@example.com")

        response = self.client.post(
            "/api/subscribe",
            data=json.dumps({"email": "existing@example.com"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["status"], "ok")
        # Issue #513: same success copy regardless of whether the user
        # already existed (no information leak).
        self.assertIn("account", data["message"].lower())

    @patch("email_app.views.newsletter._send_subscribe_verification_email")
    def test_subscribe_existing_verified_email_no_resend(self, mock_send):
        """If existing user is already verified, don't re-send verification."""
        user = User.objects.create_user(
            email="verified@example.com",
            email_verified=True,
            unsubscribed=True,
        )

        response = self.client.post(
            "/api/subscribe",
            data=json.dumps({"email": "verified@example.com"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        # Should NOT send verification email (already verified)
        mock_send.assert_not_called()
        user.refresh_from_db()
        self.assertTrue(user.unsubscribed)
        self.assertFalse(
            JobIntent.objects.filter(handler__startswith="email_app.relay_sync.").exists()
        )

    @patch("email_app.views.newsletter._send_subscribe_verification_email")
    def test_verified_owner_subscribes_and_gets_resource_immediately(self, mock_send):
        user = User.objects.create_user(
            email="verified@example.com",
            email_verified=True,
            unsubscribed=True,
            email_preferences={"newsletter": False},
        )
        self.client.force_login(user)

        response = self.client.post(
            "/api/subscribe",
            data=json.dumps({"email": "VERIFIED@example.com", "redirect_to": "/resources/"}),
            content_type="application/json",
        )

        result = response.json()
        self.assertEqual(result["status"], "ok")
        self.assertIn("You're subscribed", result["message"])
        self.assertEqual(result["redirect_to"], "/resources/")
        user.refresh_from_db()
        self.assertFalse(user.unsubscribed)
        self.assertTrue(user.email_preferences["newsletter"])
        mock_send.assert_not_called()
        job = JobIntent.objects.get(handler__startswith="email_app.relay_sync.")
        self.assertEqual(job.handler, "email_app.relay_sync.sync_contact")
        self.assertTrue(job.payload["allow_subscribe"])

    @patch("email_app.views.newsletter._send_subscribe_verification_email")
    def test_subscribe_existing_unverified_resends_email(self, mock_send):
        """If existing user is unverified, re-send verification email."""
        user = User.objects.create_user(
            email="unverified@example.com",
            email_verified=False,
        )

        response = self.client.post(
            "/api/subscribe",
            data=json.dumps({"email": "unverified@example.com"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        # A6.2 step 4: the resend goes through Relay's verification flow.
        mock_send.assert_not_called()
        self.assertTrue(
            JobIntent.objects.filter(
                handler="email_app.relay_sync.request_contact_verification"
            ).exists()
        )
        self.assertIsNotNone(user.pk)

    def test_subscribe_missing_email_returns_400(self):
        response = self.client.post(
            "/api/subscribe",
            data=json.dumps({"email": ""}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Email is required", response.json()["error"])

    def test_subscribe_invalid_email_returns_400(self):
        response = self.client.post(
            "/api/subscribe",
            data=json.dumps({"email": "not-an-email"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("Invalid email", response.json()["error"])

    def test_subscribe_invalid_json_returns_400(self):
        response = self.client.post(
            "/api/subscribe",
            data="not json",
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 400)

    def test_subscribe_get_method_not_allowed(self):
        response = self.client.get("/api/subscribe")
        self.assertEqual(response.status_code, 405)

    @patch("email_app.views.newsletter._send_subscribe_verification_email")
    def test_subscribe_case_insensitive_email(self, mock_send):
        """Email matching should be case-insensitive."""
        User.objects.create_user(email="user@example.com")

        response = self.client.post(
            "/api/subscribe",
            data=json.dumps({"email": "USER@EXAMPLE.COM"}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        # Should not create a duplicate user
        self.assertEqual(User.objects.filter(email__iexact="user@example.com").count(), 1)


class SubscribeEmailDeliveryTest(TestCase):
    """Test that subscribe API actually triggers verification email delivery."""

    @patch("email_app.views.newsletter.send_package_mail")
    def test_subscribe_new_email_dispatches_relay_not_ses(self, mock_send):
        """A6.2 step 4: new subscribers get Relay's verification message."""
        response = self.client.post(
            "/api/subscribe",
            data=json.dumps({"email": "delivery-test@example.com"}),
            content_type="application/json",
        )
        self.assertEqual(response.json()["status"], "ok")

        # The site no longer sends the verification mail itself.
        mock_send.assert_not_called()
        self.assertTrue(
            JobIntent.objects.filter(
                handler="email_app.relay_sync.request_contact_verification"
            ).exists()
        )

    @patch("email_app.views.newsletter.send_package_mail")
    def test_subscribe_existing_verified_does_not_send_email(self, mock_send):
        """Already-verified subscriber does not trigger another email."""
        User.objects.create_user(
            email="already-v@example.com",
            email_verified=True,
        )
        self.client.post(
            "/api/subscribe",
            data=json.dumps({"email": "already-v@example.com"}),
            content_type="application/json",
        )
        mock_send.assert_not_called()


class SubscribeLeadMagnetTest(TestCase):
    """Test subscribe API with redirect_to for lead magnet flow."""

    @patch("email_app.views.newsletter._send_subscribe_verification_email")
    def test_subscribe_with_redirect_to(self, mock_send):
        response = self.client.post(
            "/api/subscribe",
            data=json.dumps({
                "email": "lead@example.com",
                "redirect_to": "/downloads/ai-cheat-sheet/file",
            }),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)

        # Verify the redirect_to was passed to the email sending function
        mock_send.assert_called_once()
        call_args = mock_send.call_args
        self.assertEqual(
            call_args[1].get("redirect_to") or call_args[0][1],
            "/downloads/ai-cheat-sheet/file",
        )


@tag('core')
class VerifyEmailAPITest(TestCase):
    """Test GET /api/verify-email?token= endpoint."""

    def assert_html_result(self, response, *, heading, text=None):
        self.assertTemplateUsed(response, "email_app/verify_result.html")
        self.assertIn("text/html", response.headers["Content-Type"])
        self.assertContains(response, heading, status_code=response.status_code)
        if text:
            self.assertContains(response, text, status_code=response.status_code)
        self.assertNotContains(
            response,
            '{"status"',
            status_code=response.status_code,
            html=False,
        )
        self.assertNotContains(
            response,
            '{"error"',
            status_code=response.status_code,
            html=False,
        )

    def _make_token(self, user_id, redirect_to=None, expired=False):
        """Helper to generate a test JWT token."""
        import datetime

        payload = {
            "user_id": user_id,
            "action": "verify_email",
        }
        if expired:
            payload["exp"] = datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc)
        else:
            payload["exp"] = (
                datetime.datetime.now(datetime.timezone.utc)
                + datetime.timedelta(hours=24)
            )
        if redirect_to:
            payload["redirect_to"] = redirect_to
        return jwt.encode(payload, settings.SECRET_KEY, algorithm=JWT_ALGORITHM)

    def test_verify_email_sets_verified(self):
        user = User.objects.create_user(email="verify@example.com")
        self.assertFalse(user.email_verified)

        token = self._make_token(user.pk)
        response = self.client.get(f"/api/verify-email?token={token}")
        self.assertEqual(response.status_code, 200)
        self.assert_html_result(response, heading="Email Verified")

        user.refresh_from_db()
        self.assertTrue(user.email_verified)

    def test_verify_email_already_verified(self):
        user = User.objects.create_user(
            email="already@example.com",
            email_verified=True,
        )
        token = self._make_token(user.pk)
        response = self.client.get(f"/api/verify-email?token={token}")
        self.assertEqual(response.status_code, 200)
        self.assert_html_result(response, heading="Email Verified")

        user.refresh_from_db()
        self.assertTrue(user.email_verified)

    def test_verify_email_expired_token(self):
        user = User.objects.create_user(email="expired@example.com")
        token = self._make_token(user.pk, expired=True)
        response = self.client.get(f"/api/verify-email?token={token}")
        self.assertEqual(response.status_code, 400)
        self.assert_html_result(
            response,
            heading="Verification Failed",
            text="expired",
        )

    def test_verify_email_invalid_token(self):
        response = self.client.get("/api/verify-email?token=invalid-token")
        self.assertEqual(response.status_code, 400)
        self.assert_html_result(
            response,
            heading="Verification Failed",
            text="invalid",
        )

    def test_verify_email_missing_token(self):
        response = self.client.get("/api/verify-email")
        self.assertEqual(response.status_code, 400)
        self.assert_html_result(
            response,
            heading="Verification Failed",
            text="incomplete",
        )

    def test_verify_email_wrong_action(self):
        import datetime

        payload = {
            "user_id": 1,
            "action": "password_reset",
            "exp": (
                datetime.datetime.now(datetime.timezone.utc)
                + datetime.timedelta(hours=24)
            ),
        }
        token = jwt.encode(payload, settings.SECRET_KEY, algorithm=JWT_ALGORITHM)
        response = self.client.get(f"/api/verify-email?token={token}")
        self.assertEqual(response.status_code, 400)
        self.assert_html_result(
            response,
            heading="Verification Failed",
            text="invalid",
        )

    def test_verify_email_user_not_found(self):
        token = self._make_token(99999)
        response = self.client.get(f"/api/verify-email?token={token}")
        self.assertEqual(response.status_code, 404)
        self.assert_html_result(
            response,
            heading="Verification Failed",
            text="could not find an account",
        )

    def test_verify_email_with_redirect_to(self):
        """Lead magnet flow: verify email then redirect to download."""
        user = User.objects.create_user(email="magnet@example.com")
        token = self._make_token(
            user.pk,
            redirect_to="/downloads/ai-cheat-sheet/file",
        )
        response = self.client.get(f"/api/verify-email?token={token}")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.url,
            "/downloads/ai-cheat-sheet/file",
        )

        user.refresh_from_db()
        self.assertTrue(user.email_verified)


@tag('core')
class UnsubscribeAPITest(TestCase):
    """Test GET/POST /api/unsubscribe?token= endpoint."""

    def _make_unsubscribe_token(self, user_id):
        """Helper to generate an unsubscribe JWT token (no expiry)."""
        payload = {
            "user_id": user_id,
            "action": "unsubscribe",
        }
        return jwt.encode(payload, settings.SECRET_KEY, algorithm=JWT_ALGORITHM)

    def test_unsubscribe_sets_unsubscribed(self):
        user = User.objects.create_user(email="unsub@example.com")
        self.assertFalse(user.unsubscribed)

        token = self._make_unsubscribe_token(user.pk)
        response = self.client.get(f"/api/unsubscribe?token={token}")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "unsubscribed")

        user.refresh_from_db()
        self.assertTrue(user.unsubscribed)

    def test_unsubscribe_mirrors_the_newsletter_preference(self):
        """Issue #1593: ``unsubscribed`` is enforced, but the preference dict
        is what the users API and the CRM export publish. Now that Maven
        writes ``newsletter: True`` at creation, a stale mirror would publish
        a flat contradiction of the member's own choice.
        """
        user = User.objects.create_user(
            email="mirror@example.com",
            email_preferences={"newsletter": True, "maven_emails": True},
        )
        token = self._make_unsubscribe_token(user.pk)
        self.client.get(f"/api/unsubscribe?token={token}")

        user.refresh_from_db()
        self.assertTrue(user.unsubscribed)
        self.assertFalse(user.email_preferences["newsletter"])
        # Scoped course emails are a separate decision and are untouched.
        self.assertTrue(user.email_preferences["maven_emails"])

    def test_unsubscribe_message_does_not_claim_all_emails(self):
        """The flag gates promotional sends only, so the old copy was untrue —
        and it contradicted the same Maven welcome that offers a separate
        course-email opt-out.
        """
        user = User.objects.create_user(email="copy@example.com")
        token = self._make_unsubscribe_token(user.pk)
        response = self.client.get(f"/api/unsubscribe?token={token}")

        self.assertNotContains(response, "unsubscribed from all emails")
        self.assertContains(response, "newsletter")
        self.assertContains(response, "marketing emails")

    def test_unsubscribe_leaves_access_and_membership_alone(self):
        """Leaving the newsletter costs the member nothing they were given."""
        user = User.objects.create_user(
            email="keeps-access@example.com",
            slack_member=True,
            email_preferences={"newsletter": True, "maven_emails": True},
        )
        token = self._make_unsubscribe_token(user.pk)
        self.client.get(f"/api/unsubscribe?token={token}")

        user.refresh_from_db()
        self.assertTrue(user.slack_member)
        self.assertTrue(user.email_preferences["maven_emails"])

    def test_unsubscribe_already_unsubscribed(self):
        user = User.objects.create_user(
            email="already-unsub@example.com",
            unsubscribed=True,
            email_preferences={"newsletter": False},
        )
        token = self._make_unsubscribe_token(user.pk)
        response = self.client.get(f"/api/unsubscribe?token={token}")
        self.assertEqual(response.status_code, 200)
        # A second click still shows the confirmation, never an error page.
        self.assertContains(response, "newsletter")

        user.refresh_from_db()
        self.assertTrue(user.unsubscribed)
        self.assertFalse(user.email_preferences["newsletter"])

    def test_unsubscribe_invalid_token(self):
        response = self.client.get("/api/unsubscribe?token=garbage")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Invalid")

    def test_unsubscribe_missing_token(self):
        response = self.client.get("/api/unsubscribe")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Token is required")

    def test_unsubscribe_wrong_action(self):
        payload = {
            "user_id": 1,
            "action": "verify_email",
        }
        token = jwt.encode(payload, settings.SECRET_KEY, algorithm=JWT_ALGORITHM)
        response = self.client.get(f"/api/unsubscribe?token={token}")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Invalid")

    def test_unsubscribe_user_not_found(self):
        token = self._make_unsubscribe_token(99999)
        response = self.client.get(f"/api/unsubscribe?token={token}")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "not found")

    def test_unsubscribe_token_no_expiry(self):
        """Unsubscribe tokens should work without an expiry."""
        user = User.objects.create_user(email="noexp@example.com")
        token = self._make_unsubscribe_token(user.pk)

        # Decode the token - should have no 'exp' claim
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[JWT_ALGORITHM],
            options={"verify_exp": False},
        )
        self.assertNotIn("exp", payload)

        # Token should still work
        response = self.client.get(f"/api/unsubscribe?token={token}")
        self.assertEqual(response.status_code, 200)

        user.refresh_from_db()
        self.assertTrue(user.unsubscribed)

    def test_unsubscribe_post_sets_unsubscribed(self):
        user = User.objects.create_user(email="post-unsub@example.com")
        token = self._make_unsubscribe_token(user.pk)

        response = self.client.post(
            f"/api/unsubscribe?token={token}",
            {"List-Unsubscribe": "One-Click"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode(), "Unsubscribed")

        user.refresh_from_db()
        self.assertTrue(user.unsubscribed)

    def test_unsubscribe_post_invalid_token_returns_400(self):
        response = self.client.post("/api/unsubscribe?token=garbage")
        self.assertEqual(response.status_code, 400)
        self.assertIn("Invalid unsubscribe link.", response.content.decode())


class SubscribePageTest(TestCase):
    def test_signed_in_member_can_subscribe_with_their_account_email(self):
        user = User.objects.create_user(email="verified@example.com", email_verified=True)
        self.client.force_login(user)

        page = self.client.get("/subscribe")

        self.assertContains(page, 'name="email"')
        self.assertContains(page, 'value="verified@example.com" readonly')

    """Test the /subscribe dedicated page."""

    def test_subscribe_page_uses_correct_template(self):
        response = self.client.get("/subscribe")
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "email_app/subscribe.html")

    def test_subscribe_page_contains_form(self):
        response = self.client.get("/subscribe")
        self.assertContains(response, "subscribe-form")
        self.assertContains(response, 'type="email"')
        self.assertContains(response, "Subscribe")
        self.assertNotContains(response, 'id="newsletter"')

    def test_subscribe_page_has_single_h1_and_metadata(self):
        response = self.client.get("/subscribe")
        content = response.content.decode()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(content.count("<h1"), 1)
        self.assertContains(
            response,
            "Subscribe to the AI Shipping Labs newsletter",
        )
        self.assertContains(
            response,
            '<h2 class="text-2xl font-semibold tracking-tight sm:text-3xl"',
        )
        self.assertContains(response, "Stay on top of the community")
        self.assertNotContains(response, "<h1>Stay on top of the community")
        self.assertContains(response, "<title>Subscribe | AI Shipping Labs</title>")
        self.assertContains(
            response,
            "Subscribe to the AI Shipping Labs newsletter for free updates",
        )

    def test_subscribe_page_suppresses_footer_newsletter(self):
        response = self.client.get("/subscribe")
        content = response.content.decode()

        self.assertEqual(content.count('class="subscribe-form '), 1)
        self.assertNotIn('id="newsletter"', content)
        self.assertIn(">Community<", content)
        self.assertIn(">Legal<", content)

    def test_subscribe_page_does_not_leak_template_comments(self):
        """Documentation comment in subscribe_form.html partial must not render to HTML."""
        response = self.client.get("/subscribe")
        content = response.content.decode()
        self.assertNotIn("Reusable newsletter subscribe form partial", content)
        self.assertNotIn("Optional context variables", content)


class FooterSubscribeFormTest(TestCase):
    """Test that the subscribe form appears in the site footer."""

    def test_homepage_footer_has_subscribe_form(self):
        response = self.client.get("/")
        content = response.content.decode()
        self.assertIn("subscribe-form", content)
        self.assertIn('type="email"', content)


class SubscriberAdminTest(TestCase):
    """Test admin subscriber list, filter, and CSV export."""

    def setUp(self):
        self.admin_user = User.objects.create_superuser(
            email="admin@example.com",
            password="adminpass123",
        )
        self.client.login(email="admin@example.com", password="adminpass123")

    def test_subscriber_admin_shows_users(self):
        User.objects.create_user(email="sub1@example.com", heard_from="podcast")
        User.objects.create_user(email="sub2@example.com")

        response = self.client.get("/admin/email_app/subscriber/")
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("sub1@example.com", content)
        self.assertIn("sub2@example.com", content)
        self.assertContains(response, '<td class="field-heard_from">A podcast</td>', html=True)

    def test_subscriber_admin_filter_verified(self):
        User.objects.create_user(
            email="verified@example.com", email_verified=True
        )
        User.objects.create_user(
            email="unverified@example.com", email_verified=False
        )

        response = self.client.get(
            "/admin/email_app/subscriber/?sub_status=verified"
        )
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("verified@example.com", content)
        self.assertNotIn("unverified@example.com", content)

    def test_subscriber_admin_filter_unsubscribed(self):
        User.objects.create_user(
            email="active@example.com", unsubscribed=False
        )
        User.objects.create_user(
            email="unsub@example.com", unsubscribed=True
        )

        response = self.client.get(
            "/admin/email_app/subscriber/?sub_status=unsubscribed"
        )
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("unsub@example.com", content)
        self.assertNotIn("active@example.com", content)

    def test_subscriber_admin_csv_export(self):
        user1 = User.objects.create_user(
            email="export1@example.com",
            email_verified=True,
            heard_from="other",
            heard_from_other="An engineering meetup",
        )
        user2 = User.objects.create_user(
            email="export2@example.com", email_verified=False
        )

        # Select both users and trigger CSV export
        response = self.client.post(
            "/admin/email_app/subscriber/",
            {
                "action": "export_csv",
                "_selected_action": [user1.pk, user2.pk, self.admin_user.pk],
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/csv")
        self.assertIn("subscribers.csv", response["Content-Disposition"])

        # Parse CSV content
        csv_file = io.StringIO(response.content.decode("utf-8"))
        rows = {row["Email"]: row for row in csv.DictReader(csv_file)}
        self.assertIn("export1@example.com", rows)
        self.assertIn("export2@example.com", rows)
        self.assertEqual(rows[user1.email]["Heard From"], "other")
        self.assertEqual(rows[user1.email]["Heard From Other"], "An engineering meetup")


class AccountResubscribeTest(TestCase):
    """Test that the /account page has a toggle to re-subscribe."""

    def test_account_page_shows_newsletter_toggle(self):
        User.objects.create_user(
            email="toggle@example.com",
            password="testpass123",
            unsubscribed=True,
        )
        self.client.login(email="toggle@example.com", password="testpass123")

        response = self.client.get("/account/")
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn("newsletter-toggle", content)
        self.assertIn("Newsletter", content)

    def test_account_api_resubscribe(self):
        user = User.objects.create_user(
            email="resub@example.com",
            password="testpass123",
            unsubscribed=True,
        )
        self.client.login(email="resub@example.com", password="testpass123")

        response = self.client.post(
            "/account/api/email-preferences",
            data=json.dumps({"newsletter": True}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["newsletter"])

        user.refresh_from_db()
        self.assertFalse(user.unsubscribed)


class TokenGenerationTest(TestCase):
    """Test JWT token generation for verification and unsubscribe."""

    def test_verification_token_contains_user_id(self):
        from email_app.views.newsletter import _generate_verification_token

        token = _generate_verification_token(42)
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[JWT_ALGORITHM]
        )
        self.assertEqual(payload["user_id"], 42)
        self.assertEqual(payload["action"], "verify_email")

    def test_verification_token_with_redirect_to(self):
        from email_app.views.newsletter import _generate_verification_token

        token = _generate_verification_token(
            42, redirect_to="/downloads/test/file"
        )
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[JWT_ALGORITHM]
        )
        self.assertEqual(payload["redirect_to"], "/downloads/test/file")

    def test_verification_token_without_redirect_to(self):
        from email_app.views.newsletter import _generate_verification_token

        token = _generate_verification_token(42)
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[JWT_ALGORITHM]
        )
        self.assertNotIn("redirect_to", payload)

    def test_verification_token_has_expiry(self):
        from email_app.views.newsletter import _generate_verification_token

        token = _generate_verification_token(42)
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[JWT_ALGORITHM]
        )
        self.assertIn("exp", payload)

    def test_unsubscribe_token_has_no_expiry(self):
        from email_app.views.newsletter import _generate_unsubscribe_token

        token = _generate_unsubscribe_token(42)
        payload = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[JWT_ALGORITHM],
            options={"verify_exp": False},
        )
        self.assertNotIn("exp", payload)
        self.assertEqual(payload["action"], "unsubscribe")


class SubscribeVerificationEmailHelperTest(TestCase):
    """Issue #605: newsletter email helper narrows best-effort failures."""

    def setUp(self):
        self.user = User.objects.create_user(email="newsletter-helper@example.com")

    @patch("email_app.views.newsletter.send_package_mail")
    def test_send_subscribe_verification_email_soft_fails_mail_error(
        self, mock_send,
    ):
        from community_base.mail.service import MailError

        mock_send.side_effect = MailError(
            "unknown mail purpose: lead_magnet_delivery"
        )

        from email_app.views.newsletter import _send_subscribe_verification_email

        with self.assertLogs("email_app.views.newsletter", level="ERROR") as logs:
            result = _send_subscribe_verification_email(
                self.user,
                redirect_to="/downloads/test",
            )

        self.assertIsNone(result)
        self.assertIn(
            (
                f"Failed to send verification email to {self.user.email} "
                f"(user_id={self.user.pk}, redirect_to=/downloads/test)"
            ),
            "\n".join(logs.output),
        )

    @patch("email_app.views.newsletter.send_package_mail")
    def test_send_subscribe_verification_email_unexpected_error_propagates(
        self, mock_send,
    ):
        mock_send.side_effect = RuntimeError("bad newsletter context")

        from email_app.views.newsletter import _send_subscribe_verification_email

        with self.assertRaisesRegex(RuntimeError, "bad newsletter context"):
            _send_subscribe_verification_email(self.user)

    @patch("email_app.views.newsletter.send_package_mail")
    def test_lead_magnet_helper_stores_scalar_resolver_inputs_only(
        self, mock_send,
    ):
        """A1.2 remainder slice 4: the caller persists no bearer link —
        only the sanitized ``return_path`` input and scalar copy (#1613).
        """
        from email_app.views.newsletter import _send_subscribe_verification_email

        _send_subscribe_verification_email(
            self.user,
            redirect_to="/downloads/ai-cheat-sheet/file",
        )

        self.assertEqual(mock_send.call_count, 1)
        _user, template_name, context = mock_send.call_args[0]
        self.assertEqual(template_name, "lead_magnet_delivery")
        self.assertNotIn("verify_url", context)
        self.assertNotIn("download_url", context)
        self.assertEqual(
            context["return_path"], "/downloads/ai-cheat-sheet/file",
        )
        self.assertEqual(context["resource_title"], "your resource")
        self.assertGreater(context["ttl_days"], 0)

    @patch("email_app.views.newsletter.send_package_mail")
    def test_subscribe_helper_stores_ttl_scalar_only(self, mock_send):
        from email_app.views.newsletter import _send_subscribe_verification_email

        _send_subscribe_verification_email(self.user)

        self.assertEqual(mock_send.call_count, 1)
        _user, template_name, context = mock_send.call_args[0]
        self.assertEqual(template_name, "email_verification_subscribe")
        self.assertNotIn("verify_url", context)
        self.assertEqual(set(context), {"ttl_days"})


# Issue #513 ----------------------------------------------------------------
# Subscriber/user reconciliation: subscribe path matches register path.


class SubscribeVerificationExpiresTest(TestCase):
    """Issue #513: ``subscribe_api`` sets ``verification_expires_at`` so the
    daily purge job (#452) cleans up newsletter signups that never verify.
    """

    @patch("email_app.views.newsletter._send_subscribe_verification_email")
    def test_new_subscriber_gets_verification_expires_at(self, _send):
        before = timezone.now()
        resp = self.client.post(
            "/api/subscribe",
            data=json.dumps({"email": "subscriber@example.com"}),
            content_type="application/json",
        )
        after = timezone.now()
        self.assertEqual(resp.status_code, 200)

        user = User.objects.get(email="subscriber@example.com")
        self.assertFalse(user.email_verified)
        self.assertIsNotNone(user.verification_expires_at)
        # Default TTL is 7 days; allow a small wallclock spread.
        lower = before + datetime.timedelta(days=7) - datetime.timedelta(seconds=5)
        upper = after + datetime.timedelta(days=7) + datetime.timedelta(seconds=5)
        self.assertGreaterEqual(user.verification_expires_at, lower)
        self.assertLessEqual(user.verification_expires_at, upper)

    @patch("email_app.views.newsletter._send_subscribe_verification_email")
    def test_existing_unverified_subscriber_keeps_original_expiry(self, _send):
        """Re-subscribing must NOT extend ``verification_expires_at`` —
        otherwise a typo-squatter could keep an unclaimed account alive
        forever by re-submitting the form daily.
        """
        original_expiry = timezone.now() + datetime.timedelta(days=2)
        User.objects.create_user(
            email="dup@example.com",
            verification_expires_at=original_expiry,
        )

        resp = self.client.post(
            "/api/subscribe",
            data=json.dumps({"email": "dup@example.com"}),
            content_type="application/json",
        )
        self.assertEqual(resp.status_code, 200)

        user = User.objects.get(email="dup@example.com")
        # Same row, same expiry — no extension on every re-subscribe.
        self.assertEqual(user.verification_expires_at, original_expiry)
        # And only one row exists for that email.
        self.assertEqual(
            User.objects.filter(email__iexact="dup@example.com").count(), 1,
        )

    @patch("email_app.views.newsletter._send_subscribe_verification_email")
    @override_settings(UNVERIFIED_USER_TTL_DAYS="14")
    def test_subscribe_respects_ttl_config(self, _send):
        """Operator-set TTL flows through to the User row, same as
        ``register_api``.
        """
        from integrations.config import clear_config_cache
        clear_config_cache()

        before = timezone.now()
        resp = self.client.post(
            "/api/subscribe",
            data=json.dumps({"email": "ttl14@example.com"}),
            content_type="application/json",
        )
        after = timezone.now()
        self.assertEqual(resp.status_code, 200)

        user = User.objects.get(email="ttl14@example.com")
        lower = before + datetime.timedelta(days=14) - datetime.timedelta(seconds=5)
        upper = after + datetime.timedelta(days=14) + datetime.timedelta(seconds=5)
        self.assertGreaterEqual(user.verification_expires_at, lower)
        self.assertLessEqual(user.verification_expires_at, upper)


class SubscribeSharedTtlHelperTest(TestCase):
    """Issue #513: ``resolve_unverified_ttl_days`` lives in
    ``accounts.services.verification`` and is imported by both
    ``accounts.views.auth`` and ``email_app.views.newsletter``.
    """

    def test_helper_lives_in_shared_location(self):
        from accounts.services.verification import resolve_unverified_ttl_days

        self.assertGreater(resolve_unverified_ttl_days(), 0)

    def test_newsletter_view_imports_shared_helper(self):
        """The newsletter view module imports the shared helper, not a
        re-implementation.
        """
        from accounts.services.verification import resolve_unverified_ttl_days
        from email_app.views import newsletter as newsletter_view

        self.assertIs(
            newsletter_view.resolve_unverified_ttl_days,
            resolve_unverified_ttl_days,
        )


class EmailVerificationTemplateCopyTest(TestCase):
    """Issue #767 split: signup and subscribe use distinct Relay templates.

    The website owns the purpose selection and dynamic context. Relay owns
    the subject and body copy.
    """

    def test_subscribe_dispatches_subscription_template_and_context(self):
        # A6.2 step 4: /api/subscribe hands the standard message to Relay's
        # double opt-in flow. The lead-magnet path still uses this site
        # template family, so the #767 copy contract is asserted on the
        # worker-rendered body of a real durable delivery (A1.2 slice 4).
        from unittest.mock import patch

        from email_app.views import newsletter as newsletter_view

        user = User.objects.create_user(email="render-sub@example.com")
        newsletter_view._send_subscribe_verification_email(user)

        stub = StubRelayClient()
        with (
            patch(
                "community_base.mail.backends.relay.configured_client",
                return_value=stub,
            ),
        ):
            deliver_pending_mail()

        self.assertEqual(len(stub.calls), 1)
        call = stub.calls[0]
        self.assertEqual(call["delivery"].recipient_email, "render-sub@example.com")
        self.assertEqual(
            call["delivery"].template_key, "email_verification_subscribe",
        )
        self.assertEqual(call["context"]["ttl_days"], 7)
        self.assertIn("/api/verify-email?token=", call["context"]["verify_url"])

    @patch("accounts.views.auth._probe_slack_membership_on_signup")
    def test_register_dispatches_signup_template_and_context(
        self, _probe,
    ):
        from unittest.mock import patch as mock_patch

        from email_app.testing import StubRelayClient

        resp = self.client.post(
            "/api/register",
            data=json.dumps({
                "email": "render-reg@example.com",
                "password": "secure1234",
            }),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 201)

        stub = StubRelayClient()
        with (
            mock_patch(
                "community_base.mail.backends.relay.configured_client",
                return_value=stub,
            ),
        ):
            deliver_pending_mail()

        self.assertEqual(len(stub.calls), 1)
        call = stub.calls[0]
        self.assertEqual(
            call["delivery"].recipient_email,
            "render-reg@example.com",
        )
        self.assertEqual(
            call["delivery"].template_key, "email_verification_signup",
        )
        self.assertEqual(call["context"]["ttl_days"], 7)
        self.assertIn("/api/verify-email?token=", call["context"]["verify_url"])
