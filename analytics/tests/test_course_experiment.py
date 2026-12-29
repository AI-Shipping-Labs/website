"""Consent and attribution for anonymous AI Hero experiment actions."""

from unittest.mock import patch

from allauth.socialaccount.models import SocialApp
from django.contrib.auth import get_user_model
from django.contrib.sites.models import Site
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from analytics.middleware import FIRST_TOUCH_COOKIE, SESSION_LAST_TOUCH
from analytics.models import CampaignVisit
from analytics.tests.test_middleware import BROWSER_UA, SYNC_Q_CLUSTER, make_browser_client
from content.models import Course

LANDING = '/courses/aihero'
REGISTER = '/accounts/register/?next=/courses/aihero'
OAUTH = '/accounts/google/login/?next=/courses/aihero'
CONTROL_REFERRER = f'http://testserver{LANDING}?utm_campaign=aihero_video_a'


@override_settings(Q_CLUSTER=SYNC_Q_CLUSTER)
class AiHeroExperimentAnalyticsTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        Course.objects.create(title='AI Hero', slug='aihero', status='published')
        app = SocialApp.objects.create(provider='google', name='Google', client_id='test-id', secret='test-secret')
        app.sites.add(Site.objects.get_current())
        cls.learner = get_user_model().objects.create_user(email='learner@example.com', email_verified=True)

    def setUp(self):
        cache.clear()

    def test_control_signup_visit_does_not_change_existing_attribution(self):
        browser = make_browser_client()
        browser.get(f'{LANDING}?utm_campaign=aihero_video_a')
        first_touch = browser.cookies[FIRST_TOUCH_COOKIE].value
        last_touch = browser.session[SESSION_LAST_TOUCH]

        response = browser.get(REGISTER, HTTP_REFERER=CONTROL_REFERRER)

        self.assertContains(response, '<form id="register-form"')
        visits = CampaignVisit.objects.filter(utm_campaign='aihero_video_a')
        self.assertCountEqual(visits.values_list('path', flat=True), [LANDING, '/accounts/register/'])
        self.assertEqual(browser.cookies[FIRST_TOUCH_COOKIE].value, first_touch)
        self.assertEqual(browser.session[SESSION_LAST_TOUCH], last_touch)

    def test_control_observer_preserves_the_rendered_control_page(self):
        browser = make_browser_client()
        browser.get(LANDING)
        control_url = f'{LANDING}?utm_campaign=aihero_video_a'
        with patch('analytics.middleware.aihero_control_signup_campaign', return_value=''):
            baseline = browser.get(control_url)
        control = browser.get(control_url)
        self.assertEqual(control.content, baseline.content)
        self.assertNotContains(control, 'data-video-slot')

    def test_oauth_tag_forwarding_counts_once_and_b_remains_distinct(self):
        browser = make_browser_client()
        browser.get(f'{OAUTH}&utm_campaign=aihero_video_a', HTTP_REFERER=CONTROL_REFERRER)
        browser.get(f'{REGISTER}&utm_campaign=aihero_video_b', HTTP_REFERER=f'http://testserver{LANDING}/video-b')
        self.assertCountEqual(CampaignVisit.objects.values_list('path', 'utm_campaign'), [
            ('/accounts/google/login/', 'aihero_video_a'),
            ('/accounts/register/', 'aihero_video_b'),
        ])

    def test_control_observer_needs_consent_and_exact_anonymous_referral(self):
        Client(HTTP_USER_AGENT=BROWSER_UA).get(REGISTER, HTTP_REFERER=CONTROL_REFERRER)
        browser = make_browser_client()
        for path, referrer in (
            (REGISTER, f'http://testserver{LANDING}'),
            (REGISTER, f'https://testserver{LANDING}?utm_campaign=aihero_video_a'),
            (REGISTER, f'http://example.org{LANDING}?utm_campaign=aihero_video_a'),
            (REGISTER, f'http://testserver{LANDING}/video-b?utm_campaign=aihero_video_a'),
            (f'{REGISTER}/video-b', CONTROL_REFERRER),
            ('/accounts/login/?next=/courses/aihero', CONTROL_REFERRER),
        ):
            with self.subTest(path=path, referrer=referrer):
                browser.get(path, HTTP_REFERER=referrer)
                self.assertFalse(CampaignVisit.objects.exists())
        browser.force_login(self.learner)
        browser.get(REGISTER, HTTP_REFERER=CONTROL_REFERRER)
        self.assertFalse(CampaignVisit.objects.exists())
