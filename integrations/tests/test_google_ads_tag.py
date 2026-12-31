from django.test import TestCase, override_settings
from django.utils.html import escapejs

from analytics.consent import ANALYTICS_CONSENT_COOKIE
from content.models import Course
from integrations.config import clear_config_cache
from integrations.models import IntegrationSetting

# Rendering fixture only. The Django test client never loads external scripts.
TEST_TAG = "AW-0"
LOADER = f"https://www.googletagmanager.com/gtag/js?id={TEST_TAG}"
PROD_HOST = "aishippinglabs.com"
REQUIRED_PAGES = (
    "/courses/ai-buildcamp",
    "/courses/aihero",
    "/accounts/register/?next=/courses/aihero",
)


@override_settings(ALLOWED_HOSTS=[PROD_HOST, "testserver"])
class GoogleAdsTagTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        for slug in ("ai-buildcamp", "aihero"):
            Course.objects.create(title=slug, slug=slug, status="published")

    def setUp(self):
        clear_config_cache()
        self.addCleanup(clear_config_cache)

    def test_configured_tag_is_in_the_required_served_headers(self):
        IntegrationSetting.objects.create(key="GOOGLE_ADS_TAG_ID", value=TEST_TAG, group="analytics")
        self.client.cookies[ANALYTICS_CONSENT_COOKIE] = "granted"

        for path in REQUIRED_PAGES:
            with self.subTest(path=path):
                response = self.client.get(path, secure=True, HTTP_HOST=PROD_HOST, follow=True)
                self.assertEqual(response.status_code, 200)
                head = response.content.split(b"</head>", 1)[0].decode()
                self.assertEqual(head.count(LOADER), 1)
                self.assertIn(f"gtag('config', '{escapejs(TEST_TAG)}'", head)

    @override_settings(GOOGLE_ADS_TAG_ID=TEST_TAG)
    def test_tag_is_omitted_without_consent_or_on_other_hosts(self):
        for consent in ("", "denied", "granted"):
            with self.subTest(consent=consent):
                self.client.cookies[ANALYTICS_CONSENT_COOKIE] = consent
                host = PROD_HOST
                if consent == "granted":
                    host = "testserver"
                response = self.client.get("/accounts/register/", secure=True, HTTP_HOST=host)
                self.assertNotContains(response, "asl-google-ads-tag")

    def test_blank_or_non_ads_tag_is_omitted(self):
        self.client.cookies[ANALYTICS_CONSENT_COOKIE] = "granted"
        for tag_id in ("", "G-ANALYTICS"):
            with self.subTest(tag_id=tag_id), self.settings(GOOGLE_ADS_TAG_ID=tag_id):
                clear_config_cache()
                response = self.client.get("/accounts/register/", secure=True, HTTP_HOST=PROD_HOST)
                self.assertNotContains(response, "asl-google-ads-tag")

    @override_settings(GOOGLE_ADS_TAG_ID=TEST_TAG)
    def test_studio_can_disable_a_fallback_tag(self):
        IntegrationSetting.objects.create(key="GOOGLE_ADS_TAG_ID", value="off", group="analytics")
        self.client.cookies[ANALYTICS_CONSENT_COOKIE] = "granted"
        response = self.client.get("/accounts/register/", secure=True, HTTP_HOST=PROD_HOST)
        self.assertNotContains(response, "asl-google-ads-tag")
