import re
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit

from django.test import TestCase, override_settings
from django.test.html import parse_html

PROGRAMME_PATH = '/docs/ai-buildcamp'
PUBLIC_URL = f'https://aishippinglabs.com{PROGRAMME_PATH}'
MODULES = (
    'LLMs, RAG and Search',
    'Agentic Flows',
    'Monitoring and Observability',
    'Evaluation',
    'Deployment',
)
SESSION_DATES = (
    '25 January', '1 February', '8 February', '15 February',
    '22 February', '1 March', '8 March', '15 March',
)


@override_settings(SITE_BASE_URL='https://aishippinglabs.com')
class BuildcampProgrammeTest(TestCase):
    def test_programme_and_setup_are_public_at_the_canonical_docs_path(self):
        response = self.client.get(PROGRAMME_PATH)

        self.assertContains(response, f'<link rel="canonical" href="{PUBLIC_URL}">', count=1, html=True)
        article_html = re.search(r'<article\b[^>]*>.*?</article>', response.text, re.S)
        self.assertIsNotNone(article_html)
        heading, prose = parse_html(article_html[0]).children
        self.assertEqual((heading.name, heading.children), ('h1', ['AI Engineering Buildcamp programme and setup']))
        headings = []
        for element in prose.children:
            if element.name in ('h2', 'h3'):
                headings.append(element.children[0])
        self.assertEqual(
            headings,
            ['Programme', *MODULES, 'Capstone project', 'Live session schedule', 'Before the first session'],
        )
        self.assertHTMLEqual(
            str(prose.children[0]),
            '<p>Cohort 5 runs from 25 January to 15 March 2027 and costs $1,799.<br>'
            'The cohort has 8 live sessions with Alexey Grigorev on Mondays at 17:00 Berlin time.</p>',
        )
        self.assertIn('Incident &amp; Playbook Assistant', str(prose))
        dates = ''.join(f'<li>{date}</li>' for date in SESSION_DATES)
        self.assertContains(response, f'<ol>{dates}</ol>', html=True)
        self.assertContains(response, '<p>You do not need prior AI experience to take the Buildcamp.</p>', html=True)
        self.assertContains(
            response,
            '<a href="https://maven.com/alexey-grigorev/from-rag-to-agents" '
            'rel="noopener" target="_blank">Maven</a>',
            html=True,
        )

    def test_sitemap_includes_the_canonical_docs_path(self):
        response = self.client.get('/sitemap.xml')

        self.assertContains(response, '<urlset')
        locations = ET.fromstring(response.content).findall('.//{*}loc')
        paths = [urlsplit(location.text).path for location in locations]
        self.assertEqual(paths.count(PROGRAMME_PATH), 1)
