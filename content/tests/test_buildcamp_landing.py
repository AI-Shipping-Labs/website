"""Public URLs for the synced Buildcamp landing."""

import json
import re
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree

from django.test import TestCase, override_settings

from content.access import LEVEL_BASIC
from content.models import Course

SITE_URL = 'https://aishippinglabs.com'
CANONICAL_PATH = '/ai-buildcamp'
CATALOG_PATH = '/courses/ai-buildcamp'
ENROLL_URL = 'https://maven.com/alexey-grigorev/from-rag-to-agents'
OFFER_COPY = 'The current cohort builds and presents a capstone project.'


@override_settings(SITE_BASE_URL=SITE_URL, ALLOWED_HOSTS=['aishippinglabs.com'])
class BuildcampLandingTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        Course.objects.create(
            slug='ai-buildcamp', title='AI Engineering Buildcamp',
            status='published', description=OFFER_COPY, required_level=LEVEL_BASIC,
            access_mode='entitlement', enroll_url=ENROLL_URL,
        )
        Course.objects.create(slug='intro', title='Intro to Python', status='published')

    def get_public(self, path):
        return self.client.get(path, secure=True, HTTP_HOST='aishippinglabs.com')

    def test_both_paths_serve_the_database_offer_and_maven_enrollment(self):
        for path in (CANONICAL_PATH, CATALOG_PATH):
            with self.subTest(path=path):
                response = self.get_public(path)
                self.assertContains(response, 'data-testid="course-description"', count=1)
                description = re.search(r'data-testid="course-description">(.*?)</div>', response.text, re.S)
                self.assertIsNotNone(description)
                self.assertIn(f'<p>{OFFER_COPY}</p>', description[1])
                cta = re.search(r'<a\b[^>]+data-testid="course-hero-cta"[^>]*>', response.text)
                self.assertIsNotNone(cta)
                self.assertIn(f'href="{ENROLL_URL}"', cta[0])

    def test_both_paths_identify_the_depth_one_page_in_metadata(self):
        canonical_url = f'{SITE_URL}{CANONICAL_PATH}'
        for path in (CANONICAL_PATH, CATALOG_PATH):
            with self.subTest(path=path):
                response = self.get_public(path)
                self.assertContains(response, 'rel="canonical"', count=1)
                self.assertContains(response, f'<link rel="canonical" href="{canonical_url}">', html=True)
                self.assertContains(response, f'<meta property="og:url" content="{canonical_url}">', html=True)
                blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', response.text, re.S)
                nodes = [json.loads(block) for block in blocks]
                self.assertEqual(
                    [node['url'] for node in nodes if node.get('@type') == 'Course'],
                    [canonical_url],
                )

    def test_depth_one_path_is_indexable(self):
        response = self.get_public(CANONICAL_PATH)
        self.assertNotContains(response, '<meta name="robots" content="noindex', status_code=200)
        self.assertNotIn('noindex', response.headers.get('X-Robots-Tag', '').lower())
        robots = self.get_public('/robots.txt')
        self.assertContains(robots, f'Sitemap: {SITE_URL}/sitemap.xml')
        rules = RobotFileParser()
        rules.parse(robots.text.splitlines())
        self.assertTrue(rules.can_fetch('*', f'{SITE_URL}{CANONICAL_PATH}'))

    def test_sitemap_lists_only_the_canonical_buildcamp_landing(self):
        response = self.get_public('/sitemap.xml')
        self.assertContains(response, '<urlset')
        root = ElementTree.fromstring(response.content)
        locations = [loc.text for loc in root.findall('.//{*}loc')]
        self.assertEqual(locations.count(f'{SITE_URL}{CANONICAL_PATH}'), 1)
        self.assertNotIn(f'{SITE_URL}{CATALOG_PATH}', locations)
        self.assertIn(f'{SITE_URL}/courses/intro', locations)
