from django.test import TestCase

from content.models import SiteConfig
from content.tier_config import (
    get_membership_benefits,
    get_tiers,
    get_tiers_with_features,
)

# Minimal valid tier data for tests
SAMPLE_TIERS_DATA = [
    {
        'name': 'Basic',
        'stripe_key': 'basic',
        'tagline': 'Content only',
        'price_monthly': 20,
        'price_annual': 200,
        'hook': 'Educational content.',
        'description': 'Access content.',
        'positioning': 'Best for self-paced.',
        'highlighted': False,
        'benefits': [
            {
                'title': 'Activity A',
                'icon': 'book-open',
                'description': 'Description A.',
            },
        ],
    },
    {
        'name': 'Main',
        'stripe_key': 'main',
        'tagline': 'Community',
        'price_monthly': 50,
        'price_annual': 500,
        'hook': 'Build with community.',
        'description': 'Everything in Basic plus community.',
        'positioning': 'Best for teams.',
        'highlighted': True,
        'benefits': [
            {
                'title': 'Activity B',
                'icon': 'users',
                'description': 'Description B.',
            },
        ],
    },
    {
        'name': 'Premium',
        'stripe_key': 'premium',
        'tagline': 'Courses',
        'price_monthly': 100,
        'price_annual': 1000,
        'hook': 'Structured learning.',
        'description': 'Everything in Main plus courses.',
        'positioning': 'Best for structured learners.',
        'highlighted': False,
        'benefits': [
            {
                'title': 'Activity C',
                'icon': 'star',
                'description': 'Description C.',
            },
        ],
    },
]


def _seed_tiers(data=None):
    """Create a SiteConfig row with tier data."""
    SiteConfig.objects.update_or_create(
        key='tiers',
        defaults={'data': data if data is not None else SAMPLE_TIERS_DATA},
    )


class GetTiersTest(TestCase):
    """Tests for the get_tiers() function reading from the database."""

    def test_loads_tiers_from_db(self):
        _seed_tiers()
        tiers = get_tiers()
        self.assertEqual(len(tiers), 3)
        self.assertEqual(tiers[0]['name'], 'Basic')
        self.assertEqual(tiers[1]['name'], 'Main')
        self.assertEqual(tiers[2]['name'], 'Premium')

    def test_returns_empty_when_no_data_in_db(self):
        self.assertEqual(get_tiers(), [])

    def test_returns_empty_when_data_is_empty_list(self):
        _seed_tiers([])
        self.assertEqual(get_tiers(), [])


class GetTiersWithFeaturesTest(TestCase):
    """Tests for the get_tiers_with_features() function (homepage data)."""

    @classmethod
    def setUpTestData(cls):
        _seed_tiers()

    def test_main_tier_has_no_inheritance_prefix(self):
        tiers = get_tiers_with_features()
        main = tiers[0]
        feature_texts = [f['text'] for f in main['features']]
        self.assertFalse(feature_texts[0].startswith('Everything in'))

    def test_premium_tier_starts_with_everything_in_main(self):
        tiers = get_tiers_with_features()
        premium = tiers[1]
        self.assertEqual(premium['features'][0]['text'], 'Everything in Main')

    def test_features_collected_from_benefits(self):
        tiers = get_tiers_with_features()
        main = tiers[0]
        feature_texts = [f['text'] for f in main['features']]
        self.assertIn('Activity B', feature_texts)

    def test_all_features_have_included_true(self):
        tiers = get_tiers_with_features()
        for tier in tiers:
            for feature in tier['features']:
                self.assertTrue(feature['included'], f"Feature '{feature['text']}' not included")

    def test_feature_counts_per_tier(self):
        """Main gets its own features; Premium gets inheritance + own; Basic is excluded."""
        tiers = get_tiers_with_features()
        self.assertEqual([t['stripe_key'] for t in tiers], ['main', 'premium'])
        # Main: 1 benefit (Activity B)
        self.assertEqual(len(tiers[0]['features']), 1)
        # Premium: 1 inheritance line + 1 benefit (Activity C) = 2
        self.assertEqual(len(tiers[1]['features']), 2)


class GetActivitiesTest(TestCase):
    """Tests for the get_membership_benefits() function (activities page data)."""

    @classmethod
    def setUpTestData(cls):
        _seed_tiers()

    def test_returns_all_activities(self):
        activities = get_membership_benefits()
        self.assertEqual(len(activities), 3)
        titles = [a['title'] for a in activities]
        self.assertEqual(titles, ['Activity A', 'Activity B', 'Activity C'])

    def test_basic_activity_inherits_to_all_tiers(self):
        activities = get_membership_benefits()
        activity_a = activities[0]
        self.assertEqual(activity_a['tiers'], ['basic', 'main', 'premium'])

    def test_main_activity_inherits_to_main_and_premium(self):
        activities = get_membership_benefits()
        activity_b = activities[1]
        self.assertEqual(activity_b['tiers'], ['main', 'premium'])

    def test_premium_activity_only_in_premium(self):
        activities = get_membership_benefits()
        activity_c = activities[2]
        self.assertEqual(activity_c['tiers'], ['premium'])

    def test_activity_dict_has_required_keys(self):
        activities = get_membership_benefits()
        for activity in activities:
            self.assertIn('icon', activity)
            self.assertIn('title', activity)
            self.assertIn('description', activity)
            self.assertIn('tiers', activity)
            self.assertIn('action_label', activity)
            self.assertIn('action_url', activity)

    def test_activity_dict_has_default_action_metadata(self):
        activities = get_membership_benefits()
        self.assertEqual(activities[0]['action_label'], 'Compare membership options')
        self.assertEqual(activities[0]['action_url'], '/membership')

    def test_description_is_stripped(self):
        SiteConfig.objects.update_or_create(
            key='tiers',
            defaults={'data': [
                {
                    'name': 'Basic',
                    'stripe_key': 'basic',
                    'tagline': 'T',
                    'price_monthly': 20,
                    'price_annual': 200,
                    'hook': 'H',
                    'description': 'D',
                    'positioning': 'P',
                    'highlighted': False,
                    'benefits': [
                        {
                            'title': 'Padded',
                            'icon': 'x',
                            'description': '  padded text  \n',
                            'features': [],
                        },
                    ],
                },
            ]},
        )
        activities = get_membership_benefits()
        self.assertEqual(activities[0]['description'], 'padded text')

    def test_deduplicates_activities_by_title(self):
        """If the same title appears under multiple tiers, only the first occurrence is used."""
        SiteConfig.objects.update_or_create(
            key='tiers',
            defaults={'data': [
                {
                    'name': 'Basic',
                    'stripe_key': 'basic',
                    'tagline': 'T',
                    'price_monthly': 20,
                    'price_annual': 200,
                    'hook': 'H',
                    'description': 'D',
                    'positioning': 'P',
                    'highlighted': False,
                    'benefits': [
                        {'title': 'Shared', 'icon': 'a', 'description': 'First.', 'features': []},
                    ],
                },
                {
                    'name': 'Main',
                    'stripe_key': 'main',
                    'tagline': 'T',
                    'price_monthly': 50,
                    'price_annual': 500,
                    'hook': 'H',
                    'description': 'D',
                    'positioning': 'P',
                    'highlighted': True,
                    'benefits': [
                        {'title': 'Shared', 'icon': 'b', 'description': 'Duplicate.', 'features': []},
                    ],
                },
            ]},
        )
        activities = get_membership_benefits()
        shared = [a for a in activities if a['title'] == 'Shared']
        self.assertEqual(len(shared), 1)
        self.assertEqual(shared[0]['icon'], 'a')  # first occurrence wins

    def test_duplicate_activity_does_not_skip_later_unique_activity_in_same_tier(self):
        """Regression: a duplicate title must not stop scanning the rest of the tier's activities.

        If the dedup branch in get_membership_benefits() were `break` instead of `continue`,
        the distinct 'Unique After Dup' activity would be dropped. This test pins
        that behavior so a mutation flipping `continue` -> `break` is detected.
        """
        SiteConfig.objects.update_or_create(
            key='tiers',
            defaults={'data': [
                {
                    'name': 'Basic',
                    'stripe_key': 'basic',
                    'tagline': 'T',
                    'price_monthly': 20,
                    'price_annual': 200,
                    'hook': 'H',
                    'description': 'D',
                    'positioning': 'P',
                    'highlighted': False,
                    'benefits': [
                        {'title': 'Shared', 'icon': 'a', 'description': 'First.', 'features': []},
                    ],
                },
                {
                    'name': 'Main',
                    'stripe_key': 'main',
                    'tagline': 'T',
                    'price_monthly': 50,
                    'price_annual': 500,
                    'hook': 'H',
                    'description': 'D',
                    'positioning': 'P',
                    'highlighted': True,
                    'benefits': [
                        # Duplicate of a Basic-tier title comes FIRST in this tier...
                        {'title': 'Shared', 'icon': 'b', 'description': 'Duplicate.', 'features': []},
                        # ...followed by a unique title that must still be included.
                        {'title': 'Unique After Dup', 'icon': 'c', 'description': 'Unique.', 'features': []},
                    ],
                },
            ]},
        )
        activities = get_membership_benefits()
        titles = [a['title'] for a in activities]
        # The unique activity that comes AFTER the duplicate must still be present.
        self.assertIn('Unique After Dup', titles)
        # And it should be tagged with the Main tier (and any higher tiers, none here).
        unique = next(a for a in activities if a['title'] == 'Unique After Dup')
        self.assertEqual(unique['tiers'], ['main'])


class ProductionYamlTest(TestCase):
    """Tests that production tiers.yaml data (loaded into DB) matches expected structure."""

    @classmethod
    def setUpTestData(cls):
        """Load the tiers.yaml fixture into the DB."""
        from pathlib import Path

        import yaml
        fixture_path = Path(__file__).parent / 'fixtures' / 'tiers.yaml'
        with open(fixture_path) as f:
            tiers_data = yaml.safe_load(f)
        SiteConfig.objects.create(key='tiers', data=tiers_data)

    def test_loads_production_data(self):
        tiers = get_tiers()
        self.assertIsInstance(tiers, list)
        self.assertEqual(len(tiers), 3)

    def test_tier_names_are_correct(self):
        tiers = get_tiers()
        names = [t['name'] for t in tiers]
        self.assertEqual(names, ['Main', 'Premium', 'Project Mentorship'])

    def test_tier_stripe_keys(self):
        tiers = get_tiers()
        keys = [t['stripe_key'] for t in tiers]
        self.assertEqual(keys, ['main', 'premium', 'mentorship'])

    def test_main_tier_is_highlighted(self):
        tiers = get_tiers()
        main, premium, mentorship = tiers
        self.assertTrue(main['highlighted'])
        self.assertFalse(premium['highlighted'])
        self.assertFalse(mentorship['highlighted'])

    def test_tier_prices(self):
        tiers = get_tiers()
        self.assertEqual(tiers[0]['price_monthly'], 50)
        self.assertEqual(tiers[0]['price_annual'], 500)
        self.assertEqual(tiers[1]['price_monthly'], 100)
        self.assertEqual(tiers[1]['price_annual'], 1000)
        self.assertEqual(tiers[2]['price_monthly'], 300)
        self.assertEqual(tiers[2]['price_annual'], 3000)

    def test_benefit_counts_per_tier(self):
        """Each paid tier owns only its incremental benefits."""
        tiers = get_tiers()
        self.assertEqual(len(tiers[0]['benefits']), 7)
        self.assertEqual(len(tiers[1]['benefits']), 3)
        self.assertEqual(len(tiers[2]['benefits']), 2)

    def test_total_benefits_is_12(self):
        benefits = get_membership_benefits()
        self.assertEqual(len(benefits), 12)

    def test_benefit_inheritance_counts(self):
        benefits = get_membership_benefits()
        main_count = len([a for a in benefits if 'main' in a['tiers']])
        premium_count = len([a for a in benefits if 'premium' in a['tiers']])
        mentorship_count = len([a for a in benefits if 'mentorship' in a['tiers']])
        self.assertEqual(main_count, 7)
        self.assertEqual(premium_count, 10)
        self.assertEqual(mentorship_count, 12)

    def test_homepage_main_feature_count(self):
        """Main shows its seven benefits."""
        tiers = get_tiers_with_features()
        main_features = tiers[0]['features']
        self.assertEqual(len(main_features), 7)

    def test_homepage_premium_feature_count(self):
        """Premium shows one inheritance line plus three benefits."""
        tiers = get_tiers_with_features()
        premium_features = tiers[1]['features']
        self.assertEqual(len(premium_features), 4)

    def test_homepage_mentorship_feature_count(self):
        """Project Mentorship shows one inheritance line plus two benefits."""
        tiers = get_tiers_with_features()
        mentorship_features = tiers[2]['features']
        self.assertEqual(len(mentorship_features), 3)

    def test_homepage_premium_starts_with_everything_in_main(self):
        tiers = get_tiers_with_features()
        self.assertEqual(tiers[1]['features'][0]['text'], 'Everything in Main')

    def test_homepage_mentorship_starts_with_everything_in_premium(self):
        tiers = get_tiers_with_features()
        self.assertEqual(tiers[2]['features'][0]['text'], 'Everything in Premium')


class MembershipViewIntegrationTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        from pathlib import Path

        import yaml

        fixture_path = Path(__file__).parent / 'fixtures' / 'tiers.yaml'
        with open(fixture_path) as handle:
            tiers_data = yaml.safe_load(handle)
        SiteConfig.objects.create(key='tiers', data=tiers_data)

    def test_legacy_activities_url_redirects_to_membership_benefits(self):
        response = self.client.get('/activities')

        self.assertEqual(response.status_code, 301)
        self.assertEqual(response['Location'], '/membership#activities')

    def test_plans_precede_explained_benefits_and_previews(self):
        response = self.client.get('/membership')
        body = response.content.decode()

        self.assertLess(body.index('id="pricing-section"'), body.index('id="activities"'))
        self.assertLess(body.index('id="activities"'), body.index('id="community-sprints"'))
        self.assertContains(response, 'data-testid="pricing-tier-card"', count=4)
        self.assertContains(response, 'data-testid="membership-benefit-row"', count=9)

    def test_plan_bullets_are_cumulative_without_repetition(self):
        response = self.client.get('/membership')
        tiers = {
            item['tier'].slug: [feature['title'] for feature in item['pricing_features']]
            for item in response.context['tiers_data']
        }

        self.assertNotIn('basic', tiers)
        self.assertEqual(
            tiers['main'],
            [
                'Exclusive written content',
                'Workshop content',
                'Community sprints',
                'Live events',
                'Private Slack community',
                'Personalized onboarding plan',
                'Topic voting',
            ],
        )
        self.assertEqual(
            tiers['premium'],
            [
                'Everything in Main',
                'Courses',
                'Resume and LinkedIn teardown',
                'GitHub feedback',
            ],
        )
        self.assertEqual(
            tiers['mentorship'],
            [
                'Everything in Premium',
                'Monthly private review with Alexey',
                'Limited to 5 places across monthly and annual plans',
            ],
        )

    def test_only_benefits_with_descriptions_are_explained(self):
        config = SiteConfig.objects.get(key='tiers')
        config.data[0]['benefits'].append({
            'title': 'Pricing-only benefit',
            'description': '',
            'icon': 'circle',
        })
        config.save(update_fields=['data'])

        response = self.client.get('/membership')
        explained_titles = [
            item['title'] for item in response.context['membership_benefits']
        ]
        main_features = next(
            item['pricing_features']
            for item in response.context['tiers_data']
            if item['tier'].slug == 'main'
        )

        self.assertNotIn('Pricing-only benefit', explained_titles)
        self.assertIn('Pricing-only benefit', [item['title'] for item in main_features])
        self.assertContains(response, 'Pricing-only benefit', count=1)


class HomepageTiersIntegrationTest(TestCase):
    """Test that the homepage correctly uses DB-backed tier data."""

    @classmethod
    def setUpTestData(cls):
        from pathlib import Path

        import yaml
        fixture_path = Path(__file__).parent / 'fixtures' / 'tiers.yaml'
        with open(fixture_path) as f:
            tiers_data = yaml.safe_load(f)
        SiteConfig.objects.create(key='tiers', data=tiers_data)

    def test_homepage_has_three_tiers_in_context(self):
        response = self.client.get('/')
        tiers = response.context['tiers']
        self.assertEqual(len(tiers), 3)

    def test_homepage_tier_names(self):
        response = self.client.get('/')
        tiers = response.context['tiers']
        names = [t['name'] for t in tiers]
        self.assertEqual(names, ['Main', 'Premium', 'Project Mentorship'])

    def test_homepage_tiers_have_payment_links(self):
        response = self.client.get('/')
        tiers = response.context['tiers']
        for tier in tiers:
            self.assertIn('payment_link_monthly', tier)
            self.assertIn('payment_link_annual', tier)

    def test_homepage_tiers_have_features(self):
        response = self.client.get('/')
        tiers = response.context['tiers']
        for tier in tiers:
            self.assertIn('features', tier)
            self.assertIsInstance(tier['features'], list)
            self.assertGreater(len(tier['features']), 0)

    def test_homepage_renders_tier_names(self):
        response = self.client.get('/')
        self.assertNotContains(response, 'Basic')
        self.assertContains(response, 'Main')
        self.assertContains(response, 'Premium')
        self.assertContains(response, 'Project Mentorship')

    def test_homepage_renders_tier_prices(self):
        response = self.client.get('/')
        content = response.content.decode()
        self.assertIn('50', content)
        self.assertIn('100', content)
        self.assertIn('300', content)
