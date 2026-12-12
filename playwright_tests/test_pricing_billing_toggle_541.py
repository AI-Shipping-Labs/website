import os

import pytest
from playwright.sync_api import expect

from playwright_tests.conftest import ensure_site_config_tiers

# Issue #656: this module seeds pricing tiers via Tier.objects.update_or_create
# and cannot run against the deployed dev environment.
pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.local_only,
]
os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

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
        "description": "Everything in Main, plus courses and feedback.",
        "features": ["Everything in Main", "All mini-courses"],
    },
    {
        "slug": "mentorship",
        "name": "Project Mentorship",
        "level": 40,
        "price_eur_month": 300,
        "price_eur_year": 3000,
        "description": "Monthly private project review with Alexey. VAT included.",
        "features": ["Everything in Premium", "Monthly private review with Alexey"],
    },
]


def _ensure_pricing_tiers():
    from django.db import connection

    from payments.models import Tier

    for tier in PRICING_TIERS:
        Tier.objects.update_or_create(slug=tier["slug"], defaults=tier)
    connection.close()


def _goto_pricing(page, django_server, width=1280, height=900):
    _ensure_pricing_tiers()
    page.set_viewport_size({"width": width, "height": height})
    page.goto(f"{django_server}/membership", wait_until="domcontentloaded")
    page.locator("#pricing-section").scroll_into_view_if_needed()


def _goto_home(page, django_server, width=1280, height=900):
    ensure_site_config_tiers()
    page.set_viewport_size({"width": width, "height": height})
    page.goto(f"{django_server}/#tiers", wait_until="domcontentloaded")
    page.locator("#tiers").scroll_into_view_if_needed()


def _paid_prices(page):
    return {
        "main": page.locator('[data-tier-card="main"] .tier-price').inner_text(),
        "premium": page.locator('[data-tier-card="premium"] .tier-price').inner_text(),
        "mentorship": page.locator('[data-tier-card="mentorship"] .tier-price').inner_text(),
    }


def _assert_mentorship_vat_note(page):
    # VAT is disclosed inside the card's description copy, not as an extra row.
    description = page.locator(
        '[data-tier-card="mentorship"] p', has_text="VAT included"
    )
    expect(description).to_have_count(1)
    expect(description).to_be_visible()


def _billing_control_metrics(page):
    toggle = page.locator("#billing-toggle")
    dot = page.locator("#billing-toggle-dot")
    monthly_label = page.locator("#monthly-label")
    annual_label = page.locator("#annual-label")
    return {
        "toggle_box": toggle.bounding_box(),
        "dot_box": dot.bounding_box(),
        "toggle_class": toggle.get_attribute("class"),
        "dot_class": dot.get_attribute("class"),
        "monthly_class": monthly_label.get_attribute("class"),
        "annual_class": annual_label.get_attribute("class"),
        "pressed": toggle.get_attribute("aria-pressed"),
    }


@pytest.mark.core
def test_pricing_billing_toggle_defaults_to_annual(django_server, page):
    _goto_pricing(page, django_server)

    expect(page.locator("#billing-toggle")).to_have_attribute(
        "aria-pressed", "false"
    )
    assert "text-foreground" in page.locator(
        "#monthly-label"
    ).get_attribute("class")
    assert "text-muted-foreground" in page.locator(
        "#annual-label"
    ).get_attribute("class")
    assert _paid_prices(page) == {
        "main": "€50",
        "premium": "€100",
        "mentorship": "€300",
    }
    _assert_mentorship_vat_note(page)
    for tier in ["main", "premium", "mentorship"]:
        cta = page.locator(f'[data-tier-card="{tier}"] .tier-cta-link')
        assert cta.get_attribute("href") == cta.get_attribute(
            "data-link-monthly"
        )


@pytest.mark.core
def test_pricing_billing_toggle_keyboard_switches_monthly_and_back(
    django_server, page
):
    _goto_pricing(page, django_server)
    toggle = page.locator("#billing-toggle")

    toggle.focus()
    expect(toggle).to_be_focused()
    page.keyboard.press("Space")

    expect(toggle).to_have_attribute("aria-pressed", "true")
    assert _paid_prices(page) == {
        "main": "€500",
        "premium": "€1000",
        "mentorship": "€3000",
    }
    _assert_mentorship_vat_note(page)
    for tier in ["main", "premium", "mentorship"]:
        cta = page.locator(f'[data-tier-card="{tier}"] .tier-cta-link')
        assert cta.get_attribute("href") == cta.get_attribute(
            "data-link-annual"
        )

    page.keyboard.press("Enter")
    expect(toggle).to_have_attribute("aria-pressed", "false")
    assert _paid_prices(page)["main"] == "€50"


@pytest.mark.core
def test_home_billing_toggle_defaults_to_monthly_and_switches_annual_and_back(
    django_server, page
):
    _goto_home(page, django_server)
    toggle = page.locator("#billing-toggle")

    expect(toggle).to_have_attribute("aria-pressed", "false")
    assert "text-foreground" in page.locator("#monthly-label").get_attribute(
        "class"
    )
    assert "text-muted-foreground" in page.locator(
        "#annual-label"
    ).get_attribute("class")
    assert _paid_prices(page) == {
        "main": "€50",
        "premium": "€100",
        "mentorship": "€300",
    }
    _assert_mentorship_vat_note(page)
    for tier in ["main", "premium", "mentorship"]:
        cta = page.locator(f'[data-tier-card="{tier}"] .tier-cta-link')
        assert cta.get_attribute("href") == cta.get_attribute(
            "data-link-monthly"
        )

    toggle.focus()
    expect(toggle).to_be_focused()
    page.keyboard.press("Space")

    expect(toggle).to_have_attribute("aria-pressed", "true")
    assert _paid_prices(page) == {
        "main": "€500",
        "premium": "€1000",
        "mentorship": "€3000",
    }
    _assert_mentorship_vat_note(page)
    for tier in ["main", "premium", "mentorship"]:
        cta = page.locator(f'[data-tier-card="{tier}"] .tier-cta-link')
        assert cta.get_attribute("href") == cta.get_attribute(
            "data-link-annual"
        )

    page.keyboard.press("Enter")
    expect(toggle).to_have_attribute("aria-pressed", "false")
    assert _paid_prices(page)["main"] == "€50"


@pytest.mark.parametrize("width", [320, 393, 768, 1024, 1280])
def test_pricing_billing_toggle_stays_centered_without_body_overflow(
    django_server, page, width
):
    _goto_pricing(page, django_server, width=width, height=851)

    metrics = page.evaluate("""
        () => {
            const section = document.querySelector('#pricing-section');
            const group = document.querySelector('#billing-toggle')
                .closest('.flex');
            const groupBox = group.getBoundingClientRect();
            const sectionBox = section.getBoundingClientRect();
            return {
                scrollWidth: document.documentElement.scrollWidth,
                innerWidth: window.innerWidth,
                groupLeft: groupBox.left,
                groupRight: groupBox.right,
                groupCenter: groupBox.left + groupBox.width / 2,
                sectionCenter: sectionBox.left + sectionBox.width / 2,
            };
        }
    """)

    assert metrics["scrollWidth"] <= metrics["innerWidth"]
    assert metrics["groupLeft"] >= 0
    assert metrics["groupRight"] <= metrics["innerWidth"]
    assert abs(metrics["groupCenter"] - metrics["sectionCenter"]) <= 2

    annual_label = page.locator("#annual-label").bounding_box()
    toggle = page.locator("#billing-toggle").bounding_box()
    monthly_label = page.locator("#monthly-label").bounding_box()
    assert monthly_label["x"] + monthly_label["width"] < toggle["x"]
    assert toggle["x"] + toggle["width"] < annual_label["x"]


@pytest.mark.parametrize("width,height", [(1280, 900), (393, 851)])
def test_home_and_pricing_use_matching_billing_toggle_dimensions(
    django_server, page, width, height
):
    _goto_home(page, django_server, width=width, height=height)
    home = _billing_control_metrics(page)

    _goto_pricing(page, django_server, width=width, height=height)
    pricing = _billing_control_metrics(page)

    # Both surfaces default to monthly billing since the #2161 CRO pass.
    assert home["pressed"] == "false"
    assert pricing["pressed"] == "false"
    assert pricing["toggle_box"]["width"] == home["toggle_box"]["width"]
    assert pricing["toggle_box"]["height"] == home["toggle_box"]["height"]
    assert pricing["dot_box"]["width"] == home["dot_box"]["width"]
    assert pricing["dot_box"]["height"] == home["dot_box"]["height"]
