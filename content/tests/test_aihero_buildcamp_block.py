from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from content.models import Course, CourseCertificate, Module, Unit

User = get_user_model()

MAVEN_URL = 'https://maven.com/alexey-grigorev/from-rag-to-agents'


class AiHeroBuildcampBlockTests(TestCase):
    """Tests for the AI Engineering Buildcamp Cohort 5 next-step block."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            email='learner@example.com',
            password='password123',
            email_verified=True,
        )
        cls.aihero = Course.objects.create(
            title='AI Hero: 7-Day AI Agents Crash-Course',
            slug='aihero',
            status='published',
            required_level=0,
        )
        cls.day1 = Module.objects.create(
            course=cls.aihero,
            title='Day 1: Setup',
            slug='day-1',
            sort_order=1,
        )
        cls.day1_unit = Unit.objects.create(
            module=cls.day1,
            title='Introduction',
            slug='introduction',
            sort_order=1,
            body='Day 1 body.',
        )
        cls.day7 = Module.objects.create(
            course=cls.aihero,
            title='Day 7: Share Results',
            slug='day-7',
            sort_order=7,
        )
        cls.day7_unit = Unit.objects.create(
            module=cls.day7,
            title='Learning in Public',
            slug='learning-in-public',
            sort_order=5,
            body='Day 7 body.',
        )
        cls.cert_module = Module.objects.create(
            course=cls.aihero,
            title='Certificate',
            slug='certificate',
            sort_order=8,
        )
        cls.cert_unit = Unit.objects.create(
            module=cls.cert_module,
            title='Getting a Certificate',
            slug='getting-certificate',
            sort_order=2,
            body='Certificate body.',
        )
        cls.other_course = Course.objects.create(
            title='Other Course',
            slug='other-course',
            status='published',
            required_level=0,
        )
        cls.other_day7 = Module.objects.create(
            course=cls.other_course,
            title='Day 7',
            slug='day-7',
            sort_order=7,
        )
        cls.other_day7_unit = Unit.objects.create(
            module=cls.other_day7,
            title='Wrap Up',
            slug='wrap-up',
            sort_order=1,
            body='Other body.',
        )
        cls.aihero_cert = CourseCertificate.objects.create(
            user=cls.user,
            course=cls.aihero,
        )
        cls.revoked_user = User.objects.create_user(
            email='revoked@example.com',
            password='password123',
            email_verified=True,
        )
        cls.revoked_aihero_cert = CourseCertificate.objects.create(
            user=cls.revoked_user,
            course=cls.aihero,
            revoked_at=timezone.now(),
        )
        cls.other_cert = CourseCertificate.objects.create(
            user=cls.user,
            course=cls.other_course,
        )

    def _assert_block_present(self, response):
        self.assertContains(response, 'data-testid="aihero-buildcamp-next-step"')
        self.assertContains(response, 'AI Engineering Buildcamp Cohort 5')
        self.assertContains(response, 'Starts Monday, January 25, 2027')
        self.assertContains(response, '8 live Monday sessions at 17:00 Berlin')
        self.assertContains(response, 'Early bird: 30% off until December 15, 2026')
        self.assertContains(response, f'href="{MAVEN_URL}"')
        html = response.content.decode('utf-8')
        block_start = html.find('data-testid="aihero-buildcamp-next-step"')
        block_end = html.find('</section>', block_start)
        block_html = html[block_start:block_end]
        self.assertNotIn('€', block_html)
        self.assertNotIn('$', block_html)
        self.assertNotIn('EUR', block_html)
        self.assertNotIn('USD', block_html)

    def test_course_detail_shows_block_for_anonymous_visitor_on_aihero_only(self):
        response = self.client.get('/courses/aihero')
        self.assertEqual(response.status_code, 200)
        self._assert_block_present(response)

        other_response = self.client.get('/courses/other-course')
        self.assertEqual(other_response.status_code, 200)
        self.assertNotContains(other_response, 'data-testid="aihero-buildcamp-next-step"')

    def test_day7_and_certificate_units_show_block_for_aihero_only(self):
        self.client.force_login(self.user)

        day7_resp = self.client.get(self.day7_unit.get_absolute_url())
        self.assertEqual(day7_resp.status_code, 200)
        self._assert_block_present(day7_resp)

        cert_resp = self.client.get(self.cert_unit.get_absolute_url())
        self.assertEqual(cert_resp.status_code, 200)
        self._assert_block_present(cert_resp)

        day1_resp = self.client.get(self.day1_unit.get_absolute_url())
        self.assertEqual(day1_resp.status_code, 200)
        self.assertNotContains(day1_resp, 'data-testid="aihero-buildcamp-next-step"')

        other_resp = self.client.get(self.other_day7_unit.get_absolute_url())
        self.assertEqual(other_resp.status_code, 200)
        self.assertNotContains(other_resp, 'data-testid="aihero-buildcamp-next-step"')

    def test_public_certificate_page_shows_block_for_active_aihero_cert_only(self):
        resp = self.client.get(f'/certificates/{self.aihero_cert.id}')
        self.assertEqual(resp.status_code, 200)
        self._assert_block_present(resp)

        revoked_resp = self.client.get(f'/certificates/{self.revoked_aihero_cert.id}')
        self.assertEqual(revoked_resp.status_code, 200)
        self.assertNotContains(revoked_resp, 'data-testid="aihero-buildcamp-next-step"')

        other_resp = self.client.get(f'/certificates/{self.other_cert.id}')
        self.assertEqual(other_resp.status_code, 200)
        self.assertNotContains(other_resp, 'data-testid="aihero-buildcamp-next-step"')
