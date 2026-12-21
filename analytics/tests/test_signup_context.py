"""Tests for signup-time UTM and external referrer capture across signup paths."""

import json

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, override_settings

from accounts.models import Token
from analytics.middleware import FIRST_TOUCH_REFERRER_COOKIE
from analytics.models import UserAttribution
from analytics.signup_context import (
    SESSION_OAUTH_SIGNUP_ATTR,
    sanitize_external_referrer,
)

User = get_user_model()

BROWSER_UA = 'Mozilla/5.0 (test browser)'
SYNC_Q_CLUSTER = {'sync': True, 'orm': 'default', 'name': 'test', 'workers': 1}


@override_settings(IP_HASH_SALT='', Q_CLUSTER=SYNC_Q_CLUSTER)
class SignupTimeAttributionCaptureTest(TestCase):
    """Verify real UTM and referrer capture at signup without consent cookies."""

    def setUp(self):
        cache.clear()
        self.staff = User.objects.create_user(
            email='staff-attr@test.com',
            password='pw1234ABcd',
            is_staff=True,
        )
        self.token = Token.objects.create(user=self.staff, name='attr-test')

    def _auth_headers(self):
        return {'HTTP_AUTHORIZATION': f'Token {self.token.key}'}

    def test_sanitize_external_referrer_strips_query_and_drops_same_origin(self):
        url, host, source = sanitize_external_referrer(
            'https://www.linkedin.com/feed/update/123?secret=abc#top',
            own_host='aishippinglabs.com',
        )
        self.assertEqual(url, 'https://www.linkedin.com/feed/update/123')
        self.assertEqual(host, 'www.linkedin.com')
        self.assertEqual(source, 'linkedin')

        same_url, same_host, same_source = sanitize_external_referrer(
            'https://aishippinglabs.com/accounts/register/?utm_source=x',
            own_host='aishippinglabs.com',
        )
        self.assertEqual(same_url, '')
        self.assertEqual(same_host, '')
        self.assertEqual(same_source, 'direct')

    def test_email_register_captures_utm_and_referrer_without_consent_cookie(self):
        client = Client(HTTP_USER_AGENT=BROWSER_UA)
        response = client.post(
            '/api/register',
            data=json.dumps({
                'email': 'utm-register@test.com',
                'password': 'StrongPassword123!',
                'utm_source': 'LinkedIn',
                'utm_medium': 'organic_social',
                'utm_campaign': 'dec2026_launch',
                'utm_content': 'post_1',
                'utm_term': 'ai_engineering',
                'referrer': 'https://www.linkedin.com/posts/alexey?trk=abc',
            }),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 201)

        user = User.objects.get(email='utm-register@test.com')
        self.assertEqual(user.signup_source, 'signup')
        self.assertEqual(user.signup_utm_source, 'linkedin')
        self.assertEqual(user.signup_utm_medium, 'organic_social')
        self.assertEqual(user.signup_utm_campaign, 'dec2026_launch')
        self.assertEqual(user.signup_utm_content, 'post_1')
        self.assertEqual(user.signup_utm_term, 'ai_engineering')
        self.assertEqual(
            user.signup_referrer,
            'https://www.linkedin.com/posts/alexey',
        )

        attr = UserAttribution.objects.get(user=user)
        self.assertEqual(attr.signup_path, 'email_password')
        self.assertEqual(attr.first_touch_utm_source, 'linkedin')
        self.assertEqual(attr.first_touch_utm_medium, 'organic_social')
        self.assertEqual(attr.first_touch_utm_campaign, 'dec2026_launch')
        self.assertEqual(attr.first_touch_referrer_host, 'www.linkedin.com')
        self.assertEqual(attr.first_touch_referrer_source, 'linkedin')

        # User API surfaces the new fields alongside signup_source.
        user_resp = client.get(
            '/api/users/utm-register@test.com',
            **self._auth_headers(),
        )
        self.assertEqual(user_resp.status_code, 200)
        user_data = user_resp.json()
        self.assertEqual(user_data['signup_source'], 'signup')
        self.assertEqual(user_data['signup_utm_source'], 'linkedin')
        self.assertEqual(user_data['signup_utm_medium'], 'organic_social')
        self.assertEqual(user_data['signup_utm_campaign'], 'dec2026_launch')
        self.assertEqual(
            user_data['signup_referrer'],
            'https://www.linkedin.com/posts/alexey',
        )

        # Signup analytics API classifies it under the UTM campaign, not direct.
        analytics_resp = client.get(
            '/api/signup-analytics?range=24h&limit=10',
            **self._auth_headers(),
        )
        self.assertEqual(analytics_resp.status_code, 200)
        report = analytics_resp.json()
        matched = [
            row for row in report['recent_signups']
            if row['email'] == 'utm-register@test.com'
        ]
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0]['actionable_source']['kind'], 'utm')
        self.assertEqual(matched[0]['utm_source'], 'linkedin')
        self.assertEqual(matched[0]['utm_campaign'], 'dec2026_launch')
        self.assertEqual(
            matched[0]['signup_referrer'],
            'https://www.linkedin.com/posts/alexey',
        )
        self.assertEqual(matched[0]['referrer_source'], 'linkedin')

    def test_newsletter_subscribe_captures_external_http_referer_without_consent(self):
        client = Client(HTTP_USER_AGENT=BROWSER_UA)
        response = client.post(
            '/api/subscribe',
            data=json.dumps({'email': 'ref-newsletter@test.com'}),
            content_type='application/json',
            HTTP_REFERER='https://github.com/DataTalksClub/llm-zoomcamp?tab=readme',
        )
        self.assertEqual(response.status_code, 200)

        user = User.objects.get(email='ref-newsletter@test.com')
        self.assertEqual(user.signup_source, 'newsletter')
        self.assertEqual(
            user.signup_referrer,
            'https://github.com/DataTalksClub/llm-zoomcamp',
        )
        self.assertEqual(user.signup_utm_source, '')

        attr = UserAttribution.objects.get(user=user)
        self.assertEqual(attr.signup_path, 'newsletter')
        self.assertEqual(attr.first_touch_referrer_host, 'github.com')
        self.assertEqual(attr.first_touch_referrer_source, 'github')

        analytics_resp = client.get(
            '/api/signup-analytics?range=24h&limit=10',
            **self._auth_headers(),
        )
        self.assertEqual(analytics_resp.status_code, 200)
        matched = [
            row for row in analytics_resp.json()['recent_signups']
            if row['email'] == 'ref-newsletter@test.com'
        ]
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0]['actionable_source']['kind'], 'referrer')
        self.assertEqual(matched[0]['referrer_source'], 'github')

    def test_same_origin_referer_query_utms_captured_without_polluting_referrer(self):
        client = Client(HTTP_USER_AGENT=BROWSER_UA)
        response = client.post(
            '/api/register',
            data=json.dumps({
                'email': 'sameorigin-utm@test.com',
                'password': 'StrongPassword123!',
            }),
            content_type='application/json',
            HTTP_HOST='testserver',
            HTTP_REFERER='http://testserver/accounts/register/?utm_source=youtube&utm_medium=video',
        )
        self.assertEqual(response.status_code, 201)

        user = User.objects.get(email='sameorigin-utm@test.com')
        self.assertEqual(user.signup_utm_source, 'youtube')
        self.assertEqual(user.signup_utm_medium, 'video')
        self.assertEqual(user.signup_referrer, '')

    def test_oauth_login_initiation_stashes_attribution_in_session(self):
        from allauth.socialaccount.models import SocialApp
        from django.contrib.sites.models import Site

        app = SocialApp.objects.create(
            provider='google',
            name='Google Test',
            client_id='test-client-id',
            secret='test-secret',
        )
        app.sites.add(Site.objects.get_current())

        client = Client(HTTP_USER_AGENT=BROWSER_UA)
        client.get(
            '/accounts/google/login/?utm_source=x&utm_medium=social&utm_campaign=ai_hero',
            HTTP_REFERER='https://x.com/al_grigor/status/123',
        )
        stashed = client.session.get(SESSION_OAUTH_SIGNUP_ATTR)
        self.assertIsNotNone(stashed)
        self.assertEqual(stashed['utm_source'], 'x')
        self.assertEqual(stashed['utm_medium'], 'social')
        self.assertEqual(stashed['utm_campaign'], 'ai_hero')
        self.assertEqual(stashed['referrer'], 'https://x.com/al_grigor/status/123')
        self.assertEqual(stashed['referrer_source'], 'twitter')

    def test_direct_register_landing_with_external_referrer_is_captured(self):
        client = Client(HTTP_USER_AGENT=BROWSER_UA)
        client.cookies['aslab_analytics_consent'] = 'granted'
        resp = client.get(
            '/accounts/register/',
            HTTP_REFERER='https://www.linkedin.com/feed/update/999',
            HTTP_HOST='testserver',
        )
        self.assertIn(FIRST_TOUCH_REFERRER_COOKIE, resp.cookies)
        payload = json.loads(resp.cookies[FIRST_TOUCH_REFERRER_COOKIE].value)
        self.assertEqual(payload['source'], 'linkedin')
