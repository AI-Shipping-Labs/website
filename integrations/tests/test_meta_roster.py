"""Authenticated operator intake through the scheduled Purchase delivery."""

import csv
import hashlib
import json
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from django.utils import timezone

from accounts.models import EmailAlias
from integrations.meta.config import MetaConfig, get_meta_config, suppression_key
from integrations.meta.roster import _dispatch_event, _record_attempt, reconcile_meta_purchases
from integrations.models import (
    MavenEnrollmentEvent,
    MetaAttribution,
    MetaPaidRosterEntry,
    MetaPurchaseDelivery,
    MetaSuppression,
)

USER_EMAIL = "maven-learner@example.test"
SYNTHETIC_DATASET = "1000000000000001"
HTTP_PATH = "integrations.meta.transport.requests.post"
COMMAND = "integrations.management.commands.import_meta_paid_roster"


class MetaPaidRosterTest(TestCase):
    def setUp(self):
        self.now = timezone.now()
        self.captured_at = self.now - timedelta(minutes=5)
        self.enrolled_at = self.now - timedelta(hours=2)
        self.override = self.settings(
            META_PURCHASE_ENABLED=True,
            META_PURCHASE_ACTIVATED_AT=(self.now - timedelta(days=1)).isoformat(),
        )
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.config = self.enterContext(patch(
            "integrations.meta.roster.get_meta_config", return_value=MetaConfig(dataset_id=SYNTHETIC_DATASET, token="synthetic-token"),
        ))
        self.http = self.enterContext(patch(HTTP_PATH))
        self.http.return_value.status_code = 200
        self.http.return_value.json.return_value = {"events_received": 1}

    def row(self, **overrides):
        row = {
            "course_key": "from-rag-to-agents", "cohort_key": "5", "enrollment_id": "mvn-001",
            "email": f"  {USER_EMAIL.upper()}  ", "enrolled_at": self.enrolled_at.isoformat(),
            "enrollment_status": "enrolled", "payment_status": "paid",
            "payment_reference": "verified-receipt-7", "net_paid_amount": "1399.50",
        }
        row.update(overrides)
        return row

    def import_roster(self, rows, *, check=False, captured_at=None, output=None):
        csv_file = StringIO()
        writer = csv.DictWriter(csv_file, fieldnames=self.row())
        writer.writeheader()
        writer.writerows(rows)
        if captured_at is None:
            captured_at = self.captured_at.isoformat()
        if output is None:
            output = StringIO()
        with patch(f"{COMMAND}.sys.stdin", StringIO(csv_file.getvalue())):
            call_command("import_meta_paid_roster", "-", captured_at=captured_at, check=check, stdout=output)
        return json.loads(output.getvalue())

    def mixed_roster(self):
        return [
            self.row(),
            self.row(enrollment_id="free", payment_status="free", net_paid_amount="0"),
            self.row(enrollment_id="comp", payment_status="comp", net_paid_amount="0"),
            self.row(enrollment_id="refunded", payment_status="fully_refunded", net_paid_amount="0"),
            self.row(enrollment_id="cancelled", enrollment_status="cancelled"),
            self.row(enrollment_id="unconfirmed", payment_status="unconfirmed", payment_reference=""),
            self.row(enrollment_id="cohort4", cohort_key="4"),
            self.row(enrollment_id="wrong-course", course_key="another-course"),
        ]

    def test_only_confirmed_scoped_payment_sends_with_canonical_alias_attribution(self):
        user = get_user_model().objects.create_user(email="canonical@example.test")
        EmailAlias.objects.create(user=user, email=USER_EMAIL)
        MetaAttribution.objects.create(
            user=user, dataset_id=SYNTHETIC_DATASET, fbc="fb.1.1700000000000.test", fbp="fb.1.1700000000000.42",
        )
        self.assertEqual(self.import_roster(self.mixed_roster())["excluded"], 7)
        self.assertEqual(reconcile_meta_purchases()["sent"], 1)
        self.assertEqual(self.http.call_count, 1)

        self.assertEqual(self.http.call_args.args[0], f"https://graph.facebook.com/v25.0/{SYNTHETIC_DATASET}/events")
        event = self.http.call_args.kwargs["json"]["data"][0]
        self.assertEqual(event["event_name"], "Purchase")
        self.assertEqual(event["event_time"], int(self.enrolled_at.timestamp()))
        self.assertEqual(event["custom_data"], {"value": 1799, "currency": "USD"})
        self.assertEqual(event["user_data"], {
            "em": [hashlib.sha256(USER_EMAIL.encode()).hexdigest()],
            "external_id": [hashlib.sha256(str(user.pk).encode()).hexdigest()],
            "fbc": "fb.1.1700000000000.test",
            "fbp": "fb.1.1700000000000.42",
        })
        self.assertNotIn("verified-receipt-7", json.dumps(event))

    def test_unmatched_paid_event_retries_with_stable_identity_and_survives_disappearance(self):
        self.import_roster([self.row()])
        self.http.return_value.json.side_effect = [
            ValueError("unparseable response"), {"events_received": 1},
        ]
        self.assertEqual(reconcile_meta_purchases()["failed"], 1)
        self.assertEqual(reconcile_meta_purchases()["sent"], 1)
        events = [call.kwargs["json"]["data"][0] for call in self.http.call_args_list]
        self.assertEqual(events[0], events[1])
        self.assertEqual(events[0]["user_data"], {"em": [hashlib.sha256(USER_EMAIL.encode()).hexdigest()]})
        self.assertEqual(reconcile_meta_purchases()["status"], "no_new_eligible")
        self.import_roster([])
        self.assertEqual(self.import_roster([self.row()])["already_sent"], 1)
        self.assertEqual(reconcile_meta_purchases()["status"], "no_new_eligible")
        self.assertEqual(self.http.call_count, 2)

    def test_invalid_fresh_import_invalidates_previous_payment_without_leaking_input(self):
        self.import_roster([self.row()])
        output = StringIO()
        with self.assertRaisesMessage(CommandError, "Paid roster source is not ready"):
            self.import_roster([self.row(payment_reference="")], output=output)
        self.assertEqual(json.loads(output.getvalue()), {
            "status": "invalid_source", "eligible": 0, "invalid": 1, "excluded": 0,
        })
        self.assertEqual(reconcile_meta_purchases()["source_status"], "invalid_source")
        self.http.assert_not_called()

    def test_check_does_not_stage_and_membership_ledger_is_not_a_source(self):
        MavenEnrollmentEvent.objects.create(
            dedupe_key="mvn-enrolled", email=USER_EMAIL, course_key="from-rag-to-agents",
            cohort_key="5", event_type="user_cohort.enrolled",
            enrollment_status=MavenEnrollmentEvent.STEP_SUCCEEDED,
        )
        self.assertEqual(self.import_roster([self.row()], check=True)["eligible"], 1)
        self.assertEqual(reconcile_meta_purchases()["source_status"], "no_source")
        self.http.assert_not_called()

    def test_stale_snapshot_reports_source_unavailable_and_clears_staging(self):
        self.import_roster([self.row()])
        with patch("integrations.meta.roster_store.timezone.now", return_value=self.now + timedelta(days=2)):
            self.assertEqual(reconcile_meta_purchases()["source_status"], "stale_source")
        self.assertFalse(MetaPaidRosterEntry.objects.exists())
        self.http.assert_not_called()

    def test_delivery_is_blocked_without_enable_and_valid_activation_boundary(self):
        self.import_roster([self.row()])
        with self.settings(META_PURCHASE_ENABLED=False):
            self.assertEqual(reconcile_meta_purchases()["reason"], "purchase_disabled")
        with self.settings(META_PURCHASE_ACTIVATED_AT="2027-01-02T00:00:00"):
            self.assertEqual(reconcile_meta_purchases()["reason"], "missing_activation_boundary")
        with self.settings(META_PURCHASE_ACTIVATED_AT=self.captured_at.isoformat()):
            self.assertEqual(reconcile_meta_purchases()["before_activation"], 1)
        self.http.assert_not_called()

    def test_suppression_added_after_import_blocks_alias_and_unmatched_payment(self):
        user = get_user_model().objects.create_user(email="canonical@example.test")
        EmailAlias.objects.create(user=user, email=USER_EMAIL)
        other = "unmatched@example.test"
        self.import_roster([
            self.row(),
            self.row(email=other, enrollment_id="mvn-002", payment_reference="receipt-8"),
        ])
        for email in (user.email, other):
            MetaSuppression.objects.create(email_key=suppression_key(email))
        self.assertEqual(reconcile_meta_purchases()["suppressed"], 2)
        self.assertFalse(MetaPaidRosterEntry.objects.exists())
        self.http.assert_not_called()

    def test_overlapping_sweeps_recheck_accepted_ledger(self):
        self.import_roster([self.row()])
        event_id = MetaPaidRosterEntry.objects.get().event_id
        self.assertEqual(_record_attempt(event_id), "attempt")
        self.assertEqual(_record_attempt(event_id), "attempt")
        self.assertEqual(_dispatch_event(event_id), "sent")
        self.assertEqual(_dispatch_event(event_id), "already_sent")
        self.assertEqual(self.http.call_count, 1)

    def test_refund_import_between_scan_and_dispatch_prevents_purchase(self):
        self.import_roster([self.row()])
        event_id = MetaPaidRosterEntry.objects.get().event_id
        self.assertEqual(_record_attempt(event_id), "attempt")
        self.import_roster([self.row(payment_status="fully_refunded", net_paid_amount="0")])
        self.assertEqual(_dispatch_event(event_id), "source_changed")
        self.http.assert_not_called()

    def test_attempt_outside_deduplication_window_requires_operator_attention(self):
        self.import_roster([self.row()])
        event_id = MetaPaidRosterEntry.objects.get().event_id
        self.assertEqual(_record_attempt(event_id), "attempt")
        MetaPurchaseDelivery.objects.filter(pk=event_id).update(
            first_attempted_at=self.now - timedelta(days=2),
        )
        self.assertEqual(reconcile_meta_purchases()["retry_expired"], 1)
        self.http.assert_not_called()

    def test_dataset_rotation_does_not_redirect_an_ambiguous_purchase(self):
        self.import_roster([self.row()])
        self.http.return_value.json.return_value = {"events_received": 0}
        self.assertEqual(reconcile_meta_purchases()["failed"], 1)
        self.config.return_value = MetaConfig(dataset_id="1000000000000002", token="synthetic-token")
        self.assertEqual(reconcile_meta_purchases()["dataset_changed"], 1)
        self.assertEqual(self.http.call_count, 1)

    def test_intercepted_mode_dedupes_without_marking_live_acceptance(self):
        self.import_roster([self.row()])
        with self.settings(
            SITE_BASE_URL="http://localhost:9000",
            META_CONVERSIONS_ENABLED=True,
            META_CONVERSIONS_MODE="intercepted",
            META_DATASET_ID=SYNTHETIC_DATASET,
        ):
            self.config.side_effect = get_meta_config
            self.assertEqual(reconcile_meta_purchases()["intercepted"], 1)
            self.assertEqual(reconcile_meta_purchases()["already_intercepted"], 1)
            self.http.assert_not_called()

        self.config.side_effect = None
        self.config.return_value = MetaConfig(dataset_id=SYNTHETIC_DATASET, token="synthetic-token")
        self.assertEqual(reconcile_meta_purchases()["sent"], 1)
        self.assertEqual(self.http.call_count, 1)
