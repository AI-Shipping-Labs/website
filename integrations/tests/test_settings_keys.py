"""Equivalence checks for the A0.2 step-2 declare conversion.

The donor snapshot is the hand-written ``INTEGRATION_GROUPS`` list as it
existed before the conversion; the derived legacy view in
``integrations.settings_registry`` must match it field for field, in
donor group and key order. Provisional by design: the A0.2 cutover
deletes the legacy view together with these checks.
"""

import importlib
import json
from pathlib import Path

from django.test import SimpleTestCase

from integrations.settings_registry import INTEGRATION_GROUPS, SETTING_VALUE_TYPES

FIXTURE = Path(__file__).parent / "fixtures" / "donor_settings_inventory_2026-09-08.json"

# Site-declared optional additions (issue #1627): keys this repo marks
# ``optional=True`` beyond the donor snapshot. The donor UI accepted a
# blank submit for every key (blank meant unset), but the package form
# only allows blanks for keys declared optional, so blankable
# display/fallback keys are declared optional even though the donor
# badge metadata counted them as required.
SITE_OPTIONAL_ADDITIONS = frozenset({
    "AWS_S3_CONTENT_BUCKET",
    "AWS_S3_CONTENT_REGION",
    "AWS_S3_DOWNLOADS_BUCKET",
    "AWS_S3_RECORDINGS_BUCKET",
    "AWS_S3_RECORDINGS_REGION",
    "BANNER_GENERATOR_FUNCTION_URL",
    "CONTENT_CDN_BASE",
    "DAPIER_AGENT_NAME",
    "DAPIER_API_TOKEN",
    "DAPIER_BASE_URL",
    "EVENT_DISPLAY_TIMEZONE",
    "GITHUB_APP_ID",
    "GITHUB_APP_INSTALLATION_ID",
    "GOOGLE_CALENDAR_ID",
    "RELAY_PROMOTIONAL_FROM_EMAIL",
    "RELAY_TRANSACTIONAL_FROM_EMAIL",
    "RELAY_WELCOME_FROM_EMAIL",
    "SITE_BASE_URL",
    "SITE_BASE_URL_ALIASES",
    "SLACK_ANNOUNCEMENTS_CHANNEL_ID",
    "SLACK_COMMUNITY_CHANNEL_IDS",
    "SLACK_DEV_ANNOUNCEMENTS_CHANNEL_ID",
    "SLACK_DEV_COMMUNITY_CHANNEL_IDS",
    "SLACK_ENVIRONMENT",
    "SLACK_INVITE_URL",
    "SLACK_TEAM_ID",
    "SLACK_TEST_ANNOUNCEMENTS_CHANNEL_ID",
    "SLACK_TEST_COMMUNITY_CHANNEL_IDS",
    "STRIPE_CUSTOMER_PORTAL_URL",
    "STRIPE_DASHBOARD_ACCOUNT_ID",
})

RELAY_KEY_RENAMES = {
    "SES_TRANSACTIONAL_FROM_EMAIL": "RELAY_TRANSACTIONAL_FROM_EMAIL",
    "SES_PROMOTIONAL_FROM_EMAIL": "RELAY_PROMOTIONAL_FROM_EMAIL",
    "SES_WELCOME_FROM_EMAIL": "RELAY_WELCOME_FROM_EMAIL",
    "SES_WELCOME_REPLY_TO_EMAIL": "RELAY_WELCOME_REPLY_TO_EMAIL",
}


def _project_email_cleanup(groups):
    """Apply the approved email-key and slack-key deltas to the immutable donor snapshot."""
    for group in groups:
        if group["name"] == "relay":
            _project_relay_group(group)
        if group["name"] == "analytics":
            _project_google_ads_settings(group)
            _project_meta_settings(group)
        if group["name"] == "slack":
            _project_slack_group(group)
        if group["name"] == "site":
            _project_site_group(group)
        if group["name"] == "s3_recordings":
            _project_recording_preparation(group)
        if group["name"] == "stripe":
            _project_stripe_group(group)
        _project_email_descriptions(group)
    return groups


def _project_google_ads_settings(group):
    expected = (
        ("GOOGLE_ADS_TAG_ID",
         "Google tag ID (AW or GT) from the dedicated Buildcamp test Google Ads account. Set to off to disable the loader."),
        ("GOOGLE_ADS_AI_HERO_REGISTRATION_ACTION_ID",
         "ID assigned to AI Hero registration in the Buildcamp test Google Ads account. "
         "Reserved for the registration conversion."),
        ("GOOGLE_ADS_BUILDCAMP_PAID_ENROLMENT_ACTION_ID",
         "ID assigned to Buildcamp paid enrolment in the Buildcamp test Google Ads account. "
         "Reserved for the Data Manager import."),
    )
    keys = group["keys"]
    start = next(index for index, key in enumerate(keys) if key["key"] == "GOOGLE_ANALYTICS_ID") + 1
    for offset, (key, description) in enumerate(expected):
        keys.insert(start + offset, {
            "key": key, "is_secret": False, "optional": True, "default": "",
            "docs_url": f"_docs/integrations/analytics.md#{key.lower()}", "description": description,
        })


def _project_meta_settings(group):
    """Project the site's post-donor Meta measurement declarations."""
    expected = (
        ("META_CONVERSIONS_ENABLED", False, "false",
         "Master switch. Off prevents Meta browser tracking, account attribution capture, and CAPI delivery."),
        ("META_CONVERSIONS_MODE", False, "",
         "Blank disables delivery. Intercepted permits synthetic verification on dev only. Live requires an approved basis and published policy."),
        ("META_DATASET_ID", False, "",
         "Enter the operator-approved numeric dataset ID for Buildcamp measurement. Blank disables the integration."),
        ("META_POLICY_PUBLISHED", False, "false",
         "Operator attestation that the approved ASL policy for Meta measurement (#2184) is published."),
        ("META_APPROVED_BASIS", False, "",
         "Set to legitimate-interests only after the operator has explicitly approved and documented it. Leave blank otherwise."),
        ("META_CAPI_ACCESS_TOKEN", True, "",
         "Server-only access token for the approved dataset. Never include it in browser or diagnostic output."),
        ("META_TEST_EVENT_CODE", True, "",
         "Optional Events Manager Test Events code for an explicitly authorized server-side verification."),
        ("META_PURCHASE_ENABLED", False, "false",
         "Enable daily Purchase processing only after the operator has verified the Maven paid-roster mapping."),
        ("META_PURCHASE_ACTIVATED_AT", False, "",
         "Timezone-bearing ISO 8601 boundary. Older paid enrollments are excluded."),
    )
    for key, secret, default, description in expected:
        key_def = {
            "key": key, "is_secret": secret, "optional": True, "default": default,
            "docs_url": f"_docs/integrations/meta.md#{key.lower()}", "description": description,
        }
        if default == "false":
            key_def["is_boolean"] = True
        group["keys"].append(key_def)


def _project_recording_preparation(group):
    """Project the site's workshop pipeline settings onto the donor inventory."""
    group["keys"].extend([
        {
            "key": "RECORDING_PREPARATION_HUB_URL", "is_secret": False,
            "optional": True, "docs_url": "_docs/integrations/s3_recordings.md#workshop-preparation",
            "description": "HTTPS Hub inbound job route called when a recording transcript is ready. Results are review drafts only.",
        },
        {
            "key": "RECORDING_PREPARATION_HUB_TOKEN", "is_secret": True,
            "optional": True, "docs_url": "_docs/integrations/s3_recordings.md#workshop-preparation",
            "description": "Producer secret for the Hub recording workshop-preparation webhook and its delivery status endpoint.",
        },
        {
            "key": "DATAOPS_COMPLETION_URL", "is_secret": False,
            "optional": True, "docs_url": "_docs/integrations/s3_recordings.md#workshop-preparation",
            "description": "HTTPS origin of the DataOps work API for workshop recording stage evidence.",
            "default": "https://ops.dtcdev.click",
        },
        {
            "key": "DATAOPS_COMPLETION_TOKEN", "is_secret": True,
            "optional": True, "docs_url": "_docs/integrations/s3_recordings.md#workshop-preparation",
            "description": "Scoped DataOps work API token with cards:write. Leave blank to disable workshop recording callbacks.",
        },
    ])


def _project_site_group(group):
    group["keys"].append({
        "key": "INDEXNOW_KEY",
        "is_secret": False,
        "description": (
            "Public IndexNow verification key served at /<key>.txt for search engine URL "
            "submission verification. 8 to 128 ASCII letters, digits, or dashes. Leave blank to disable."
        ),
        "docs_url": "_docs/integrations/site.md#indexnow_key",
        "optional": True,
    })
    group["keys"].append({
        "key": "COURSEWORK_DEADLINE_START_AT",
        "is_secret": False,
        "description": "Earliest nominal coursework deadline eligible for automatic closure. Use an ISO 8601 timestamp with timezone. Leave blank to disable.",
        "docs_url": "_docs/integrations/site.md#coursework_deadline_start_at",
        "optional": True,
        "default": "",
    })
    group["keys"].append({
        "key": "CHALLENGES_CONFIG_JSON",
        "is_secret": False,
        "description": (
            "Optional JSON object keyed by challenge slug to override dates, copy slots, "
            "publication status (draft or published), or define additional challenges without redeploy."
        ),
        "docs_url": "_docs/integrations/site.md#challenges_config_json",
        "optional": True,
        "default": "",
    })
    group["keys"].append({
        "key": "SITE_DESCRIPTION",
        "is_secret": False,
        "description": "Default meta description, OpenGraph/Twitter description, and Organization JSON-LD description for the site. Leave blank to use the Django settings default.",
        "docs_url": "_docs/integrations/site.md#site_description",
        "optional": True,
        "default": "",
    })


def _project_stripe_group(group):
    group["keys"].append({
        "key": "PROJECT_MENTORSHIP_CAP",
        "is_secret": False,
        "description": (
            "Maximum number of Project Mentorship places shared by monthly and annual memberships "
            "and active overrides. Defaults to 5."
        ),
        "docs_url": "_docs/integrations/stripe.md#project_mentorship_cap",
        "optional": True,
        "default": "5",
    })


def _project_slack_group(group):
    after_team_requests = next(
        (
            index + 1
            for index, key_def in enumerate(group["keys"])
            if key_def["key"] == "SLACK_TEST_TEAM_REQUESTS_CHANNEL_ID"
        ),
        None,
    )
    if after_team_requests is not None:
        group["keys"].insert(after_team_requests, {
            "key": "SLACK_ONBOARDING_NOTIFY_USER_ID",
            "is_secret": False,
            "description": (
                "Slack user ID (U... or W...) to receive onboarding-submitted DM notifications. "
                "Leave blank to skip the Slack DM; staff email + in-app notifications still run."
            ),
            "docs_url": "_docs/integrations/slack.md#slack_onboarding_notify_user_id",
            "optional": True,
        })


def _project_relay_group(group):
    for key_def in group["keys"]:
        old_key = key_def["key"]
        key_def["key"] = RELAY_KEY_RENAMES.get(old_key, old_key)
        key_def["docs_url"] = f"_docs/integrations/relay.md#{key_def['key'].lower()}"
        if key_def["key"] == "RELAY_WELCOME_REPLY_TO_EMAIL":
            key_def["description"] = "Reply-To address for welcome emails. Leave blank to omit Reply-To."
    group["keys"].insert(4, {
        "key": "RELAY_UNSUBSCRIBE_EMAIL",
        "is_secret": False,
        "description": "Optional mailto address included with one-click unsubscribe headers.",
        "docs_url": "_docs/integrations/relay.md#relay_unsubscribe_email",
        "optional": True,
        "is_email": True,
    })
    group["keys"].insert(4, {
        "key": "RELAY_CALENDAR_FROM_EMAIL",
        "is_secret": False,
        "description": (
            "Sender and iCalendar ORGANIZER for event calendar invites. "
            "Must match a registered Relay sender."
        ),
        "docs_url": "_docs/integrations/relay.md#relay_calendar_from_email",
        "optional": True,
    })
    after_test_recipients = next(
        (
            index + 1
            for index, key_def in enumerate(group["keys"])
            if key_def["key"] == "CAMPAIGN_TEST_RECIPIENTS"
        ),
        None,
    )
    if after_test_recipients is not None:
        group["keys"].insert(after_test_recipients, {
            "key": "AIHERO_SEQUENCE_PILOT_EMAIL",
            "is_secret": True,
            "description": (
                "One primary account email authorized for the AI Hero sequence while general rollout is disabled."
            ),
            "docs_url": "_docs/integrations/relay.md#aihero_sequence_pilot_email",
            "optional": True,
            "is_email": True,
        })
        group["keys"].insert(after_test_recipients + 1, {
            "key": "AIHERO_SEQUENCE_ROLLOUT_ENABLED",
            "is_secret": False,
            "is_boolean": True,
            "default": False,
            "description": "Enable the eight-email sequence for new AI Hero signups and signed reactivation links.",
            "docs_url": "_docs/integrations/relay.md#aihero_sequence_rollout_enabled",
        })
        group["keys"].insert(after_test_recipients + 2, {
            "key": "RELAY_CAMPAIGN_STALL_TIMEOUT_MINUTES",
            "is_secret": False,
            "description": (
                "Minutes a native Relay campaign may go without progress before the watchdog marks it "
                "Needs attention and alerts operators. Default 30; invalid, zero, or negative overrides "
                "fall back to 30."
            ),
            "docs_url": "_docs/integrations/relay.md#relay_campaign_stall_timeout_minutes",
            "optional": True,
            "default": "30",
        })


def _project_email_descriptions(group):
    replacements = {
        "CAMPAIGN_BATCH_INTERVAL_SECONDS": (
            "Requested spacing between campaign batches. Effective spacing is "
            "clamped to at least 300 seconds and the configured batch size times "
            "the 1.5-second per-send delay. Lower values, including 0, cannot "
            "disable pacing. Batch i is scheduled at now + i * the effective interval."
        ),
        "CAMPAIGN_TEST_RECIPIENTS": (
            "Common addresses suggested in Studio test-send chips. The Relay bulk tracking proof (management "
            "command, or the staff API and `asl campaigns relay-proof`) also reads this list, but requires a "
            "reviewed dry-run key and 200–500 unique addresses at internal AI Shipping Labs/DataTalksClub domains "
            "or their subdomains, or reserved test domains; it never resolves the campaign audience. Leave blank "
            "to disable the bulk proof path."
        ),
        "SES_WEBHOOK_SHARED_SECRET": (
            "Optional shared secret required in the X-SES-Webhook-Secret header on the SES webhook. "
            "In production, Relay's aisl-ses-ingress reads it from Secrets Manager. Leave blank locally to allow "
            "runserver replay."
        ),
        "STRIPE_PAYMENT_LINKS": (
            "JSON matrix of Stripe Payment Links for Main and Premium (monthly/annual), with optional "
            "Project Mentorship and legacy Basic (monthly/annual) entries. Invalid overrides fall back "
            "to the links bundled in Django settings."
        ),
        "STAFF_SIGNUP_NOTIFY_EMAIL": (
            "Single staff mailbox used for paid-signup BCC and internal notices. Replies still route only via "
            "RELAY_WELCOME_REPLY_TO_EMAIL."
        ),
    }
    for key_def in group["keys"]:
        description = replacements.get(key_def["key"])
        if description is not None:
            key_def["description"] = description


def _normalize(groups):
    """Annotate donor value types and drop empty-string defaults.

    The donor snapshot was captured from the pre-annotation list literal,
    so the legacy ``SETTING_VALUE_TYPES`` pass is replayed here; the
    derived view has already been through it. Empty-string defaults are
    dropped so donor-absent and donor-``''`` agree. The site optional
    addendum is folded in so the comparison proves the declared optional
    set is exactly donor-optional plus the documented additions.
    """
    normalized = []
    for group in groups:
        keys = []
        for key_def in group["keys"]:
            cleaned = {field: value for field, value in key_def.items() if not (field == "default" and value == "")}
            value_type = SETTING_VALUE_TYPES.get(cleaned["key"])
            if value_type:
                cleaned["value_type"] = value_type
            if cleaned["key"] in SITE_OPTIONAL_ADDITIONS:
                cleaned["optional"] = True
            keys.append(cleaned)
        normalized.append({"name": group["name"], "label": group["label"], "keys": keys})
    return normalized


class DonorInventoryEquivalenceTest(SimpleTestCase):
    def test_derived_registry_matches_donor_inventory(self):
        donor = json.loads(FIXTURE.read_text())
        self.assertEqual(_normalize(INTEGRATION_GROUPS), _normalize(_project_email_cleanup(donor)))

    def test_group_and_key_counts(self):
        self.assertEqual(len(INTEGRATION_GROUPS), 21)
        self.assertEqual(sum(len(group["keys"]) for group in INTEGRATION_GROUPS), 202)


class DeclarationIdempotenceTest(SimpleTestCase):
    def test_reimport_does_not_conflict(self):
        from integrations import settings_keys

        # Re-executing the declares must hit the registry's identical-
        # definition path, not the conflicting-declaration error; Django
        # startup declares them twice (this app and community_base.config).
        importlib.reload(settings_keys)


class PackageMappingTest(SimpleTestCase):
    def test_value_types_are_mapped(self):
        from integrations import settings_keys

        self.assertEqual(settings_keys.S3_ENABLED.value_type, "bool")
        self.assertEqual(settings_keys.EMAIL_BATCH_SIZE.value_type, "int")
        self.assertEqual(settings_keys.STRIPE_SECRET_KEY.value_type, "str")
        self.assertEqual(settings_keys.SITE_BASE_URL.value_type, "str")

    def test_defaults_are_donor_literals(self):
        from integrations import settings_keys

        self.assertEqual(settings_keys.MAVEN_ENROLLMENT_ENABLED.default, "false")
        self.assertEqual(settings_keys.LLM_JUDGE_MODEL.default, "")
        self.assertEqual(settings_keys.USER_ACTIVITY_RETENTION_DAYS.default, "365")
        self.assertEqual(
            settings_keys.STRIPE_WEBHOOK_EXPECTED_URL.default, "https://aishippinglabs.com/api/webhooks/payments"
        )
        self.assertEqual(
            settings_keys.STRIPE_PAYMENT_LINKS.django_settings_fallback,
            "STRIPE_PAYMENT_LINKS",
        )

    def test_keys_without_donor_default_declare_zero_values(self):
        from community_base.config.registry import definition as registry_definition

        from integrations import settings_keys
        from integrations.settings_registry import _legacy_key_entry

        for key_name in settings_keys._KEYS_WITHOUT_DONOR_DEFAULT:
            declared = registry_definition(key_name)
            expected = {"bool": False, "int": 0}.get(declared.value_type, "")
            self.assertEqual(declared.default, expected, key_name)
            self.assertNotIn("default", _legacy_key_entry(key_name), key_name)

    def test_docs_url_preserved_on_every_key(self):
        from community_base.config.registry import definitions

        from integrations import settings_keys  # noqa: F401

        for declared in definitions():
            self.assertTrue(declared.docs_url, declared.key)


class SiteOptionalAdditionsTest(SimpleTestCase):
    def test_additions_are_disjoint_from_donor_optional(self):
        donor = json.loads(FIXTURE.read_text())
        donor_optional = {
            key_def["key"]
            for group in donor
            for key_def in group["keys"]
            if key_def.get("optional")
        }
        self.assertFalse(SITE_OPTIONAL_ADDITIONS & donor_optional)

    def test_additions_are_declared_optional(self):
        from integrations import settings_keys

        for key in SITE_OPTIONAL_ADDITIONS:
            self.assertTrue(getattr(settings_keys, key).optional, key)


class RelaySettingsGroupsTest(SimpleTestCase):
    def test_ses_group_contains_only_event_ingest_settings(self):
        from integrations.settings_registry import get_group_by_name

        group = get_group_by_name("ses")
        self.assertEqual({item["key"] for item in group["keys"]}, {
            "SES_WEBHOOK_VALIDATION_ENABLED", "SES_WEBHOOK_SHARED_SECRET",
        })

    def test_sender_settings_and_storage_credentials_remain_available(self):
        from integrations.settings_keys import (
            AWS_ACCESS_KEY_ID,
            AWS_SECRET_ACCESS_KEY,
            RELAY_PROMOTIONAL_FROM_EMAIL,
            RELAY_TRANSACTIONAL_FROM_EMAIL,
            RELAY_WELCOME_FROM_EMAIL,
            RELAY_WELCOME_REPLY_TO_EMAIL,
        )

        for definition in (
            RELAY_TRANSACTIONAL_FROM_EMAIL, RELAY_PROMOTIONAL_FROM_EMAIL,
            RELAY_WELCOME_FROM_EMAIL, RELAY_WELCOME_REPLY_TO_EMAIL,
        ):
            with self.subTest(key=definition.key):
                self.assertEqual(definition.group, "relay")
        self.assertEqual(AWS_ACCESS_KEY_ID.group, "s3_content")
        self.assertEqual(AWS_SECRET_ACCESS_KEY.group, "s3_content")
