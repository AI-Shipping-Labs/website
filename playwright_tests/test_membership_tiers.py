"""
Playwright E2E tests for the Membership Tiers pricing page (Issue #68).

Tests cover:
- Anonymous visitor browsing the pricing page
- Tier comparison (4 tiers in order)
- Monthly/annual billing toggle
- Stripe payment link integration
- Visual distinction of the Main ("Most popular") tier
- Cumulative feature lists
- Rapid toggle stress test

Usage:
    uv run pytest playwright_tests/test_membership_tiers.py -v --timeout=30
"""


import pytest
from django.conf import settings
from playwright.sync_api import expect

from scripts.browser_journey_policy import browser_journey

# Use transactional django_db so the autouse tier-seeding fixture writes
# survive into the running Django server's connection. With the default
# (non-transactional) mode, the fixture's INSERTs roll back before the
# server thread queries the table.
#
# Issue #656: this module uses the local-only autouse ``_seed_tier_data``
# fixture (Tier.objects.update_or_create) and cannot run against the
# deployed dev environment. See _docs/testing-guidelines.md.
pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.local_only,
]

VIEWPORT = {"width": 1280, "height": 720}

# Since #684, the bootstrap migration only seeds slug/level/name. Tests in
# this module assert against prices, descriptions, and cumulative feature
# lists, so they seed the post-yaml-sync state explicitly via the fixture
# below. The values mirror the canonical tiers.yaml content.
EXPECTED_TIERS = [
    {
        "name": "Free",
        "slug": "free",
        "level": 0,
        "price_eur_month": None,
        "price_eur_year": None,
        "monthly": None,
        "annual": None,
        "description": (
            "Subscribe to the newsletter and access open content. "
            "No payment required."
        ),
        "features": [
            "Newsletter emails",
            "Access to open content",
        ],
    },
    {
        "name": "Main",
        "slug": "main",
        "level": 20,
        "price_eur_month": 50,
        "price_eur_year": 500,
        "monthly": 50,
        "annual": 500,
        "description": (
            "Structure, accountability, and peer support to ship your AI "
            "projects consistently."
        ),
        "features": [
            "Exclusive written content",
            "Slack community access",
            "Group coding sessions",
            "Project-based learning",
            "Community hackathons",
            "Career discussions",
            "Personal brand guidance",
            "Topic voting",
        ],
    },
    {
        "name": "Premium",
        "slug": "premium",
        "level": 30,
        "price_eur_month": 100,
        "price_eur_year": 1000,
        "monthly": 100,
        "annual": 1000,
        "description": (
            "Everything in Main, plus structured learning paths through "
            "mini-courses and personalized career guidance."
        ),
        "features": [
            "Everything in Main",
            "All mini-courses",
            "Mini-course topic voting",
            "Resume/LinkedIn/GitHub teardowns",
        ],
    },
    {
        "name": "Project Mentorship",
        "slug": "mentorship",
        "level": 40,
        "price_eur_month": 300,
        "price_eur_year": 3000,
        "monthly": 300,
        "annual": 3000,
        "description": (
            "Work directly with Alexey on one active AI project with structured "
            "monthly reviews. VAT included."
        ),
        "features": [
            "Everything in Premium",
            "Monthly private review with Alexey",
            "Only 5 places",
        ],
    },
]

STRIPE_LINKS = settings.STRIPE_PAYMENT_LINKS


def _seed_full_tier_state():
    """Populate every editable Tier column with the canonical post-sync values.

    Mirrors what running ``sync_content`` against a yaml file containing
    all five tier-data fields produces. Tests in this module assert
    against prices, descriptions, and feature bullets; #684's bootstrap
    migration no longer seeds them.
    """
    from django.db import connection

    from payments.models import Tier

    for entry in EXPECTED_TIERS:
        defaults = {
            "name": entry["name"],
            "level": entry["level"],
            "price_eur_month": entry["price_eur_month"],
            "price_eur_year": entry["price_eur_year"],
            "description": entry["description"],
            "features": entry["features"],
        }
        Tier.objects.update_or_create(slug=entry["slug"], defaults=defaults)
    connection.close()


@pytest.fixture(autouse=True)
def _seed_tier_data(django_server, django_db_blocker):
    """Auto-seed full tier state for every test in this module."""
    with django_db_blocker.unblock():
        _seed_full_tier_state()


def _get_tier_cards(page):
    """Return all tier card elements in order."""
    # Each tier card is a direct child div of the grid container
    grid = page.locator(
        "div.grid.sm\\:grid-cols-2.lg\\:grid-cols-4"
    )
    return grid.locator("> div")


def _get_tier_card_by_name(page, tier_name):
    """Return the tier card element that contains the given tier name in its h2."""
    cards = _get_tier_cards(page)
    count = cards.count()
    for i in range(count):
        card = cards.nth(i)
        h2_text = card.locator("h2").inner_text()
        if h2_text.strip() == tier_name:
            return card
    raise ValueError(f"Tier card '{tier_name}' not found")


@pytest.mark.django_db(transaction=True)
class TestScenario1AnonymousBrowsesFreeSubscribe:
    """
    Scenario 1: Anonymous visitor browses pricing to understand what they get
    for free.
    """

    @pytest.mark.core
    def test_pricing_page_loads_without_login(self, django_server, page):
        """Navigate to /membership without being logged in. Verify HTTP 200."""
        response = page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        assert response.status == 200
    def test_free_tier_shows_zero_price_and_subscribe_button(self, django_server, page):
        """
        Read the Free tier card -- verify it shows currency 0 with /forever
        and a single Join CTA that links to the register page (the inline
        register form was removed).
        """
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        free_card = _get_tier_card_by_name(page, "Free")

        # Check price shows 0
        price_text = free_card.locator(
            "span.text-4xl"
        ).inner_text()
        assert "0" in price_text

        # Check /forever label
        period_text = free_card.locator(
            "span.text-muted-foreground",
        ).filter(has_text="/forever").inner_text()
        assert "/forever" in period_text

        # Free-tier CTA is now a single Join button that links to the
        # register page (no inline form).
        signup_cta = free_card.locator(
            "[data-testid='pricing-free-signup-cta']"
        )
        assert signup_cta.count() == 1
        assert signup_cta.get_attribute("href") == "/accounts/register/?next=/membership"
        # Paid-tier Join button must NOT exist on the Free card.
        assert free_card.locator("a.tier-cta-link").count() == 0
    def test_free_tier_features_include_newsletter_and_open_content(
        self, django_server
    , page):
        """Verify the Free tier's feature list includes expected items."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        free_card = _get_tier_card_by_name(page, "Free")
        features_text = free_card.locator("ul").inner_text()
        assert "Newsletter emails" in features_text
        assert "Access to open content" in features_text
    def test_free_subscribe_button_navigates_to_register(self, django_server, page):
        """The Free tier CTA is a single Join button that links to the
        register page with next=/membership so users land back here after
        creating an account. The inline register form was removed.
        """
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        free_card = _get_tier_card_by_name(page, "Free")

        signup_cta = free_card.locator(
            "[data-testid='pricing-free-signup-cta']"
        )
        assert signup_cta.count() == 1
        assert signup_cta.get_attribute("href") == "/accounts/register/?next=/membership"
@pytest.mark.django_db(transaction=True)
class TestScenario2CompareAllFourTiers:
    """
    Scenario 2: Prospective member compares all four tiers to decide which
    to join.
    """

    def test_four_tiers_in_ascending_order(self, django_server, page):
        """Verify all four tiers appear in ascending order: Free, Main,
        Premium, Project Mentorship."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        cards = _get_tier_cards(page)
        assert cards.count() == 4

        names = []
        for i in range(4):
            name = cards.nth(i).locator("h2").inner_text().strip()
            names.append(name)

        assert names == ["Free", "Main", "Premium", "Project Mentorship"]
    def test_each_tier_has_name_price_description_and_features(
        self, django_server
    , page):
        """Verify each tier card has a name, a price, a description, and at
        least one feature."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        cards = _get_tier_cards(page)
        for i in range(4):
            card = cards.nth(i)
            # Name
            name = card.locator("h2").inner_text().strip()
            assert len(name) > 0

            # Price (all cards have a span with text-4xl class)
            price_el = card.locator("span.text-4xl")
            assert price_el.count() == 1

            # Description (paragraph)
            desc = card.locator("p").first.inner_text().strip()
            assert len(desc) > 0

            # Features (at least one li)
            features = card.locator("ul li")
            assert features.count() >= 1
    def test_cumulative_value_communicated(self, django_server, page):
        """Verify cumulative value across Main, Premium, and Project Mentorship."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        # Main card
        main_card = _get_tier_card_by_name(page, "Main")
        main_features = main_card.locator("ul").inner_text()
        assert "Slack community access" in main_features
        assert "Group coding sessions" in main_features

        # Premium card
        premium_card = _get_tier_card_by_name(page, "Premium")
        premium_features = premium_card.locator("ul").inner_text()
        assert "Everything in Main" in premium_features
        assert "All mini-courses" in premium_features
        assert "Resume/LinkedIn/GitHub teardowns" in premium_features

        # Project Mentorship card
        mentorship_card = _get_tier_card_by_name(page, "Project Mentorship")
        mentorship_features = mentorship_card.locator("ul").inner_text()
        assert "Everything in Premium" in mentorship_features
        assert "Monthly private review with Alexey" in mentorship_features
    def test_only_main_tier_has_most_popular_badge(self, django_server, page):
        """Verify only the Main tier card displays the Most popular badge."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        # The "Most popular" text should appear exactly once on the page
        badges = page.locator("text=Most popular")
        assert badges.count() == 1

        # And it should be inside the Main tier card
        main_card = _get_tier_card_by_name(page, "Main")
        main_badge = main_card.locator("text=Most popular")
        assert main_badge.count() == 1

        # Verify other tiers do NOT have it
        for tier_name in ["Free", "Premium", "Project Mentorship"]:
            card = _get_tier_card_by_name(page, tier_name)
            badge = card.locator("text=Most popular")
            assert badge.count() == 0
    def test_paid_tiers_show_join_free_shows_subscribe(self, django_server, page):
        """Verify paid tiers show Join, Free shows a single Join CTA.

        The Free tier renders a single Join button that links to the
        register page (the inline register form was removed). Paid tiers
        continue to use the Join button (Stripe Payment Link or portal).
        """
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        # Free -> single signup CTA, no tier-cta-link anchor.
        free_card = _get_tier_card_by_name(page, "Free")
        assert free_card.locator(
            "[data-testid='pricing-free-signup-cta']"
        ).count() == 1
        assert free_card.locator("a.tier-cta-link").count() == 0

        # Paid tiers -> Join
        for tier_name in ["Main", "Premium", "Project Mentorship"]:
            card = _get_tier_card_by_name(page, tier_name)
            cta = card.locator("a")
            assert cta.inner_text().strip() == "Join"
@pytest.mark.django_db(transaction=True)
class TestScenario3BillingToggle:
    """
    Scenario 3: Cost-conscious visitor compares annual and monthly billing.
    """

    def test_default_shows_annual_prices(self, django_server, page):
        """Verify the default state shows monthly prices and unpressed state."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        toggle = page.locator("#billing-toggle")
        assert toggle.get_attribute("aria-pressed") == "false"

        monthly_label = page.locator("#monthly-label")
        assert "text-foreground" in monthly_label.get_attribute("class")
        annual_label = page.locator("#annual-label")
        assert "text-muted-foreground" in annual_label.get_attribute("class")

        # Check Main price
        main_card = _get_tier_card_by_name(page, "Main")
        main_price = main_card.locator(".tier-price").inner_text()
        assert "50" in main_price
        assert "/month" in main_card.locator(".tier-period").inner_text()

        # Check Premium price
        premium_card = _get_tier_card_by_name(page, "Premium")
        premium_price = premium_card.locator(".tier-price").inner_text()
        assert "100" in premium_price

        # Project Mentorship shows monthly VAT-inclusive pricing by default
        mentorship_card = _get_tier_card_by_name(page, "Project Mentorship")
        assert "300" in mentorship_card.locator(".tier-price").inner_text()
        assert "/month" in mentorship_card.locator(".tier-period").inner_text()
        assert "VAT included" in mentorship_card.inner_text()
    def test_save_indicator_visible(self, django_server, page):
        """Verify the Save ~17% indicator is visible near the Annual label."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        annual_label = page.locator("#annual-label")
        label_text = annual_label.inner_text()
        assert "Save ~17%" in label_text
    @pytest.mark.core
    def test_toggle_to_monthly_shows_monthly_prices(self, django_server, page):
        """Click the toggle to switch to Annual and verify annual prices."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        # Click the toggle to switch from monthly default to annual
        page.locator("#billing-toggle").click()
        page.wait_for_load_state("domcontentloaded")

        # Verify Annual label is highlighted (text-foreground) and
        # Monthly is muted
        toggle = page.locator("#billing-toggle")
        assert toggle.get_attribute("aria-pressed") == "true"
        annual_label = page.locator("#annual-label")
        assert "text-foreground" in annual_label.get_attribute("class")
        monthly_label = page.locator("#monthly-label")
        assert "text-muted-foreground" in monthly_label.get_attribute(
            "class"
        )

        # Check annual prices
        main_card = _get_tier_card_by_name(page, "Main")
        assert "500" in main_card.locator(".tier-price").inner_text()
        assert "/year" in main_card.locator(".tier-period").inner_text()

        premium_card = _get_tier_card_by_name(page, "Premium")
        assert "1000" in premium_card.locator(
            ".tier-price"
        ).inner_text()

        mentorship_card = _get_tier_card_by_name(page, "Project Mentorship")
        assert "3000" in mentorship_card.locator(".tier-price").inner_text()
        assert "/year" in mentorship_card.locator(".tier-period").inner_text()
        assert "VAT included" in mentorship_card.inner_text()
    def test_free_tier_unaffected_by_toggle(self, django_server, page):
        """Verify the Free tier price remains 0 when toggling billing."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        free_card = _get_tier_card_by_name(page, "Free")
        price_before = free_card.locator(
            "span.text-4xl"
        ).inner_text()
        assert "0" in price_before

        # Toggle to monthly
        page.locator("#billing-toggle").click()
        page.wait_for_load_state("domcontentloaded")

        price_after = free_card.locator(
            "span.text-4xl"
        ).inner_text()
        assert "0" in price_after

        # Period should still say /forever
        period = free_card.locator(
            "span.text-muted-foreground"
        ).filter(has_text="/forever")
        assert period.count() == 1
    def test_toggle_back_to_annual_restores_prices(self, django_server, page):
        """Toggle to annual and back to monthly, verify prices revert."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        toggle = page.locator("#billing-toggle")

        # Toggle to annual
        toggle.click()
        page.wait_for_load_state("domcontentloaded")

        # Toggle back to monthly
        toggle.click()
        page.wait_for_load_state("domcontentloaded")

        # Verify monthly prices
        main_card = _get_tier_card_by_name(page, "Main")
        assert "50" in main_card.locator(".tier-price").inner_text()
        assert "/month" in main_card.locator(".tier-period").inner_text()

        premium_card = _get_tier_card_by_name(page, "Premium")
        assert "100" in premium_card.locator(
            ".tier-price"
        ).inner_text()
        assert "/month" in premium_card.locator(
            ".tier-period"
        ).inner_text()
@pytest.mark.django_db(transaction=True)
class TestScenario4MainMonthlyStripeLink:
    """
    Scenario 4: Visitor selects Main (monthly) and is sent to the correct
    Stripe payment link.
    """

    def test_main_monthly_join_button_has_correct_stripe_link(
        self, django_server
    , page):
        """Verify the Main Join button href is a valid Stripe link matching
        the configured monthly payment link."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )

        main_card = _get_tier_card_by_name(page, "Main")
        join_button = main_card.locator("a.tier-cta-link")
        monthly_link = join_button.get_attribute("href")

        # Verify it starts with https://buy.stripe.com/
        assert monthly_link.startswith("https://buy.stripe.com/")

        # Verify it matches the configured payment link
        expected = STRIPE_LINKS["main"]["monthly"]
        assert monthly_link == expected
    @pytest.mark.core
    def test_main_join_button_uses_payment_link(self, django_server, page):
        """Verify the Join button is a direct Stripe Payment Link."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        main_card = _get_tier_card_by_name(page, "Main")
        join_button = main_card.locator("a.tier-cta-link")
        assert join_button.get_attribute("data-tier") is None
        assert join_button.get_attribute("href").startswith("https://buy.stripe.com/")
@pytest.mark.django_db(transaction=True)
class TestScenario5AnnualStripeLinksSwap:
    """
    Scenario 5: Visitor switches between annual and monthly billing and verifies
    Join button links.
    """

    def test_paid_tiers_have_distinct_monthly_and_annual_data_attributes(
        self, django_server
    , page):
        """Verify each paid tier's Join button has distinct values in
        data-link-monthly and data-link-annual."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        for tier_name in ["Main", "Premium"]:
            card = _get_tier_card_by_name(page, tier_name)
            cta = card.locator("a.tier-cta-link")
            monthly_attr = cta.get_attribute("data-link-monthly")
            annual_attr = cta.get_attribute("data-link-annual")
            assert monthly_attr is not None, (
                f"{tier_name} missing data-link-monthly"
            )
            assert annual_attr is not None, (
                f"{tier_name} missing data-link-annual"
            )
            assert monthly_attr != annual_attr, (
                f"{tier_name} monthly and annual links are the same"
            )
    @pytest.mark.core
    def test_default_href_uses_annual_links(
        self, django_server
    , page):
        """By default, each paid tier Join button href matches data-link-monthly."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )

        for tier_name in ["Main", "Premium"]:
            card = _get_tier_card_by_name(page, tier_name)
            cta = card.locator("a.tier-cta-link")
            href = cta.get_attribute("href")
            monthly_attr = cta.get_attribute("data-link-monthly")
            assert href == monthly_attr, (
                f"{tier_name} href {href} does not match "
                f"data-link-monthly {monthly_attr}"
            )
    def test_toggle_to_monthly_reverts_href_to_monthly_links(
        self, django_server
    , page):
        """After toggling to annual, each paid tier Join button href matches
        data-link-annual."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        toggle = page.locator("#billing-toggle")

        # Toggle to annual
        toggle.click()
        page.wait_for_load_state("domcontentloaded")

        for tier_name in ["Main", "Premium"]:
            card = _get_tier_card_by_name(page, tier_name)
            cta = card.locator("a.tier-cta-link")
            href = cta.get_attribute("href")
            annual_attr = cta.get_attribute("data-link-annual")
            assert href == annual_attr, (
                f"{tier_name} href {href} does not match "
                f"data-link-annual {annual_attr}"
            )
@pytest.mark.django_db(transaction=True)
class TestScenario6PremiumAnnualStripeLink:
    """
    Scenario 6: Visitor picks Premium (annual) and confirms it leads to
    the most expensive Stripe link.
    """

    def test_premium_annual_shows_correct_price_and_stripe_link(
        self, django_server
    , page):
        """Verify Premium switches to 1000/year and the correct
        Stripe link when annual billing is toggled."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        page.locator("#billing-toggle").click()
        page.wait_for_load_state("domcontentloaded")

        premium_card = _get_tier_card_by_name(page, "Premium")

        # Verify price
        price = premium_card.locator(".tier-price").inner_text()
        assert "1000" in price

        period = premium_card.locator(".tier-period").inner_text()
        assert "/year" in period

        # Verify Stripe link
        cta = premium_card.locator("a.tier-cta-link")
        href = cta.get_attribute("href")
        assert href.startswith("https://buy.stripe.com/")

        expected = STRIPE_LINKS["premium"]["annual"]
        assert href == expected
    def test_premium_annual_link_differs_from_monthly(self, django_server, page):
        """Verify Premium annual link is different from its monthly link."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        premium_card = _get_tier_card_by_name(page, "Premium")
        cta = premium_card.locator("a.tier-cta-link")
        monthly_link = cta.get_attribute("data-link-monthly")
        annual_link = cta.get_attribute("data-link-annual")
        assert monthly_link != annual_link
@pytest.mark.django_db(transaction=True)
class TestScenario7FreeSubscribeFlow:
    """
    Scenario 7: Free-tier subscriber clicks Create an account and starts
    the newsletter signup flow.
    """

    def test_free_tier_has_no_join_button(self, django_server, page):
        """Verify the Free tier card does NOT have a Join button."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        free_card = _get_tier_card_by_name(page, "Free")
        join_buttons = free_card.locator("a.tier-cta-link")
        assert join_buttons.count() == 0
    def test_free_subscribe_links_to_register(self, django_server, page):
        """The Free tier CTA is now a single Join button linking to the
        register page. Assert the button is present and points at the
        register page rather than chasing an inline form that no longer
        exists.
        """
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        free_card = _get_tier_card_by_name(page, "Free")
        signup_cta = free_card.locator(
            "[data-testid='pricing-free-signup-cta']"
        )
        assert signup_cta.count() == 1
        assert signup_cta.get_attribute("href") == "/accounts/register/?next=/membership"
    def test_free_tier_shows_zero_forever(self, django_server, page):
        """Verify the Free tier card shows 0 with /forever."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        free_card = _get_tier_card_by_name(page, "Free")
        price = free_card.locator("span.text-4xl").inner_text()
        assert "0" in price

        forever = free_card.locator(
            "span.text-muted-foreground"
        ).filter(has_text="/forever")
        assert forever.count() == 1
    def test_subscribe_click_navigates_to_register(
        self, django_server
    , page):
        """The Free tier CTA is a single Join button. Clicking it
        navigates to the register page with next=/membership so the visitor
        can create an account and land back on /membership.
        """
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        free_card = _get_tier_card_by_name(page, "Free")
        signup_cta = free_card.locator(
            "[data-testid='pricing-free-signup-cta']"
        )
        assert signup_cta.count() == 1
        assert signup_cta.is_visible()
        signup_cta.click()
        page.wait_for_url(
            f"{django_server}/accounts/register/?next=/membership",
            timeout=10000,
        )
@pytest.mark.django_db(transaction=True)
class TestScenario8MainTierVisualDistinction:
    """
    Scenario 8: Visitor confirms the Main tier is visually distinguished as
    the recommended plan.
    """

    def test_main_tier_has_most_popular_badge(self, django_server, page):
        """Verify Most popular badge appears on Main and no other card."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        main_card = _get_tier_card_by_name(page, "Main")
        badge = main_card.locator("text=Most popular")
        assert badge.count() == 1

        # No other card has it
        for name in ["Free", "Premium", "Project Mentorship"]:
            card = _get_tier_card_by_name(page, name)
            assert card.locator("text=Most popular").count() == 0
    def test_main_tier_has_accent_border_and_ring(self, django_server, page):
        """Verify the Main tier card has border-accent and ring-2 ring-accent/20
        CSS classes."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        main_card = _get_tier_card_by_name(page, "Main")
        classes = main_card.get_attribute("class")
        assert "border-accent" in classes
        assert "ring-2" in classes
        assert "ring-accent/20" in classes

        # Other cards should NOT have these accent classes
        for name in ["Free", "Premium", "Project Mentorship"]:
            card = _get_tier_card_by_name(page, name)
            card_classes = card.get_attribute("class")
            assert "border-accent" not in card_classes
    def test_main_join_button_styled_differently(self, django_server, page):
        """Verify the Main Join button uses bg-accent while others use
        bg-secondary."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        # Main Join button should have bg-accent
        main_card = _get_tier_card_by_name(page, "Main")
        main_cta = main_card.locator("a.tier-cta-link")
        main_classes = main_cta.get_attribute("class")
        assert "bg-accent" in main_classes

        # Premium and Project Mentorship should have bg-secondary
        for name in ["Premium", "Project Mentorship"]:
            card = _get_tier_card_by_name(page, name)
            cta = card.locator("a")
            cta_classes = cta.get_attribute("class")
            assert "bg-secondary" in cta_classes
@pytest.mark.django_db(transaction=True)
class TestScenario9CumulativeFeatureLists:
    """
    Scenario 9: All tier feature lists accurately reflect the cumulative
    value proposition.
    """

    def test_free_tier_features(self, django_server, page):
        """Verify Free tier lists exactly Newsletter emails and Access to
        open content."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        free_card = _get_tier_card_by_name(page, "Free")
        features = free_card.locator("ul li")
        assert features.count() == 2

        texts = [
            features.nth(i).inner_text().strip()
            for i in range(features.count())
        ]
        assert "Newsletter emails" in texts
        assert "Access to open content" in texts
    def test_main_tier_features(self, django_server, page):
        """Verify Main tier includes expected features."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        main_card = _get_tier_card_by_name(page, "Main")
        features_text = main_card.locator("ul").inner_text()

        for expected in [
            "Exclusive written content",
            "Slack community access",
            "Group coding sessions",
            "Project-based learning",
            "Community hackathons",
            "Career discussions",
            "Personal brand guidance",
            "Topic voting",
        ]:
            assert expected in features_text, (
                f"Main tier missing feature: {expected}"
            )

    @browser_journey
    def test_mentorship_tier_features(self, django_server, page):
        """Verify Project Mentorship starts with Everything in Premium."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        mentorship_card = _get_tier_card_by_name(page, "Project Mentorship")
        features_text = mentorship_card.locator("ul").inner_text()

        for expected in [
            "Everything in Premium",
            "Monthly private review with Alexey",
            "Only 5 places",
        ]:
            assert expected in features_text, (
                f"Project Mentorship tier missing feature: {expected}"
            )
    def test_premium_tier_features(self, django_server, page):
        """Verify Premium tier starts with Everything in Main and includes
        expected features."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        premium_card = _get_tier_card_by_name(page, "Premium")
        features_text = premium_card.locator("ul").inner_text()

        for expected in [
            "Everything in Main",
            "All mini-courses",
            "Mini-course topic voting",
            "Resume/LinkedIn/GitHub teardowns",
        ]:
            assert expected in features_text, (
                f"Premium tier missing feature: {expected}"
            )
@pytest.mark.django_db(transaction=True)
class TestScenario10RapidToggleStressTest:
    """
    Scenario 10: Visitor rapidly toggles billing multiple times and prices
    stay consistent.
    """

    def test_rapid_toggle_returns_to_annual_after_even_clicks(
        self, django_server
    , page):
        """Click toggle rapidly multiple times. An even number of clicks
        (starting from the annual default) returns to annual. Verify that
        rapid toggling does not corrupt state."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )

        # Use JavaScript to fire exactly 6 click events rapidly
        # (even number -> back to annual default)
        # annual->monthly->annual->monthly->annual->monthly->annual
        page.evaluate("""
            const toggle = document.getElementById('billing-toggle');
            for (let i = 0; i < 6; i++) {
                toggle.click();
            }
        """)

        page.wait_for_load_state("domcontentloaded")

        # Verify monthly prices (even clicks = back to default)
        main_card = _get_tier_card_by_name(page, "Main")
        assert "50" in main_card.locator(".tier-price").inner_text()
        assert "/month" in main_card.locator(
            ".tier-period"
        ).inner_text()

        premium_card = _get_tier_card_by_name(page, "Premium")
        assert "100" in premium_card.locator(
            ".tier-price"
        ).inner_text()
        assert "/month" in premium_card.locator(
            ".tier-period"
        ).inner_text()

        # Verify links match monthly
        for tier_name in ["Main", "Premium"]:
            card = _get_tier_card_by_name(page, tier_name)
            cta = card.locator("a.tier-cta-link")
            href = cta.get_attribute("href")
            monthly_attr = cta.get_attribute("data-link-monthly")
            assert href == monthly_attr, (
                f"{tier_name} href after rapid toggle doesn't match "
                f"monthly link"
            )
    def test_one_more_toggle_after_rapid_switches_to_monthly(
        self, django_server
    , page):
        """After rapid even-number toggles (back to monthly), one more click
        switches to annual. Confirms state is not corrupted by rapid
        toggling."""
        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )

        # Fire exactly 6 click events via JavaScript (back to monthly)
        page.evaluate("""
            const toggle = document.getElementById('billing-toggle');
            for (let i = 0; i < 6; i++) {
                toggle.click();
            }
        """)

        page.wait_for_load_state("domcontentloaded")

        # One more click -> annual (7 total = odd = annual)
        page.locator("#billing-toggle").click()
        page.wait_for_load_state("domcontentloaded")

        # Verify annual state
        main_card = _get_tier_card_by_name(page, "Main")
        assert "500" in main_card.locator(".tier-price").inner_text()

        premium_card = _get_tier_card_by_name(page, "Premium")
        assert "1000" in premium_card.locator(
            ".tier-price"
        ).inner_text()
        assert "/year" in premium_card.locator(
            ".tier-period"
        ).inner_text()

        # Verify links match annual
        for tier_name in ["Main", "Premium"]:
            card = _get_tier_card_by_name(page, tier_name)
            cta = card.locator("a.tier-cta-link")
            href = cta.get_attribute("href")
            annual_attr = cta.get_attribute("data-link-annual")
            assert href == annual_attr, (
                f"{tier_name} href after toggle doesn't match "
                f"annual link"
            )


@pytest.mark.django_db(transaction=True)
@pytest.mark.local_only
class TestScenario11ProjectMentorship:
    """Project Mentorship cap, portal upgrade, and /book/alexey handoff."""

    @browser_journey
    def test_cap_reached_shows_full_disabled_state(self, django_server, page):
        from django.contrib.auth import get_user_model

        from payments.models import Tier
        from tests.fixtures import create_user_with_membership

        User = get_user_model()
        mentorship_tier = Tier.objects.get(slug="mentorship")
        for idx in range(5):
            User.objects.filter(email=f"pw-cap-{idx}@test.com").delete()
            create_user_with_membership(
                email=f"pw-cap-{idx}@test.com",
                password="pw",
                tier=mentorship_tier,
                subscription_id=f"sub_pw_cap_{idx}",
            )

        page.goto(
            f"{django_server}/membership", wait_until="domcontentloaded"
        )
        mentorship_card = _get_tier_card_by_name(page, "Project Mentorship")
        expect(mentorship_card.get_by_text("Full", exact=True)).to_be_visible()
        expect(mentorship_card).not_to_contain_text("waitlist")
        assert mentorship_card.locator("a").count() == 0

    @browser_journey
    def test_mentorship_member_sees_review_email_cta_on_account(
        self, django_server, browser
    ):
        from booking.models import BookingHost
        from payments.models import Tier
        from playwright_tests.conftest import auth_context, create_user
        from tests.fixtures import set_membership

        BookingHost.objects.get_or_create(
            slug="alexey",
            defaults={"name": "Alexey Grigorev", "is_active": True},
        )
        mentorship_tier = Tier.objects.get(slug="mentorship")
        user = create_user("pw-mentorship@test.com", tier_slug="free")
        set_membership(
            user,
            tier=mentorship_tier,
            subscription_id="sub_pw_mentorship",
        )

        context = auth_context(browser, "pw-mentorship@test.com")
        page = context.new_page()
        try:
            page.goto(f"{django_server}/account/", wait_until="domcontentloaded")
            callout = page.locator('[data-testid="mentorship-review-callout"]')
            assert callout.is_visible()
            assert "one example artifact and one blocker" in callout.inner_text()
            assert "45-minute call with Alexey" in callout.inner_text()
            cta = callout.get_by_test_id("mentorship-review-email-cta")
            assert cta.get_attribute("href") == "mailto:team@aishippinglabs.com"
        finally:
            context.close()
