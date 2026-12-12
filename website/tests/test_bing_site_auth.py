"""Tests for the Bing Webmaster Tools verification file."""

from django.test import TestCase, override_settings

from website.bing_site_auth import BING_SITE_AUTH_USER


@override_settings(ALLOWED_HOSTS=['aishippinglabs.com', 'testserver'])
class BingSiteAuthViewTest(TestCase):
    def test_serves_verification_xml_at_root(self):
        response = self.client.get('/BingSiteAuth.xml', HTTP_HOST='aishippinglabs.com')

        self.assertContains(response, f'<user>{BING_SITE_AUTH_USER}</user>')
        self.assertTrue(response['Content-Type'].startswith('application/xml'))
        self.assertTrue(response.content.decode('utf-8').startswith('<?xml version="1.0"?>'))

    def test_rejects_post(self):
        response = self.client.post('/BingSiteAuth.xml', HTTP_HOST='aishippinglabs.com')

        self.assertEqual(response.status_code, 405)
