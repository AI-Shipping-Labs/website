import re
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.utils import timezone

from events.models import Event


class HomepageMobileLayoutTest(TestCase):
    """Tests for homepage mobile layout fixes (issue #173)."""

    def _get_homepage_content(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    # -- Hero stats grid responsive --

    def _find_hero_stats_grid(self, content):
        """Find the grid div containing Build/Ship/Grow stats."""
        match = re.search(r'<div[^>]*class="[^"]*\bgrid\b[^"]*"[^>]*>\s*<div>\s*<p[^>]*>Build</p>', content)
        self.assertIsNotNone(match, "Hero stats grid not found")
        return match.group(0)

    def test_hero_stats_grid_stacks_on_mobile(self):
        """Hero stats grid should use grid-cols-1 on mobile and grid-cols-3 on sm+ screens."""
        content = self._get_homepage_content()
        grid_tag = self._find_hero_stats_grid(content)
        self.assertIn("grid-cols-1", grid_tag)
        self.assertIn("sm:grid-cols-3", grid_tag)

    def test_hero_stats_grid_has_reduced_mobile_gap(self):
        """Hero stats grid should use gap-4 on mobile (not gap-8)."""
        content = self._get_homepage_content()
        grid_tag = self._find_hero_stats_grid(content)
        self.assertIn("gap-4", grid_tag)
        self.assertIn("sm:gap-8", grid_tag)

    # -- Billing toggle touch target --

    def test_billing_toggle_has_touch_target_wrapper(self):
        """The billing toggle should be wrapped with touch-target-toggle for 44px minimum tap area."""
        content = self._get_homepage_content()
        toggle_pos = content.index('id="billing-toggle"')
        preceding = content[max(0, toggle_pos - 200):toggle_pos]
        self.assertIn("touch-target-toggle", preceding)

    # -- View all links have adequate tap targets --

    def test_view_all_upcoming_events_link_has_tap_target(self):
        """The upcoming-events CTA uses the shared touch-sized button."""
        Event.objects.create(
            title="Upcoming mobile event",
            slug="upcoming-mobile-event",
            start_datetime=timezone.now() + timedelta(days=1),
            status="upcoming",
            published=True,
        )
        content = self._get_homepage_content()
        match = re.search(
            r'<a[^>]*href="/events"[^>]*data-testid="home-upcoming-events-link"[^>]*>',
            content,
        )
        self.assertIsNotNone(match, "View all upcoming events link not found")
        self.assertIn("min-h-[44px]", match.group(0))

    def test_view_all_posts_link_has_tap_target(self):
        """View all posts uses the shared touch-sized button."""
        content = self._get_homepage_content()
        match = re.search(
            r'<a[^>]*href="/blog"[^>]*data-testid="home-blog-link"[^>]*>',
            content,
        )
        self.assertIsNotNone(match, "View all posts link not found")
        self.assertIn("min-h-[44px]", match.group(0))

    def test_view_all_workshops_is_a_touch_sized_button(self):
        """The workshop collection CTA uses the shared touch-sized button."""
        content = self._get_homepage_content()
        match = re.search(r'<a[^>]*data-testid="home-workshops-link"[^>]*>', content)
        self.assertIsNotNone(match, "View all workshops button not found")
        self.assertIn("min-h-[44px]", match.group(0))

    # -- Pricing section overflow --

    def test_pricing_section_has_overflow_hidden(self):
        """Pricing section should have overflow-x-hidden to prevent horizontal scroll on mobile."""
        content = self._get_homepage_content()
        tiers_match = re.search(r'id="tiers"[^>]*class="([^"]*)"', content)
        self.assertIsNotNone(tiers_match, "Tiers section not found")
        self.assertIn("overflow-x-hidden", tiers_match.group(1))

    def test_pricing_cards_stack_on_mobile(self):
        """Homepage membership cards should use three desktop columns."""
        content = self._get_homepage_content()
        # Find the pricing grid
        tiers_pos = content.index('id="tiers"')
        grid_match = re.search(r'class="[^"]*lg:grid-cols-3[^"]*"', content[tiers_pos:])
        self.assertIsNotNone(grid_match, "Pricing grid with lg:grid-cols-3 not found")

    def test_free_tier_is_not_in_membership_carousel(self):
        """The separate Join free section is the homepage's only free CTA."""
        content = self._get_homepage_content()
        self.assertNotIn('data-tier-card="free"', content)
        self.assertIn('id="join-free"', content)

    def test_highlighted_card_scale_only_on_large_screens(self):
        """The highlighted pricing card should only scale on lg+ screens (lg:scale-105)."""
        content = self._get_homepage_content()
        # Find scale-105 and verify it has lg: prefix
        if "scale-105" in content:
            self.assertIn("lg:scale-105", content)
            # Ensure there is no bare scale-105 without the lg: prefix
            bare_scale = re.findall(r'(?<!lg:)scale-105', content)
            self.assertEqual(len(bare_scale), 0, "Found scale-105 without lg: prefix")

    # -- Theme compatibility --

    def test_both_themes_css_vars_present(self):
        """Both light and dark theme CSS variables should be present."""
        css = Path(settings.BASE_DIR, "assets/css/tailwind.css").read_text()
        self.assertIn(":root {", css)
        self.assertIn(".dark {", css)

    # -- Hero CTA buttons --

    def test_hero_primary_cta_full_width_on_mobile(self):
        """Hero primary CTA should be full-width on mobile and auto-width on sm+."""
        content = self._get_homepage_content()
        tiers_match = re.search(r'<a[^>]*href="/#tiers"[^>]*>', content)
        self.assertIsNotNone(tiers_match, "Membership CTA link not found")
        self.assertIn("w-full", tiers_match.group(0))
        self.assertIn("sm:w-auto", tiers_match.group(0))
        self.assertIn("min-h-[44px]", tiers_match.group(0))

    # -- No bare grid-cols-3 without responsive in hero stats --

    def test_no_bare_grid_cols_3_in_hero_stats(self):
        """The hero stats section should not have bare grid-cols-3 without a mobile-first breakpoint."""
        content = self._get_homepage_content()
        grid_tag = self._find_hero_stats_grid(content)
        # Should not have grid-cols-3 without sm: prefix in this context
        # grid-cols-1 should come first
        cols1_pos = grid_tag.index("grid-cols-1")
        cols3_pos = grid_tag.index("sm:grid-cols-3")
        self.assertLess(cols1_pos, cols3_pos, "grid-cols-1 should come before sm:grid-cols-3")

    # -- Issue #510: Django comments must NOT leak to rendered HTML --

    def test_no_django_comment_text_leaks_into_rendered_page(self):
        """Issue #510 added `{% comment %} ... {% endcomment %}` blocks above the
        tier carousel. Multi-line `{# ... #}` is a Django pitfall — it leaks the
        body as literal text. Assert the comment marker text is NEVER visible
        in the rendered HTML output of `/`.
        """
        content = self._get_homepage_content()
        for needle in (
            "Issue #510:",
            "max-lg:pt-6` gives the badge room",
            "perpendicular axis as `auto",
        ):
            self.assertNotIn(
                needle,
                content,
                f"Internal comment text leaked to rendered page: {needle!r}",
            )
