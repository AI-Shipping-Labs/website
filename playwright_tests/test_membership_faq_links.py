"""Header/footer pricing and FAQ navigation."""

import os

import pytest

from playwright_tests.conftest import (
    auth_context as _auth_context,
)
from playwright_tests.conftest import (
    create_user as _create_user,
)
from playwright_tests.conftest import ensure_mentorship_tier

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

# Issue #656: this module uses local-only fixtures (DB seeding,
# session-cookie injection, etc.) and cannot run against the
# deployed dev environment. See _docs/testing-guidelines.md.
pytestmark = pytest.mark.local_only


@pytest.mark.django_db(transaction=True)
class TestLoggedInUserMembershipNavigation:
    """The top-level Membership link reaches the pricing surface."""

    def test_header_membership_link_loads_current_membership_page(
        self, django_server, browser, django_db_blocker
    ):
        with django_db_blocker.unblock():
            _create_user("nav-membership@test.com", tier_slug="free")
            ensure_mentorship_tier()

        ctx = _auth_context(browser, "nav-membership@test.com")
        page = ctx.new_page()
        page.goto(f"{django_server}/", wait_until="domcontentloaded")

        membership = page.get_by_test_id("nav-membership-link")
        assert membership.is_visible()
        assert membership.get_attribute('href') == '/membership'
        membership.click()
        page.wait_for_load_state("domcontentloaded")

        assert page.url.rstrip("/").endswith("/membership"), (
            f"Expected to land on /membership, got {page.url}"
        )

        # The four public tier names must be visible; Basic is retired (#2161).
        cards = page.get_by_test_id("pricing-tier-card")
        assert cards.locator("h2").all_inner_texts() == [
            "Free", "Main", "Premium", "Project Mentorship",
        ]
        body_text = page.locator("body").inner_text()
        for tier_name in ("Free", "Main", "Premium", "Project Mentorship"):
            assert tier_name in body_text, (
                f"Tier '{tier_name}' missing on pricing page"
            )

        ctx.close()


@pytest.mark.django_db(transaction=True)
class TestLoggedInUserFaqNavigation:
    """A logged-in user can reach the standalone FAQ page from the footer."""

    def test_footer_faq_link_lands_on_standalone_faq_page(
        self, django_server, browser, django_db_blocker
    ):
        with django_db_blocker.unblock():
            _create_user("nav-faq@test.com", tier_slug="free")

        ctx = _auth_context(browser, "nav-faq@test.com")
        page = ctx.new_page()
        # Start on the dashboard.
        page.goto(f"{django_server}/", wait_until="domcontentloaded")

        # Click the footer FAQ link.
        footer_faq = page.locator("footer a", has_text="FAQ")
        footer_faq.scroll_into_view_if_needed()
        footer_faq.click()
        page.wait_for_load_state("domcontentloaded")

        assert page.url.endswith("/faq"), (
            f"Expected to land on /faq, got {page.url}"
        )

        body_text = page.locator("body").inner_text()
        assert "Who is this community for?" in body_text, (
            "Expected FAQ questions to render on /faq"
        )

        ctx.close()
