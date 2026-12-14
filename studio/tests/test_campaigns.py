"""Tests for studio campaign management views."""

import re
from html import unescape
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import Client, TestCase
from django.urls import reverse

from email_app.models import EmailCampaign
from email_app.services.campaign_test_send import TEST_EMAIL_FOOTER_NOTE
from jobs.tasks import build_task_name
from payments.models import Tier
from tests.fixtures import set_membership

User = get_user_model()


class StudioCampaignListTest(TestCase):
    """Test campaign list view."""

    def setUp(self):
        self.client = Client()
        self.staff = User.objects.create_user(
            email="staff@test.com",
            password="testpass",
            is_staff=True,
        )
        self.client.login(email="staff@test.com", password="testpass")

    def test_list_returns_200(self):
        response = self.client.get("/studio/campaigns/")
        self.assertEqual(response.status_code, 200)

    def test_list_uses_correct_template(self):
        response = self.client.get("/studio/campaigns/")
        self.assertTemplateUsed(response, "studio/campaigns/list.html")

    def test_list_shows_campaigns(self):
        EmailCampaign.objects.create(
            subject="Test Campaign",
            body="Hello",
        )
        response = self.client.get("/studio/campaigns/")
        self.assertContains(response, "Test Campaign")

    def test_list_filter_by_status(self):
        EmailCampaign.objects.create(
            subject="Draft Campaign",
            body="Hello",
            status="draft",
        )
        EmailCampaign.objects.create(
            subject="Sent Campaign",
            body="Hello",
            status="sent",
        )
        response = self.client.get("/studio/campaigns/?status=draft")
        self.assertContains(response, "Draft Campaign")
        self.assertNotContains(response, "Sent Campaign")

    def test_list_search(self):
        EmailCampaign.objects.create(
            subject="Welcome Email",
            body="Hello",
        )
        EmailCampaign.objects.create(
            subject="Update Email",
            body="News",
        )
        response = self.client.get("/studio/campaigns/?q=Welcome")
        self.assertContains(response, "Welcome Email")
        self.assertNotContains(response, "Update Email")

    def test_empty_state_message_and_create_link(self):
        """When no campaigns exist, show empty-state message and 'New campaign' CTA.

        Covers Playwright Scenario 11 (test_empty_campaign_list_shows_message_and_create_link)
        from the deleted playwright_tests/test_email_campaigns.py. Empty-state
        copy follows the canonical ``studio_empty_state`` partial (#756); the
        sentence-case "New campaign" header CTA convention comes from #752.
        """
        # No campaigns exist for this test.
        self.assertEqual(EmailCampaign.objects.count(), 0)

        response = self.client.get("/studio/campaigns/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "No campaigns yet")
        self.assertContains(response, 'href="/studio/campaigns/new"')
        self.assertContains(response, "New campaign")

    def test_list_shows_cached_stats_without_relay_refresh(self):
        """List renders cached stats and never calls Relay on GET."""
        EmailCampaign.objects.create(
            subject="Relay Campaign",
            body="Hello",
            relay_campaign_key="aishl-campaign-cached",
            relay_campaign_keys=["aishl-campaign-cached"],
            sent_count=41,
        )
        with patch(
            "studio.views.campaigns.refresh_campaign_relay_stats_loud",
        ) as refresh:
            with self.assertNumQueries(7):
                response = self.client.get("/studio/campaigns/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(refresh.call_count, 0)
        self.assertContains(response, "Relay Campaign")


class StudioCampaignCreateTest(TestCase):
    """Test campaign creation."""

    def setUp(self):
        self.client = Client()
        self.staff = User.objects.create_user(
            email="staff@test.com",
            password="testpass",
            is_staff=True,
        )
        self.client.login(email="staff@test.com", password="testpass")

    def test_create_form_returns_200(self):
        response = self.client.get("/studio/campaigns/new")
        self.assertEqual(response.status_code, 200)

    def test_create_campaign_post(self):
        response = self.client.post(
            "/studio/campaigns/new",
            {
                "subject": "New Campaign",
                "body": "# Hello World",
                "target_min_level": "0",
            },
        )
        self.assertEqual(response.status_code, 302)
        campaign = EmailCampaign.objects.get(subject="New Campaign")
        self.assertRedirects(
            response,
            reverse("studio_campaign_detail", args=[campaign.pk]),
        )
        self.assertEqual(campaign.status, "draft")
        self.assertEqual(campaign.target_min_level, 0)

    def test_create_campaign_with_target(self):
        self.client.post(
            "/studio/campaigns/new",
            {
                "subject": "Premium Campaign",
                "body": "Premium content",
                "target_min_level": "30",
            },
        )
        campaign = EmailCampaign.objects.get(subject="Premium Campaign")
        self.assertEqual(campaign.target_min_level, 30)

    def test_create_campaign_default_slack_filter_is_any(self):
        # Issue #358: omitting the field defaults to "any".
        self.client.post(
            "/studio/campaigns/new",
            {
                "subject": "Default Slack",
                "body": "x",
                "target_min_level": "0",
            },
        )
        campaign = EmailCampaign.objects.get(subject="Default Slack")
        self.assertEqual(campaign.slack_filter, "any")

    def test_create_campaign_with_slack_filter_yes(self):
        self.client.post(
            "/studio/campaigns/new",
            {
                "subject": "Members Only",
                "body": "x",
                "target_min_level": "20",
                "slack_filter": "yes",
            },
        )
        campaign = EmailCampaign.objects.get(subject="Members Only")
        self.assertEqual(campaign.slack_filter, "yes")

    def test_create_campaign_with_invalid_slack_filter_falls_back_to_any(self):
        self.client.post(
            "/studio/campaigns/new",
            {
                "subject": "Bad Slack",
                "body": "x",
                "target_min_level": "0",
                "slack_filter": "garbage",
            },
        )
        campaign = EmailCampaign.objects.get(subject="Bad Slack")
        self.assertEqual(campaign.slack_filter, "any")


class StudioCampaignDetailTest(TestCase):
    """Test campaign detail/preview view."""

    def setUp(self):
        self.client = Client()
        self.staff = User.objects.create_user(
            email="staff@test.com",
            password="testpass",
            is_staff=True,
        )
        self.client.login(email="staff@test.com", password="testpass")
        self.campaign = EmailCampaign.objects.create(
            subject="Detail Campaign",
            body="Test body",
        )

    def test_detail_returns_200(self):
        response = self.client.get(f"/studio/campaigns/{self.campaign.pk}/")
        self.assertEqual(response.status_code, 200)

    @patch("studio.views.campaigns.configured_template_client")
    def test_detail_shows_campaign_info(self, configured_template_client):
        relay = configured_template_client.return_value
        relay.preview.return_value = {"html_body": "<p>Relay campaign preview</p>"}

        response = self.client.get(f"/studio/campaigns/{self.campaign.pk}/")

        self.assertContains(response, "Detail Campaign")
        self.assertContains(response, "Relay campaign preview")
        call = relay.preview.call_args
        self.assertEqual(call.args[0], "campaign-broadcast")
        self.assertEqual(call.args[1]["body_markdown"], "Test body")
        self.assertEqual(call.kwargs["version"], 2)

    def test_detail_shows_recipient_count(self):
        response = self.client.get(f"/studio/campaigns/{self.campaign.pk}/")
        self.assertIn("recipient_count", response.context)

    def test_detail_nonexistent_returns_404(self):
        response = self.client.get("/studio/campaigns/99999/")
        self.assertEqual(response.status_code, 404)

    def test_detail_shows_test_send_form(self):
        response = self.client.get(f"/studio/campaigns/{self.campaign.pk}/")
        self.assertContains(response, 'data-testid="send-campaign-btn"')
        self.assertContains(response, "Send Test")
        self.assertContains(response, "Duplicate campaign")
        self.assertContains(response, 'name="test_recipients"')

    def test_detail_hides_send_button_for_non_draft_campaign(self):
        self.campaign.status = "sent"
        self.campaign.save(update_fields=["status"])

        response = self.client.get(f"/studio/campaigns/{self.campaign.pk}/")

        self.assertNotContains(response, 'data-testid="send-campaign-btn"')
        self.assertContains(response, "Duplicate campaign")

    def test_duplicate_campaign_creates_draft_copy_and_redirects(self):
        self.campaign.status = "sent"
        self.campaign.sent_count = 42
        self.campaign.save(update_fields=["status", "sent_count"])

        response = self.client.post(
            reverse("studio_campaign_duplicate", args=[self.campaign.pk]),
            follow=True,
        )

        duplicate = EmailCampaign.objects.exclude(pk=self.campaign.pk).get()
        self.assertRedirects(
            response,
            reverse("studio_campaign_detail", args=[duplicate.pk]),
        )
        self.assertEqual(duplicate.subject, "Detail Campaign (Copy)")
        self.assertEqual(duplicate.body, self.campaign.body)
        self.assertEqual(
            duplicate.target_min_level,
            self.campaign.target_min_level,
        )
        self.assertEqual(duplicate.status, "draft")
        self.assertEqual(duplicate.sent_count, 0)
        self.assertIsNone(duplicate.sent_at)
        self.assertContains(response, "Created draft copy")
        self.assertContains(response, "Detail Campaign (Copy)")

    @patch("studio.views.campaigns._send_studio_test_campaign", return_value="relay-id")
    def test_test_send_single_address(self, send):
        response = self.client.post(
            f"/studio/campaigns/{self.campaign.pk}/test-send",
            {"test_recipients": "preview@example.com"},
            follow=True,
        )

        self.assertContains(
            response, "Test email sent to 1 address(es): preview@example.com.",
        )
        message = send.call_args.kwargs["message"]
        self.assertEqual(message.recipient, "preview@example.com")
        self.assertEqual(message.subject, "[TEST] Detail Campaign")
        self.assertEqual(message.body_markdown, self.campaign.body)
        self.assertEqual(message.footer_note, TEST_EMAIL_FOOTER_NOTE)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, "draft")
        self.assertEqual(self.campaign.sent_count, 0)

    @patch("studio.views.campaigns._send_studio_test_campaign", return_value="relay-id")
    def test_test_send_to_unsubscribed_user_has_no_subscription_actions(self, send):
        recipient = User.objects.create_user(
            email="recipient@example.com",
            email_verified=True,
            unsubscribed=True,
        )

        self.client.post(
            f"/studio/campaigns/{self.campaign.pk}/test-send",
            {"test_recipients": recipient.email},
        )

        message = send.call_args.kwargs["message"]
        self.assertEqual(message.recipient, recipient.email)
        self.assertEqual(message.unsubscribe_url, "")
        self.assertEqual(message.verify_email_url, "")
        self.assertEqual(message.footer_note, "")

    @patch("studio.views.campaigns._send_studio_test_campaign", return_value="relay-id")
    def test_test_send_multiple_addresses_deduplicates(self, send):
        response = self.client.post(
            f"/studio/campaigns/{self.campaign.pk}/test-send",
            {"test_recipients": "one@example.com,\ntwo@example.com; one@example.com"},
            follow=True,
        )

        self.assertContains(
            response,
            "Test email sent to 2 address(es): one@example.com, two@example.com.",
        )
        self.assertEqual(send.call_count, 2)

    @patch("studio.views.campaigns._send_studio_test_campaign")
    def test_test_send_invalid_address_shows_error(self, send):
        response = self.client.post(
            f"/studio/campaigns/{self.campaign.pk}/test-send",
            {"test_recipients": "good@example.com, not-an-email"},
        )

        self.assertContains(response, "Invalid email address(es): not-an-email.")
        self.assertContains(response, "good@example.com, not-an-email")
        send.assert_not_called()

    def test_test_send_requires_staff(self):
        self.client.logout()
        User.objects.create_user(
            email="member@test.com",
            password="testpass",
            is_staff=False,
        )
        self.client.login(email="member@test.com", password="testpass")

        response = self.client.post(
            f"/studio/campaigns/{self.campaign.pk}/test-send",
            {"test_recipients": "preview@example.com"},
        )

        self.assertEqual(response.status_code, 403)

    @patch("jobs.tasks.async_task", return_value="task-id-123")
    def test_send_campaign_queues_job_and_redirects_to_worker(self, mock_async_task):
        response = self.client.post(
            f"/studio/campaigns/{self.campaign.pk}/send",
            follow=True,
        )

        self.assertRedirects(response, "/studio/worker/")
        self.assertContains(response, "queued for sending")
        mock_async_task.assert_called_once_with(
            "email_app.tasks.send_campaign.send_campaign",
            campaign_id=self.campaign.pk,
            task_name=build_task_name(
                "Send campaign",
                f"#{self.campaign.pk} {self.campaign.subject}",
                "Studio campaign detail",
            ),
        )

    @patch("jobs.tasks.async_task")
    def test_send_campaign_non_draft_shows_error(self, mock_async_task):
        self.campaign.status = "sent"
        self.campaign.save(update_fields=["status"])

        response = self.client.post(
            f"/studio/campaigns/{self.campaign.pk}/send",
            follow=True,
        )

        self.assertRedirects(
            response,
            reverse("studio_campaign_detail", args=[self.campaign.pk]),
        )
        self.assertContains(response, "is already sent")
        mock_async_task.assert_not_called()


class StudioCampaignCreateFormTest(TestCase):
    """Test create form UX (issue #292)."""

    @classmethod
    def setUpTestData(cls):
        cls.free, _ = Tier.objects.get_or_create(
            slug="free", defaults={"name": "Free", "level": 0},
        )
        cls.main, _ = Tier.objects.get_or_create(
            slug="main", defaults={"name": "Main", "level": 20},
        )

    def setUp(self):
        self.client = Client()
        self.staff = User.objects.create_user(
            email="staff@test.com", password="testpass", is_staff=True,
        )
        self.client.login(email="staff@test.com", password="testpass")

    def test_create_form_submit_button_reads_save_as_draft(self):
        """The create-form submit button reads 'Save as Draft' (not
        'Create Campaign') and uses the neutral/secondary button class,
        not 'bg-accent'."""
        response = self.client.get("/studio/campaigns/new")
        self.assertContains(response, "Save as Draft")
        self.assertNotContains(response, ">Create Campaign<")

    def test_create_form_shows_recipient_count_for_default_audience(self):
        """GET renders the recipient-count helper using level=0."""
        # 2 eligible at level 0 (free tier, verified, subscribed)
        member_user_1 = User.objects.create_user(email="free1@t.com", password="p", email_verified=True, unsubscribed=False)
        set_membership(member_user_1, tier=self.free)
        member_user_2 = User.objects.create_user(email="main1@t.com", password="p", email_verified=True, unsubscribed=False)
        set_membership(member_user_2, tier=self.main)
        # Not counted: unsubscribed + unverified
        member_user_3 = User.objects.create_user(email="free2@t.com", password="p", email_verified=True, unsubscribed=True)
        set_membership(member_user_3, tier=self.free)
        member_user_4 = User.objects.create_user(email="free3@t.com", password="p", email_verified=False, unsubscribed=False)
        set_membership(member_user_4, tier=self.free)

        response = self.client.get("/studio/campaigns/new")
        # Staff user from setUp has no tier assigned so they are NOT counted.
        self.assertEqual(response.context["recipient_count"], 2)
        self.assertContains(response, "Will reach 2 eligible recipient")


class StudioCampaignListActionsTest(TestCase):
    """Test list page actions (issue #292)."""

    def setUp(self):
        self.client = Client()
        self.staff = User.objects.create_user(
            email="staff@test.com", password="testpass", is_staff=True,
        )
        self.client.login(email="staff@test.com", password="testpass")

    def test_list_empty_state_shows_create_cta(self):
        """With zero campaigns the page renders the canonical fresh-zero
        empty-state card with a visible 'New campaign' CTA link
        (#756 — ``studio_empty_state`` partial; #752 sentence-case label)."""
        self.assertEqual(EmailCampaign.objects.count(), 0)

        response = self.client.get("/studio/campaigns/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-testid="studio-empty-state-fresh"')
        self.assertContains(response, 'data-empty-state="campaigns-empty-state"')
        self.assertContains(response, "No campaigns yet")
        self.assertContains(response, "New campaign")
        self.assertContains(response, 'href="/studio/campaigns/new"')

    def test_list_draft_rows_show_edit_link(self):
        """Draft rows link to the new edit URL."""
        draft = EmailCampaign.objects.create(
            subject="Draft Row", body="Hello", status="draft",
        )
        response = self.client.get("/studio/campaigns/")
        self.assertContains(
            response,
            f'href="/studio/campaigns/{draft.pk}/edit"',
        )

    def test_list_sent_rows_hide_edit_link(self):
        """Non-draft rows do NOT link to the edit URL."""
        sent = EmailCampaign.objects.create(
            subject="Sent Row", body="Hello", status="sent",
        )
        response = self.client.get("/studio/campaigns/")
        self.assertNotContains(
            response,
            f'href="/studio/campaigns/{sent.pk}/edit"',
        )
        # View link is still present for non-drafts.
        self.assertContains(
            response,
            f'href="/studio/campaigns/{sent.pk}/"',
        )

    def test_list_status_select_does_not_auto_submit(self):
        """The status <select> no longer has onchange=this.form.submit().

        Explicit Search click is now the only way to filter — prevents
        accidental re-renders from keyboard navigation in a staff tool.
        """
        response = self.client.get("/studio/campaigns/")
        self.assertNotContains(response, 'onchange="this.form.submit()"')


class StudioCampaignEditTest(TestCase):
    """Test campaign edit view (issue #292)."""

    @classmethod
    def setUpTestData(cls):
        cls.free, _ = Tier.objects.get_or_create(
            slug="free", defaults={"name": "Free", "level": 0},
        )
        cls.main, _ = Tier.objects.get_or_create(
            slug="main", defaults={"name": "Main", "level": 20},
        )

    def setUp(self):
        self.client = Client()
        self.staff = User.objects.create_user(
            email="staff@test.com", password="testpass", is_staff=True,
        )
        self.client.login(email="staff@test.com", password="testpass")
        self.campaign = EmailCampaign.objects.create(
            subject="Draft Edit Me",
            body="Original body",
            target_min_level=0,
            status="draft",
        )

    def test_edit_form_prefills_draft_fields(self):
        """GET renders form.html with subject, body, target_min_level."""
        response = self.client.get(
            f"/studio/campaigns/{self.campaign.pk}/edit",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "studio/campaigns/form.html")
        self.assertContains(response, 'value="Draft Edit Me"')
        # The body textarea contains the current body.
        self.assertContains(response, "Original body")
        # Edit form: button label is 'Save Changes'.
        self.assertContains(response, "Save Changes")

    def test_edit_form_shows_recipient_count_for_campaign_audience(self):
        """The recipient-count helper reflects the campaign's current
        target_min_level (not the default level=0 count)."""
        # Setup: one Main-tier user, one Free-tier user. Only Main counts
        # at level=20.
        member_user_5 = User.objects.create_user(email="free-u@t.com", password="p", email_verified=True, unsubscribed=False)
        set_membership(member_user_5, tier=self.free)
        member_user_6 = User.objects.create_user(email="main-u@t.com", password="p", email_verified=True, unsubscribed=False)
        set_membership(member_user_6, tier=self.main)
        self.campaign.target_min_level = 20
        self.campaign.save(update_fields=["target_min_level"])

        response = self.client.get(
            f"/studio/campaigns/{self.campaign.pk}/edit",
        )
        self.assertEqual(response.context["recipient_count"], 1)
        self.assertContains(response, "Will reach 1 eligible recipient")

    def test_edit_post_updates_draft_and_redirects(self):
        response = self.client.post(
            f"/studio/campaigns/{self.campaign.pk}/edit",
            {
                "subject": "New Subject",
                "body": "New body",
                "target_min_level": "10",
            },
        )
        self.assertRedirects(
            response,
            f"/studio/campaigns/{self.campaign.pk}/",
            fetch_redirect_response=False,
        )
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.subject, "New Subject")
        self.assertEqual(self.campaign.body, "New body")
        self.assertEqual(self.campaign.target_min_level, 10)
        self.assertEqual(self.campaign.status, "draft")
        flashed = list(get_messages(response.wsgi_request))
        self.assertEqual(len(flashed), 1)
        self.assertEqual(flashed[0].tags, "success")
        self.assertIn("updated", flashed[0].message.lower())

    def test_edit_post_rejects_non_draft_and_does_not_change_fields(self):
        """POST on sent campaign: fields unchanged, error message, redirect
        to detail."""
        self.campaign.status = "sent"
        self.campaign.save(update_fields=["status"])
        original_subject = self.campaign.subject
        original_body = self.campaign.body
        original_level = self.campaign.target_min_level

        response = self.client.post(
            f"/studio/campaigns/{self.campaign.pk}/edit",
            {
                "subject": "Hijacked Subject",
                "body": "Hijacked body",
                "target_min_level": "30",
            },
        )
        self.assertRedirects(
            response,
            f"/studio/campaigns/{self.campaign.pk}/",
            fetch_redirect_response=False,
        )
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.subject, original_subject)
        self.assertEqual(self.campaign.body, original_body)
        self.assertEqual(self.campaign.target_min_level, original_level)
        self.assertEqual(self.campaign.status, "sent")

        flashed = list(get_messages(response.wsgi_request))
        self.assertEqual(len(flashed), 1)
        self.assertEqual(flashed[0].tags, "error")
        self.assertIn("cannot be edited", flashed[0].message.lower())

    def test_edit_get_on_non_draft_redirects_with_error(self):
        """GET on sent campaign redirects to detail with an error."""
        self.campaign.status = "sent"
        self.campaign.save(update_fields=["status"])
        response = self.client.get(
            f"/studio/campaigns/{self.campaign.pk}/edit",
        )
        self.assertRedirects(
            response,
            f"/studio/campaigns/{self.campaign.pk}/",
            fetch_redirect_response=False,
        )
        flashed = list(get_messages(response.wsgi_request))
        self.assertEqual(len(flashed), 1)
        self.assertEqual(flashed[0].tags, "error")

    def test_edit_requires_staff_get_returns_403(self):
        """Non-staff GET is forbidden and the campaign is unchanged."""
        self.client.logout()
        non_staff = User.objects.create_user(
            email="member@test.com", password="p", is_staff=False,
        )
        self.assertFalse(non_staff.is_staff)
        self.client.login(email="member@test.com", password="p")

        response = self.client.get(
            f"/studio/campaigns/{self.campaign.pk}/edit",
        )
        self.assertEqual(response.status_code, 403)

    def test_edit_requires_staff_post_returns_403_no_side_effect(self):
        self.client.logout()
        User.objects.create_user(
            email="member@test.com", password="p", is_staff=False,
        )
        self.client.login(email="member@test.com", password="p")

        original_subject = self.campaign.subject
        response = self.client.post(
            f"/studio/campaigns/{self.campaign.pk}/edit",
            {
                "subject": "Hijack",
                "body": "Hijack",
                "target_min_level": "0",
            },
        )
        self.assertEqual(response.status_code, 403)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.subject, original_subject)

    def test_edit_nonexistent_returns_404(self):
        response = self.client.get("/studio/campaigns/99999/edit")
        self.assertEqual(response.status_code, 404)


class StudioCampaignDeleteTest(TestCase):
    """Test campaign delete view (issue #292)."""

    def setUp(self):
        self.client = Client()
        self.staff = User.objects.create_user(
            email="staff@test.com", password="testpass", is_staff=True,
        )
        self.client.login(email="staff@test.com", password="testpass")
        self.campaign = EmailCampaign.objects.create(
            subject="Delete Me", body="Bye", status="draft",
        )

    def test_delete_removes_draft_and_redirects_to_list(self):
        response = self.client.post(
            f"/studio/campaigns/{self.campaign.pk}/delete",
        )
        self.assertRedirects(
            response,
            "/studio/campaigns/",
            fetch_redirect_response=False,
        )
        self.assertFalse(
            EmailCampaign.objects.filter(pk=self.campaign.pk).exists(),
        )
        flashed = list(get_messages(response.wsgi_request))
        self.assertEqual(len(flashed), 1)
        self.assertEqual(flashed[0].tags, "success")
        self.assertIn("Deleted draft campaign", flashed[0].message)
        self.assertIn("Delete Me", flashed[0].message)

    def test_delete_rejects_non_draft_and_keeps_record(self):
        self.campaign.status = "sent"
        self.campaign.save(update_fields=["status"])
        response = self.client.post(
            f"/studio/campaigns/{self.campaign.pk}/delete",
        )
        self.assertRedirects(
            response,
            f"/studio/campaigns/{self.campaign.pk}/",
            fetch_redirect_response=False,
        )
        # Record is still there.
        self.assertTrue(
            EmailCampaign.objects.filter(pk=self.campaign.pk).exists(),
        )
        flashed = list(get_messages(response.wsgi_request))
        self.assertEqual(len(flashed), 1)
        self.assertEqual(flashed[0].tags, "error")
        self.assertIn("Only draft campaigns", flashed[0].message)

    def test_delete_get_returns_405(self):
        response = self.client.get(
            f"/studio/campaigns/{self.campaign.pk}/delete",
        )
        self.assertEqual(response.status_code, 405)

    def test_delete_requires_staff_no_side_effect(self):
        """Non-staff POST gets 403 AND the campaign still exists."""
        self.client.logout()
        User.objects.create_user(
            email="member@test.com", password="p", is_staff=False,
        )
        self.client.login(email="member@test.com", password="p")

        before = EmailCampaign.objects.count()
        response = self.client.post(
            f"/studio/campaigns/{self.campaign.pk}/delete",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(EmailCampaign.objects.count(), before)
        self.assertTrue(
            EmailCampaign.objects.filter(pk=self.campaign.pk).exists(),
        )

    def test_delete_nonexistent_returns_404(self):
        response = self.client.post("/studio/campaigns/99999/delete")
        self.assertEqual(response.status_code, 404)


class StudioCampaignDetailPreviewTest(TestCase):
    """Preview rendering + layout tests (issue #292)."""

    def setUp(self):
        self.client = Client()
        self.staff = User.objects.create_user(
            email="staff@test.com", password="testpass", is_staff=True,
        )
        self.client.login(email="staff@test.com", password="testpass")

    @patch("studio.views.campaigns.configured_template_client")
    def test_preview_uses_campaign_v2_relay_context(self, configured):
        configured.return_value.preview.return_value = {
            "subject": "Relay subject",
            "html_body": "<h1>Relay preview</h1>",
            "text_body": "Relay preview",
        }
        campaign = EmailCampaign.objects.create(
            subject="Pipeline subject", body="# Pipeline body",
            status="draft",
        )

        response = self.client.get(f"/studio/campaigns/{campaign.pk}/")

        self.assertEqual(response.context["preview_html"], "<h1>Relay preview</h1>")
        call = configured.return_value.preview.call_args
        self.assertEqual(call.args[0], "campaign-broadcast")
        self.assertEqual(call.args[1]["subject"], "Pipeline subject")
        self.assertEqual(call.args[1]["body_markdown"], "# Pipeline body")
        self.assertEqual(call.kwargs["version"], 2)

    @patch("studio.views.campaigns.configured_template_client")
    def test_preview_sizes_markdown_images_without_mutating_campaign(self, configured):
        configured.return_value.preview.return_value = {
            "subject": "S", "html_body": "<p>x</p>", "text_body": "x",
        }
        body = "Hi\n\n![Hero](https://cdn.jsdelivr.net/x/social-preview.png)\n"
        campaign = EmailCampaign.objects.create(
            subject="Hero", body=body, status="draft",
        )

        self.client.get(f"/studio/campaigns/{campaign.pk}/")

        sent = configured.return_value.preview.call_args.args[1]["body_markdown"]
        self.assertIn(
            "social-preview.png){: style=max-width:100%;height:auto width=536 }",
            sent,
        )
        campaign.refresh_from_db()
        self.assertEqual(campaign.body, body)

    @patch("studio.views.campaigns.configured_template_client")
    def test_preview_styles_email_btn_links_without_mutating_campaign(self, configured):
        configured.return_value.preview.return_value = {
            "subject": "S", "html_body": "<p>x</p>", "text_body": "x",
        }
        body = (
            "Hi\n\n"
            "[Join the launch stream](https://luma.com/xey7h50c){: .email-btn }\n\n"
            "[Read more](https://example.com)\n"
        )
        campaign = EmailCampaign.objects.create(
            subject="CTA", body=body, status="draft",
        )

        self.client.get(f"/studio/campaigns/{campaign.pk}/")

        sent = configured.return_value.preview.call_args.args[1]["body_markdown"]
        self.assertIn("background-color:#6b8e23", sent)
        self.assertIn("[Read more](https://example.com)", sent)
        campaign.refresh_from_db()
        self.assertEqual(campaign.body, body)

    def test_campaign_form_documents_email_btn_markup(self):
        response = self.client.get("/studio/campaigns/new")
        self.assertContains(response, "{: .email-btn }")

    def test_preview_is_scoped_to_iframe_via_srcdoc(self):
        """The response contains an <iframe ... srcdoc="..."> element
        carrying the rendered preview HTML."""
        campaign = EmailCampaign.objects.create(
            subject="Iframe check", body="# Iframe content",
            status="draft",
        )
        response = self.client.get(f"/studio/campaigns/{campaign.pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-testid="campaign-preview-iframe"')
        self.assertContains(response, 'title="Campaign email preview"')
        self.assertContains(response, "srcdoc=")

    @patch("studio.views.campaigns.configured_template_client")
    def test_preview_srcdoc_contains_complete_relay_document(self, configured):
        rendered = '<!doctype html><html lang="en"><body><p>Relay</p></body></html>'
        configured.return_value.preview.return_value = {
            "subject": "Ready", "html_body": rendered, "text_body": "Relay",
        }
        campaign = EmailCampaign.objects.create(
            subject="Reg test", body="Body", status="draft",
        )

        response = self.client.get(f"/studio/campaigns/{campaign.pk}/")

        match = re.search(r'srcdoc="([^"]*)"', response.content.decode())
        self.assertIsNotNone(match)
        self.assertEqual(unescape(match.group(1)), rendered)

    def test_detail_shows_edit_and_delete_for_draft(self):
        """Draft campaigns render the Edit link and Delete form."""
        campaign = EmailCampaign.objects.create(
            subject="Draft Actions", body="x", status="draft",
        )
        response = self.client.get(f"/studio/campaigns/{campaign.pk}/")
        self.assertContains(
            response, f'href="/studio/campaigns/{campaign.pk}/edit"',
        )
        self.assertContains(
            response,
            f'action="/studio/campaigns/{campaign.pk}/delete"',
        )

    def test_detail_hides_edit_and_delete_for_sent(self):
        """Sent campaigns do NOT render the Edit link or Delete form."""
        campaign = EmailCampaign.objects.create(
            subject="Sent Actions", body="x", status="sent",
        )
        response = self.client.get(f"/studio/campaigns/{campaign.pk}/")
        self.assertNotContains(
            response, f'href="/studio/campaigns/{campaign.pk}/edit"',
        )
        self.assertNotContains(
            response,
            f'action="/studio/campaigns/{campaign.pk}/delete"',
        )

    def test_detail_send_button_shows_recipient_count(self):
        """The Send button label includes the eligible recipient count."""
        free, _ = Tier.objects.get_or_create(
            slug="free", defaults={"name": "Free", "level": 0},
        )
        for i in range(3):
            set_membership(
                User.objects.create_user(
                    email=f"u{i}@t.com", password="p",
                    email_verified=True, unsubscribed=False,
                ),
                tier=free,
            )
        # The staff user from setUp has no tier; not counted.
        campaign = EmailCampaign.objects.create(
            subject="Send btn", body="x", status="draft",
            target_min_level=0,
        )
        response = self.client.get(f"/studio/campaigns/{campaign.pk}/")
        self.assertEqual(response.context["recipient_count"], 3)
        self.assertContains(response, "Send to 3 recipient")

    def test_detail_send_button_has_destructive_class(self):
        """Send uses the outlined destructive treatment, distinct from Edit."""
        campaign = EmailCampaign.objects.create(
            subject="Send style", body="x", status="draft",
        )
        response = self.client.get(f"/studio/campaigns/{campaign.pk}/")
        html = response.content.decode()
        self.assertContains(response, 'data-testid="send-campaign-btn"')
        self.assertIn("border-red-500/40 bg-red-500/10 text-red-300", html)
        self.assertNotIn("bg-red-600", html)

    def test_detail_send_form_has_confirm_onsubmit(self):
        """The Send form has an onsubmit confirm() guard — the JS
        behaviour is verified in Playwright."""
        campaign = EmailCampaign.objects.create(
            subject="Send confirm", body="x", status="draft",
        )
        response = self.client.get(f"/studio/campaigns/{campaign.pk}/")
        self.assertContains(response, 'onsubmit="return confirm(')
