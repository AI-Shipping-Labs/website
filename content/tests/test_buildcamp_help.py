import re
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

from django.test import TestCase, override_settings
from django.test.html import parse_html

MAVEN_URL = 'https://maven.com/alexey-grigorev/from-rag-to-agents'
MAVEN_LINK = f'<a href="{MAVEN_URL}" rel="noopener" target="_blank">'
UPDATE_NOTE = '<blockquote><p>Last updated: 29 December 2026</p></blockquote>'
PAGES = {
    'price': (
        'Buildcamp price',
        'Cohort 5 of the AI Engineering Buildcamp costs $1,799.',
        f'You enrol on {MAVEN_LINK}Maven</a>.',
    ),
    'dates': (
        'Cohort 5 dates',
        'Cohort 5 runs from 25 January to 15 March 2027.',
        'The 8 sessions run live on Mondays at 17:00 Berlin.',
    ),
    'format': (
        'Buildcamp format',
        'Cohort 5 of the Buildcamp runs as a live cohort, not as a self-paced course.',
        'The 8 sessions run live on Mondays at 17:00 Berlin. '
        'You build the course projects during the cohort and submit a capstone project at the end.',
    ),
    'prerequisites': (
        'Buildcamp prerequisites',
        "The Buildcamp doesn't require prior AI experience.",
        'During the cohort you build the course projects and submit a capstone project at the end.',
    ),
    'enrolment': (
        'Enrolment',
        'Enrolment for the AI Engineering Buildcamp is on Maven.',
        f'Enrol on the course page: {MAVEN_LINK}AI Engineering Buildcamp: From RAG to Agents</a>',
    ),
}


@override_settings(SITE_BASE_URL='https://aishippinglabs.com')
class BuildcampHelpTest(TestCase):
    def test_public_pages_render_approved_copy_in_order(self):
        for slug, (title, answer, follow_up) in PAGES.items():
            with self.subTest(slug=slug):
                path = f'/buildcamp/{slug}'
                response = self.client.get(path)
                self.assertContains(response, f'<title>{title} | AI Shipping Labs</title>', html=True)
                self.assertContains(
                    response,
                    f'<link rel="canonical" href="https://aishippinglabs.com{path}">',
                    count=1,
                    html=True,
                )
                article_html = re.search(r'<article\b[^>]*>.*?</article>', response.text, re.S)
                self.assertIsNotNone(article_html)
                heading, prose = parse_html(article_html[0]).children
                self.assertEqual(heading.name, 'h1')
                self.assertEqual(heading.children, [title])

                expected_body = f'<p>{answer}<br>{follow_up}</p>'
                if slug == 'enrolment':
                    expected_body += '<p>Cohort 5 runs from 25 January to 15 March 2027 and costs $1,799.</p>'
                expected_body += UPDATE_NOTE
                self.assertHTMLEqual(''.join(map(str, prose.children)), expected_body)

    def test_public_sitemap_includes_the_five_buildcamp_paths(self):
        response = self.client.get('/sitemap.xml')
        self.assertContains(response, '<urlset')
        paths = []
        for location in ET.fromstring(response.content).findall('.//{*}loc'):
            path = urlsplit(location.text).path
            if path.startswith('/buildcamp/'):
                paths.append(path)
        self.assertCountEqual(paths, [f'/buildcamp/{slug}' for slug in PAGES])
