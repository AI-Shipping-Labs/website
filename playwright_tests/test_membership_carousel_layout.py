"""Issue #482 membership/membership card carousel layout coverage."""

import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from playwright_tests.conftest import (
    SETTLE_TIMEOUT_MS,
    auth_context,
    create_user,
    ensure_site_config_tiers,
)
from tests.fixtures import set_membership

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

# Issue #656: this module uses local-only fixtures (DB seeding,
# session-cookie injection, etc.) and cannot run against the
# deployed dev environment. See _docs/testing-guidelines.md.
pytestmark = pytest.mark.local_only

SCREENSHOT_DIR = Path("playwright_tests/screenshots/issue-482")
MOBILE = {"width": 390, "height": 844}
DESKTOP = {"width": 1280, "height": 900}

PRICING_TIERS = [
    {
        "slug": "free",
        "name": "Free",
        "level": 0,
        "price_eur_month": None,
        "price_eur_year": None,
        "description": "Subscribe to the newsletter and access open content.",
        "features": ["Newsletter emails", "Access to open content"],
    },
    {
        "slug": "main",
        "name": "Main",
        "level": 20,
        "price_eur_month": 50,
        "price_eur_year": 500,
        "description": "Community sprints, live events, and peer support.",
        "features": ["Exclusive written content", "Slack community access"],
    },
    {
        "slug": "premium",
        "name": "Premium",
        "level": 30,
        "price_eur_month": 100,
        "price_eur_year": 1000,
        "description": "Everything in Main, plus courses and personalized feedback.",
        "features": ["Everything in Main", "All mini-courses"],
    },
    {
        "slug": "mentorship",
        "name": "Project Mentorship",
        "level": 40,
        "price_eur_month": 300,
        "price_eur_year": 3000,
        "description": "Monthly private project review with Alexey.",
        "features": ["Everything in Premium", "Monthly private review with Alexey"],
    },
]


def _ensure_pricing_tiers():
    from django.db import connection

    from payments.models import Tier

    for tier in PRICING_TIERS:
        Tier.objects.update_or_create(slug=tier["slug"], defaults=tier)
    connection.close()


def _assert_no_body_overflow(page):
    overflow = page.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    assert overflow <= 1


def _assert_mobile_carousel(page, selector):
    carousel = page.locator(selector)
    expect(carousel).to_be_visible()
    assert carousel.evaluate("el => getComputedStyle(el).display") == "flex"
    assert carousel.evaluate("el => el.scrollWidth > el.clientWidth")
    assert carousel.evaluate("el => getComputedStyle(el).scrollSnapType").startswith(
        "x"
    )
    _assert_no_body_overflow(page)


def _assert_main_centered(page, selector):
    # The centering JS runs on window `load`, which can lag behind
    # `networkidle` on a loaded shard. Poll the centered effect instead of
    # sleeping a fixed beat (Issue #1560).
    page.wait_for_function(
        """selector => {
          const el = document.querySelector(selector);
          const main = el && el.querySelector('[data-tier-card="main"]');
          if (!el || !main) return false;
          const elRect = el.getBoundingClientRect();
          const mainRect = main.getBoundingClientRect();
          return Math.abs(
            (mainRect.left + mainRect.width / 2) - (elRect.left + elRect.width / 2)
          ) < 24;
        }""",
        arg=selector,
        timeout=SETTLE_TIMEOUT_MS,
    )
    carousel = page.locator(selector)
    delta = carousel.evaluate(
        """el => {
          const main = el.querySelector('[data-tier-card="main"]');
          const elRect = el.getBoundingClientRect();
          const mainRect = main.getBoundingClientRect();
          return Math.abs(
            (mainRect.left + mainRect.width / 2) - (elRect.left + elRect.width / 2)
          );
        }"""
    )
    assert delta < 24


def _screenshot(page, selector, name):
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    page.add_style_tag(content="header, #section-nav { visibility: hidden !important; }")
    page.locator(selector).screenshot(path=SCREENSHOT_DIR / f"{name}.png")


@pytest.mark.django_db(transaction=True)
def test_home_membership_mobile_carousel_and_desktop_grid(django_server, page):
    ensure_site_config_tiers()

    page.set_viewport_size(MOBILE)
    page.goto(f"{django_server}/", wait_until="networkidle")
    _assert_mobile_carousel(page, '[data-testid="home-tier-carousel"]')
    _assert_main_centered(page, '[data-testid="home-tier-carousel"]')
    _screenshot(page, '[data-testid="home-tier-carousel"]', "home-mobile-tiers")

    page.set_viewport_size(DESKTOP)
    page.goto(f"{django_server}/", wait_until="networkidle")
    carousel = page.locator('[data-testid="home-tier-carousel"]')
    expect(carousel).to_be_visible()
    assert carousel.evaluate("el => getComputedStyle(el).display") == "grid"
    assert page.locator('[data-testid="home-tier-card"]').count() == 3
    expect(page.locator('[data-tier-card="free"]')).to_have_count(0)
    expect(page.locator("#join-free [data-testid='signup-actions']")).to_be_visible()
    _assert_no_body_overflow(page)
    _screenshot(page, '[data-testid="home-tier-carousel"]', "home-desktop-tiers")


@pytest.mark.django_db(transaction=True)
def test_pricing_mobile_carousel_free_copy_and_desktop_grid(django_server, page):
    _ensure_pricing_tiers()

    page.set_viewport_size({"width": 360, "height": 800})
    page.goto(f"{django_server}/membership", wait_until="networkidle")
    _assert_mobile_carousel(page, '[data-testid="pricing-tier-carousel"]')
    _assert_main_centered(page, '[data-testid="pricing-tier-carousel"]')
    free_card = page.locator('[data-tier-card="free"]')
    expect(free_card).to_contain_text("Newsletter emails")
    expect(free_card).to_contain_text("Access to open content")
    # The Free tier CTA is a single Join button that links to the register
    # page (the inline register form was removed).
    expect(
        free_card.locator('[data-testid="pricing-free-signup-cta"]')
    ).to_be_visible()
    _screenshot(page, '[data-testid="pricing-tier-carousel"]', "pricing-mobile-anon")
    page.get_by_role("button", name="Show Project Mentorship tier").click()
    page.wait_for_function(
        """() => {
            const card = document.querySelector('[data-tier-card="mentorship"]');
            const bounds = card.getBoundingClientRect();
            return bounds.left >= 0 && bounds.right <= window.innerWidth;
        }""",
        timeout=SETTLE_TIMEOUT_MS,
    )
    mentorship_card = page.locator('[data-tier-card="mentorship"]')
    expect(mentorship_card.get_by_role("heading", name="Project Mentorship")).to_be_visible()
    expect(mentorship_card.locator(".tier-price")).to_be_visible()
    expect(mentorship_card.get_by_role("link", name="Join")).to_be_visible()
    _screenshot(page, '[data-tier-card="mentorship"]', "pricing-mobile-mentorship")

    page.set_viewport_size({"width": 768, "height": 1024})
    page.goto(f"{django_server}/membership", wait_until="networkidle")
    for slug, name in (
        ("mentorship", "Project Mentorship"),
        ("premium", "Premium"),
        ("free", "Free"),
        ("main", "Main"),
    ):
        indicator = page.get_by_role("button", name=f"Show {name} tier", exact=True)
        indicator.click()
        page.wait_for_function(
            """slug => {
                const carousel = document.querySelector('[data-testid="pricing-tier-carousel"]');
                const card = carousel.querySelector(`[data-tier-card="${slug}"]`);
                const viewport = carousel.getBoundingClientRect();
                const bounds = card.getBoundingClientRect();
                const cardCenter = bounds.left + bounds.width / 2;
                const carouselCenter = viewport.left + viewport.width / 2;
                return Math.abs(cardCenter - carouselCenter) <= 2;
            }""",
            arg=slug,
            timeout=SETTLE_TIMEOUT_MS,
        )
        expect(indicator).to_have_attribute("aria-current", "true")

    page.set_viewport_size(DESKTOP)
    page.goto(f"{django_server}/membership", wait_until="networkidle")
    carousel = page.locator('[data-testid="pricing-tier-carousel"]')
    expect(carousel).to_be_visible()
    assert carousel.evaluate("el => getComputedStyle(el).display") == "grid"
    assert page.locator('[data-testid="pricing-tier-card"]').count() == 4
    _assert_no_body_overflow(page)
    _screenshot(page, '[data-testid="pricing-tier-carousel"]', "pricing-desktop")


@pytest.mark.django_db(transaction=True)
def test_pricing_mobile_carousel_preserves_current_plan_state(
    django_server, browser, django_db_blocker
):
    with django_db_blocker.unblock():
        _ensure_pricing_tiers()
        user = create_user("issue-482-main@test.com", tier_slug="main")
        set_membership(user, subscription_id='sub_issue_482_main')

    context = auth_context(browser, "issue-482-main@test.com")
    page = context.new_page()
    page.set_viewport_size(MOBILE)
    try:
        page.goto(f"{django_server}/membership", wait_until="networkidle")
        _assert_mobile_carousel(page, '[data-testid="pricing-tier-carousel"]')
        _assert_main_centered(page, '[data-testid="pricing-tier-carousel"]')
        expect(page.locator('[data-tier-card="basic"]')).to_have_count(0)
        expect(page.locator('[data-tier-card="main"]')).to_contain_text("Current plan")
        expect(page.locator('[data-tier-card="free"]')).to_contain_text("Downgrade")
        expect(page.locator('[data-tier-card="premium"]')).to_contain_text(
            "Manage Subscription"
        )
        # #2161: an active paid subscription cannot be upgraded in place to
        # Mentorship; the card routes the member through the portal instead.
        mentorship = page.locator('[data-tier-card="mentorship"]')
        expect(mentorship).to_contain_text("Manage Subscription")
        expect(mentorship).to_contain_text("Cancel in Manage Subscription first")
        _screenshot(page, '[data-testid="pricing-tier-carousel"]', "pricing-mobile-member")
    finally:
        context.close()
