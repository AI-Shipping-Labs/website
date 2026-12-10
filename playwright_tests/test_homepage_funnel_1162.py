import os
from datetime import date, timedelta

import pytest
from django.utils import timezone
from playwright.sync_api import expect

from playwright_tests.conftest import (
    auth_context,
    create_user,
    ensure_site_config_tiers,
    ensure_tiers,
)

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.local_only,
    pytest.mark.core,
]


def _seed_homepage_tiers(django_db_blocker):
    with django_db_blocker.unblock():
        from allauth.socialaccount.models import SocialApp

        SocialApp.objects.all().delete()
        ensure_tiers()
        ensure_site_config_tiers()


def test_homepage_separate_free_section_links_to_register(
    django_server, page, django_db_blocker
):
    _seed_homepage_tiers(django_db_blocker)

    page.goto(f"{django_server}/", wait_until="domcontentloaded")
    tiers = page.locator("#tiers")
    expect(tiers.locator('[data-testid="home-tier-card"]')).to_have_count(3)
    expect(tiers.locator('[data-tier-card="free"]')).to_have_count(0)
    expect(tiers.locator('[data-tier-card="basic"]')).to_have_count(0)
    page.goto(f"{django_server}/#join-free", wait_until="domcontentloaded")
    join_section = page.locator("#join-free")
    expect(join_section).to_be_visible()
    # The join-free section renders the shared signup-actions stack
    # (no inline register form) and sits outside the tier carousel.
    actions = join_section.locator("[data-testid='signup-actions']")
    expect(actions).to_be_visible()
    expect(join_section.locator("#register-form")).to_have_count(0)
    assert join_section.evaluate("el => !el.closest('[data-tier-carousel]')")
    # The primary CTA sends the visitor to the register page.
    signup_cta = actions.locator("[data-testid='teaser-signup-cta']")
    expect(signup_cta).to_be_visible()
    href = signup_cta.get_attribute("href")
    assert href is not None
    assert href.startswith("/accounts/register/")
    # And a "Sign in" companion link routes to the login page.
    signin_cta = actions.locator("[data-testid='teaser-signin-cta']")
    href_signin = signin_cta.get_attribute("href")
    assert href_signin is not None
    assert href_signin.startswith("/accounts/login/")


def test_homepage_free_handoff_keeps_oauth_on_dedicated_page_only(
    django_server, page, django_db_blocker
):
    with django_db_blocker.unblock():
        from allauth.socialaccount.models import SocialApp
        from django.contrib.sites.models import Site

        ensure_site_config_tiers()
        SocialApp.objects.all().delete()
        app = SocialApp.objects.create(
            provider="google",
            name="Google",
            client_id="google-1222",
            secret="secret-1222",
        )
        app.sites.add(Site.objects.get_current())

    page.goto(f"{django_server}/", wait_until="domcontentloaded")
    expect(page.locator("#tiers").get_by_role("link", name="Sign up with Google")).to_have_count(0)
    page.goto(f"{django_server}/#join-free", wait_until="domcontentloaded")
    join_section = page.locator("#join-free")
    expect(join_section.get_by_role("link", name="Sign up with Google")).to_be_visible()
    expect(page.get_by_role("link", name="Terms of Service").first).to_be_visible()
    expect(page.get_by_role("link", name="Privacy Policy").first).to_be_visible()

    expect(page.locator("#tiers").get_by_role("link", name="Sign up with Google")).to_have_count(0)


def test_homepage_slack_only_signup_keeps_register_link_usable(
    django_server, page, django_db_blocker
):
    with django_db_blocker.unblock():
        from allauth.socialaccount.models import SocialApp
        from django.contrib.sites.models import Site
        from django.db import connection

        ensure_site_config_tiers()
        SocialApp.objects.all().delete()
        app = SocialApp.objects.create(
            provider="slack",
            name="Slack",
            client_id="slack-1300",
            secret="secret-1300",
        )
        app.sites.add(Site.objects.get_current())
        connection.close()

    # Slack is not offered as a sign-up provider, so the OAuth row renders
    # nothing. The signup-actions stack must never become a dead end: the
    # "Create a free account" and "Sign in" links stay usable.
    page.goto(f"{django_server}/#join-free", wait_until="domcontentloaded")
    join_section = page.locator("#join-free")
    expect(
        join_section.locator("[data-testid='teaser-signup-cta']")
    ).to_be_visible()
    expect(
        join_section.locator("[data-testid='teaser-signin-cta']")
    ).to_be_visible()
    expect(join_section.locator("[data-auth-oauth-divider]")).to_have_count(0)
    expect(join_section.locator("[data-auth-oauth-providers]")).to_have_count(0)
    expect(join_section.get_by_role("link", name="Sign up with Slack")).to_have_count(0)


def test_homepage_billing_toggle_changes_all_three_paid_links(
    django_server, page, django_db_blocker
):
    _seed_homepage_tiers(django_db_blocker)
    page.goto(f"{django_server}/", wait_until="domcontentloaded")

    tier_ctas = {
        slug: page.locator(f'[data-tier-card="{slug}"] .tier-cta-link')
        for slug in ("main", "premium", "mentorship")
    }
    links = {
        slug: (
            cta.get_attribute("data-link-monthly"),
            cta.get_attribute("data-link-annual"),
        )
        for slug, cta in tier_ctas.items()
    }
    for slug, cta in tier_ctas.items():
        expect(cta).to_have_attribute("href", links[slug][0])
    expect(page.locator('[data-tier-card="free"]')).to_have_count(0)

    page.locator("#billing-toggle").click()
    for slug, cta in tier_ctas.items():
        expect(cta).to_have_attribute("href", links[slug][1])
    expect(page.locator('[data-tier-card="main"]')).to_contain_text("Most popular")

    page.locator("#billing-toggle").click()
    for slug, cta in tier_ctas.items():
        expect(cta).to_have_attribute("href", links[slug][0])


def test_homepage_mobile_all_paid_tiers_and_separate_free_path_are_reachable(
    django_server, page, django_db_blocker
):
    _seed_homepage_tiers(django_db_blocker)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{django_server}/", wait_until="domcontentloaded")
    page.wait_for_load_state("load")

    carousel = page.locator('[data-testid="home-tier-carousel"]')
    expect(carousel.locator('[data-testid="home-tier-card"]')).to_have_count(3)
    expect(carousel.locator('[data-tier-card="free"]')).to_have_count(0)
    assert carousel.evaluate("el => el.scrollWidth > el.clientWidth")
    assert page.evaluate(
        "() => document.documentElement.scrollWidth - window.innerWidth"
    ) <= 1

    main = carousel.locator('[data-tier-card="main"]')
    main_delta = page.wait_for_function(
        """carousel => {
          const card = carousel.querySelector('[data-tier-card="main"]');
          const outer = carousel.getBoundingClientRect();
          const inner = card.getBoundingClientRect();
          const delta = Math.abs(
            (inner.left + inner.width / 2) - (outer.left + outer.width / 2)
          );
          return delta < 60 ? delta : false;
        }""",
        arg=carousel.element_handle(),
    )
    assert main_delta.json_value() < 60
    expect(main).to_contain_text("Most popular")

    for slug in ("main", "premium", "mentorship"):
        card = carousel.locator(f'[data-tier-card="{slug}"]')
        card.scroll_into_view_if_needed()
        expect(card).to_be_visible()
    page.goto(f"{django_server}/#join-free", wait_until="domcontentloaded")
    join_section = page.locator("#join-free")
    expect(join_section).to_be_visible()
    expect(join_section.locator("[data-testid='signup-actions']")).to_be_visible()
    assert page.evaluate(
        "() => document.documentElement.scrollWidth - window.innerWidth"
    ) <= 1


def test_homepage_sprint_story_links_to_active_sprint_detail(
    django_server, page, django_db_blocker
):
    with django_db_blocker.unblock():
        from plans.models import Sprint

        ensure_site_config_tiers()
        Sprint.objects.all().delete()
        sprint = Sprint.objects.create(
            name="July Sprint",
            slug="july-sprint-1162",
            start_date=timezone.localdate() - timedelta(days=7),
            duration_weeks=4,
            status="active",
            min_tier_level=20,
        )

    page.goto(f"{django_server}/", wait_until="domcontentloaded")
    section = page.locator('[data-testid="home-sprint-story-section"]')
    section.scroll_into_view_if_needed()
    expect(section).to_contain_text("Plan → Sprint → Ship")
    expect(section.locator('[data-testid="home-featured-sprint-name"]')).to_contain_text(
        "July Sprint"
    )
    section.locator('[data-testid="home-featured-sprint-link"]').click()
    page.wait_for_url(f"{django_server}{sprint.get_absolute_url()}", timeout=10000)
    expect(page.locator("main")).to_contain_text("July Sprint")


def test_homepage_upcoming_event_card_navigates_to_event_detail(
    django_server, page, django_db_blocker
):
    with django_db_blocker.unblock():
        from django.contrib.auth import get_user_model

        from events.models import Event, EventRegistration

        ensure_site_config_tiers()
        Event.objects.all().delete()
        event = Event.objects.create(
            title="Open Office Hours",
            slug="open-office-hours-1162",
            description="A live open session for guests.",
            start_datetime=timezone.now() + timedelta(days=2),
            end_datetime=timezone.now() + timedelta(days=2, hours=1),
            status="upcoming",
            published=True,
            required_level=20,
        )
        quiet_event = Event.objects.create(
            title="Quiet Build Session",
            slug="quiet-build-session-1162",
            description="A small build session for guests.",
            start_datetime=timezone.now() + timedelta(days=3),
            end_datetime=timezone.now() + timedelta(days=3, hours=1),
            status="upcoming",
            published=True,
        )
        Event.objects.create(
            title="New Community Session",
            slug="new-community-session-1162",
            description="A newly scheduled session for guests.",
            start_datetime=timezone.now() + timedelta(days=4),
            end_datetime=timezone.now() + timedelta(days=4, hours=1),
            status="upcoming",
            published=True,
        )
        user_model = get_user_model()
        for index in range(5):
            attendee = user_model.objects.create(
                email=f"homepage-popular-{index}@example.com",
            )
            EventRegistration.objects.create(event=event, user=attendee)
        for index in range(4):
            attendee = user_model.objects.create(
                email=f"homepage-quiet-{index}@example.com",
            )
            EventRegistration.objects.create(event=quiet_event, user=attendee)

    page.goto(f"{django_server}/", wait_until="domcontentloaded")
    section = page.locator('[data-testid="home-upcoming-events-section"]')
    section.scroll_into_view_if_needed()
    cards = section.locator('[data-testid="home-upcoming-event-card"]')
    expect(cards).to_have_count(3)
    card = cards.filter(has_text="Open Office Hours")
    expect(card).to_contain_text("Open Office Hours")
    expect(card.get_by_test_id("event-attendee-count")).to_have_text(
        "5 people are going"
    )
    expect(
        cards.filter(has_text="Quiet Build Session").get_by_test_id(
            "event-attendee-count"
        )
    ).to_have_count(0)
    expect(
        cards.filter(has_text="New Community Session").get_by_test_id(
            "event-attendee-count"
        )
    ).to_have_count(0)
    access = card.locator(
        '[data-testid="event-tier-badge"][data-required-level="20"]'
    )
    expect(access).to_have_text("Main or above")
    expect(access.locator('svg.lucide-lock, i[data-lucide="lock"]')).to_have_count(1)
    cta = section.get_by_test_id("home-upcoming-events-link")
    expect(cta).to_have_attribute("href", "/events?filter=upcoming")
    cta.click()
    page.wait_for_url(f"{django_server}/events?filter=upcoming", timeout=10000)
    page.go_back(wait_until="domcontentloaded")
    card = page.locator('[data-testid="home-upcoming-event-card"]').filter(
        has_text="Open Office Hours"
    )
    card.locator('[data-testid="event-card-link"]').click()
    page.wait_for_url(f"{django_server}{event.get_absolute_url()}", timeout=10000)
    expect(page.locator("main")).to_contain_text("Open Office Hours")


def test_homepage_workshop_card_and_collection_cta_use_canonical_destinations(
    django_server, page, django_db_blocker
):
    with django_db_blocker.unblock():
        from content.models import Workshop

        ensure_site_config_tiers()
        Workshop.objects.all().delete()
        workshop = Workshop.objects.create(
            title="Build a Retrieval Agent",
            slug="retrieval-agent-1301",
            status="published",
            date=date(2026, 7, 18),
            description="Build and evaluate a practical retrieval workflow.",
            landing_required_level=0,
            pages_required_level=5,
            recording_required_level=20,
        )

    page.goto(f"{django_server}/", wait_until="domcontentloaded")
    section = page.get_by_test_id("home-workshops-section")
    card = section.get_by_test_id("home-workshop-card")
    expect(card).to_contain_text("Build a Retrieval Agent")
    expect(card.get_by_test_id("home-workshop-type-badge")).to_have_text("Workshop")
    access = card.locator(
        '[data-testid="home-workshop-access-badge"][data-required-level="5"]'
    )
    expect(access).to_have_text("Free with sign-in")
    expect(access.locator('svg.lucide-badge-check, i[data-lucide="badge-check"]')).to_have_count(1)
    expect(section.get_by_test_id("home-workshops-link")).to_have_attribute(
        "href", "/workshops"
    )
    card.locator("a").click()
    page.wait_for_url(f"{django_server}{workshop.get_absolute_url()}")


def test_homepage_upcoming_events_empty_state_stays_discoverable(
    django_server, page, django_db_blocker
):
    with django_db_blocker.unblock():
        from events.models import Event

        ensure_site_config_tiers()
        Event.objects.all().delete()
        Event.objects.create(
            title="Draft Session",
            slug="draft-session-1162",
            description="Should not render on the homepage.",
            start_datetime=timezone.now() + timedelta(days=1),
            end_datetime=timezone.now() + timedelta(days=1, hours=1),
            status="draft",
            published=True,
        )
        Event.objects.create(
            title="Stale Session",
            slug="stale-session-1162",
            description="Already ended.",
            start_datetime=timezone.now() - timedelta(hours=2),
            end_datetime=timezone.now() - timedelta(minutes=1),
            status="upcoming",
            published=True,
        )

    page.goto(f"{django_server}/", wait_until="domcontentloaded")
    expect(page.locator('[data-testid="home-upcoming-events-section"]')).to_have_count(0)
    expect(page.locator('[data-testid="home-upcoming-events-empty"]')).to_have_count(0)


def test_authenticated_member_keeps_dashboard_path(
    django_server, browser, django_db_blocker
):
    with django_db_blocker.unblock():
        ensure_site_config_tiers()
        create_user("dashboard-1162@example.com", tier_slug="main")

    context = auth_context(browser, "dashboard-1162@example.com")
    page = context.new_page()
    try:
        page.goto(f"{django_server}/", wait_until="domcontentloaded")
        assert page.locator('#join-free').count() == 0
        assert page.locator('#register-form').count() == 0
        assert page.locator('[data-testid="home-upcoming-events-section"]').count() == 0
        assert page.locator('[data-testid="home-sprint-story-section"]').count() == 0
        expect(page.get_by_test_id("dashboard-heading")).to_be_visible()
        expect(page.get_by_test_id("dashboard-commitment-zones")).to_be_visible()
        expect(
            page.get_by_role("heading", name="For you", exact=True)
        ).to_be_visible()
        destinations = page.get_by_test_id("dashboard-feed-destinations")
        expect(destinations).to_be_visible()
        expect(destinations.get_by_role("link", name="Courses")).to_be_visible()
        expect(destinations.get_by_role("link", name="Polls")).to_be_visible()
    finally:
        context.close()
