"""Tests for reusable challenge email sequence scaffolding and draft safety."""

import json
from io import StringIO

from community_base.mail.models import EmailDelivery
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings

from content.challenge_defaults import PRODUCT_SHIPPING_CHALLENGE_SLUG
from content.challenges import get_challenge_by_slug
from content.services.challenge_registrations import register_for_challenge
from email_app.models import EmailCampaign
from email_app.services.challenge_sequences import (
    REQUIRED_CATEGORIES,
    build_challenge_email_sequence,
    scaffold_challenge_campaign_drafts,
)
from integrations.config import clear_config_cache
from integrations.models import IntegrationSetting

SECRET_PROMO_CODES = ("COHORT1-1599", "COHORT1-799", "COHORT1-100")


@override_settings(SITE_BASE_URL="https://aishippinglabs.com")
class ChallengeEmailSequenceScaffoldingTest(TestCase):
    def setUp(self):
        super().setUp()
        clear_config_cache()

    def tearDown(self):
        clear_config_cache()
        super().tearDown()

    def test_sequence_covers_all_required_categories_dates_and_terms(self):
        sequence = build_challenge_email_sequence(PRODUCT_SHIPPING_CHALLENGE_SLUG)
        self.assertEqual(len(sequence), 9)

        step_keys = [step.step_key for step in sequence]
        self.assertEqual(
            step_keys,
            [
                "confirmation",
                "day_before",
                "day_1_morning",
                "day_1_recording",
                "day_2_morning",
                "day_2_recording",
                "day_3_morning",
                "day_3_recording",
                "application_deadline",
            ],
        )

        present_categories = set()
        for step in sequence:
            present_categories.add(step.category)
            for code in SECRET_PROMO_CODES:
                self.assertNotIn(code, step.subject)
                self.assertNotIn(code, step.body)

        for required in REQUIRED_CATEGORIES:
            self.assertIn(required, present_categories)

        deadline_step = sequence[-1]
        self.assertIn("Friday 8 January 2027", deadline_step.subject)
        self.assertIn("$1,599", deadline_step.body)
        self.assertIn("$799", deadline_step.body)
        self.assertIn("5%", deadline_step.body)
        self.assertIn("$100", deadline_step.body)
        self.assertIn("10%", deadline_step.body)
        self.assertIn("$3,000", deadline_step.body)
        self.assertIn("20 places", deadline_step.body)
        self.assertIn("never shared publicly", deadline_step.body)

    def test_scaffold_creates_unscheduled_drafts_excluding_test_signups_and_sends_nothing(self):
        challenge = get_challenge_by_slug(PRODUCT_SHIPPING_CHALLENGE_SLUG)
        real_signup = register_for_challenge("participant@example.com", challenge, is_test=False)
        test_signup = register_for_challenge("test-probe@example.com", challenge, is_test=True)

        results = scaffold_challenge_campaign_drafts(PRODUCT_SHIPPING_CHALLENGE_SLUG)
        self.assertEqual(len(results), 9)
        self.assertEqual(EmailCampaign.objects.count(), 9)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(EmailDelivery.objects.count(), 0)

        for campaign, created in results:
            self.assertTrue(created)
            self.assertEqual(campaign.status, "draft")
            self.assertIsNone(campaign.scheduled_at)
            self.assertIsNone(campaign.scheduled_timezone)
            self.assertEqual(campaign.target_tags_any, ["challenge-product-shipping-2027-01"])
            self.assertEqual(campaign.target_tags_none, ["test", "challenge-test"])

            recipient_ids = set(campaign.get_eligible_recipients().values_list("pk", flat=True))
            self.assertIn(real_signup.user.pk, recipient_ids)
            self.assertNotIn(test_signup.user.pk, recipient_ids)

        rerun = scaffold_challenge_campaign_drafts(PRODUCT_SHIPPING_CHALLENGE_SLUG)
        self.assertEqual(EmailCampaign.objects.count(), 9)
        for _campaign, created in rerun:
            self.assertFalse(created)

    def test_management_command_defaults_to_dry_run_and_supports_apply(self):
        out = StringIO()
        call_command("scaffold_challenge_campaigns", PRODUCT_SHIPPING_CHALLENGE_SLUG, stdout=out)
        self.assertEqual(EmailCampaign.objects.count(), 0)
        self.assertIn("Dry-run preview", out.getvalue())

        apply_out = StringIO()
        call_command(
            "scaffold_challenge_campaigns",
            PRODUCT_SHIPPING_CHALLENGE_SLUG,
            "--step",
            "confirmation",
            "--apply",
            stdout=apply_out,
        )
        self.assertEqual(EmailCampaign.objects.count(), 1)
        draft = EmailCampaign.objects.get()
        self.assertEqual(draft.status, "draft")
        self.assertIsNone(draft.scheduled_at)
        self.assertEqual(EmailDelivery.objects.count(), 0)

    def test_runtime_email_overrides_apply_to_sequence(self):
        override = {
            "product-shipping": {
                "email_overrides": {
                    "confirmation": {
                        "subject": "Custom Mira confirmation subject",
                    }
                }
            }
        }
        IntegrationSetting.objects.update_or_create(
            key="CHALLENGES_CONFIG_JSON",
            defaults={"value": json.dumps(override)},
        )
        clear_config_cache()

        sequence = build_challenge_email_sequence(PRODUCT_SHIPPING_CHALLENGE_SLUG)
        self.assertEqual(sequence[0].subject, "Custom Mira confirmation subject")
