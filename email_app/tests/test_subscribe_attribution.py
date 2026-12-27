import csv
import io

from django.test import TestCase

from accounts.models import Token, User
from accounts.services.auth_throttle import clear_auth_throttle_cache


class SubscribeAttributionTest(TestCase):
    def setUp(self):
        clear_auth_throttle_cache()
        self.addCleanup(clear_auth_throttle_cache)

    def _subscribe(self, email, **answers):
        response = self.client.post(
            "/api/subscribe",
            {"email": email, **answers},
            content_type="application/json",
        )
        self.assertEqual(response.json()["status"], "ok")
        return User.objects.get(email=email)

    def test_guest_answer_keeps_source_and_discards_unselected_other(self):
        user = self._subscribe(
            "podcast@example.com", heard_from="podcast", heard_from_other="discard me"
        )
        self.assertEqual(user.heard_from, "podcast")
        self.assertEqual(user.heard_from_other, "")

    def test_guest_other_is_trimmed_and_limited(self):
        user = self._subscribe(
            "other@example.com",
            heard_from="other",
            heard_from_other="  " + "x" * 255 + "excess  ",
        )
        self.assertEqual(user.heard_from, "other")
        self.assertEqual(user.heard_from_other, "x" * 255)

    def test_guest_can_skip_question(self):
        user = self._subscribe("skip@example.com")
        self.assertEqual((user.heard_from, user.heard_from_other), ("", ""))

    def test_invalid_optional_choice_does_not_block_signup(self):
        for index, value in enumerate(("unsupported", ["other"])):
            with self.subTest(value=value):
                user = self._subscribe(
                    f"invalid-{index}@example.com",
                    heard_from=value,
                    heard_from_other="discard me",
                )
                self.assertEqual((user.heard_from, user.heard_from_other), ("", ""))

    def test_invalid_other_text_does_not_block_signup(self):
        user = self._subscribe(
            "invalid-text@example.com", heard_from="other", heard_from_other=["oops"]
        )
        self.assertEqual((user.heard_from, user.heard_from_other), ("other", ""))

    def test_anonymous_submit_cannot_add_attribution_to_an_existing_account(self):
        user = User.objects.create_user(email="existing@example.com", email_verified=True)
        existing = self._subscribe(
            user.email, heard_from="other", heard_from_other="someone else's answer"
        )
        self.assertEqual(existing.pk, user.pk)
        self.assertEqual((existing.heard_from, existing.heard_from_other), ("", ""))

    def test_verified_owner_can_supply_their_first_answer(self):
        user = User.objects.create_user(
            email="member@example.com", email_verified=True, unsubscribed=True
        )
        self.client.force_login(user)

        updated = self._subscribe(
            user.email, heard_from="other", heard_from_other="  A local meetup  "
        )
        self.assertFalse(updated.unsubscribed)
        self.assertEqual((updated.heard_from, updated.heard_from_other), ("other", "A local meetup"))

        updated = self._subscribe(user.email, heard_from="google")
        self.assertEqual((updated.heard_from, updated.heard_from_other), ("other", "A local meetup"))


class SubscriberAttributionReportingTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = User.objects.create_superuser(email="admin@example.com")
        cls.token = Token.objects.create(user=cls.admin, name="reporting-test")
        cls.subscriber = User.objects.create_user(
            email="subscriber@example.com",
            heard_from="other",
            heard_from_other="An engineering meetup",
        )

    def test_admin_subscriber_detail_shows_attribution(self):
        self.client.force_login(self.admin)
        response = self.client.get(f"/admin/email_app/subscriber/{self.subscriber.pk}/change/")
        self.assertContains(response, '<div class="readonly">Other</div>', html=True)
        self.assertContains(
            response, '<div class="readonly">An engineering meetup</div>', html=True
        )

    def test_admin_csv_exports_attribution(self):
        self.client.force_login(self.admin)
        response = self.client.post(
            "/admin/email_app/subscriber/",
            {"action": "export_csv", "_selected_action": [self.subscriber.pk]},
        )
        self.assertEqual(response["Content-Type"], "text/csv")
        row, = csv.DictReader(io.StringIO(response.content.decode()))
        self.assertEqual(row["Email"], self.subscriber.email)
        self.assertEqual(row["Heard From"], "other")
        self.assertEqual(row["Heard From Other"], "An engineering meetup")

    def test_user_api_returns_attribution(self):
        response = self.client.get(
            f"/api/users/{self.subscriber.email}",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )
        self.assertEqual(response.json()["heard_from"], "other")
        self.assertEqual(response.json()["heard_from_other"], "An engineering meetup")
