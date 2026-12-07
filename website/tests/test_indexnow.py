"""Tests for the IndexNow root key-file verification endpoint."""

import os
from unittest.mock import patch

from community_base.config.models import Setting
from community_base.config.service import set as package_set
from django.test import TestCase, override_settings

from integrations.config import clear_config_cache

VALID_KEY = 'a1b2c3d4e5f60718293a4b5c6d7e8f90'


@override_settings(
    SITE_BASE_URL='https://aishippinglabs.com',
    ALLOWED_HOSTS=['aishippinglabs.com', 'dev.aishippinglabs.com', 'testserver'],
)
class IndexNowKeyFileViewTest(TestCase):
    def setUp(self):
        clear_config_cache()

    def tearDown(self):
        Setting.objects.filter(key='INDEXNOW_KEY').delete()
        clear_config_cache()

    def test_serves_exact_key_body_when_configured_in_setting(self):
        package_set('INDEXNOW_KEY', VALID_KEY, actor_ref='test:indexnow')
        clear_config_cache()

        response = self.client.get(f'/{VALID_KEY}.txt', HTTP_HOST='aishippinglabs.com')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode('utf-8'), VALID_KEY)
        self.assertTrue(response['Content-Type'].startswith('text/plain'))
        self.assertEqual(response['Cache-Control'], 'no-store, max-age=0')
        self.assertEqual(response['Pragma'], 'no-cache')

    def test_serves_key_from_environment_fallback(self):
        with patch.dict(os.environ, {'INDEXNOW_KEY': VALID_KEY}):
            clear_config_cache()
            response = self.client.get(f'/{VALID_KEY}.txt', HTTP_HOST='aishippinglabs.com')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content.decode('utf-8'), VALID_KEY)

    def test_returns_404_when_key_unset(self):
        with patch.dict(os.environ, {'INDEXNOW_KEY': ''}):
            clear_config_cache()
            response = self.client.get(f'/{VALID_KEY}.txt', HTTP_HOST='aishippinglabs.com')

        self.assertEqual(response.status_code, 404)

    def test_returns_404_for_mismatched_key(self):
        package_set('INDEXNOW_KEY', VALID_KEY, actor_ref='test:indexnow')
        clear_config_cache()

        response = self.client.get('/ffffffffffffffffffffffffffffffff.txt', HTTP_HOST='aishippinglabs.com')

        self.assertEqual(response.status_code, 404)

    def test_returns_404_when_configured_key_is_invalid_format(self):
        package_set('INDEXNOW_KEY', 'short', actor_ref='test:indexnow')
        clear_config_cache()

        response = self.client.get('/short.txt', HTTP_HOST='aishippinglabs.com')

        self.assertEqual(response.status_code, 404)

    def test_returns_404_on_dev_host(self):
        package_set('INDEXNOW_KEY', VALID_KEY, actor_ref='test:indexnow')
        clear_config_cache()

        response = self.client.get(f'/{VALID_KEY}.txt', HTTP_HOST='dev.aishippinglabs.com')

        self.assertEqual(response.status_code, 404)

    def test_returns_405_on_post(self):
        package_set('INDEXNOW_KEY', VALID_KEY, actor_ref='test:indexnow')
        clear_config_cache()

        response = self.client.post(f'/{VALID_KEY}.txt', HTTP_HOST='aishippinglabs.com')

        self.assertEqual(response.status_code, 405)

    def test_robots_txt_still_served(self):
        package_set('INDEXNOW_KEY', VALID_KEY, actor_ref='test:indexnow')
        clear_config_cache()

        response = self.client.get('/robots.txt', HTTP_HOST='aishippinglabs.com')

        self.assertEqual(response.status_code, 200)
        self.assertIn('User-agent: *', response.content.decode('utf-8'))
