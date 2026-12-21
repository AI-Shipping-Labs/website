"""About page Team section driven by the top-level ``team/`` files (#2177).

The live test server reads the real repository files, so these journeys
cover the committed team. Bio edits, malformed files, and an empty
directory are covered by ``content.tests.test_team``.
"""

import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from playwright_tests.conftest import ensure_tiers
from scripts.browser_journey_policy import browser_journey

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.local_only,
]

SCREENSHOT_DIR = Path(".tmp/screenshots/issue-2177")
TEAM_CARD = '[data-testid="team-member-card"]'
CREDIT = '[data-testid="team-cofounder-credit"]'


def _shot(page, name):
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(SCREENSHOT_DIR / f"{name}.png"), full_page=True)


def _stub_linkedin(page):
    page.context.route(
        "https://linkedin.com/**",
        lambda route: route.fulfill(status=200, body="LinkedIn profile"),
    )


@browser_journey
def test_header_team_link_lands_on_the_current_team(django_server, page):
    page.set_viewport_size({"width": 1280, "height": 900})
    page.goto(f"{django_server}/", wait_until="domcontentloaded")
    page.locator('[data-testid="nav-about-trigger"]').hover()
    page.locator('[data-testid="nav-about-link-team"]').click()
    page.wait_for_url(f"{django_server}/about**")

    team = page.locator("#team")
    expect(team.get_by_role("heading", level=2, name="Team", exact=True)).to_be_visible()
    cards = team.locator(TEAM_CARD)
    expect(cards).to_have_count(2)
    expect(cards.nth(0).get_by_role("heading", level=3)).to_have_text("Alexey Grigorev")
    expect(cards.nth(0)).to_contain_text("Co-founder & ML Engineer")
    expect(cards.nth(0)).to_contain_text("production ML systems")
    expect(cards.nth(1).get_by_role("heading", level=3)).to_have_text("Vancesca Dinh")
    expect(cards.nth(1)).to_contain_text("Teaching Assistant & Community Lead")
    _shot(page, "01-desktop-team")


@browser_journey
def test_vancesca_card_shows_bio_and_initials_avatar(django_server, page):
    page.goto(f"{django_server}/about", wait_until="domcontentloaded")
    card = page.locator(TEAM_CARD).filter(
        has=page.get_by_role("heading", name="Vancesca Dinh", exact=True)
    )
    card.scroll_into_view_if_needed()
    for phrase in (
        "AI Shipping Labs community",
        "AI Engineering Buildcamp",
        "DataTalks.Club Academy",
    ):
        expect(card).to_contain_text(phrase)
    avatar = card.get_by_role("img", name="Vancesca Dinh")
    expect(avatar).to_be_visible()
    expect(avatar).to_have_text("VD")
    expect(card.locator("img")).to_have_count(0)


@browser_journey
def test_cofounder_is_credited_not_shown_as_active_staff(django_server, page):
    page.goto(f"{django_server}/about", wait_until="domcontentloaded")
    team = page.locator("#team")
    credit = team.locator(CREDIT)
    expect(credit).to_have_count(1)
    credit.scroll_into_view_if_needed()
    expect(credit).to_contain_text("Valeriia Kuka")
    expect(credit).to_contain_text("Co-founder")
    expect(credit).to_contain_text("Helped shape the early content strategy")
    expect(team.get_by_role("heading", name="Valeriia Kuka")).to_have_count(0)
    expect(team.locator(TEAM_CARD)).to_have_count(2)
    expect(page.get_by_text("currently inactive")).to_have_count(0)


@browser_journey
def test_linkedin_links_open_in_a_new_tab(django_server, page):
    _stub_linkedin(page)
    page.goto(f"{django_server}/about", wait_until="domcontentloaded")
    alexey = page.locator(TEAM_CARD).first.get_by_role("link", name="LinkedIn")
    with page.expect_popup() as popup_info:
        alexey.click()
    popup = popup_info.value
    popup.wait_for_load_state("domcontentloaded")
    assert popup.url.rstrip("/") == "https://linkedin.com/in/agrigorev"
    assert page.url.startswith(f"{django_server}/about")
    popup.close()

    valeriia = page.locator(CREDIT).get_by_role("link", name="LinkedIn")
    with page.expect_popup() as popup_info:
        valeriia.click()
    popup = popup_info.value
    popup.wait_for_load_state("domcontentloaded")
    assert popup.url.rstrip("/") == "https://linkedin.com/in/valeriia-kuka"
    popup.close()


@browser_journey
def test_reader_continues_from_team_to_membership(django_server, page):
    ensure_tiers()
    page.goto(f"{django_server}/about", wait_until="domcontentloaded")
    page.locator(CREDIT).scroll_into_view_if_needed()
    page.get_by_role("link", name="View Membership Tiers").click()
    page.wait_for_url(f"{django_server}/membership")
    expect(page.locator('[data-testid="pricing-tier-card"]').first).to_be_visible()


@browser_journey
def test_mobile_menu_reaches_team_section(django_server, browser):
    context = browser.new_context(viewport={"width": 390, "height": 844})
    page = context.new_page()
    try:
        page.goto(f"{django_server}/", wait_until="domcontentloaded")
        page.locator("#mobile-menu-btn").click()
        page.locator("#mobile-menu:not(.hidden)").wait_for(state="visible", timeout=3000)
        page.get_by_test_id("mobile-nav-about-trigger").click()
        page.get_by_test_id("mobile-nav-about-link-team").click()
        page.wait_for_url(f"{django_server}/about**")

        team = page.locator("#team")
        team.scroll_into_view_if_needed()
        expect(team.get_by_role("heading", level=2, name="Team", exact=True)).to_be_visible()
        cards = team.locator(TEAM_CARD)
        expect(cards).to_have_count(2)
        first_box = cards.nth(0).bounding_box()
        second_box = cards.nth(1).bounding_box()
        assert second_box["y"] > first_box["y"] + first_box["height"] - 1
        expect(team.get_by_role("img", name="Vancesca Dinh")).to_have_text("VD")
        credit_box = team.locator(CREDIT).bounding_box()
        assert credit_box["y"] > second_box["y"] + second_box["height"] - 1
        _shot(page, "02-mobile-team")
    finally:
        context.close()
