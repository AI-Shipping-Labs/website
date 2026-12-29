"""Root robots.txt response contracts (issue #1380)."""

import re
from pathlib import Path

from django.contrib.sites.models import Site
from django.core.cache import cache
from django.test import Client, SimpleTestCase, TestCase, override_settings, tag

from analytics.models import CampaignVisit
from integrations.config import clear_config_cache
from integrations.models import IntegrationSetting
from website.robots import robots_txt
from website.search_indexing import NOINDEX_ROBOTS_DIRECTIVE

PRODUCTION_URL = 'https://aishippinglabs.com'
PRODUCTION_BODY = (
    'User-agent: *\n'
    'Allow: /\n'
    'Disallow: /accounts/\n'
    'Disallow: /register\n'
    'Disallow: /api/\n'
    'Disallow: /events/calendar/\n'
    'Disallow: /blog?*tag=\n'
    'Disallow: /blog?*topic=\n'
    'Disallow: /courses?*page=\n'
    'Disallow: /courses?*tag=\n'
    'Disallow: /projects?*difficulty=\n'
    'Disallow: /projects?*tag=\n'
    'Disallow: /resources?*tag=\n'
    'Disallow: /downloads?*tag=\n'
    'Disallow: /workshops/catalog?*tag=\n'
    'Disallow: /workshops/catalog?*topic=\n'
    'Disallow: /events?*filter=\n'
    'Disallow: /events?*tag=\n'
    'Disallow: /workshops/coding-agent-skills-commands?page=\n'
    'Disallow: /workshops/coding-agent-skills-commands?*&page=\n'
    'Disallow: /workshops/youtube-ai-agent-temporal?page=\n'
    'Disallow: /workshops/youtube-ai-agent-temporal?*&page=\n'
    '\n'
    'Sitemap: https://aishippinglabs.com/sitemap.xml\n'
)
NON_PRODUCTION_BODY = 'User-agent: *\nAllow: /\n'
MEASURED_WORKSHOP_PATHS = (
    '/workshops/coding-agent-skills-commands',
    '/workshops/youtube-ai-agent-temporal',
)


def _disallow_matchers(body):
    """Compile the prefix and wildcard exclusions in this robots contract."""
    matchers = []
    for line in body.splitlines():
        directive, _, pattern = line.partition(': ')
        if directive == 'Disallow':
            matchers.append(re.compile(re.escape(pattern).replace(r'\*', '.*')))
    return matchers


class RobotsConfigMixin:
    def setUp(self):
        IntegrationSetting.objects.filter(key='SITE_BASE_URL').delete()
        clear_config_cache()

    def tearDown(self):
        clear_config_cache()


@tag('core')
@override_settings(
    SITE_BASE_URL=PRODUCTION_URL,
    ALLOWED_HOSTS=['testserver', 'alias.example.test'],
)
class ProductionRobotsResponseTest(RobotsConfigMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        site, _created = Site.objects.get_or_create(pk=1)
        site.domain = 'example.com'
        site.name = 'Stale Site row'
        site.save(update_fields=['domain', 'name'])

    def test_direct_plain_text_contract_and_directive_cardinality(self):
        response = self.client.get('/robots.txt')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/plain; charset=utf-8')
        self.assertEqual(response.content.decode(), PRODUCTION_BODY)
        self.assertIs(response.resolver_match.func, robots_txt)
        self.assertEqual(response.content.decode().count('User-agent:'), 1)
        self.assertEqual(response.content.decode().count('Allow:'), 1)
        self.assertEqual(response.content.decode().count('Sitemap:'), 1)
        self.assertEqual(response.content.decode().count('Disallow:'), 20)
        self.assertNotIn('X-Robots-Tag', response)
        self.assertEqual(response['Cache-Control'], 'no-store, max-age=0')
        self.assertEqual(response['Pragma'], 'no-cache')

    def test_only_exact_page_parameters_on_measured_workshop_details_are_blocked(self):
        response = self.client.get('/robots.txt')
        matchers = _disallow_matchers(response.content.decode())
        cases = {
            '?page=2': True,
            '?ref=x&page=2': True,
            '?page=': True,
            '?ref=x&page=': True,
            '': False,
            '/?page=2': False,
            '-extra?page=2': False,
            '/video?page=2': False,
            '/video?t=60': False,
            '/intro?page=2': False,
            '?per_page=2': False,
            '?homepage=2': False,
            '?ref=page=2': False,
            '?ref=x&per_page=2': False,
        }
        for path in MEASURED_WORKSHOP_PATHS:
            for suffix, disallowed in cases.items():
                target = f'{path}{suffix}'
                with self.subTest(target=target):
                    self.assertEqual(any(rule.match(target) for rule in matchers), disallowed)

    def test_workshop_and_listing_crawl_decisions_outside_the_measured_paths(self):
        response = self.client.get('/robots.txt')
        matchers = _disallow_matchers(response.content.decode())
        cases = {
            '/workshops/another-workshop?page=2': False,
            '/workshops?page=2': False,
            '/workshops/catalog?page=2': False,
            '/events?page=2': False,
            '/events?filter=past&page=2': True,
            '/workshops/catalog?tag=agents': True,
            '/workshops/catalog?topic=agents': True,
            '/courses?page=2': True,
            '/courses?tag=agents': True,
        }
        for target, disallowed in cases.items():
            with self.subTest(target=target):
                self.assertEqual(any(rule.match(target) for rule in matchers), disallowed)

    def test_request_host_scheme_and_site_row_cannot_change_sitemap(self):
        response = self.client.get(
            '/robots.txt',
            secure=False,
            HTTP_HOST='alias.example.test',
        )

        self.assertEqual(response.content.decode(), PRODUCTION_BODY)
        self.assertNotContains(response, 'alias.example.test')
        self.assertNotContains(response, 'example.com')

    def test_runtime_canonical_override_is_used_without_double_slash(self):
        first = self.client.get('/robots.txt')
        self.assertEqual(first.content.decode(), PRODUCTION_BODY)

        IntegrationSetting.objects.create(
            key='SITE_BASE_URL',
            value='https://runtime-canonical.test/',
            group='site',
        )
        clear_config_cache()

        second = self.client.get('/robots.txt')
        self.assertEqual(
            second.content.decode(),
            PRODUCTION_BODY.replace(
                'https://aishippinglabs.com/sitemap.xml',
                'https://runtime-canonical.test/sitemap.xml',
            ),
        )
        self.assertNotContains(second, 'runtime-canonical.test//sitemap.xml')
        self.assertEqual(second['Cache-Control'], 'no-store, max-age=0')


@tag('core')
@override_settings(SITE_BASE_URL='https://dev.aishippinglabs.com')
class DevRobotsResponseTest(RobotsConfigMixin, TestCase):
    def test_dev_allows_crawling_omits_sitemap_and_retains_noindex_header(self):
        response = self.client.get('/robots.txt')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/plain; charset=utf-8')
        self.assertEqual(response.content.decode(), NON_PRODUCTION_BODY)
        self.assertNotIn('Disallow:', response.content.decode())
        self.assertNotIn('Sitemap:', response.content.decode())
        self.assertEqual(response['X-Robots-Tag'], NOINDEX_ROBOTS_DIRECTIVE)

    def test_crawl_targets_keep_status_body_and_environment_header(self):
        robots = self.client.get('/robots.txt')
        self.assertEqual(robots.content.decode(), NON_PRODUCTION_BODY)

        responses = (
            self.client.get('/'),
            self.client.get('/ping'),
            self.client.get('/account/'),
            self.client.get('/missing-robots-target-1380'),
        )
        self.assertEqual(
            [response.status_code for response in responses],
            [200, 200, 302, 404],
        )
        self.assertTrue(responses[1].content)
        for response in responses:
            self.assertEqual(response['X-Robots-Tag'], NOINDEX_ROBOTS_DIRECTIVE)


@tag('core')
@override_settings(
    SITE_BASE_URL=PRODUCTION_URL,
    ALLOWED_HOSTS=['testserver', 'dev.aishippinglabs.com'],
)
class DevHostRobotsResponseTest(RobotsConfigMixin, TestCase):
    """A dev-host request gets minimal robots with prod config (#1994).

    The shared Contabo container serves prod and dev hostnames with one
    configured production origin. Dev-host robots must stay minimal
    (no Disallow beyond Allow, no production Sitemap) and header-tagged
    noindex even though ``SITE_BASE_URL`` says production.
    """

    def test_dev_host_allows_crawling_without_production_sitemap(self):
        response = self.client.get('/robots.txt', HTTP_HOST='dev.aishippinglabs.com')

        self.assertEqual(response['Content-Type'], 'text/plain; charset=utf-8')
        self.assertEqual(response.content.decode(), NON_PRODUCTION_BODY)
        self.assertNotIn('Sitemap:', response.content.decode())
        self.assertNotContains(response, 'aishippinglabs.com')
        self.assertEqual(response['X-Robots-Tag'], NOINDEX_ROBOTS_DIRECTIVE)
        self.assertEqual(response['Cache-Control'], 'no-store, max-age=0')

    def test_prod_host_keeps_full_production_robots(self):
        response = self.client.get('/robots.txt', HTTP_HOST='testserver')

        self.assertEqual(response.content.decode(), PRODUCTION_BODY)


@tag('core')
@override_settings(SITE_BASE_URL='http://127.0.0.1:8000')
class LocalRobotsResponseTest(RobotsConfigMixin, TestCase):
    def test_local_allows_crawling_without_any_deployed_sitemap(self):
        response = self.client.get('/robots.txt')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode(), NON_PRODUCTION_BODY)
        self.assertNotIn('Sitemap:', response.content.decode())
        self.assertNotContains(response, 'aishippinglabs.com')
        self.assertNotIn('X-Robots-Tag', response)


@override_settings(
    SITE_BASE_URL=PRODUCTION_URL,
    IP_HASH_SALT='',
    Q_CLUSTER={'sync': True, 'orm': 'default', 'name': 'test', 'workers': 1},
)
class RobotsAnalyticsExclusionTest(RobotsConfigMixin, TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()

    def test_anonymous_crawler_request_does_not_create_campaign_visit(self):
        client = Client(HTTP_USER_AGENT='Mozilla/5.0 (crawler contract)')
        client.cookies['aslab_analytics_consent'] = 'granted'

        response = client.get(
            '/robots.txt?utm_source=search&utm_campaign=robots-audit',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(CampaignVisit.objects.count(), 0)
        self.assertFalse(response.cookies)


class RobotsSourceOwnershipTest(SimpleTestCase):
    def test_stale_static_copy_is_removed(self):
        project_root = Path(__file__).resolve().parent.parent
        self.assertFalse((project_root / 'static' / 'robots.txt').exists())
