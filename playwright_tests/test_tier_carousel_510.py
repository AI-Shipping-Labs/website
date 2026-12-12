"""Issue #510 — mobile tier carousel reworked: Main visually dominant,
total section height reduced, `Most Popular` badge fully visible.

All scenarios run at viewport 393x851 (Pixel 7) unless noted.
Screenshots are written to ``playwright_tests/screenshots/issue-510/``.
"""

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

SCREENSHOT_DIR = Path("playwright_tests/screenshots/issue-510")
PIXEL_7 = {"width": 393, "height": 851}
DESKTOP = {"width": 1280, "height": 900}

PRICING_TIERS = [
    {
        "slug": "free",
        "name": "Free",
        "level": 0,
        "price_eur_month": None,
        "price_eur_year": None,
        "description": "Subscribe to the newsletter and access open content.",
        "features": [
            "Newsletter emails",
            "Access to open content",
            "Curated public resources",
            "Community blog updates",
            "Public interview prep",
        ],
    },
    {
        "slug": "main",
        "name": "Main",
        "level": 20,
        "price_eur_month": 50,
        "price_eur_year": 500,
        "description": "Structure, accountability, and peer support.",
        "features": [
            "Exclusive articles",
            "Slack community access",
            "Group coding sessions",
            "Project-based learning",
            "Community hackathons",
        ],
    },
    {
        "slug": "premium",
        "name": "Premium",
        "level": 30,
        "price_eur_month": 100,
        "price_eur_year": 1000,
        "description": "Everything in Main, plus courses and personalized feedback.",
        "features": [
            "Everything in Main",
            "All mini-courses",
            "Personalized profile teardowns",
            "Career feedback",
            "1:1 office hours",
        ],
    },
    # Issue #2161: Project Mentorship replaced Basic as a public paid peer.
    {
        "slug": "mentorship",
        "name": "Project Mentorship",
        "level": 40,
        "price_eur_month": 300,
        "price_eur_year": 3000,
        "description": "Monthly private project review with Alexey.",
        "features": [
            "Everything in Premium",
            "Monthly private review",
            "Only 5 places",
        ],
    },
]

# Non-highlighted paid peers of Main on both / and /membership (#2161).
PAID_PEERS = ("premium", "mentorship")


def _ensure_pricing_tiers():
    from django.db import connection

    from payments.models import Tier

    for tier in PRICING_TIERS:
        Tier.objects.update_or_create(slug=tier["slug"], defaults=tier)
    connection.close()


def _screenshot(page, name):
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=SCREENSHOT_DIR / f"{name}.png", full_page=True)


def _section_screenshot(page, selector, name):
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    page.locator(selector).first.screenshot(
        path=SCREENSHOT_DIR / f"{name}.png"
    )


def _get_card_height(page, slug):
    return page.evaluate(
        """slug => {
            const el = document.querySelector(`[data-tier-card="${slug}"]`);
            return el ? el.getBoundingClientRect().height : 0;
        }""",
        slug,
    )


def _badge_visible(page, slug):
    """Return (top, bottom, parentTop, parentBottom) for the Most Popular badge.

    The badge top must be >= the closest scrolling ancestor's top so it is
    not clipped. The full element bounding box must be inside the viewport.
    """
    return page.evaluate(
        """slug => {
            const card = document.querySelector(`[data-tier-card="${slug}"]`);
            if (!card) return null;
            // find absolutely-positioned badge (the only absolute child with a star icon)
            const badge = card.querySelector('.absolute');
            if (!badge) return null;
            const r = badge.getBoundingClientRect();
            // walk up to find the scrolling ancestor (carousel or html)
            let ancestor = card.parentElement;
            while (ancestor && ancestor !== document.body) {
                const cs = getComputedStyle(ancestor);
                if (cs.overflowX === 'auto' || cs.overflowX === 'scroll' ||
                    cs.overflowY === 'auto' || cs.overflowY === 'scroll') {
                    break;
                }
                ancestor = ancestor.parentElement;
            }
            const ar = ancestor ? ancestor.getBoundingClientRect() : null;
            return {
                top: r.top,
                bottom: r.bottom,
                left: r.left,
                right: r.right,
                width: r.width,
                height: r.height,
                ancestorTop: ar ? ar.top : null,
                ancestorBottom: ar ? ar.bottom : null,
                ancestorTag: ancestor ? ancestor.tagName : null,
            };
        }""",
        slug,
    )


def _assert_no_body_overflow(page):
    overflow = page.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    assert overflow <= 1, f"body horizontally overflows by {overflow}px"


def _carousel_centering_metrics(page, selector):
    return page.evaluate(
        """sel => {
            const el = document.querySelector(sel);
            if (!el) return null;
            const main = el.querySelector('[data-tier-card="main"]');
            if (!main) return null;
            const er = el.getBoundingClientRect();
            const mr = main.getBoundingClientRect();
            return {
                scrollLeft: el.scrollLeft,
                scrollWidth: el.scrollWidth,
                clientWidth: el.clientWidth,
                delta: Math.abs(
                    (mr.left + mr.width / 2) - (er.left + er.width / 2)
                ),
            };
        }""",
        selector,
    )


def _wait_for_recommended_tier_centered(
    page, selector, max_delta, require_scroll=True
):
    page.wait_for_function(
        """({selector, maxDelta, requireScroll}) => {
            const el = document.querySelector(selector);
            if (!el) return false;
            const main = el.querySelector('[data-tier-card="main"]');
            if (!main) return false;
            if (el.scrollWidth <= el.clientWidth) return false;
            if (requireScroll && el.scrollLeft <= 0) return false;
            const er = el.getBoundingClientRect();
            const mr = main.getBoundingClientRect();
            const delta = Math.abs(
                (mr.left + mr.width / 2) - (er.left + er.width / 2)
            );
            return delta < maxDelta;
        }""",
        arg={
            "selector": selector,
            "maxDelta": max_delta,
            "requireScroll": require_scroll,
        },
        timeout=SETTLE_TIMEOUT_MS,
    )


def _wait_for_tier_layout(page, selector='[data-tier-card="main"]'):
    """Wait for tier-card layout inputs (webfonts, reflow) to settle.

    Replaces fixed ``wait_for_timeout`` sleeps before card-height reads:
    blocks on ``document.fonts.ready`` (evaluate awaits the promise) and
    then polls the Main card height across two animation frames so slow
    font/JS timing cannot skew the height comparison.
    """
    page.evaluate("() => (document.fonts ? document.fonts.ready : null)")
    page.wait_for_function(
        """selector => new Promise(resolve => {
            const el = document.querySelector(selector);
            if (!el || !el.getBoundingClientRect().height) {
                resolve(false);
                return;
            }
            const h = el.getBoundingClientRect().height;
            requestAnimationFrame(() => requestAnimationFrame(() => {
                const next = document.querySelector(selector);
                resolve(
                    !!next &&
                    Math.abs(next.getBoundingClientRect().height - h) < 1
                );
            }));
        })""",
        arg=selector,
        timeout=SETTLE_TIMEOUT_MS,
    )


def _wait_for_scroll_settle(page):
    """Wait for smooth-scroll window movement (scrollIntoView) to finish."""
    page.wait_for_function(
        """() => new Promise(resolve => {
            const y = window.scrollY;
            requestAnimationFrame(() => requestAnimationFrame(() => {
                resolve(Math.abs(window.scrollY - y) < 1);
            }));
        })""",
        timeout=SETTLE_TIMEOUT_MS,
    )


def _wait_for_carousel_settle(page, selector):
    """Wait for smooth carousel scrolling (programmatic scrollLeft) to end."""
    page.wait_for_function(
        """selector => new Promise(resolve => {
            const el = document.querySelector(selector);
            if (!el) {
                resolve(false);
                return;
            }
            const x = el.scrollLeft;
            requestAnimationFrame(() => requestAnimationFrame(() => {
                const next = document.querySelector(selector);
                resolve(
                    !!next && Math.abs(next.scrollLeft - x) < 1
                );
            }));
        })""",
        arg=selector,
        timeout=SETTLE_TIMEOUT_MS,
    )


# ---------------------------------------------------------------------------
# Scenario 1: Mobile visitor sees Main as visually dominant on the homepage
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_home_main_dominant_and_badge_visible_on_mobile(django_server, page):
    ensure_site_config_tiers()
    page.set_viewport_size(PIXEL_7)
    page.goto(f"{django_server}/", wait_until="networkidle")

    # Tier-card layout (fonts, centering JS) has settled.
    _wait_for_tier_layout(page)

    # Main is taller than peers on mobile (>= 1.20x).
    main_h = _get_card_height(page, "main")
    mentorship_h = _get_card_height(page, "mentorship")
    premium_h = _get_card_height(page, "premium")
    section_h = page.evaluate(
        "() => document.getElementById('tiers').getBoundingClientRect().height"
    )
    carousel_h = page.evaluate(
        "() => document.querySelector('[data-tier-carousel]').getBoundingClientRect().height"
    )
    section_top = page.evaluate(
        "() => document.getElementById('tiers').getBoundingClientRect().top + window.scrollY"
    )
    carousel_top = page.evaluate(
        "() => document.querySelector('[data-tier-carousel]').getBoundingClientRect().top + window.scrollY"
    )
    print(
        f"\n[issue-510] home #tiers section={section_h:.0f}px "
        f"carousel={carousel_h:.0f}px head={carousel_top - section_top:.0f}px "
        f"main={main_h:.0f}px premium={premium_h:.0f}px "
        f"mentorship={mentorship_h:.0f}px"
    )
    assert main_h > 0, "Main card not found"
    assert premium_h > 0 and mentorship_h > 0, "Peer cards not found"
    assert _get_card_height(page, "basic") == 0, "Retired Basic card rendered"
    assert main_h >= 1.20 * mentorship_h, (
        f"Main ({main_h}px) must be >=1.20x Project Mentorship "
        f"({mentorship_h}px) on mobile"
    )
    assert main_h >= 1.20 * premium_h, (
        f"Main ({main_h}px) must be >=1.20x Premium ({premium_h}px) on mobile"
    )

    # `Most Popular` badge is fully visible (top >= 0 inside the page viewport,
    # AND fully visible inside its scrolling ancestor).
    badge = _badge_visible(page, "main")
    assert badge is not None, "Badge not found inside Main card"
    assert badge["top"] >= 0, (
        f"Badge top ({badge['top']}) is above viewport top — clipped"
    )
    if badge["ancestorTop"] is not None:
        assert badge["top"] >= badge["ancestorTop"] - 1, (
            f"Badge top ({badge['top']}) is above its scrolling ancestor "
            f"top ({badge['ancestorTop']}) — clipped by overflow"
        )
    # Badge has non-zero size.
    assert badge["width"] > 0 and badge["height"] > 0

    _section_screenshot(
        page,
        '[data-testid="home-tier-carousel"]',
        "home_tiers_mobile_main_dominant",
    )
    # Scroll the section into view and capture the in-viewport rendering so
    # the screenshot reflects what a user actually sees.
    page.evaluate(
        "() => document.getElementById('tiers').scrollIntoView({block:'start'})"
    )
    _wait_for_scroll_settle(page)
    _screenshot(page, "home_tiers_in_viewport")


# ---------------------------------------------------------------------------
# Scenario 2: Mobile peer tiers reachable by swipe with 44px CTAs
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_home_peer_tiers_reachable_via_swipe(django_server, page):
    ensure_site_config_tiers()
    page.set_viewport_size(PIXEL_7)
    page.goto(f"{django_server}/", wait_until="networkidle")
    _wait_for_tier_layout(page)

    # Each peer card must contain its own CTA button with min-height 44px.
    for slug in PAID_PEERS:
        cta_height = page.evaluate(
            """slug => {
                const card = document.querySelector(`[data-tier-card="${slug}"]`);
                if (!card) return 0;
                const cta = card.querySelector('a.tier-cta-link');
                return cta ? cta.getBoundingClientRect().height : 0;
            }""",
            slug,
        )
        assert cta_height >= 44, (
            f"{slug} CTA height {cta_height}px is under 44px tap-target minimum"
        )

    # Programmatically scroll the carousel right by one card width.
    page.evaluate(
        """() => {
            const c = document.querySelector('[data-tier-carousel]');
            c.scrollLeft = c.scrollLeft + c.clientWidth;
        }"""
    )
    _wait_for_carousel_settle(page, "[data-tier-carousel]")

    # Scroll back two card widths to the left to return to Main.
    page.evaluate(
        """() => {
            const c = document.querySelector('[data-tier-carousel]');
            c.scrollLeft = Math.max(0, c.scrollLeft - 2 * c.clientWidth);
        }"""
    )
    _wait_for_carousel_settle(page, "[data-tier-carousel]")

    _section_screenshot(
        page,
        '[data-testid="home-tier-carousel"]',
        "home_tiers_mobile_peer_swipe",
    )


# ---------------------------------------------------------------------------
# Scenario 3: Most Popular badge fully visible on /membership on mobile
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_pricing_main_dominant_and_badge_visible_on_mobile(django_server, page):
    _ensure_pricing_tiers()
    page.set_viewport_size(PIXEL_7)
    page.goto(f"{django_server}/membership", wait_until="networkidle")
    _wait_for_tier_layout(page)

    main_h = _get_card_height(page, "main")
    free_h = _get_card_height(page, "free")
    premium_h = _get_card_height(page, "premium")
    mentorship_h = _get_card_height(page, "mentorship")
    assert main_h > 0
    assert _get_card_height(page, "basic") == 0, "Retired Basic card rendered"
    # Issue #652 replaced the Free tier's "Create an account" button
    # with an inline registration form (email + password + OAuth +
    # legal). The Free card is now intentionally taller than the
    # paid-tier cards because it renders a full form, not a CTA. The
    # "Main is dominant" check therefore only compares against the
    # paid peers (Premium, Project Mentorship) whose shape Main is meant
    # to outsize.
    assert free_h > 0, "free card not found"
    for slug, h in (("premium", premium_h), ("mentorship", mentorship_h)):
        assert h > 0, f"{slug} card not found"
        assert main_h >= 1.20 * h, (
            f"Main ({main_h}px) must be >=1.20x {slug} ({h}px) on mobile"
        )

    badge = _badge_visible(page, "main")
    assert badge is not None
    assert badge["top"] >= 0
    if badge["ancestorTop"] is not None:
        assert badge["top"] >= badge["ancestorTop"] - 1

    _section_screenshot(
        page,
        '[data-testid="pricing-tier-carousel"]',
        "pricing_tiers_mobile_badge_visible",
    )
    page.evaluate(
        "() => document.getElementById('pricing-section').scrollIntoView({block:'start'})"
    )
    _wait_for_scroll_settle(page)
    _screenshot(page, "pricing_tiers_in_viewport")


# ---------------------------------------------------------------------------
# Scenario 4: Logged-in paid Main member sees account-aware states
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_pricing_logged_in_main_member_account_states(
    django_server, browser, django_db_blocker
):
    with django_db_blocker.unblock():
        _ensure_pricing_tiers()
        user = create_user("issue-510-main@test.com", tier_slug="main")
        set_membership(user, subscription_id='sub_issue_510_main')

    context = auth_context(browser, "issue-510-main@test.com")
    page = context.new_page()
    page.set_viewport_size(PIXEL_7)
    try:
        page.goto(f"{django_server}/membership", wait_until="networkidle")
        _wait_for_tier_layout(page)

        # Account-aware state: Main shows "Current plan"; paid users with
        # a live subscription manage tier changes through the portal.
        expect(page.locator('[data-tier-card="main"]')).to_contain_text(
            "Current plan"
        )
        expect(page.locator('[data-tier-card="free"]')).to_contain_text(
            "Downgrade"
        )
        expect(page.locator('[data-tier-card="premium"]')).to_contain_text(
            "Manage Subscription"
        )
        # #2161: no in-place upgrade to Mentorship for active subscribers.
        expect(page.locator('[data-tier-card="mentorship"]')).to_contain_text(
            "Manage Subscription"
        )

        # Main is still dominant over the compact peers. Mentorship is
        # excluded here because it intentionally carries the portal-switch
        # note for paid members (#2161).
        main_h = _get_card_height(page, "main")
        for slug in ("free", "premium"):
            peer_h = _get_card_height(page, slug)
            assert main_h >= 1.10 * peer_h, (
                f"Main ({main_h}px) must dominate {slug} ({peer_h}px) "
                f"even with account-aware state"
            )

        # Badge still fully visible.
        badge = _badge_visible(page, "main")
        assert badge is not None
        assert badge["top"] >= 0
        if badge["ancestorTop"] is not None:
            assert badge["top"] >= badge["ancestorTop"] - 1

        _section_screenshot(
            page,
            '[data-testid="pricing-tier-carousel"]',
            "pricing_tiers_mobile_logged_in_main",
        )
    finally:
        context.close()


# ---------------------------------------------------------------------------
# Scenario 5: Mobile section consumes less vertical real estate
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_home_tiers_section_height_under_threshold(django_server, page):
    """Issue #510 acceptance criterion: the `#tiers` section's mobile vertical
    footprint at Pixel 7 (393x851) must be at least 15 percent smaller than
    the pre-fix dev rendering.

    Pre-fix baseline measured at 393x851 on this branch: section = 1449px,
    all cards uniform 942px (uniform because flex `align-items: stretch`
    forced peers to match Main's height, and the full feature list rendered
    for every card on mobile).

    Acceptance threshold: section height <= 1449 * 0.85 = 1232px.

    All three paid membership paths must still be in the carousel; the free
    account path remains available in the separate Start Free section.
    """
    ensure_site_config_tiers()
    page.set_viewport_size(PIXEL_7)
    page.goto(f"{django_server}/", wait_until="networkidle")
    _wait_for_tier_layout(page)

    section_height = page.evaluate(
        """() => {
            const s = document.getElementById('tiers');
            return s ? s.getBoundingClientRect().height : 0;
        }"""
    )
    pre_fix_baseline_px = 1449
    upper_bound = pre_fix_baseline_px * 0.85
    assert 0 < section_height <= upper_bound, (
        f"#tiers section height {section_height}px exceeds 15% reduction "
        f"target ({upper_bound}px) vs pre-fix baseline {pre_fix_baseline_px}px"
    )

    # All three paid membership paths still present.
    for slug in ("main", "premium", "mentorship"):
        assert page.locator(
            f'[data-testid="home-tier-carousel"] [data-tier-card="{slug}"]'
        ).count() == 1
    assert page.locator('[data-tier-card="basic"]').count() == 0
    assert page.locator('[data-tier-card="free"]').count() == 0
    assert page.locator("#join-free [data-testid='signup-actions']").count() == 1


# ---------------------------------------------------------------------------
# Scenario 6: No body overflow at multiple widths on / and /membership
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_no_horizontal_body_overflow_across_widths(django_server, page):
    ensure_site_config_tiers()
    _ensure_pricing_tiers()
    for width in (320, 393, 768, 1024):
        page.set_viewport_size({"width": width, "height": 851})
        for path in ("/", "/membership"):
            page.goto(f"{django_server}{path}", wait_until="networkidle")
            overflow = page.evaluate(
                "() => document.documentElement.scrollWidth - "
                "window.innerWidth"
            )
            assert overflow <= 1, (
                f"Body horizontally overflows by {overflow}px at "
                f"width={width} on {path}"
            )


# ---------------------------------------------------------------------------
# Scenario 7: Desktop layout is unchanged
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_desktop_layout_unchanged(django_server, page):
    ensure_site_config_tiers()
    _ensure_pricing_tiers()

    page.set_viewport_size(DESKTOP)
    page.goto(f"{django_server}/", wait_until="networkidle")

    # Grid display, 3 paid columns on home.
    home_carousel = page.locator('[data-testid="home-tier-carousel"]')
    assert (
        home_carousel.evaluate("el => getComputedStyle(el).display") == "grid"
    )
    assert page.locator('[data-testid="home-tier-card"]').count() == 3
    assert page.locator('[data-tier-card="free"]').count() == 0

    # Highlighted Main has lg:scale-105 in effect.
    main_transform = page.evaluate(
        """() => {
            const main = document.querySelector('[data-tier-card="main"]');
            return main ? getComputedStyle(main).transform : '';
        }"""
    )
    # `transform: matrix(1.05, 0, 0, 1.05, 0, 0)` is what Tailwind's
    # `scale-105` resolves to — accept any matrix containing 1.05.
    assert "1.05" in main_transform, (
        f"Expected lg:scale-105 transform on Main, got: {main_transform}"
    )

    # Every configured Premium feature remains visible on desktop, including
    # the fourth one that the mobile-only condensation hides (max-lg:hidden).
    premium_features = page.evaluate(
        """() => {
            const card = document.querySelector('[data-tier-card="premium"]');
            if (!card) return {all: [], visible: []};
            const items = Array.from(card.querySelectorAll('ul li'));
            return {
                all: items.map(li => li.innerText.trim()),
                visible: items.filter(
                    li => getComputedStyle(li).display !== 'none'
                ).map(li => li.innerText.trim()),
            };
        }"""
    )
    expected_premium_features = [
        "Everything in Main",
        "Courses",
        "Resume and LinkedIn teardown",
        "GitHub feedback",
    ]
    assert premium_features["all"] == expected_premium_features
    assert premium_features["visible"] == expected_premium_features

    _screenshot(page, "home_tiers_desktop_unchanged")

    page.goto(f"{django_server}/membership", wait_until="networkidle")
    pricing_carousel = page.locator(
        '[data-testid="pricing-tier-carousel"]'
    )
    assert (
        pricing_carousel.evaluate("el => getComputedStyle(el).display")
        == "grid"
    )
    assert page.locator('[data-testid="pricing-tier-card"]').count() == 4

    _screenshot(page, "pricing_tiers_desktop_unchanged")


# ---------------------------------------------------------------------------
# Scenario 8: Recommended-tier auto-centering still works on mobile
# ---------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_main_auto_centered_on_mobile_load(django_server, page):
    ensure_site_config_tiers()
    _ensure_pricing_tiers()
    page.set_viewport_size(PIXEL_7)

    # Main is the first homepage card since Basic was retired (#2161), so
    # it already sits in the centered band at scrollLeft 0; on /membership
    # Free precedes Main and the script must scroll to center it.
    for path, selector, require_scroll in (
        ("/", '[data-testid="home-tier-carousel"]', False),
        ("/membership", '[data-testid="pricing-tier-carousel"]', True),
    ):
        page.goto(f"{django_server}{path}", wait_until="networkidle")
        max_delta = 60
        _wait_for_recommended_tier_centered(
            page, selector, max_delta, require_scroll=require_scroll
        )
        metrics = _carousel_centering_metrics(page, selector)
        assert metrics is not None, f"Tier carousel not found on {path}"
        assert not require_scroll or metrics["scrollLeft"] > 0, (
            f"Recommended-tier auto-centering must set scrollLeft > 0 on "
            f"{path}, got {metrics['scrollLeft']}"
        )

        # And Main is roughly centered. Allow up to 60px slack — the centering
        # is computed by the JS using offsetLeft / clientWidth math, but the
        # asymmetric card widths introduced for issue #510 plus the carousel's
        # left-padding mean exact midline alignment can vary by tens of pixels.
        # The user-perceived test is "Main is the prominent card on screen" —
        # 60px on a 393px-wide viewport is still well within the centered band.
        assert metrics["delta"] < max_delta, (
            f"Main not centered on {path}, delta from carousel midline = "
            f"{metrics['delta']}px"
        )
