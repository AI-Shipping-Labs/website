"""API surface for the verify-or-delete campaign."""

import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from accounts.models import DeletedUserArchive, Token
from email_app.models import CampaignDelivery, CampaignWave, EmailCampaign, EmailLog
from email_app.services.relay_campaign_control import reconcile_native_campaign_deliveries
from tests.fixtures import TierSetupMixin, create_user_with_membership

User = get_user_model()


class CampaignVerifyApiTest(TierSetupMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        staff = User.objects.create_user(
            email="staff-verify@test.com", password="pw", is_staff=True,
            email_verified=True,
        )
        cls.token = Token.objects.create(user=staff, name="verify")
        cls.campaign = EmailCampaign.objects.create(
            subject="Confirm",
            body="Body",
            audience_verification="unverified_only",
            verify_deadline_days=7,
            status="sent",
        )
        cls.target = create_user_with_membership(
            email="target@example.com", tier=cls.free_tier, email_verified=False,
        )
        log = EmailLog.objects.create(
            campaign=cls.campaign,
            user=cls.target,
            recipient_email=cls.target.email,
            email_type="campaign_verify_deadline",
        )
        CampaignDelivery.objects.create(
            campaign=cls.campaign,
            user=cls.target,
            recipient_user_pk=cls.target.pk,
            recipient_email=cls.target.email,
            state=CampaignDelivery.State.SENT,
            email_log=log,
            completed_at=timezone.now() - timedelta(days=8),
        )

    def call(self, method, path, body=None):
        return getattr(self.client, method)(
            path,
            data=json.dumps(body) if body is not None else None,
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Token {self.token.key}",
        )

    def purge_path(self):
        return f"/api/campaigns/{self.campaign.pk}/unverified-deletion"

    def test_default_call_is_a_dry_run(self):
        response = self.call("post", self.purge_path(), {})

        self.assertTrue(response.json()["dry_run"])
        self.assertEqual(response.json()["reasons"], {"deletable": 1})
        self.assertTrue(User.objects.filter(pk=self.target.pk).exists())

    def test_real_run_requires_explicit_confirmation(self):
        response = self.call("post", self.purge_path(), {"dry_run": False})

        self.assertEqual(response.status_code, 422)
        self.assertTrue(User.objects.filter(pk=self.target.pk).exists())

    def test_deadline_purge_accepts_confirmed_relay_send_with_generic_log(self):
        EmailLog.objects.filter(campaign=self.campaign).delete()
        sent_at = timezone.now() - timedelta(days=8)
        wave = CampaignWave.objects.create(
            campaign=self.campaign, number=1, released_at=sent_at,
            relay_campaign_key=f"aishl-campaign-{self.campaign.pk}-wave-1",
        )
        delivery = self.campaign.deliveries.get()
        delivery.wave = wave
        delivery.state = CampaignDelivery.State.PENDING
        delivery.completed_at = None
        delivery.save(update_fields=["wave", "state", "completed_at"])
        with (
            patch("email_app.services.relay_campaign_control.timezone.now", return_value=sent_at),
            patch(
                "email_app.services.relay_campaign_control.fetch_relay_recipient_statuses",
                return_value=({str(delivery.pk): "relay-ses-id"}, set()),
            ),
        ):
            reconcile_native_campaign_deliveries(self.campaign)

        preview = self.call("post", self.purge_path(), {}).json()
        self.assertEqual(preview["reasons"], {"deletable": 1})
        self.assertTrue(User.objects.filter(pk=self.target.pk).exists())
        result = self.call(
            "post", self.purge_path(), {"dry_run": False, "confirm": "delete"},
        ).json()
        self.assertEqual(result["deleted"], 1)
        self.assertFalse(User.objects.filter(pk=self.target.pk).exists())
        self.assertTrue(DeletedUserArchive.objects.filter(original_user_id=self.target.pk).exists())

    def test_deadline_purge_requires_matching_provider_id_for_generic_log(self):
        delivery = self.campaign.deliveries.get()
        delivery.wave = CampaignWave.objects.create(
            campaign=self.campaign, number=1, released_at=delivery.completed_at,
            relay_campaign_key=f"aishl-campaign-{self.campaign.pk}-wave-1",
        )
        delivery.ses_message_id = "relay-ses-id"
        delivery.save(update_fields=["wave", "ses_message_id"])
        EmailLog.objects.filter(pk=delivery.email_log_id).update(
            email_type="campaign", ses_message_id="other-ses-id",
        )

        payload = self.call(
            "post", self.purge_path(), {"dry_run": False, "confirm": "delete"},
        ).json()

        self.assertEqual(payload["due_deliveries"], 0)
        self.assertTrue(User.objects.filter(pk=self.target.pk).exists())

    def test_confirmed_run_deletes_and_backup_is_exportable(self):
        response = self.call(
            "post", self.purge_path(), {"dry_run": False, "confirm": "delete"},
        )

        self.assertEqual(response.json()["deleted"], 1)
        self.assertFalse(User.objects.filter(pk=self.target.pk).exists())
        export = self.call(
            "get", f"/api/campaigns/{self.campaign.pk}/deleted-users",
        ).json()
        self.assertEqual(export["total"], 1)
        self.assertEqual(export["results"][0]["email"], "target@example.com")
        self.assertEqual(DeletedUserArchive.objects.count(), 1)

    def test_unknown_campaign_is_404_and_plain_campaign_is_409(self):
        self.assertEqual(
            self.call("post", "/api/campaigns/99999/unverified-deletion", {}).status_code,
            404,
        )
        plain = EmailCampaign.objects.create(subject="p", body="b")
        self.assertEqual(
            self.call("post", f"/api/campaigns/{plain.pk}/unverified-deletion", {}).status_code,
            409,
        )

    def test_audit_endpoint_returns_age_buckets(self):
        response = self.call("get", "/api/campaigns/unverified-audit")

        self.assertEqual(response.json()["unverified"]["total"], 1)
        self.assertIn("under_30_days", response.json()["by_signup_age"])

    def test_endpoints_require_a_token(self):
        for path in (
            "/api/campaigns/unverified-audit",
            f"/api/campaigns/{self.campaign.pk}/deleted-users",
        ):
            self.assertEqual(self.client.get(path).status_code, 401)

    def test_deadline_can_be_set_only_on_unverified_campaigns(self):
        ok = self.call("post", "/api/campaigns", {
            "subject": "s", "body": "b",
            "audience_verification": "unverified_only",
            "verify_deadline_days": 7,
        })
        bad = self.call("post", "/api/campaigns", {
            "subject": "s", "body": "b", "verify_deadline_days": 7,
        })

        self.assertEqual(ok.status_code, 201)
        self.assertEqual(ok.json()["verify_deadline_days"], 7)
        self.assertEqual(bad.status_code, 422)

    def test_sent_campaign_deletion_promise_is_immutable(self):
        deadline = self.call(
            "patch", f"/api/campaigns/{self.campaign.pk}",
            {"verify_deadline_days": 1},
        )
        audience = self.call(
            "patch", f"/api/campaigns/{self.campaign.pk}",
            {"audience_verification": "everyone"},
        )
        body = self.call(
            "patch", f"/api/campaigns/{self.campaign.pk}",
            {"body": "Confirm your email."},
        )
        subject = self.call(
            "patch", f"/api/campaigns/{self.campaign.pk}",
            {"subject": "Confirm now"},
        )

        self.campaign.refresh_from_db()
        self.assertEqual(deadline.status_code, 422)
        self.assertEqual(audience.status_code, 422)
        self.assertEqual(body.status_code, 422)
        self.assertEqual(subject.status_code, 422)
        self.assertEqual(self.campaign.verify_deadline_days, 7)
        self.assertEqual(self.campaign.audience_verification, "unverified_only")
        self.assertEqual(self.campaign.body, "Body")
        self.assertEqual(self.campaign.subject, "Confirm")
