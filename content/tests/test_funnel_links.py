"""Anonymous visitors can follow the course funnel and related learning links."""

import re
from datetime import date

from django.test import TestCase

from content.models import Course, Workshop

BUILDCAMP_PATH = '/courses/ai-buildcamp'
PRODUCT_SHIPPING_PATH = '/courses/product-shipping-with-ai'
ZOOMCAMP_URL = 'https://datatalks.club/courses/llm-zoomcamp'
ZOOMCAMP_LABEL = 'LLM Zoomcamp, the free course'


class FunnelLinksTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        for slug in ('ai-buildcamp', 'aihero', 'python'):
            Course.objects.create(title=slug, slug=slug, status='published')
        for slug, tags in (
            ('rag-workshop', ['rag']),
            ('agents-workshop', ['ai-agents']),
            ('vector-search-sqlite', []),
            ('career-workshop', ['careers']),
        ):
            Workshop.objects.create(
                title=slug, slug=slug, status='published', tags=tags,
                date=date(2026, 12, 1),
            )

    def assert_anchor(self, html, url, label):
        self.assertRegex(html, rf'<a\b[^>]*href="{re.escape(url)}"[^>]*>\s*{re.escape(label)}\s*</a>')

    def test_homepage_features_both_courses_directly_under_the_hero(self):
        html = self.client.get('/').text
        section = re.search(r'<section id="featured-courses"[^>]*>(.*?)</section>', html, re.S)
        self.assertIsNotNone(section)
        self.assertLess(html.index('data-testid="home-hero-tiers-cta"'), section.start())
        self.assertLess(section.end(), html.index('id="about"'))
        self.assert_anchor(section[1], BUILDCAMP_PATH, 'AI Engineering Buildcamp: from RAG to agents')
        self.assert_anchor(section[1], PRODUCT_SHIPPING_PATH, 'Product Shipping with AI')

    def test_homepage_description_describes_free_open_membership(self):
        html = self.client.get('/').text
        self.assertRegex(html, r'<meta name="description" content="[^"]*an open community, free to join[^"]*">')

    def test_course_catalog_has_a_product_shipping_card(self):
        html = self.client.get('/courses').text
        card = re.search(r'<article[^>]*data-testid="product-shipping-catalog-card"[^>]*>(.*?)</article>', html, re.S)
        self.assertIsNotNone(card)
        self.assert_anchor(card[1], PRODUCT_SHIPPING_PATH, 'Product Shipping with AI')

    def test_ai_hero_closes_with_a_link_to_the_buildcamp_landing_page(self):
        html = self.client.get('/courses/aihero').text
        section = re.search(r'<section[^>]*aria-labelledby="aihero-buildcamp-heading"[^>]*>(.*?)</section>', html, re.S)
        self.assertIsNotNone(section)
        self.assert_anchor(section[1], BUILDCAMP_PATH, 'AI Engineering Buildcamp: the full cohort')

    def test_relevant_course_and_workshop_landings_link_to_zoomcamp(self):
        for path in (
            '/courses/aihero', '/courses/ai-buildcamp',
            '/workshops/rag-workshop', '/workshops/agents-workshop', '/workshops/vector-search-sqlite',
        ):
            with self.subTest(path=path):
                self.assert_anchor(self.client.get(path).text, ZOOMCAMP_URL, ZOOMCAMP_LABEL)

        for path in ('/courses/python', '/workshops/career-workshop'):
            with self.subTest(path=path):
                self.assertNotContains(self.client.get(path), ZOOMCAMP_URL)
