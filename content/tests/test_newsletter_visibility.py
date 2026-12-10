"""Tests for hiding newsletter signup for logged-in users - issue #149.

Covers:
- Footer newsletter form hidden for authenticated users, visible for anonymous
- Pricing page Free tier CTA hidden for authenticated users, visible for anonymous
- Blog empty-state stays browse-first; footer remains the anonymous signup
- Footer still shows logo, tagline, community links for all users
"""

from django.contrib.auth import get_user_model
from django.test import TestCase

from tests.fixtures import TierSetupMixin

User = get_user_model()


class FooterNewsletterTest(TierSetupMixin, TestCase):
    """Test that the footer newsletter block respects authentication state."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.user = User.objects.create_user(
            email="member@test.com", password="testpass123"
        )

    def test_anonymous_user_sees_newsletter_form_in_footer(self):
        response = self.client.get("/about")
        self.assertContains(response, 'name="email"')
        # Post-launch footer copy (issue #319).
        self.assertContains(response, "Build AI in public, with a group.")
        self.assertContains(response, "Subscribe to stay on top of what's happening in the community")

    def test_authenticated_user_does_not_see_newsletter_form_in_footer(self):
        self.client.login(email="member@test.com", password="testpass123")
        response = self.client.get("/about")
        # Authenticated members do not see the footer signup block.
        self.assertNotContains(response, "Build AI in public, with a group.")
        self.assertNotContains(
            response, 'class="subscribe-form', msg_prefix="footer"
        )

    def test_authenticated_user_still_sees_footer_logo_links_and_version(self):
        self.client.login(email="member@test.com", password="testpass123")
        response = self.client.get("/about")
        self.assertContains(response, "AI Shipping Labs")
        self.assertContains(response, "Community")
        self.assertContains(response, "<!-- version: N/A -->")
        self.assertNotContains(response, "Version N/A")
        self.assertNotContains(response, "All rights reserved")


class PricingFreeTierCTATest(TierSetupMixin, TestCase):
    """Test that the Free tier Subscribe button respects authentication state."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.user = User.objects.create_user(
            email="member@test.com", password="testpass123"
        )

    def test_anonymous_user_sees_free_tier_signup_cta(self):
        response = self.client.get("/membership")
        # The free tier is a single Join button linking to the standalone
        # register page (the inline register form was retired).
        self.assertContains(response, 'data-testid="pricing-free-signup-cta"')
        self.assertContains(response, 'href="/accounts/register/?next=/membership"')
        self.assertNotContains(response, 'data-testid="inline-register-card"')
        self.assertNotContains(response, 'href="/#newsletter"')

    def test_authenticated_user_does_not_see_free_tier_subscribe_button(self):
        self.client.login(email="member@test.com", password="testpass123")
        response = self.client.get("/membership")
        self.assertNotContains(response, 'href="/#newsletter"')
        self.assertNotContains(response, 'data-testid="inline-register-card"')
        self.assertNotContains(response, 'data-testid="pricing-free-signup-cta"')

    def test_authenticated_user_still_sees_paid_tier_upgrade_buttons(self):
        self.client.login(email="member@test.com", password="testpass123")
        response = self.client.get("/membership")
        # Paid tiers should still offer a paid upgrade path.
        self.assertContains(response, "Upgrade")


class BlogEmptyStateSubscribeTest(TierSetupMixin, TestCase):
    """Test that the blog empty-state no longer competes with the footer."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.user = User.objects.create_user(
            email="member@test.com", password="testpass123"
        )

    def test_anonymous_user_sees_browse_first_empty_blog_copy(self):
        response = self.client.get("/blog")
        self.assertContains(response, "No articles yet")
        self.assertContains(response, "Browse all articles as the archive grows.")
        self.assertContains(response, 'data-testid="member-empty-state"')
        self.assertContains(response, 'data-empty-kind="fresh"')
        self.assertNotContains(response, "No articles match this filter yet")
        self.assertNotContains(response, "Get articles in the Friday newsletter")

    def test_authenticated_user_does_not_see_subscribe_link_in_empty_blog(self):
        self.client.login(email="member@test.com", password="testpass123")
        response = self.client.get("/blog")
        self.assertNotContains(
            response, "Get articles in the Friday newsletter"
        )

    def test_authenticated_user_still_sees_empty_state_text(self):
        self.client.login(email="member@test.com", password="testpass123")
        response = self.client.get("/blog")
        self.assertContains(response, "No articles yet")
        self.assertContains(response, 'data-testid="member-empty-state"')
        self.assertContains(response, 'data-empty-kind="fresh"')
        self.assertNotContains(response, "No articles match this filter yet")
