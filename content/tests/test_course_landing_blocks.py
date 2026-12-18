"""Landing blocks on the public course page render from data, never a slug."""

import json
import re

from django.test import TestCase

from content.models import Course, Module, Unit
from content.models.course import CourseExtension

LANDING = {
    'tagline': 'Build one agent in seven days.',
    'duration': '7 days',
    'effort': '1 to 2 hours a day',
    'level': 'Basic Python',
    'audience': ['Python developers new to agents'],
    'outcomes': ['Search a repository'],
    'prerequisites': ['A laptop'],
    'prerequisites_note': 'The API cost is small.',
    'deliverables': ['A deployed web app'],
    'faq': [{
        'question': 'Why is it free?',
        'answer': 'It shows how we teach.',
        'answer_html': '<p>It shows how we teach.</p>',
    }],
    'module_summaries': {'day-1': 'Ingest and index the data.'},
}
BLOCK_TESTIDS = (
    'course-tagline', 'course-facts', 'course-audience', 'course-outcomes',
    'course-outline', 'course-prerequisites', 'course-deliverables',
    'course-faq', 'course-featured-testimonial',
)


def _course(slug, landing=None, **extra):
    course = Course.objects.create(
        title=slug.title(), slug=slug, status='published', required_level=0,
        description='Intro paragraph.', **extra,
    )
    module = Module.objects.create(
        course=course, title='Day 1: Ingest', slug='day-1', sort_order=1,
    )
    Unit.objects.create(module=module, title='Intro', slug='intro', sort_order=1)
    if landing is not None:
        CourseExtension.objects.update_or_create(
            course=course, defaults={'landing': landing},
        )
    return course


class CourseLandingBlocksTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.filled = _course('filled', LANDING, testimonials=[
            {'quote': 'Smooth intro.', 'name': 'Ann'},
            {'quote': 'Very practical.', 'name': 'Bob'},
        ])
        cls.plain = _course('plain', testimonials=[
            {'quote': 'Only quote.', 'name': 'Cid'},
        ])

    def test_filled_course_renders_every_block(self):
        response = self.client.get('/courses/filled')

        for testid in BLOCK_TESTIDS:
            with self.subTest(testid=testid):
                self.assertContains(response, f'data-testid="{testid}"')
        self.assertContains(response, 'Build one agent in seven days.')
        self.assertContains(response, 'Ingest and index the data.')
        self.assertContains(response, 'The API cost is small.')

    def test_course_without_landing_renders_no_block(self):
        response = self.client.get('/courses/plain')

        for testid in BLOCK_TESTIDS:
            with self.subTest(testid=testid):
                self.assertNotContains(response, f'data-testid="{testid}"')
        self.assertContains(response, 'Intro paragraph.')
        self.assertContains(response, 'data-testid="testimonial-card"', count=1)

    def test_featured_quote_is_not_repeated_in_the_grid(self):
        response = self.client.get('/courses/filled')

        self.assertContains(response, 'Smooth intro.', count=1)
        self.assertContains(response, 'data-testid="testimonial-card"', count=1)

    def test_facts_strip_adds_derived_price(self):
        response = self.client.get('/courses/filled')
        facts = dict(
            (fact['label'], fact['value'])
            for fact in response.context['landing_facts']
        )

        self.assertEqual(facts['Duration'], '7 days')
        self.assertEqual(facts['Price'], 'Free')

    def test_anonymous_visitor_gets_hero_cta_before_description(self):
        response = self.client.get('/courses/filled')
        html = response.content.decode()

        self.assertContains(response, 'data-testid="course-hero-cta"', count=1)
        self.assertIn('/accounts/register/?next=%2Fcourses%2Ffilled', html)
        self.assertLess(
            html.index('data-testid="course-hero-cta"'),
            html.index('data-testid="course-description"'),
        )

    def test_blocks_follow_the_agreed_order(self):
        html = self.client.get('/courses/filled').content.decode()
        order = (
            'course-hero', 'course-facts', 'course-featured-testimonial',
            'course-description', 'course-outcomes', 'course-outline',
            'course-prerequisites', 'course-deliverables',
            'course-testimonials', 'course-faq', 'id="syllabus"',
            'course-final-cta',
        )
        positions = []
        for marker in order:
            positions.append(html.index(marker))

        self.assertEqual(positions, sorted(positions))

    def test_meta_description_uses_the_tagline(self):
        response = self.client.get('/courses/filled')

        self.assertContains(
            response,
            '<meta name="description" content="Build one agent in seven days.">',
            html=False,
        )

    def test_faq_emits_faqpage_structured_data(self):
        html = self.client.get('/courses/filled').content.decode()
        blocks = re.findall(
            r'<script type="application/ld\+json">(.*?)</script>', html, re.S,
        )
        parsed = []
        for block in blocks:
            parsed.append(json.loads(block))
        by_type = dict((data['@type'], data) for data in parsed)

        question = by_type['FAQPage']['mainEntity'][0]
        self.assertEqual(question['name'], 'Why is it free?')
        self.assertEqual(
            question['acceptedAnswer']['text'], 'It shows how we teach.',
        )
        self.assertEqual(by_type['Course']['educationalLevel'], 'Basic Python')

    def test_plain_course_has_no_faq_structured_data(self):
        response = self.client.get('/courses/plain')

        self.assertNotContains(response, 'FAQPage')

    def test_learner_with_access_gets_enrollment_card_not_hero_cta(self):
        from django.contrib.auth import get_user_model

        user = get_user_model().objects.create_user(
            email='member@example.com', password='password123',
            email_verified=True,
        )
        self.client.force_login(user)

        response = self.client.get('/courses/filled?view=overview')

        self.assertNotContains(response, 'data-testid="course-hero-cta"')
        self.assertContains(response, 'data-testid="enrollment-cta"')
        self.assertEqual(response.context['landing_steps'], [])
