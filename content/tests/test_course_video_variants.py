"""Direct course variants and their existing enrollment journeys."""

import re
from html import unescape
from urllib.parse import parse_qs, urlsplit

from allauth.socialaccount.models import SocialApp
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings

from analytics.models import CampaignVisit
from analytics.tests.test_middleware import SYNC_Q_CLUSTER, make_browser_client
from content.access import LEVEL_MAIN
from content.models import Course, Enrollment

BUILDCAMP_PATH = '/courses/ai-buildcamp'
AIHERO_PATH = '/courses/aihero'
MAVEN_EDITORIAL = 'https://maven.com/alexey-grigorev/from-rag-to-agents'
MAVEN_ENROLLMENT = f'{MAVEN_EDITORIAL}/self-paced/join?seats=1&coupon=#enroll'


def _action(response, testid):
    match = re.search(r'<a href="([^"]*)"[^>]*data-testid="' + re.escape(testid) + '"', response.content.decode())
    assert match, f'No anchor with data-testid={testid}'
    return unescape(match[1])


def _editorial_action(response):
    match = re.search(r'Enrolment: on Maven, <a href="([^"]*)"[^>]*>([^<]*)</a>', response.content.decode())
    assert match, 'No editorial enrollment link'
    return unescape(match[1]), match[2]


@override_settings(Q_CLUSTER=SYNC_Q_CLUSTER)
class CourseVideoVariantTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.buildcamp = Course.objects.create(
            slug='ai-buildcamp', title='AI Engineering Buildcamp', status='published',
            required_level=LEVEL_MAIN, access_mode='entitlement', program_label='Maven', enroll_url=MAVEN_ENROLLMENT,
            description=(
                'Cohort 5 starts 25 January 2027.\n\n'
                f'- Enrolment: on Maven, [{MAVEN_EDITORIAL}]({MAVEN_EDITORIAL})\n'
            ),
        )
        cls.aihero = Course.objects.create(slug='aihero', title='AI Hero', status='published')
        for provider in ('google', 'github'):
            SocialApp.objects.create(provider=provider, name=provider, client_id=f'test-{provider}')
        cls.learner = get_user_model().objects.create_user(email='learner@example.com', email_verified=True)

    def setUp(self):
        cache.clear()

    def test_only_the_direct_variants_have_empty_hero_slots_and_noindex(self):
        for path, slot in ((BUILDCAMP_PATH, 'buildcamp-hero'), (AIHERO_PATH, 'aihero-hero')):
            with self.subTest(path=path):
                variant = self.client.get(f'{path}/video-b')
                control = self.client.get(path)
                self.assertEqual(variant.headers['X-Robots-Tag'], 'noindex')
                self.assertContains(variant, '<meta name="robots" content="noindex">', html=True)
                self.assertNotContains(control, '<meta name="robots" content="noindex">', html=True)
                self.assertNotContains(control, 'data-video-slot')
                html = variant.content.decode()
                match = re.search(rf'<div id="{slot}" data-video-slot="{slot}" class="[^"]+"></div>', html)
                self.assertIsNotNone(match)
                self.assertLess(match.start(), html.index('data-testid="course-hero-cta"'))

    def test_variant_links_are_absent_from_catalog_and_sitemap(self):
        for path, buildcamp_landing in (('/courses', BUILDCAMP_PATH), ('/sitemap.xml', '/ai-buildcamp')):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertContains(response, buildcamp_landing)
                self.assertContains(response, AIHERO_PATH)
                self.assertNotContains(response, '/video-b')
        self.assertEqual(self.client.get('/courses/product-shipping-with-ai/video-b').status_code, 404)

    def test_buildcamp_ctas_follow_published_maven_urls_and_record_clicks(self):
        browser = make_browser_client()
        variant = browser.get(f'{BUILDCAMP_PATH}/video-b?utm_campaign=buildcamp_video_b')
        control = self.client.get(BUILDCAMP_PATH)
        for testid in ('course-hero-cta', 'course-gated-cta-button'):
            with self.subTest(testid=testid):
                self.assertEqual(_action(control, testid), MAVEN_ENROLLMENT)
                click = browser.get(_action(variant, testid))
                self.assertRedirects(
                    click, f'{MAVEN_EDITORIAL}/self-paced/join?seats=1&coupon=&utm_campaign=buildcamp_video_b#enroll',
                    fetch_redirect_response=False,
                )
                self.assertIn('no-store', click.headers['Cache-Control'])

        self.assertEqual(_editorial_action(control), (MAVEN_EDITORIAL, MAVEN_EDITORIAL))
        editorial_url, displayed_url = _editorial_action(variant)
        self.assertEqual(displayed_url, MAVEN_EDITORIAL)
        self.assertRedirects(
            browser.get(editorial_url), f'{MAVEN_EDITORIAL}?utm_campaign=buildcamp_video_b',
            fetch_redirect_response=False,
        )
        visits = CampaignVisit.objects.filter(utm_campaign='buildcamp_video_b')
        self.assertEqual(visits.filter(path=f'{BUILDCAMP_PATH}/video-b', utm_content='').count(), 1)
        self.assertEqual(visits.filter(path__startswith=f'{BUILDCAMP_PATH}/video-b/maven', utm_content='enrollment_click').count(), 3)

    def test_buildcamp_click_redirect_preserves_destinations_without_consent(self):
        variant = self.client.get(f'{BUILDCAMP_PATH}/video-b')
        url = _action(variant, 'course-hero-cta') + '&next=https://example.com'
        response = self.client.get(url)
        self.assertEqual(urlsplit(response.url).netloc, 'maven.com')
        self.assertFalse(CampaignVisit.objects.exists())

    def test_aihero_registration_links_keep_the_same_return_path(self):
        variant = self.client.get(f'{AIHERO_PATH}/video-b')
        control = self.client.get(AIHERO_PATH)
        for testid, destination in (
            ('course-hero-cta', '/accounts/register/'),
            ('teaser-signup-cta', '/accounts/register/'),
            ('oauth-google-action', '/accounts/google/login/'),
            ('oauth-github-action', '/accounts/github/login/'),
        ):
            with self.subTest(action=testid):
                link = urlsplit(_action(variant, testid))
                self.assertEqual(link.path, destination)
                self.assertEqual(parse_qs(link.query), {'next': [AIHERO_PATH], 'utm_campaign': ['aihero_video_b']})
                self.assertEqual(parse_qs(urlsplit(_action(control, testid)).query), {'next': [AIHERO_PATH]})
        self.assertEqual(_action(variant, 'teaser-signin-cta'), _action(control, 'teaser-signin-cta'))

    def test_aihero_enrollment_keeps_the_campaign_when_retrying_validation(self):
        self.client.force_login(self.learner)
        variant = self.client.get(f'{AIHERO_PATH}/video-b')
        control = self.client.get(AIHERO_PATH)
        enroll_url = f'{AIHERO_PATH}/enroll?utm_campaign=aihero_video_b'
        self.assertContains(variant, f'<form method="post" action="{enroll_url}"', count=1)
        self.assertContains(control, f'<form method="post" action="{AIHERO_PATH}/enroll"', count=1)
        invalid = self.client.post(enroll_url, {})
        self.assertContains(invalid, f'<form method="post" action="{enroll_url}"', count=1)
        self.assertContains(invalid, 'Choose Yes or Not now.')
        response = self.client.post(enroll_url, {'aihero_call_consent': 'not_now', 'aihero_payer': 'self'})
        self.assertRedirects(response, f'{AIHERO_PATH}/home', fetch_redirect_response=False)
        self.assertTrue(Enrollment.objects.filter(user=self.learner, course=self.aihero).exists())
