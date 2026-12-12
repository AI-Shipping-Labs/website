import re
from datetime import timedelta
from pathlib import Path

import yaml
from allauth.socialaccount.models import SocialApp
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site
from django.test import TestCase
from django.utils import timezone

from accounts.templatetags.accounts_extras import button_classes
from content.models import SiteConfig
from content.sync_parsers.families.tiers import _sync_tier_fields
from events.models import Event
from payments.models import Tier
from plans.models import Sprint
from tests.fixtures import (
    TierSetupMixin,
    create_user_with_membership,
    set_membership,
)

HOME_TEMPLATE = Path(settings.BASE_DIR) / 'templates' / 'home.html'


def _anchor_with_testid(source, testid):
    match = re.search(
        rf'<a\b(?=[^>]*\bdata-testid="{re.escape(testid)}")[^>]*>',
        source,
        re.DOTALL,
    )
    if match is None:
        raise AssertionError(f'Could not find anchor with data-testid={testid!r}')
    return match.group(0)


def _tier_card_html(source, slug):
    """Return one rendered tier card, from its opening div to its closing div."""
    marker = f'data-tier-card="{slug}"'
    start = source.rfind('<div', 0, source.index(marker))
    depth = 0
    for match in re.finditer(r'</?div\b', source[start:]):
        if match.group(0) == '<div':
            depth += 1
        else:
            depth -= 1
        if depth == 0:
            return source[start:start + match.end()]
    raise AssertionError(f'Tier card {slug!r} never closes')


def _card_skeleton(card):
    """Return tag names with class strings: a card's layout without its content."""
    single_item = re.sub(
        r'(<li\b.*?</li>)(?:\s*<li\b.*?</li>)+', r'\1', card, flags=re.DOTALL
    )
    without_positioning = re.sub(
        r'<p\b[^>]*>[^<]*</p>\s*(?=<a\b)', '', single_item
    )
    skeleton = []
    tags = re.findall(r'<([a-z0-9]+)\b([^>]*)>', without_positioning)
    for tag_name, attributes in tags:
        class_value = ''
        class_match = re.search(r'\bclass="([^"]*)"', attributes)
        if class_match is not None:
            class_value = class_match.group(1)
        skeleton.append((tag_name, class_value))
    return skeleton


def _feature_texts(card):
    """Return the bullets rendered in a tier card's feature list."""
    feature_list = re.search(r'<ul\b.*?</ul>', card, re.DOTALL)
    if feature_list is None:
        raise AssertionError('Tier card has no feature list')
    pattern = r'<span\b[^>]*>(.*?)</span>'
    return re.findall(pattern, feature_list.group(0), re.DOTALL)


HOME_CTA_OWNERS = {
    'home-hero-activities-cta': (
        "{% button_classes 'primary' size='lg' extra='w-full sm:w-auto' %}",
        'primary',
        'lg',
        'w-full sm:w-auto',
    ),
    'home-hero-tiers-cta': (
        "{% button_classes 'secondary' size='lg' extra='w-full sm:w-auto' %}",
        'secondary',
        'lg',
        'w-full sm:w-auto',
    ),
    'home-upcoming-events-link': (
        "{% button_classes 'secondary' size='lg' extra='shrink-0' %}",
        'secondary',
        'lg',
        'shrink-0',
    ),
    'home-workshops-link': (
        "{% button_classes 'secondary' size='lg' extra='shrink-0' %}",
        'secondary',
        'lg',
        'shrink-0',
    ),
}


def _seed_site_config_tiers():
    fixture_path = Path(__file__).parent / 'fixtures' / 'tiers.yaml'
    with fixture_path.open(encoding='utf-8') as handle:
        tiers_data = yaml.safe_load(handle)
    SiteConfig.objects.update_or_create(key='tiers', defaults={'data': tiers_data})


def _make_event(slug, *, start_datetime, **overrides):
    defaults = {
        'title': slug.replace('-', ' ').title(),
        'slug': slug,
        'start_datetime': start_datetime,
        'status': 'upcoming',
        'published': True,
        'description': f'Description for {slug}.',
    }
    defaults.update(overrides)
    return Event.objects.create(**defaults)


class HomepageFunnelTest(TierSetupMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        _seed_site_config_tiers()

    @staticmethod
    def _body(response):
        return response.content.decode()

    def _section(self, response, section_id):
        body = self._body(response)
        start = body.index(f'<section id="{section_id}"')
        end = body.find('<section ', start + 1)
        return body[start:end if end != -1 else len(body)]

    def _card(self, response, slug):
        tier = self._section(response, 'tiers')
        start = tier.index(f'data-tier-card="{slug}"')
        end = tier.find('data-tier-card="', start + 1)
        return tier[start:end if end != -1 else len(tier)]

    def _rendered_card(self, path, slug):
        return _tier_card_html(self._body(self.client.get(path)), slug)

    def _sync_fixture_onto_tier_rows(self):
        """Copy yaml-managed columns onto Tier rows, as the content sync does."""
        _sync_tier_fields(SiteConfig.objects.get(key='tiers').data)

    def _fill_mentorship_cap(self):
        mentorship_tier = Tier.objects.get(slug='mentorship')
        for index in range(5):
            create_user_with_membership(
                email=f'funnel-cap-{index}@test.com',
                password='pw',
                tier=mentorship_tier,
                subscription_id=f'sub_funnel_cap_{index}',
            )

    def test_changed_home_ctas_use_the_documented_button_owner(self):
        source = HOME_TEMPLATE.read_text(encoding='utf-8')

        for testid, (owner_call, _variant, _size, _extra) in HOME_CTA_OWNERS.items():
            with self.subTest(testid=testid):
                anchor = _anchor_with_testid(source, testid)
                self.assertIn(f'class="{owner_call}"', anchor)
                self.assertEqual(anchor.count('{% button_classes '), 1)

    def test_changed_home_ctas_render_exact_owned_variants_and_sizes(self):
        _make_event('cta-event', start_datetime=timezone.now() + timedelta(days=1))
        body = self._body(self.client.get('/'))

        for testid, (_owner_call, variant, size, extra) in HOME_CTA_OWNERS.items():
            with self.subTest(testid=testid):
                anchor = _anchor_with_testid(body, testid)
                class_match = re.search(r'\bclass="([^"]*)"', anchor)
                self.assertIsNotNone(class_match)
                self.assertEqual(
                    class_match.group(1),
                    button_classes(variant, size=size, extra=extra),
                )

    def test_anonymous_home_renders_binding_section_order(self):
        Sprint.objects.create(
            name='Active Shipping Sprint',
            slug='active-shipping-sprint',
            start_date=timezone.localdate() + timedelta(days=7),
            duration_weeks=4,
            status='active',
            min_tier_level=20,
        )
        _make_event(
            'member-session',
            start_datetime=timezone.now() + timedelta(days=1),
        )
        response = self.client.get('/')
        body = self._body(response)
        markers = [
            'id="about"',
            'id="activities"',
            'id="sprint-story"',
            'id="upcoming-events"',
            'id="testimonials"',
            'id="tiers"',
            'id="join-free"',
            'id="blog"',
            'id="workshops"',
            'id="faq"',
            'id="newsletter"',
        ]
        offsets = [body.index(marker) for marker in markers]
        self.assertEqual(offsets, sorted(offsets))

    def test_sprint_story_hidden_when_no_current_or_upcoming_sprint(self):
        response = self.client.get('/')
        self.assertNotContains(response, 'id="sprint-story"')
        self.assertNotContains(response, 'data-testid="home-sprint-story-section"')
        self.assertNotIn(
            'sprint-story',
            [item['id'] for item in response.context['section_nav']],
        )

    def test_value_story_and_hero_precede_membership(self):
        response = self.client.get('/')
        body = self._body(response)
        for title in [
            'Accountability circles',
            'Group learning',
            'Building sessions',
            'Trend breakdowns',
            'Career support',
        ]:
            self.assertContains(response, title, count=1)
        self.assertContains(response, 'A personalized onboarding plan')
        self.assertNotContains(response, 'Main + Premium')
        self.assertContains(response, 'href="/membership#activities"')
        self.assertContains(response, 'href="/#activities"')
        self.assertContains(response, 'href="/#tiers"')
        self.assertNotContains(response, 'Browse Resources')
        self.assertLess(body.index('id="activities"'), body.index('id="tiers"'))
        self.assertLess(body.index('id="testimonials"'), body.index('id="tiers"'))

    def test_free_signup_lives_only_in_separate_section(self):
        response = self.client.get('/')
        body = self._body(response)
        tiers = self._section(response, 'tiers')
        join = self._section(response, 'join-free')
        self.assertNotIn('data-tier-card="free"', tiers)
        self.assertNotIn('Join free', tiers)
        self.assertLess(body.index('id="tiers"'), body.index('id="join-free"'))
        self.assertLess(body.index('id="join-free"'), body.index('id="blog"'))
        self.assertIn('data-testid="home-join-free-form"', join)
        # The shared signup-actions stack lives only in the join-free
        # section — there is no inline register form on the homepage.
        self.assertIn('data-testid="teaser-signup-cta"', join)
        self.assertEqual(body.count('data-testid="teaser-signup-cta"'), 1)
        self.assertNotIn('id="register-form"', body)
        self.assertIn('Start free', join)
        self.assertIn('Create your free account', join)
        self.assertIn('Already have an account?', join)
        self.assertIn('Sign in', join)

    def test_home_join_free_uses_shared_signup_actions(self):
        response = self.client.get('/')
        join = self._section(response, 'join-free')
        # Shared signup-actions stack: create-account + sign-in links.
        self.assertIn('data-testid="teaser-signup-cta"', join)
        self.assertIn('data-testid="teaser-signin-cta"', join)
        self.assertIn('Create a free account', join)
        # The retired inline register form + its JS must be gone.
        self.assertNotIn('id="register-email"', join)
        self.assertNotIn('inline-register-opt-in', join)
        body = self._body(response)
        self.assertEqual(body.count('/static/js/accounts/inline-register.js'), 0)
        self.assertEqual(body.count('id="auth-next-url"'), 0)
        self.assertIn('scroll-mt-24', join)

    def test_oauth_provider_is_only_in_separate_conversion_section(self):
        app = SocialApp.objects.create(
            provider='google', name='Google', client_id='home-google', secret='secret'
        )
        app.sites.add(Site.objects.get_current())
        response = self.client.get('/')
        self.assertIn('Sign up with Google', self._section(response, 'join-free'))
        self.assertNotIn('Sign up with Google', self._section(response, 'tiers'))
        # The email path is now the Create-a-free-account button (the
        # inline email form/disclosure was retired).
        self.assertContains(response, 'data-testid="teaser-signup-cta"')
        self.assertNotContains(response, 'data-testid="inline-register-email-link"')

    def test_no_oauth_provider_shows_create_account_without_oauth_row(self):
        SocialApp.objects.all().delete()
        response = self.client.get('/')
        join = self._section(response, 'join-free')
        # No OAuth provider: the create-account + sign-in links still
        # render (never a dead-end), and no empty OAuth row appears.
        self.assertIn('data-testid="teaser-signup-cta"', join)
        self.assertIn('data-testid="teaser-signin-cta"', join)
        self.assertNotIn('id="register-email"', join)
        self.assertNotIn('data-auth-oauth-providers', join)

    def test_paid_tiers_and_pricing_page_remain_independent(self):
        response = self.client.get('/')
        tiers_section = self._section(response, 'tiers')
        self.assertNotIn('data-tier-card="basic"', tiers_section)
        for slug, price in [('main', 50), ('premium', 100), ('mentorship', 300)]:
            card = self._card(response, slug)
            self.assertIn(f'&euro;{price}', card)
            self.assertIn('data-link-annual=', card)
            if slug == 'mentorship':
                self.assertIn('/accounts/register/?next=/membership%3Fbilling%3Dmonthly', card)
                self.assertNotIn('buy.stripe.com', card)
            else:
                self.assertIn(
                    f'href="{settings.STRIPE_PAYMENT_LINKS[slug]["monthly"]}"', card
                )
        self.assertIn('Most popular', self._card(response, 'main'))

        pricing = self.client.get('/membership')
        self.assertContains(pricing, 'data-testid="pricing-free-signup-cta"')
        self.assertNotContains(pricing, 'data-testid="inline-register-card"')
        self.assertNotContains(pricing, 'data-testid="home-join-free-section"')

    def test_mentorship_card_reuses_the_premium_card_layout(self):
        self._sync_fixture_onto_tier_rows()

        for path in ('/', '/membership'):
            with self.subTest(path=path):
                body = self._body(self.client.get(path))
                self.assertEqual(
                    _card_skeleton(_tier_card_html(body, 'mentorship')),
                    _card_skeleton(_tier_card_html(body, 'premium')),
                )

    def test_mentorship_card_lists_places_once_and_discloses_vat_in_copy(self):
        self._sync_fixture_onto_tier_rows()

        for path in ('/', '/membership'):
            with self.subTest(path=path):
                card = self._rendered_card(path, 'mentorship')

                self.assertEqual(_feature_texts(card)[-1], 'Only 5 places')
                self.assertEqual(card.count('Only 5 places'), 1)
                self.assertNotIn('places left', card)
                self.assertNotIn('places taken', card)
                vat_copy = re.search(r'<p\b[^>]*>([^<]*VAT included[^<]*)</p>', card)
                self.assertIsNotNone(vat_copy)
                self.assertTrue(vat_copy.group(1).startswith('Work directly with Alexey'))
                self.assertEqual(card.count('VAT included'), 1)

    def test_mentorship_fallback_lists_places_once_as_a_feature(self):
        config = SiteConfig.objects.get(key='tiers')
        config.data = [tier for tier in config.data if tier['stripe_key'] != 'mentorship']
        config.save(update_fields=['data'])
        places_copy = 'Limited to 5 places across monthly and annual plans'

        card = self._card(self.client.get('/'), 'mentorship')

        self.assertEqual(_feature_texts(card)[-1], places_copy)
        self.assertEqual(card.count(places_copy), 1)
        self.assertNotIn('places left', card)
        self.assertIn('45-min call', card)

    def test_pricing_cards_show_the_standard_disabled_action_when_cap_is_full(self):
        self._sync_fixture_onto_tier_rows()
        self._fill_mentorship_cap()

        for path in ('/', '/membership'):
            with self.subTest(path=path):
                card = self._rendered_card(path, 'mentorship')
                self.assertNotIn('<a ', card)
                self.assertIsNotNone(re.search(r'>\s*Full\s*</span>', card))
                self.assertEqual(card.count('Only 5 places'), 1)
                self.assertNotIn('places are taken', card)
                self.assertNotIn('waitlist', card)

    def test_upcoming_section_is_live_schedule_and_omitted_when_empty(self):
        empty = self.client.get('/')
        self.assertNotContains(empty, 'id="upcoming-events"')
        self.assertNotContains(empty, 'home-upcoming-events-empty')
        self.assertNotIn('upcoming-events', [item['id'] for item in empty.context['section_nav']])

        event = _make_event('live-build', start_datetime=timezone.now() + timedelta(days=2))
        populated = self.client.get('/')
        self.assertContains(populated, 'Live sessions on the calendar')
        self.assertContains(populated, 'See what the community is doing live')
        events_anchor = _anchor_with_testid(
            self._body(populated), 'home-upcoming-events-link'
        )
        self.assertIn('href="/events"', events_anchor)
        self.assertNotIn('?filter=upcoming', events_anchor)
        self.assertNotIn('rel="nofollow"', events_anchor)
        self.assertIn(event.timezone, self._section(populated, 'upcoming-events'))
        self.assertIn('upcoming-events', [item['id'] for item in populated.context['section_nav']])

    def test_sampling_and_past_recordings_proof_are_removed(self):
        _make_event(
            'past-recording',
            start_datetime=timezone.now() - timedelta(days=2),
            status='completed',
            recording_url='https://video.test/recording',
        )
        response = self.client.get('/')
        self.assertNotIn('recordings', response.context)
        for forbidden in [
            'Sample the community before you commit',
            'home-past-recordings-section',
            'home-recordings-carousel',
            'View all past recordings',
        ]:
            self.assertNotContains(response, forbidden)

    def test_section_navigation_has_no_dead_target(self):
        response = self.client.get('/')
        body = self._body(response)
        ids = [item['id'] for item in response.context['section_nav']]
        self.assertEqual(
            ids,
            [
                'about', 'activities', 'testimonials', 'tiers',
                'join-free', 'blog', 'workshops', 'faq', 'newsletter',
            ],
        )
        for section_id in ids:
            self.assertIn(f'id="{section_id}"', body)

    def test_pricing_cards_do_not_duplicate_hook_and_description(self):
        response = self.client.get('/')
        for tier in response.context['tiers']:
            card = self._card(response, tier['stripe_key'])
            self.assertIn(tier['description'], card)
            if tier.get('hook') and tier['hook'] != tier['description']:
                self.assertNotIn(tier['hook'], card)

    def test_faq_get_started_reflects_immediate_access_on_home_and_faq(self):
        for path in ('/', '/faq'):
            response = self.client.get(path)
            self.assertNotContains(response, 'within 24 hours')
            self.assertContains(response, 'upgrades immediately')

    def test_testimonial_attributions_use_comma_not_middot(self):
        response = self.client.get('/')
        testimonials = self._section(response, 'testimonials')
        self.assertIn('AI Data Scientist, AeroMexico', testimonials)
        self.assertNotIn('&middot;', testimonials)

    def test_authenticated_member_keeps_dashboard_without_anonymous_assets(self):
        user = get_user_model().objects.create_user(email='member1241@example.com', password='pw')
        set_membership(user, tier=self.main_tier)
        self.client.force_login(user)
        response = self.client.get('/')
        self.assertTemplateUsed(response, 'content/dashboard.html')
        for forbidden in [
            'id="join-free"', 'id="register-form"', 'auth-next-url',
            '/static/js/accounts/inline-register.js', 'home-free-tier-cta',
        ]:
            self.assertNotContains(response, forbidden)

    def test_standalone_registration_remains_canonical(self):
        response = self.client.get('/accounts/register/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="register-form"')
        self.assertContains(response, 'Create account')
