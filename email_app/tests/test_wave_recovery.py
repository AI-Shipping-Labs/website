"""Regression coverage for interrupted verification uploads and safe resume."""

from datetime import timedelta
from unittest.mock import ANY, patch

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from email_app.models import CampaignDelivery, CampaignWave
from email_app.services.campaign_resume import CampaignResumeConflict, resume_pending_campaign
from email_app.services.campaign_waves import refresh_campaign_waves
from email_app.services.relay_campaigns import RelayCampaignApiError, queue_native_campaign
from email_app.services.wave_upload import deadline_members, sync_wave_members
from email_app.tests.test_campaign_waves_1594 import RepermissionCampaignBase


class DeadlineWaveTests(RepermissionCampaignBase, TestCase):
    def setUp(self):
        super().setUp()
        self.campaign = self.make_campaign(
            status="needs_attention", verify_deadline_days=2,
            relay_campaign_state="timed_out", relay_campaign_error="stalled",
            audience_snapshotted_at=timezone.now(),
        )
        self.key = f"aishl-campaign-{self.campaign.pk}-wave-1"
        self.campaign.relay_campaign_key = self.key
        self.campaign.relay_campaign_keys = [self.key]
        self.campaign.save()
        self.wave = CampaignWave.objects.create(
            campaign=self.campaign, number=1, state="sending",
            released_at=timezone.now(), relay_campaign_key=self.key,
        )
        self.delivery = self.add_recipient("first")

    def add_recipient(self, suffix, **kwargs):
        user = self.make_user(suffix, **kwargs)
        return CampaignDelivery.objects.create(
            campaign=self.campaign, wave=self.wave, user=user,
            recipient_email=user.email, recipient_user_pk=user.pk,
        )

    @patch("integrations.config.site_base_url", return_value="https://example.org")
    def test_query_count_and_changed_email(self, base_url):
        second = self.add_recipient("second")
        self.add_recipient("verified", email_verified=True)
        self.add_recipient("unsub", unsubscribed=True)
        self.add_recipient("changed").user.__class__.objects.filter(
            email="changed@example.com",
        ).update(email="new@example.com")
        with self.assertNumQueries(1):
            members, verified, ids = deadline_members(self.campaign, self.wave.deliveries.all())
        base_url.assert_called_once_with()
        self.assertEqual(ids, [self.delivery.pk, second.pk])
        self.assertEqual(verified, [])
        links = []
        for member, pk in zip(members, ids, strict=True):
            ctx = member["metadata"]["relay_campaign_context"]
            self.assertEqual(ctx["client_recipient_key"], str(pk))
            self.assertTrue(ctx["verify_email_url"].startswith("https://example.org/api/verify-email?token="))
            links.append(ctx["verify_email_url"])
        self.assertNotEqual(*links)

    @patch("email_app.services.relay_campaigns.get_native_campaign_stats", return_value=None)
    def test_missing_relay_campaign_preserves_needs_attention(self, stats):
        snapshot = refresh_campaign_waves(self.campaign.pk)
        self.wave.refresh_from_db()
        self.assertEqual(snapshot.status, "needs_attention")
        self.assertEqual(snapshot.relay_campaign_error, "stalled")
        self.assertIsNone(self.wave.relay_stats_synced_at)
        stats.assert_called_once_with(self.key, allow_not_found=True)

    @patch("email_app.services.wave_resume.get_native_campaign_stats", return_value=None)
    @patch("jobs.tasks.async_task", return_value="task")
    def test_resume_once_under_original_key(self, enqueue, stats):
        result = resume_pending_campaign(self.campaign.pk)
        self.assertEqual(result.external_key, self.key)
        with self.assertRaises(CampaignResumeConflict):
            resume_pending_campaign(self.campaign.pk)
        enqueue.assert_called_once_with(
            "email_app.tasks.send_campaign.send_campaign_batch", self.campaign.pk,
            delivery_ids=[self.delivery.pk], wave_id=self.wave.pk, task_name=ANY,
        )

    @patch("email_app.services.wave_resume.get_native_campaign_stats")
    @patch("jobs.tasks.async_task")
    def test_rejects_relay_campaign_uncertainty_live_work_and_ambiguous(self, enqueue, stats):
        stats.side_effect = [{"status": "queued"}, RelayCampaignApiError("offline"), None, None]
        for _ in range(2):
            with self.assertRaises(CampaignResumeConflict):
                resume_pending_campaign(self.campaign.pk)
        with patch("email_app.services.wave_resume.live_batch_delivery_ids", return_value={self.delivery.pk}):
            with self.assertRaises(CampaignResumeConflict):
                resume_pending_campaign(self.campaign.pk)
        self.delivery.state = "ambiguous"
        self.delivery.save()
        with self.assertRaises(CampaignResumeConflict):
            resume_pending_campaign(self.campaign.pk)
        enqueue.assert_not_called()

    @patch("email_app.services.wave_upload._campaign_api_request")
    @patch("email_app.services.relay_campaigns._campaign_api_request")
    def test_deadline_queue_preserves_context_and_key(self, api, lists):
        counts = {"recipient_count": 1, "skipped_count": 0}
        api.side_effect = [None, {}, counts, counts]
        lists.side_effect = [None, {}]
        queue_native_campaign(self.campaign, self.wave.deliveries.all(), external_key=self.key)
        self.assertEqual(lists.call_args_list[0].args[0], "GET")
        self.assertTrue(lists.call_args.args[1].endswith("/members/bulk-upsert"))
        self.assertTrue(api.call_args_list[1].kwargs["payload"]["allow_unverified"])
        self.assertEqual(api.call_args.args[1], f"/api/campaigns/{self.key}/queue")


class WaveUploadTests(SimpleTestCase):
    def member(self, pk):
        return {
            "email": f"user{pk}@example.org", "source_object_key": str(pk),
            "metadata": {"relay_campaign_context": {"client_recipient_key": str(pk)}},
        }

    @patch("email_app.services.wave_upload._campaign_api_request")
    def test_resume_skips_only_fresh_matching_uploads(self, api):
        now = timezone.now()
        remote = []
        for pk in range(55):
            row = self.member(pk)
            row.update(active=True, updated_at=now.isoformat(), metadata={"wave_delivery_id": str(pk)})
            remote.append(row)
        remote[1]["updated_at"] = (now - timedelta(hours=2)).isoformat()
        remote[2]["metadata"] = {}
        remote[3]["email"] = "old@example.org"
        api.return_value = {"members": remote, "has_more": False}
        sync_wave_members("key", {}, {}, [self.member(i) for i in range(4)], None)
        calls = api.call_args_list
        self.assertEqual([len(c.kwargs["payload"]["source_object_keys"]) for c in calls[1:3]], [50, 1])
        uploaded = calls[3].kwargs["payload"]["members"]
        self.assertEqual([m["metadata"]["wave_delivery_id"] for m in uploaded], ["1", "2", "3"])
        self.assertIn("relay_campaign_context", uploaded[0]["metadata"])

    @patch("email_app.services.wave_upload._campaign_api_request")
    def test_truncated_list_blocks_writes(self, api):
        api.return_value = {"members": [], "has_more": True}
        with self.assertRaises(RelayCampaignApiError):
            sync_wave_members("key", {}, {}, [self.member(1)], None)
        api.assert_called_once_with(
            "GET", "/api/recipient-lists/key/members", params={"limit": 10000},
            allow_not_found=True, session=None,
        )
