"""Targeted tests for P0 landing SEO, AEO, sitemap, and head fixes."""

import json
import re
import xml.etree.ElementTree as ET
from datetime import date
from html.parser import HTMLParser
from urllib.parse import urlsplit

from django.conf import settings
from django.test import TestCase, override_settings

from content.models import Article
from integrations.config import (
    clear_config_cache,
    delete_package_override,
    set_package_override,
)

SITE_URL = 'https://aishippinglabs.com'


class _HeadParser(HTMLParser):
    """Minimal HTML head parser for canonical, meta, and script tags."""

    def __init__(self):
        super().__init__()
        self.canonicals = []
        self.meta = {}
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == 'link' and attributes.get('rel') == 'canonical':
            self.canonicals.append(attributes.get('href', ''))
        if tag == 'meta':
            key = attributes.get('property') or attributes.get('name')
            if key:
                self.meta.setdefault(key, []).append(
                    attributes.get('content', ''),
                )
        if tag == 'script':
            self.scripts.append(attributes)


def _parse_head(response):
    parser = _HeadParser()
    parser.feed(response.content.decode())
    return parser


def _extract_jsonld(html):
    blocks = re.findall(
        r'<script type="application/ld\+json">\s*(.*?)\s*</script>',
        html,
        re.DOTALL,
    )
    return [json.loads(block) for block in blocks]


def _find_organization_jsonld(html):
    nodes = []
    for node in _extract_jsonld(html):
        if node.get('@type') == 'Organization':
            nodes.append(node)
    return nodes


def _find_lucide_scripts(head):
    scripts = []
    for attrs in head.scripts:
        if 'js/vendor/lucide.min.js' in attrs.get('src', ''):
            scripts.append(attrs)
    return scripts


def _sitemap_paths(response):
    root = ET.fromstring(response.content)
    paths = set()
    for url_el in root.findall('.//{*}url'):
        loc = url_el.find('{*}loc')
        if loc is not None and loc.text:
            paths.add(urlsplit(loc.text).path)
    return paths


@override_settings(SITE_BASE_URL=SITE_URL)
class SiteDescriptionConfigTest(TestCase):
    """SITE_DESCRIPTION uses factual copy and supports Studio DB overrides."""

    def tearDown(self):
        delete_package_override('SITE_DESCRIPTION')
        clear_config_cache()

    def test_default_site_description_is_factual_and_rendered_on_homepage(self):
        self.assertNotIn('invite-only', settings.SITE_DESCRIPTION.lower())
        response = self.client.get('/')
        head = _parse_head(response)
        self.assertEqual(head.meta.get('description'), [settings.SITE_DESCRIPTION])
        self.assertEqual(head.meta.get('og:description'), [settings.SITE_DESCRIPTION])
        self.assertEqual(
            head.meta.get('twitter:description'),
            [settings.SITE_DESCRIPTION],
        )
        org_nodes = _find_organization_jsonld(response.content.decode())
        self.assertEqual(len(org_nodes), 1)
        self.assertEqual(org_nodes[0]['description'], settings.SITE_DESCRIPTION)

    def test_site_description_override_propagates_to_meta_and_jsonld(self):
        custom = 'Custom Studio site description for AI Shipping Labs.'
        set_package_override('SITE_DESCRIPTION', custom, actor_ref='test:seo')
        clear_config_cache()

        response = self.client.get('/')
        head = _parse_head(response)
        self.assertEqual(head.meta.get('description'), [custom])
        self.assertEqual(head.meta.get('og:description'), [custom])
        self.assertEqual(head.meta.get('twitter:description'), [custom])
        org_nodes = _find_organization_jsonld(response.content.decode())
        self.assertEqual(org_nodes[0]['description'], custom)


@override_settings(SITE_BASE_URL=SITE_URL)
class DefaultCanonicalUrlTest(TestCase):
    """Pages without explicit canonical overrides emit self-referencing URLs."""

    @classmethod
    def setUpTestData(cls):
        Article.objects.create(
            title='Tagged Canonical Article',
            slug='tagged-canonical-article',
            date=date(2026, 6, 1),
            published=True,
            required_level=0,
            tags=['ai-agents'],
        )

    def test_homepage_canonical_remains_bare_origin(self):
        response = self.client.get('/')
        head = _parse_head(response)
        self.assertEqual(head.canonicals, [SITE_URL])
        self.assertEqual(head.meta.get('og:url'), [SITE_URL])

    def test_fallback_pages_emit_self_referencing_canonical_and_og_url(self):
        routes = (
            '/sprints',
            '/faq',
            '/books',
            '/interview',
            '/tags/ai-agents',
        )
        for path in routes:
            with self.subTest(path=path):
                response = self.client.get(path)
                head = _parse_head(response)
                expected = f'{SITE_URL}{path}'
                self.assertEqual(head.canonicals, [expected])
                self.assertEqual(head.meta.get('og:url'), [expected])


@override_settings(SITE_BASE_URL=SITE_URL)
class StaticViewSitemapP0Test(TestCase):
    """StaticViewSitemap includes key public pages and omits deprecated ones."""

    def test_sitemap_includes_membership_sprints_faq_and_books(self):
        response = self.client.get('/sitemap.xml')
        paths = _sitemap_paths(response)
        for expected in ('/membership', '/sprints', '/faq', '/books'):
            with self.subTest(path=expected):
                self.assertIn(expected, paths)

    def test_sitemap_excludes_deprecated_projects_and_resources_listings(self):
        response = self.client.get('/sitemap.xml')
        paths = _sitemap_paths(response)
        self.assertNotIn('/projects', paths)
        self.assertNotIn('/resources', paths)


@override_settings(SITE_BASE_URL=SITE_URL)
class DeferredLucideHeadTest(TestCase):
    """Lucide is served locally, pinned, and deferred without render-blocking."""

    def test_homepage_loads_deferred_local_lucide_bundle(self):
        response = self.client.get('/')
        html = response.content.decode()
        self.assertNotIn('unpkg.com/lucide', html)
        head = _parse_head(response)
        lucide_scripts = _find_lucide_scripts(head)
        self.assertEqual(len(lucide_scripts), 1)
        self.assertIn('defer', lucide_scripts[0])
