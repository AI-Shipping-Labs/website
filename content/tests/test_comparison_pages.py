import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

from django.test import TestCase, override_settings
from django.test.html import Element, parse_html

SITE_URL = 'https://aishippinglabs.com'
MAVEN_URL = 'https://maven.com/alexey-grigorev/from-rag-to-agents'
BUILDCAMP_PATH = '/buildcamp/vs-alternatives'
AI_HERO_PATH = '/ai-hero-comparison'
PAGE_FACTS = (
    (BUILDCAMP_PATH, 'AI Engineering Buildcamp vs Alternatives', 6, 5, 'Maven', MAVEN_URL),
    (AI_HERO_PATH, 'AI Hero vs Alternatives: Where to Start in AI', 7, 4,
     'course page', f'{SITE_URL}/courses/aihero'),
)


def _elements_named(element, name):
    if element.name == name:
        yield element
    for child in element.children:
        if isinstance(child, Element):
            yield from _elements_named(child, name)


def _outbound_links(document):
    for anchor in _elements_named(document, 'a'):
        destination = dict(anchor.attributes).get('href', '')
        host = urlsplit(destination).hostname
        if host and host != 'aishippinglabs.com':
            yield destination


@override_settings(SITE_BASE_URL=SITE_URL, SOCIAL_YOUTUBE_URL='https://www.youtube.com/@example')
class ComparisonPagesTest(TestCase):
    def test_comparison_pages_show_semantic_tables_and_only_approved_links(self):
        for path, title, rows, columns, label, href in PAGE_FACTS:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertContains(
                    response, f'<link rel="canonical" href="{SITE_URL}{path}">', count=1, html=True,
                )
                document = parse_html(response.text)
                article, = _elements_named(document, 'article')
                heading, = _elements_named(article, 'h1')
                self.assertEqual(heading.children, [title])
                self.assertInHTML('<blockquote><p>Last updated: 29 December 2026</p></blockquote>', str(article))

                table, = _elements_named(article, 'table')
                self.assertEqual(len(list(_elements_named(table, 'th'))), columns)
                self.assertEqual(len(list(_elements_named(table, 'td'))), rows * columns)
                self.assertFalse(list(_elements_named(table, 'a')))

                approved_link, = _elements_named(article, 'a')
                self.assertEqual(approved_link.children, [label])
                self.assertEqual(dict(approved_link.attributes)['href'], href)
                expected_links = []
                if path == BUILDCAMP_PATH:
                    expected_links = [MAVEN_URL]
                self.assertEqual(list(_outbound_links(document)), expected_links)

    def test_datacamp_price_is_an_em_dash(self):
        response = self.client.get(AI_HERO_PATH)
        document = parse_html(response.text)
        table, = _elements_named(document, 'table')
        body, = _elements_named(table, 'tbody')
        row = body.children[-1]
        self.assertEqual(row.children[0].children, ['DataCamp: Associate AI Engineer for Developers'])
        self.assertEqual(row.children[1].children, ['—'])

    def test_public_sitemap_includes_both_comparison_pages(self):
        response = self.client.get('/sitemap.xml')
        self.assertEqual(response.status_code, 200)
        locations = ET.fromstring(response.content).findall('.//{*}loc')
        urls = [location.text for location in locations]
        self.assertEqual(urls.count(f'{SITE_URL}{BUILDCAMP_PATH}'), 1)
        self.assertEqual(urls.count(f'{SITE_URL}{AI_HERO_PATH}'), 1)
