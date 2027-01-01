"""Regression coverage for interrupted verification uploads and safe resume."""

import ast
from datetime import timedelta
from unittest.mock import ANY, call, patch

from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from django_q.models import Schedule

from email_app.models import CampaignDelivery, CampaignWave
from email_app.services.campaign_resume import CampaignResumeConflict, resume_pending_campaign
from email_app.services.campaign_waves import (
    WAVE_QUEUE_RETRY_SECONDS,
    WAVE_QUEUE_TIMEOUT_SECONDS,
    refresh_campaign_waves,
    release_initial_wave,
)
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


class MultiWaveStatsRefreshTests(RepermissionCampaignBase, TestCase):
    def setUp(self):
        super().setUp()
        now = timezone.now()
        self.campaign = self.make_campaign(
            status="sending",
            sent_count=98,
            relay_campaign_state="pending",
            audience_snapshotted_at=now,
        )
        self.wave1_key = f"aishl-campaign-{self.campaign.pk}-wave-1"
        self.wave2_key = f"aishl-campaign-{self.campaign.pk}-wave-2"
        self.campaign.relay_campaign_key = self.wave1_key
        self.campaign.relay_campaign_keys = [self.wave1_key, self.wave2_key]
        self.campaign.save()
        self.wave1_stats = {
            "status": "sent",
            "sent_count": 98,
            "bounce_count": 0,
            "complaint_count": 0,
        }
        self.wave1 = CampaignWave.objects.create(
            campaign=self.campaign,
            number=1,
            state=CampaignWave.State.COMPLETE,
            released_at=now - timedelta(hours=25),
            completed_at=now - timedelta(minutes=5),
            relay_campaign_key=self.wave1_key,
            relay_campaign_stats=self.wave1_stats,
        )
        self.wave2 = CampaignWave.objects.create(
            campaign=self.campaign,
            number=2,
            state=CampaignWave.State.SENDING,
            released_at=now - timedelta(minutes=2),
            relay_campaign_key=self.wave2_key,
            relay_campaign_stats=None,
        )
        u1 = self.make_user("w1-sent")
        u2 = self.make_user("w2-pending")
        self.d1 = CampaignDelivery.objects.create(
            campaign=self.campaign,
            wave=self.wave1,
            user=u1,
            recipient_email=u1.email,
            recipient_user_pk=u1.pk,
            state=CampaignDelivery.State.SENT,
        )
        self.d2 = CampaignDelivery.objects.create(
            campaign=self.campaign,
            wave=self.wave2,
            user=u2,
            recipient_email=u2.email,
            recipient_user_pk=u2.pk,
            state=CampaignDelivery.State.PENDING,
        )

    @patch("email_app.services.relay_campaigns.alert_relay_campaign_failure")
    @patch("email_app.services.relay_campaigns.get_native_campaign_stats")
    def test_pending_wave2_missing_in_relay_does_not_fail_when_wave1_already_sent(
        self, mock_stats, mock_alert,
    ):
        mock_stats.side_effect = [self.wave1_stats, None]

        snapshot = refresh_campaign_waves(self.campaign.pk)

        self.wave1.refresh_from_db()
        self.wave2.refresh_from_db()
        self.assertEqual(
            mock_stats.call_args_list,
            [
                call(self.wave1_key),
                call(self.wave2_key, allow_not_found=True),
            ],
        )
        self.assertIsNotNone(self.wave1.relay_stats_synced_at)
        self.assertIsNone(self.wave2.relay_campaign_stats)
        self.assertIsNone(self.wave2.relay_stats_synced_at)
        self.assertEqual(snapshot.status, "sending")
        self.assertEqual(snapshot.relay_campaign_error, "")
        mock_alert.assert_not_called()

    @patch("email_app.services.relay_campaigns.alert_relay_campaign_failure")
    @patch("email_app.services.relay_campaigns.get_native_campaign_stats")
    def test_queued_wave2_404_still_fails_loudly_and_alerts_wave2_key(
        self, mock_stats, mock_alert,
    ):
        self.campaign.relay_campaign_state = "queued"
        self.campaign.save(update_fields=["relay_campaign_state"])
        error = RelayCampaignApiError("HTTP 404 external_key=not_found", status_code=404)
        mock_stats.side_effect = [self.wave1_stats, error]

        with self.assertRaises(RelayCampaignApiError):
            refresh_campaign_waves(self.campaign.pk)

        self.assertEqual(
            mock_stats.call_args_list,
            [call(self.wave1_key), call(self.wave2_key)],
        )
        mock_alert.assert_called_once_with(
            self.campaign, "wave stats refresh", error, relay_key=self.wave2_key,
        )

    @patch("email_app.services.relay_campaigns.alert_relay_campaign_failure")
    @patch("email_app.services.relay_campaigns.get_native_campaign_stats")
    def test_dispatched_wave2_timed_out_404_still_fails_loudly(
        self, mock_stats, mock_alert,
    ):
        self.campaign.relay_campaign_state = "timed_out"
        self.campaign.save(update_fields=["relay_campaign_state"])
        self.d2.state = CampaignDelivery.State.DISPATCHING
        self.d2.save(update_fields=["state"])
        error = RelayCampaignApiError("HTTP 404 external_key=not_found", status_code=404)
        mock_stats.side_effect = [self.wave1_stats, error]

        with self.assertRaises(RelayCampaignApiError):
            refresh_campaign_waves(self.campaign.pk)

        self.assertEqual(
            mock_stats.call_args_list,
            [call(self.wave1_key), call(self.wave2_key)],
        )
        mock_alert.assert_called_once_with(
            self.campaign, "wave stats refresh", error, relay_key=self.wave2_key,
        )

    @patch("email_app.services.relay_campaigns.alert_relay_campaign_failure")
    @patch("email_app.services.relay_campaigns.get_native_campaign_stats")
    def test_wave1_404_still_fails_loudly_while_wave2_is_pending(
        self, mock_stats, mock_alert,
    ):
        error = RelayCampaignApiError("HTTP 404 external_key=not_found", status_code=404)
        mock_stats.side_effect = error

        with self.assertRaises(RelayCampaignApiError):
            refresh_campaign_waves(self.campaign.pk)

        mock_stats.assert_called_once_with(self.wave1_key)
        mock_alert.assert_called_once_with(
            self.campaign, "wave stats refresh", error, relay_key=self.wave1_key,
        )

    def test_release_initial_wave_sets_extended_q_timeout(self):
        wave3 = CampaignWave.objects.create(campaign=self.campaign, number=3)
        u3 = self.make_user("w3-pending")
        CampaignDelivery.objects.create(
            campaign=self.campaign,
            wave=wave3,
            user=u3,
            recipient_email=u3.email,
            recipient_user_pk=u3.pk,
            state=CampaignDelivery.State.PENDING,
        )

        release_initial_wave(wave3, source="test-release")

        sched = Schedule.objects.get(
            func="email_app.tasks.send_campaign.send_campaign_batch",
            name__contains="wave 3",
        )
        kwargs = ast.literal_eval(sched.kwargs)
        self.assertEqual(kwargs["q_options"]["timeout"], WAVE_QUEUE_TIMEOUT_SECONDS)
        self.assertEqual(kwargs["q_options"]["retry"], WAVE_QUEUE_RETRY_SECONDS)
        self.assertGreater(
            kwargs["q_options"]["retry"],
            kwargs["q_options"]["timeout"],
        )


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
