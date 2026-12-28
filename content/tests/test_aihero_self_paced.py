from django.contrib.auth import get_user_model
from django.test import TestCase

from content.models import (
    Cohort,
    Course,
    CourseCertificate,
    CourseExtension,
    CourseProject,
    Module,
    ProjectSubmission,
    Unit,
)
from content.services.enrollment import is_enrolled


class AiHeroSelfPacedTest(TestCase):
    course_url = '/courses/aihero'
    submit_url = '/courses/aihero/submit'
    project = {
        'recipient_name': 'Test Learner',
        'project_url': 'https://github.com/example/ai-hero-project',
    }

    @classmethod
    def setUpTestData(cls):
        cls.learner = get_user_model().objects.create_user(
            email='learner@example.com', email_verified=True,
        )
        cls.course = Course.objects.create(
            title='AI Hero', slug='aihero', status='published', required_level=0,
        )
        cls.lessons = []
        for day in range(1, 8):
            module = Module.objects.create(
                course=cls.course, title=f'Day {day}', slug=f'day-{day}', sort_order=day,
            )
            cls.lessons.append(Unit.objects.create(
                module=module, title='Introduction', slug='introduction', sort_order=1,
                required_level=5, available_after_days=day - 1, body=f'<p>Lesson for day {day}.</p>',
            ))

    def test_public_page_explains_self_paced_course(self):
        # The explainer is derived from the course settings, not the slug:
        # a self-paced cohort plus a certificate template.
        Cohort.objects.create(course=self.course, name='Self-paced', mode='self_paced')
        CourseExtension.objects.update_or_create(
            course=self.course, defaults={'certificate_template': 'ai-hero-certificate'},
        )
        page = self.client.get(self.course_url)
        self.assertContains(page, 'Start any time. There is no cohort to wait for.')
        self.assertContains(page, 'You get a certificate of completion when you finish the course.')

    def test_free_learner_enrolls_and_opens_all_seven_days_immediately(self):
        Cohort.objects.create(course=self.course, name='Self-paced', mode='self_paced')
        self.client.force_login(self.learner)
        response = self.client.post(
            f'{self.course_url}/enroll', {'aihero_call_consent': 'not_now', 'aihero_payer': 'cannot_pay'},
        )
        self.assertRedirects(response, self.lessons[0].get_absolute_url(), fetch_redirect_response=False)
        self.assertTrue(is_enrolled(self.learner, self.course))

        for day, lesson in enumerate(reversed(self.lessons)):
            with self.subTest(day=7 - day):
                page = self.client.get(lesson.get_absolute_url())
                self.assertContains(page, f'Lesson for day {7 - day}.')

    def test_submission_issues_one_public_certificate_without_any_cohort(self):
        self.client.force_login(self.learner)
        projects = self.client.get(f'{self.course_url}/home/projects')
        self.assertContains(projects, f'href="{self.submit_url}"')
        form = self.client.get(self.submit_url)
        self.assertContains(form, 'Name on certificate')
        response = self.client.post(self.submit_url, self.project)
        submission = ProjectSubmission.objects.get(user=self.learner, course=self.course)
        certificate = CourseCertificate.objects.get(submission=submission)
        self.assertEqual(submission.project_url, self.project['project_url'])
        self.assertEqual(submission.status, 'certified')
        self.assertIsNone(submission.cohort_id)
        self.assertRedirects(response, certificate.get_absolute_url(), fetch_redirect_response=False)

        duplicate = self.client.post(self.submit_url, {
            'recipient_name': 'Different Learner',
            'project_url': 'https://github.com/example/other-project',
        })
        self.assertRedirects(duplicate, certificate.get_absolute_url(), fetch_redirect_response=False)
        self.assertEqual(ProjectSubmission.objects.get(pk=submission.pk).project_url, self.project['project_url'])
        self.client.logout()
        public = self.client.get(certificate.get_absolute_url())
        self.assertContains(public, 'Test Learner')
        self.assertNotContains(public, self.learner.email)
        self.assertNotContains(public, self.project['project_url'])

    def test_existing_project_is_certified_without_replacing_its_url(self):
        existing = ProjectSubmission.objects.create(
            user=self.learner, course=self.course, project_url='https://github.com/example/original-project',
        )
        self.client.force_login(self.learner)
        self.client.post(self.submit_url, self.project)

        certificate = CourseCertificate.objects.get(user=self.learner, course=self.course)
        self.assertEqual(certificate.submission_id, existing.pk)
        self.assertEqual(certificate.submission.project_url, existing.project_url)

    def test_certificate_requires_valid_submission_from_a_verified_account(self):
        anonymous = self.client.post(self.submit_url, self.project)
        self.assertRedirects(anonymous, f'/accounts/login/?next={self.submit_url}', fetch_redirect_response=False)

        unverified = get_user_model().objects.create_user(email='unverified@example.com')
        self.client.force_login(unverified)
        response = self.client.post(self.submit_url, self.project)
        self.assertContains(response, 'Verify your email address to submit your project', status_code=403)

        self.client.force_login(self.learner)
        invalid = self.client.post(self.submit_url, {**self.project, 'project_url': 'ftp://example.com/project'})
        self.assertIn('project_url', invalid.context['form'].errors)
        self.assertFalse(CourseCertificate.objects.filter(course=self.course).exists())

    def test_legacy_certificate_link_leads_to_project_submission(self):
        response = self.client.get(f'{self.course_url}/certificate.html')
        self.assertRedirects(response, self.submit_url, fetch_redirect_response=False)

    def test_explicit_peer_review_configuration_uses_the_project_attempt(self):
        CourseExtension.objects.update_or_create(course=self.course, defaults={'peer_review_enabled': True})
        cohort = Cohort.objects.create(course=self.course, name='Self-paced', mode='self_paced')
        CourseProject.objects.create(course=self.course, cohort=cohort, slug='capstone', title='Capstone')
        self.client.force_login(self.learner)

        response = self.client.post(self.submit_url, self.project)

        self.assertRedirects(response, f'{self.course_url}/home/projects', fetch_redirect_response=False)
        self.assertFalse(CourseCertificate.objects.filter(course=self.course).exists())
