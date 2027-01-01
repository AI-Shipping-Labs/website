"""Unit and integration tests for Relay campaign and newsletter delivery (Path B)."""

import json
import re
import uuid
from io import StringIO
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.cache import caches
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings, tag
from django.urls import reverse
from django.utils import timezone

from email_app.models import CampaignDelivery, EmailCampaign
from email_app.services.relay_campaigns import (
    RelayCampaignApiError,
    _campaign_api_request,
    alert_relay_campaign_failure,
    preview_native_test_campaign,
    queue_native_campaign,
    queue_native_test_campaign,
    validate_native_campaign_recipient_counts,
)
from email_app.tasks.send_campaign import (
    send_campaign_batch,
)
from tests.fixtures import TierSetupMixin, create_user_with_membership

User = get_user_model()


@tag("core")
class RelayCampaignRecipientCountTest(SimpleTestCase):
    def test_unknown_and_unreported_skips_share_the_legacy_tolerance(self):
        for explained, unknown in ((266, 205), (265, 206)):
            with self.subTest(unknown=unknown):
                response = {
                    "recipient_count": 1584,
                    "skipped_count": 472,
                    "skip_reason_counts": {"suppressed": explained, "unknown": unknown},
                }
                with self.assertRaisesRegex(RelayCampaignApiError, "preflight recipient count mismatch"):
                    validate_native_campaign_recipient_counts(2056, response, stage="preflight")

    def test_explained_skips_do_not_excuse_a_total_mismatch(self):
        response = {
            "recipient_count": 1583,
            "skipped_count": 472,
            "skip_reason_counts": {"suppressed": 472},
        }
        with self.assertRaisesRegex(RelayCampaignApiError, "preflight recipient count mismatch"):
            validate_native_campaign_recipient_counts(2056, response, stage="preflight")

    def test_missing_breakdown_preserves_legacy_tolerance(self):
        for expected in (50, 2056):
            limit = max(10, expected // 10)
            with self.subTest(expected=expected):
                response = {"recipient_count": expected - limit, "skipped_count": limit}
                validate_native_campaign_recipient_counts(expected, response, stage="preflight")
                response = {"recipient_count": expected - limit - 1, "skipped_count": limit + 1}
                with self.assertRaisesRegex(RelayCampaignApiError, "preflight recipient count mismatch"):
                    validate_native_campaign_recipient_counts(expected, response, stage="preflight")


@tag("core")
class RelayCampaignDeliveryTest(TierSetupMixin, TestCase):
    def setUp(self):
        super().setUp()
        # The 60-minute alert cooldown lives in the django_q cache; campaign
        # pks repeat across rolled-back tests, so a stale entry would silence
        # the delivery assertions below.
        caches["django_q"].clear()
        self.user = create_user_with_membership(
            email=f"recipient-{uuid.uuid4().hex[:8]}@test.com",
            tier=self.free_tier,
            email_verified=True,
            unsubscribed=False,
        )
        self.campaign = EmailCampaign.objects.create(
            subject="Relay Campaign Test Subject",
            body="Hello **member**, this is a test newsletter body.",
            status="sending",
            audience_snapshotted_at=timezone.now(),
        )
        self.delivery = CampaignDelivery.objects.create(
            campaign=self.campaign,
            user=self.user,
            recipient_user_pk=self.user.pk,
            recipient_email=self.user.email,
            state=CampaignDelivery.State.PENDING,
        )

    @patch("email_app.services.relay_campaigns._native_members")
    @patch("email_app.services.relay_campaigns._campaign_api_request")
    def test_campaign_with_472_explained_skips_can_queue(self, mock_request, mock_members):
        self.campaign.relay_campaign_state = "pending"
        self.campaign.save(update_fields=["relay_campaign_state"])
        included_ids = list(range(self.delivery.pk, self.delivery.pk + 2056))
        mock_members.return_value = ([], included_ids)
        counts = {"recipient_count": 1584, "skipped_count": 472}
        recount = counts | {"skip_reason_counts": {
            "suppressed": 335, "unverified": 65, "audience_unsubscribe": 35,
            "global_unsubscribe": 31, "hard_bounce": 6,
        }}
        for queue_response in ({"queued": True} | counts, {"queued": True} | recount):
            with self.subTest(queue_reports_reasons="skip_reason_counts" in queue_response):
                mock_request.side_effect = [None, {}, {}, recount, queue_response]
                result = send_campaign_batch(self.campaign.pk, delivery_ids=[self.delivery.pk])
                self.assertTrue(result["relay_queued"])
                self.assertTrue(mock_request.call_args.args[1].endswith("/queue"))
                self.delivery.refresh_from_db()
                self.assertEqual(self.delivery.state, CampaignDelivery.State.DISPATCHING)
                self.delivery.state = CampaignDelivery.State.PENDING
                self.delivery.save(update_fields=["state"])

    @patch("email_app.services.relay_campaigns._native_members")
    @patch("email_app.services.relay_campaigns._campaign_api_request")
    def test_queue_does_not_inherit_recount_reasons_when_queue_evidence_differs(
        self, mock_request, mock_members,
    ):
        mock_members.return_value = ([], list(range(2056)))
        recount = {
            "recipient_count": 1584, "skipped_count": 472,
            "skip_reason_counts": {"suppressed": 472},
        }
        for queued in (
            {"recipient_count": 1584, "skipped_count": 472, "skip_reason_counts": {"unknown": 472}},
            {"recipient_count": 1583, "skipped_count": 473},
        ):
            with self.subTest(queued=queued):
                mock_request.side_effect = [None, {}, {}, recount, queued]
                with self.assertRaisesRegex(RelayCampaignApiError, "queue recipient count mismatch"):
                    queue_native_campaign(self.campaign, [])

    @override_settings(
        RELAY_BASE_URL="https://relay.test.datatalks.club",
        RELAY_API_KEY="test-relay-key-123",
        PUBLIC_BASE_URL="https://aishippinglabs.test",
    )
    @override_settings(
        RELAY_BASE_URL="https://relay.test.datatalks.club",
        RELAY_API_KEY="test-relay-key-123",
    )
    @patch("email_app.services.relay_campaigns.requests.Session.request")
    def test_pending_campaign_queues_exact_snapshot_through_relay_campaign_api(self, mock_request):
        self.campaign.relay_campaign_state = "pending"
        self.campaign.body = "large campaign body " * 5_000
        self.campaign.save(update_fields=["relay_campaign_state", "body"])
        responses = []
        for status, document in [
            (404, {}),
            (200, {"recipient_list": {}}),
            (200, {"recipient_list": {}}),
            (201, {"campaign": {"status": "draft"}}),
            (200, {"recipient_count": 1, "skipped_count": 0}),
            (200, {"queued": True, "recipient_count": 1, "skipped_count": 0,
                   "campaign": {"status": "queued"}}),
        ]:
            response = MagicMock()
            response.status_code = status
            response.json.return_value = document
            responses.append(response)
        mock_request.side_effect = responses

        result = send_campaign_batch(
            self.campaign.pk,
            delivery_ids=[self.delivery.pk],
            send_delay=0,
        )

        self.assertEqual(result["relay_campaign_key"], f"aishl-campaign-{self.campaign.pk}")
        self.assertTrue(result["relay_queued"])
        self.assertEqual(mock_request.call_count, 6)
        # No contact writes happen during queueing: eligibility is handled by
        # Relay's recount, never by /api/contacts or /api/contacts/imports.
        self.assertFalse(
            any(call.args[1].endswith(("/api/contacts", "/api/contacts/imports"))
                for call in mock_request.call_args_list)
        )
        clear_call = mock_request.call_args_list[1]
        self.assertTrue(clear_call.args[1].endswith("/members/reconcile"))
        self.assertEqual(clear_call.kwargs["json"]["members"], [])
        list_call = mock_request.call_args_list[2]
        self.assertTrue(list_call.args[1].endswith("/members/bulk-upsert"))
        member = list_call.kwargs["json"]["members"][0]
        self.assertEqual(member["source_object_key"], f"website-user-{self.user.pk}")
        # List uploads must never subscribe missing contacts: the flag
        # resurrected unsubscribed members at Relay.
        self.assertNotIn("subscribe_if_missing", member)
        recipient_context = member["metadata"]["relay_campaign_context"]
        self.assertEqual(set(recipient_context), {"verify_email_url", "client_recipient_key"})
        self.assertNotIn(self.campaign.body, json.dumps(list_call.kwargs["json"]))
        self.assertLess(len(json.dumps(list_call.kwargs["json"])), 2_000)
        campaign_call = mock_request.call_args_list[3]
        self.assertEqual(campaign_call.kwargs["json"]["template_key"], "campaign-broadcast")
        self.assertEqual(campaign_call.kwargs["json"]["recipient_list_key"], f"aishl-campaign-{self.campaign.pk}")
        self.assertEqual(campaign_call.kwargs["json"]["allow_unverified"], False)
        campaign_context = campaign_call.kwargs["json"]["context"]
        self.assertEqual(campaign_context["body_markdown"], self.campaign.body)
        self.assertEqual(json.dumps(campaign_call.kwargs["json"]).count(self.campaign.body), 1)
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.state, CampaignDelivery.State.DISPATCHING)
        self.assertIsNone(self.delivery.email_log)

    @override_settings(
        RELAY_BASE_URL="https://relay.test.datatalks.club",
        RELAY_API_KEY="test-relay-key-123",
    )
    @patch("email_app.tasks.send_campaign.alert_relay_campaign_failure")
    @patch("email_app.services.relay_campaigns.requests.Session.request")
    def test_campaign_put_failure_aborts_queue_and_alerts(self, mock_request, mock_alert):
        self.campaign.relay_campaign_state = "pending"
        self.campaign.save(update_fields=["relay_campaign_state"])
        responses = []
        for status, document in [
            (404, {}),
            (200, {"recipient_list": {}}),
            (200, {"recipient_list": {}}),
            (500, {}),
        ]:
            response = MagicMock()
            response.status_code = status
            response.json.return_value = document
            responses.append(response)
        mock_request.side_effect = responses

        with self.assertRaises(RelayCampaignApiError):
            send_campaign_batch(self.campaign.pk, delivery_ids=[self.delivery.pk], send_delay=0)

        self.assertEqual(mock_request.call_count, 4)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.relay_campaign_state, "failed")
        self.assertEqual(mock_alert.call_count, 1)

    @override_settings(
        RELAY_BASE_URL="https://relay.test.datatalks.club",
        RELAY_API_KEY="test-relay-key-123",
    )
    @patch("email_app.services.relay_campaigns.time.sleep")
    @patch("email_app.services.relay_campaigns.requests.Session.request")
    def test_post_retries_relay_409_database_lock_timeout(self, mock_request, mock_sleep):
        self.campaign.relay_campaign_state = "pending"
        self.campaign.save(update_fields=["relay_campaign_state"])
        lock_timeout = MagicMock()
        lock_timeout.status_code = 409
        lock_timeout.headers = {"Content-Type": "application/json"}
        lock_timeout.json.return_value = {
            "error": {
                "code": "database_lock_timeout",
                "message": "The request could not acquire a database lock. Please retry.",
            },
        }
        lock_timeout.text = json.dumps(lock_timeout.json.return_value)
        responses = []
        for status, document in [
            (404, {}),
            (200, {"recipient_list": {}}),
            (200, {"recipient_list": {}}),
            (201, {"campaign": {"status": "draft"}}),
            (200, {"recipient_count": 1, "skipped_count": 0}),
            (200, {"queued": True, "recipient_count": 1, "skipped_count": 0}),
        ]:
            response = MagicMock()
            response.status_code = status
            response.headers = {"Content-Type": "application/json"}
            response.json.return_value = document
            responses.append(response)
        # Inject a transient 409 database_lock_timeout on POST .../members/reconcile.
        responses.insert(1, lock_timeout)
        mock_request.side_effect = responses

        result = send_campaign_batch(
            self.campaign.pk, delivery_ids=[self.delivery.pk], send_delay=0,
        )

        self.assertEqual(result["queued_count"], 1)
        self.assertEqual(mock_request.call_count, 7)
        mock_sleep.assert_called_once_with(1.0)

    @override_settings(
        RELAY_BASE_URL="https://relay.test.datatalks.club",
        RELAY_API_KEY="test-relay-key-123",
    )
    @patch("email_app.services.relay_campaigns.time.sleep")
    @patch("email_app.tasks.send_campaign.alert_relay_campaign_failure")
    @patch("email_app.services.relay_campaigns.requests.Session.request")
    def test_post_does_not_retry_other_409_conflict_codes(
        self, mock_request, mock_alert, mock_sleep,
    ):
        self.campaign.relay_campaign_state = "pending"
        self.campaign.save(update_fields=["relay_campaign_state"])
        not_found = MagicMock()
        not_found.status_code = 404
        not_found.headers = {"Content-Type": "application/json"}
        not_found.json.return_value = {}
        conflict = MagicMock()
        conflict.status_code = 409
        conflict.headers = {"Content-Type": "application/json"}
        conflict.json.return_value = {"error": {"code": "already_exists"}}
        conflict.text = json.dumps(conflict.json.return_value)
        mock_request.side_effect = [not_found, conflict]

        with self.assertRaises(RelayCampaignApiError):
            send_campaign_batch(
                self.campaign.pk, delivery_ids=[self.delivery.pk], send_delay=0,
            )

        self.assertEqual(mock_request.call_count, 2)
        mock_sleep.assert_not_called()
        self.assertEqual(mock_alert.call_count, 1)

    @override_settings(
        RELAY_BASE_URL="https://relay.test.datatalks.club",
        RELAY_API_KEY="test-relay-key-123",
    )
    @patch("email_app.services.relay_campaigns.requests.Session.request")
    def test_retry_after_partial_local_persistence_confirms_recipient_key(self, mock_request):
        self.campaign.relay_campaign_state = "pending"
        self.campaign.save(update_fields=["relay_campaign_state"])
        existing = MagicMock()
        existing.status_code = 200
        existing.json.return_value = {
            "campaign": {"status": "queued", "recipient_count": 1377, "skipped_count": 0},
        }
        recipients = MagicMock()
        recipients.status_code = 200
        recipients.json.return_value = {
            "recipients": [{
                "client_recipient_key": str(self.delivery.pk),
                "status": "pending",
            }],
        }
        mock_request.side_effect = [existing, recipients]

        result = send_campaign_batch(
            self.campaign.pk,
            delivery_ids=[self.delivery.pk],
            send_delay=0,
        )

        self.assertEqual(result["queued_count"], 1)
        self.assertEqual(result["sent_count"], 0)
        self.assertEqual(mock_request.call_count, 2)
        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.state, CampaignDelivery.State.DISPATCHING)

    @override_settings(
        RELAY_BASE_URL="https://relay.test.datatalks.club",
        RELAY_API_KEY="test-relay-key-123",
    )
    @patch("email_app.tasks.send_campaign.alert_relay_campaign_failure")
    @patch("email_app.services.relay_campaigns.requests.Session.request")
    def test_queued_retry_missing_recipient_key_fails_without_marking_sent(
        self, mock_request, mock_alert,
    ):
        self.campaign.relay_campaign_state = "pending"
        self.campaign.save(update_fields=["relay_campaign_state"])
        existing = MagicMock()
        existing.status_code = 200
        existing.json.return_value = {
            "campaign": {"status": "queued", "recipient_count": 1377, "skipped_count": 0},
        }
        recipients = MagicMock()
        recipients.status_code = 200
        recipients.json.return_value = {"recipients": []}
        mock_request.side_effect = [existing, recipients]

        with self.assertRaisesRegex(RelayCampaignApiError, "could not confirm 1 local recipients"):
            send_campaign_batch(self.campaign.pk, delivery_ids=[self.delivery.pk], send_delay=0)

        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.state, CampaignDelivery.State.PENDING)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.relay_campaign_state, "failed")
        self.assertEqual(mock_alert.call_count, 1)

    @override_settings(
        RELAY_BASE_URL="https://relay.test.datatalks.club",
        RELAY_API_KEY="test-relay-key-123",
    )
    @patch("email_app.tasks.send_campaign.alert_relay_campaign_failure")
    @patch("email_app.services.relay_campaigns.requests.Session.request")
    def test_relay_preflight_count_mismatch_fails_before_local_sent(
        self, mock_request, mock_alert,
    ):
        self.campaign.relay_campaign_state = "pending"
        self.campaign.save(update_fields=["relay_campaign_state"])
        responses = []
        for status, document in [
            (404, {}),
            (200, {"recipient_list": {}}),
            (200, {"recipient_list": {}}),
            (201, {"campaign": {"status": "draft"}}),
            (200, {"recipient_count": 0, "skipped_count": 1}),
        ]:
            response = MagicMock()
            response.status_code = status
            response.json.return_value = document
            responses.append(response)
        mock_request.side_effect = responses

        with self.assertRaisesRegex(RelayCampaignApiError, "preflight recipient count mismatch"):
            send_campaign_batch(self.campaign.pk, delivery_ids=[self.delivery.pk], send_delay=0)

        self.delivery.refresh_from_db()
        self.assertEqual(self.delivery.state, CampaignDelivery.State.PENDING)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.relay_campaign_state, "failed")
        self.assertIn("preflight recipient count mismatch", self.campaign.relay_campaign_error)
        self.assertEqual(mock_alert.call_count, 1)

    @override_settings(
        RELAY_BASE_URL="https://relay.test.datatalks.club",
        RELAY_API_KEY="test-relay-key-123",
    )
    @patch("email_app.tasks.send_campaign.alert_relay_campaign_failure")
    @patch("email_app.services.relay_campaigns.requests.Session.request")
    def test_cancelled_relay_campaign_fails_without_changing_delivery(
        self, mock_request, mock_alert,
    ):
        self.campaign.relay_campaign_state = "pending"
        self.campaign.save(update_fields=["relay_campaign_state"])
        responses = []
        for terminal_status in ("cancelled", "failed"):
            response = MagicMock()
            response.status_code = 200
            response.json.return_value = {"campaign": {"status": terminal_status}}
            responses.append(response)
        mock_request.side_effect = responses

        for terminal_status in ("cancelled", "failed"):
            self.campaign.relay_campaign_state = "pending"
            self.campaign.save(update_fields=["relay_campaign_state"])
            with self.subTest(status=terminal_status):
                with self.assertRaisesRegex(
                    RelayCampaignApiError,
                    f"terminal state '{terminal_status}'",
                ):
                    send_campaign_batch(
                        self.campaign.pk,
                        delivery_ids=[self.delivery.pk],
                        send_delay=0,
                    )
            self.delivery.refresh_from_db()
            self.assertEqual(self.delivery.state, CampaignDelivery.State.PENDING)
            self.campaign.refresh_from_db()
            self.assertEqual(self.campaign.relay_campaign_state, "failed")
        self.assertEqual(mock_alert.call_count, 2)

    @override_settings(
        RELAY_BASE_URL="https://relay.test.datatalks.club",
        RELAY_API_KEY="test-relay-key-123",
    )
    @patch("email_app.services.relay_campaigns.requests.Session.request")
    @patch("email_app.services.relay_campaigns.get_config")
    def test_test_campaign_uses_only_exact_allowed_list_without_audience_resolution(
        self, mock_get_config, mock_request,
    ):
        addresses = [f"seed-{index:03d}@example.test" for index in range(200)]
        mock_get_config.side_effect = lambda key, default="", **kwargs: (
            ",".join(addresses) if key == "CAMPAIGN_TEST_RECIPIENTS" else default
        )
        responses = []
        # GET, reconcile, four member chunks, PUT, recount, queue
        for index in range(9):
            response = MagicMock()
            response.status_code = 404 if index == 0 else 200
            response.json.return_value = (
                {"recipient_count": 200, "skipped_count": 0}
                if index in {7, 8}
                else {"queued": True, "campaign": {"status": "queued"}}
            )
            responses.append(response)
        mock_request.side_effect = responses

        with (
            patch("email_app.services.relay_campaigns.get_relay_template_key", return_value="campaign-broadcast"),
            patch("email_app.services.relay_campaigns.get_relay_from_email", return_value="newsletter"),
            patch.object(
                self.campaign,
                "get_eligible_recipients",
                side_effect=AssertionError("normal audience resolver must not run"),
            ),
        ):
            result = queue_native_test_campaign(self.campaign)

        self.assertEqual(result["recipient_count"], 200)
        self.assertTrue(result["queued"])
        self.assertTrue(result["campaign_key"].startswith(f"aishl-test-{self.campaign.pk}-"))
        self.assertEqual(result["recipient_list_key"], result["campaign_key"])
        member_calls = [call for call in mock_request.call_args_list if call.args[1].endswith("bulk-upsert")]
        queued_members = [
            member
            for call in member_calls
            for member in call.kwargs["json"]["members"]
        ]
        self.assertEqual(len(queued_members), 200)
        self.assertEqual({member["email"] for member in queued_members}, set(addresses))
        # Test-send list uploads must not subscribe missing contacts either.
        self.assertTrue(
            all("subscribe_if_missing" not in member for member in queued_members)
        )
        self.assertFalse(
            any(call.args[1].endswith(("/api/contacts", "/api/contacts/imports"))
                for call in mock_request.call_args_list)
        )
        campaign_payload = next(
            call.kwargs["json"]
            for call in mock_request.call_args_list
            if call.args[0] == "PUT"
        )
        self.assertFalse(campaign_payload["allow_unverified"])
        self.assertTrue(campaign_payload["metadata"]["is_test_campaign"])
        self.assertTrue(campaign_payload["subject"].startswith("[TEST] "))

    @patch("email_app.services.relay_campaigns.requests.Session.request")
    @patch("email_app.services.relay_campaigns.get_config")
    def test_test_campaign_refuses_empty_invalid_and_oversize_lists_before_relay(
        self, mock_get_config, mock_request,
    ):
        for raw in ("", "not-an-address", ",".join(
            f"seed-{index:03d}@example.test" for index in range(501)
        )):
            with self.subTest(address_count=len(raw.split(",")) if raw else 0):
                mock_get_config.side_effect = lambda key, default="", **kwargs: (
                    raw if key == "CAMPAIGN_TEST_RECIPIENTS" else default
                )
                with self.assertRaises(RelayCampaignApiError):
                    queue_native_test_campaign(self.campaign)
        mock_request.assert_not_called()

    @patch("email_app.services.relay_campaigns.requests.Session.request")
    @patch("email_app.services.relay_campaigns.get_config")
    def test_test_campaign_preflight_key_is_bound_to_campaign_and_exact_list(
        self, mock_get_config, mock_request,
    ):
        first = [f"seed-{index:03d}@example.test" for index in range(200)]
        second = [f"changed-{index:03d}@example.test" for index in range(200)]
        configured = {"value": ",".join(first)}
        mock_get_config.side_effect = lambda key, default="", **kwargs: (
            configured["value"] if key == "CAMPAIGN_TEST_RECIPIENTS" else default
        )

        plan = preview_native_test_campaign(self.campaign)
        self.assertEqual(plan["recipient_count"], 200)
        with self.assertRaisesRegex(RelayCampaignApiError, "belongs to another campaign"):
            preview_native_test_campaign(
                EmailCampaign(pk=self.campaign.pk + 1),
                campaign_key=plan["campaign_key"],
            )
        configured["value"] = ",".join(second)
        with self.assertRaisesRegex(RelayCampaignApiError, "changed after preflight"):
            queue_native_test_campaign(self.campaign, campaign_key=plan["campaign_key"])

        mock_request.assert_not_called()

    @patch("email_app.management.commands.queue_relay_test_campaign.queue_native_test_campaign")
    @patch("email_app.services.relay_campaigns.get_config")
    def test_test_campaign_command_requires_explicit_key_and_dry_run_hides_addresses(
        self, mock_get_config, mock_queue,
    ):
        addresses = [f"private-seed-{index:03d}@example.test" for index in range(200)]
        mock_get_config.side_effect = lambda key, default="", **kwargs: (
            ",".join(addresses) if key == "CAMPAIGN_TEST_RECIPIENTS" else default
        )
        output = StringIO()
        call_command(
            "queue_relay_test_campaign",
            str(self.campaign.pk),
            "--dry-run",
            stdout=output,
        )
        rendered = output.getvalue()
        self.assertIn("recipient_count=200", rendered)
        self.assertIn("domain_counts=example.test=200", rendered)
        self.assertNotIn("private-seed-", rendered)
        key = re.search(
            r"campaign_key=(aishl-test-[0-9]+-[0-9a-f]{32}-[0-9a-f]{32})",
            rendered,
        ).group(1)

        mock_queue.return_value = {
            "campaign_key": key,
            "recipient_count": 200,
            "queued": True,
        }
        call_command("queue_relay_test_campaign", str(self.campaign.pk), "--confirm", key)
        mock_queue.assert_called_once_with(self.campaign, campaign_key=key)

    @override_settings(
        EMAIL_BACKEND="email_app.backends.relay.RelayEmailBackend",
        RELAY_BASE_URL="https://relay.test.datatalks.club",
        RELAY_API_KEY="test-relay-key-123",
    )
    @patch("email_app.backends.relay.requests.post")
    def test_relay_failure_alert_is_sent_through_relay(self, mock_post):
        response = MagicMock()
        response.status_code = 202
        mock_post.return_value = response

        alert_relay_campaign_failure(self.campaign, "queue", RuntimeError("relay timeout"))

        self.assertEqual(mock_post.call_count, 1)
        self.assertEqual(
            mock_post.call_args.args[0],
            "https://relay.test.datatalks.club/api/transactional/send",
        )
        self.assertEqual(mock_post.call_args.kwargs["json"]["email"], "dev@dtcdev.click")

    @patch("email_app.services.relay_campaign_alerts.send_mail", side_effect=RuntimeError("alert unavailable"))
    def test_failure_alert_does_not_mask_original_error(self, _mock_send_mail):
        original = RelayCampaignApiError("Relay request timed out")

        alert_relay_campaign_failure(self.campaign, "queue", original)

        self.assertEqual(str(original), "Relay request timed out")

    @patch(
        "email_app.services.relay_campaign_alerts.send_mail",
        side_effect=RuntimeError("alert unavailable"),
    )
    @patch(
        "email_app.tasks.send_campaign.queue_native_campaign",
        side_effect=RelayCampaignApiError("Relay request timed out"),
    )
    def test_queue_failure_propagates_when_alert_delivery_fails(
        self, _mock_queue, _mock_send_mail,
    ):
        self.campaign.relay_campaign_state = "pending"
        self.campaign.save(update_fields=["relay_campaign_state"])

        with self.assertRaisesRegex(RelayCampaignApiError, "Relay request timed out"):
            send_campaign_batch(self.campaign.pk, delivery_ids=[self.delivery.pk])

        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.relay_campaign_state, "failed")
        self.assertIn("Relay request timed out", self.campaign.relay_campaign_error)

    @patch("email_app.tasks.send_campaign.alert_relay_campaign_failure")
    @patch(
        "email_app.tasks.send_campaign.queue_native_campaign",
        side_effect=RelayCampaignApiError("Relay request timed out after 30s"),
    )
    def test_native_queue_failure_marks_campaign_needs_attention_and_alerts(
        self, mock_queue, mock_alert,
    ):
        self.campaign.relay_campaign_state = "pending"
        self.campaign.save(update_fields=["relay_campaign_state"])

        with self.assertRaisesRegex(RelayCampaignApiError, "timed out after 30s"):
            send_campaign_batch(self.campaign.pk, delivery_ids=[self.delivery.pk])

        self.campaign.refresh_from_db()
        self.delivery.refresh_from_db()
        self.assertEqual(self.campaign.status, "needs_attention")
        self.assertEqual(self.campaign.relay_campaign_state, "failed")
        self.assertIn("timed out after 30s", self.campaign.relay_campaign_error)
        self.assertEqual(self.delivery.state, CampaignDelivery.State.PENDING)
        self.assertEqual(mock_queue.call_count, 1)
        self.assertEqual(mock_alert.call_count, 1)

    @patch("email_app.tasks.send_campaign.alert_relay_campaign_failure")
    def test_first_stale_quarantined_task_persists_error_and_alerts_once(self, mock_alert):
        campaign = EmailCampaign.objects.create(
            subject="Legacy campaign",
            body="Old campaign body",
            status="needs_attention",
            audience_snapshotted_at=timezone.now(),
            relay_campaign_state="",
        )

        first = send_campaign_batch(campaign.pk, user_ids=[self.user.pk])
        second = send_campaign_batch(campaign.pk, user_ids=[self.user.pk])

        self.assertTrue(first["legacy_quarantined"])
        self.assertTrue(second["legacy_quarantined"])
        campaign.refresh_from_db()
        self.assertIn("pre-Relay send state cannot be reconstructed", campaign.relay_campaign_error)
        self.assertEqual(campaign.status, "needs_attention")
        self.assertEqual(mock_alert.call_count, 1)

    @override_settings(TESTING=False)
    @patch("email_app.tasks.send_campaign.alert_relay_campaign_failure")
    @patch("email_app.services.relay_campaigns.requests.Session.request")
    def test_production_campaign_without_native_state_fails_without_transactional_fallback(
        self, mock_request, _mock_alert,
    ):
        with self.assertRaisesRegex(RelayCampaignApiError, "refusing transactional fallback"):
            send_campaign_batch(self.campaign.pk, delivery_ids=[self.delivery.pk])

        mock_request.assert_not_called()
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.relay_campaign_state, "failed")






@tag("core")
class RelayStudioCampaignTestSendTest(TierSetupMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.staff_user = create_user_with_membership(
            email="staff@aishippinglabs.com",
            is_staff=True,
            tier=self.free_tier,
        )
        self.client.force_login(self.staff_user)
        self.campaign = EmailCampaign.objects.create(
            subject="Studio Test Newsletter",
            body="Hello from Studio test send.",
            status="draft",
        )

    @override_settings(
        RELAY_BASE_URL="https://relay.test.datatalks.club",
        RELAY_API_KEY="test-relay-key-123",
    )
    @patch("email_app.services.relay_campaigns.requests.Session.request")
    def test_studio_test_send_calls_relay(self, mock_request):
        """Studio campaign test send sends via Relay with [TEST] prefix and returns success."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "message": {"id": "relay-msg-studio-test", "status": "queued"},
            "idempotent_replay": False,
        }
        mock_request.return_value = mock_response

        response = self.client.post(
            reverse("studio_campaign_test_send", args=[self.campaign.pk]),
            {"test_recipients": "alexey.s.grigoriev@gmail.com"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(mock_request.call_count, 1)
        payload = mock_request.call_args[1]["json"]

        self.assertEqual(payload["email"], "alexey.s.grigoriev@gmail.com")
        self.assertEqual(payload["template_key"], "campaign-broadcast")
        self.assertEqual(payload["context"]["subject"], "[TEST] Studio Test Newsletter")
        self.assertEqual(
            payload["context"]["body_markdown"],
            "Hello from Studio test send.",
        )
        self.assertTrue(payload["metadata"]["is_test_send"])


@tag("core")
class SubscriptionFlagCentralStripTest(TestCase):
    """The campaign API sink drops ``subscribe_if_missing`` before the wire.

    Uploading a recipient with ``subscribe_if_missing`` subscribed the
    contact to the newsletter audience and resurrected unsubscribed
    members. Builders no longer set the flag, and this central strip also
    covers any payload replayed from a stale queued upload.
    """

    @override_settings(
        RELAY_BASE_URL="https://relay.test.datatalks.club",
        RELAY_API_KEY="test-relay-key-123",
    )
    @patch("email_app.services.relay_campaigns.requests.Session.request")
    def test_member_upload_payload_is_stripped_central(self, mock_request):
        response = MagicMock()
        response.status_code = 200
        response.json.return_value = {"recipient_list": {}}
        mock_request.return_value = response

        stale_member = {
            "source_object_key": "website-user-1",
            "email": "member@example.com",
            # The flag as a stale queued upload would still carry it.
            "subscribe_if_missing": True,
            "metadata": {"relay_campaign_context": {"client_recipient_key": "1"}},
        }
        _campaign_api_request(
            "POST",
            "/api/recipient-lists/aishl-campaign-1/members/bulk-upsert",
            payload={
                "audience": "aisl",
                "client": "aisl-website",
                "list": {"type": "custom", "name": "AISHL campaign 1 snapshot"},
                "members": [stale_member],
            },
        )

        sent = mock_request.call_args.kwargs["json"]
        self.assertNotIn("subscribe_if_missing", sent["members"][0])
        self.assertEqual(sent["members"][0]["source_object_key"], "website-user-1")
        self.assertIn("relay_campaign_context", sent["members"][0]["metadata"])

    @override_settings(
        RELAY_BASE_URL="https://relay.test.datatalks.club",
        RELAY_API_KEY="test-relay-key-123",
    )
    @patch("email_app.services.relay_campaigns.requests.Session.request")
    def test_campaign_submit_recipients_are_stripped_central(self, mock_request):
        response = MagicMock()
        response.status_code = 201
        response.json.return_value = {"created": True, "queued": True}
        mock_request.return_value = response

        _campaign_api_request(
            "POST",
            "/api/campaigns/event-rescheduled-7-seq-1/submit",
            payload={
                "audience": "aisl",
                "client": "aisl-website",
                "recipients": [{
                    "email": "member@example.com",
                    "source_object_key": "user-1",
                    "subscribe_if_missing": True,
                    "metadata": {"relay_campaign_context": {}},
                }],
                "context": {},
            },
        )

        sent = mock_request.call_args.kwargs["json"]
        self.assertTrue(
            all("subscribe_if_missing" not in member for member in sent["recipients"])
        )
        self.assertEqual(sent["recipients"][0]["email"], "member@example.com")
