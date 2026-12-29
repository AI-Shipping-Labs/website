import re
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

from django.test import TestCase, override_settings

BUILDCAMP_CODES = 'b01 b02 b03 b05 b06 b07 b08 b10 b11 b12 b13 b14 b15 b19 b22'.split()
PRODUCT_SHIPPING_CODES = 'ps02 ps03 ps05 ps07 ps09'.split()
QUESTION_PATHS = [f'/qa/{code}/' for code in BUILDCAMP_CODES + PRODUCT_SHIPPING_CODES]


@override_settings(SITE_BASE_URL='https://aishippinglabs.com')
class QAHubTest(TestCase):
    def test_index_links_to_every_question_in_panel_order(self):
        response = self.client.get('/qa/')
        main = response.text.split('<main', 1)[1].split('</main>', 1)[0]
        sections = re.findall(r'<section\b[^>]*>(.*?)</section>', main, re.S)
        paths = [re.findall(r'href="(/qa/[^"]+)"', section) for section in sections]
        self.assertEqual(paths, [QUESTION_PATHS[:15], QUESTION_PATHS[15:]])
        self.assertIn(
            'Which cohort-based AI engineering course has live sessions and a capstone project?',
            sections[0],
        )

    def test_pointer_preserves_opening_and_links_to_format_and_maven(self):
        response = self.client.get('/qa/b03/')
        self.assertContains(response, '<link rel="canonical" href="https://aishippinglabs.com/qa/b03/">', html=True)
        self.assertContains(
            response,
            '<p>Take the <a href="https://maven.com/alexey-grigorev/from-rag-to-agents" '
            'rel="noopener" target="_blank">AI Engineering Buildcamp: From RAG to Agents</a>.'
            "<br>It's a live cohort with 8 live sessions and a capstone project at the end.</p>",
            html=True,
        )
        self.assertContains(response, '<a href="/buildcamp/format">Buildcamp format</a>', html=True)
        self.assertContains(response, '<blockquote><p>Last updated: 29 December 2026</p></blockquote>', html=True)

    def test_sitemap_includes_the_canonical_hub_paths(self):
        response = self.client.get('/sitemap.xml')
        locations = ET.fromstring(response.content).findall('.//{*}loc')
        paths = []
        for location in locations:
            path = urlsplit(location.text).path
            if path.startswith('/qa'):
                paths.append(path)
        self.assertCountEqual(paths, ['/qa/', *QUESTION_PATHS])

    def test_all_buildcamp_help_pages_link_to_the_hub(self):
        for slug in ('price', 'dates', 'format', 'prerequisites', 'enrolment'):
            with self.subTest(slug=slug):
                response = self.client.get(f'/buildcamp/{slug}')
                self.assertContains(response, '<a href="/qa/">Course Q&amp;A</a>', html=True)
