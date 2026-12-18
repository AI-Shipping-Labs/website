"""The data-driven "Next step" block on the course page, lessons and certificate."""

import datetime

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from content.models import Cohort, Course, CourseCertificate, Module, Unit
from content.models.course import CourseExtension
from content.services.course_next_step import build_next_step

User = get_user_model()

MAVEN_URL = 'https://maven.com/example/next-course'
BLOCK = 'data-testid="course-next-step"'


def _module_with_unit(course, slug, order):
    module = Module.objects.create(
        course=course, title=slug, slug=slug, sort_order=order,
    )
    unit = Unit.objects.create(
        module=module, title='Lesson', slug='lesson', sort_order=1, body='Body.',
    )
    return unit


class CourseNextStepTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.start = cls.today + datetime.timedelta(days=30)
        cls.target = Course.objects.create(
            title='Advanced Camp', slug='advanced-camp', status='published',
            required_level=10, access_mode='entitlement',
            enroll_url=MAVEN_URL, program_label='Maven',
        )
        Cohort.objects.create(
            course=cls.target, name='Cohort 5', start_date=cls.start,
            end_date=cls.start + datetime.timedelta(days=50),
        )
        cls.course = Course.objects.create(
            title='Starter', slug='starter', status='published', required_level=0,
        )
        CourseExtension.objects.update_or_create(course=cls.course, defaults={
            'landing': {'next_step': {
                'course': 'advanced-camp',
                'text': 'Keep building in a live cohort.',
                'show_in_modules': ['day-7'],
                'facts': [
                    {'text': '8 live Monday sessions'},
                    {
                        'text': 'Early bird ended',
                        'until': (cls.today - datetime.timedelta(days=1)).isoformat(),
                    },
                    {'text': 'Early bird open', 'until': cls.today.isoformat()},
                ],
            }},
        })
        cls.course = Course.objects.get(pk=cls.course.pk)
        cls.day1_unit = _module_with_unit(cls.course, 'day-1', 1)
        cls.day7_unit = _module_with_unit(cls.course, 'day-7', 7)
        cls.other = Course.objects.create(
            title='Other', slug='other', status='published', required_level=0,
        )
        cls.user = User.objects.create_user(
            email='learner@example.com', password='password123',
            email_verified=True,
        )

    def test_block_is_derived_from_target_course_and_cohort(self):
        block = build_next_step(self.course)

        self.assertEqual(block['title'], 'Advanced Camp Cohort 5')
        self.assertEqual(block['url'], MAVEN_URL)
        self.assertTrue(block['external'])
        self.assertEqual(block['cta_label'], 'View Cohort 5 on Maven')
        self.assertTrue(block['facts'][0].startswith('Starts '))
        self.assertIn(str(self.start.year), block['facts'][0])

    def test_fact_is_hidden_after_its_until_date(self):
        facts = build_next_step(self.course)['facts']

        self.assertIn('8 live Monday sessions', facts)
        self.assertIn('Early bird open', facts)
        self.assertNotIn('Early bird ended', facts)

    def test_typed_title_url_and_label_override_derived_values(self):
        extension = CourseExtension.objects.get(course=self.other)
        extension.landing = {'next_step': {
            'course': 'advanced-camp', 'title': 'Camp',
            'url': '/courses/advanced-camp', 'cta_label': 'See the camp',
        }}
        extension.save(update_fields=['landing'])
        other = Course.objects.get(pk=self.other.pk)

        block = build_next_step(other)

        self.assertEqual(block['title'], 'Camp Cohort 5')
        self.assertEqual(block['url'], '/courses/advanced-camp')
        self.assertFalse(block['external'])
        self.assertEqual(block['cta_label'], 'See the camp')

    def test_missing_target_course_renders_nothing(self):
        extension = CourseExtension.objects.get(course=self.other)
        extension.landing = {'next_step': {'course': 'does-not-exist'}}
        extension.save(update_fields=['landing'])

        self.assertIsNone(build_next_step(Course.objects.get(pk=self.other.pk)))

    def test_course_page_shows_block_after_syllabus_without_a_price(self):
        response = self.client.get('/courses/starter')
        html = response.content.decode('utf-8')

        self.assertContains(response, BLOCK)
        self.assertContains(response, f'href="{MAVEN_URL}"')
        self.assertLess(html.index('id="syllabus"'), html.index(BLOCK))
        block_html = html[html.index(BLOCK):]
        block_html = block_html[:block_html.index('</section>')]
        for symbol in ('€', '$', 'EUR', 'USD'):
            self.assertNotIn(symbol, block_html)

    def test_course_without_next_step_has_no_block(self):
        Module.objects.create(course=self.other, title='M', slug='m', sort_order=1)

        response = self.client.get('/courses/other')

        self.assertNotContains(response, BLOCK)

    def test_lesson_shows_block_only_in_opted_in_modules(self):
        self.client.force_login(self.user)

        day7 = self.client.get(self.day7_unit.get_absolute_url())
        day1 = self.client.get(self.day1_unit.get_absolute_url())

        self.assertContains(day7, BLOCK)
        self.assertContains(day7, 'Advanced Camp Cohort 5')
        self.assertNotContains(day1, BLOCK)

    def test_certificate_page_shows_block_unless_revoked(self):
        active = CourseCertificate.objects.create(user=self.user, course=self.course)
        revoked_user = User.objects.create_user(
            email='revoked@example.com', password='password123',
        )
        revoked = CourseCertificate.objects.create(
            user=revoked_user, course=self.course, revoked_at=timezone.now(),
        )

        self.assertContains(self.client.get(f'/certificates/{active.id}'), BLOCK)
        self.assertNotContains(
            self.client.get(f'/certificates/{revoked.id}'), BLOCK,
        )
