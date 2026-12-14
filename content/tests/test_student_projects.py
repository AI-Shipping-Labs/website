import re
from html import unescape

from django.contrib.auth import get_user_model
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.test import TestCase
from django.utils import timezone
from django.utils.html import escape

from content.models import Course, ProjectSubmission
from content.student_projects import (
    COHORT_4_PROJECTS,
    COHORT_ORDER,
    LEGACY_COHORT_1_PROJECT_SLUGS,
    STUDENT_PROJECTS,
)
from integrations.config import site_base_url

User = get_user_model()


class StudentProjectPagesTest(TestCase):
    def test_list_links_every_project_grouped_by_cohort(self):
        response = self.client.get('/student-projects')
        self.assertContains(
            response,
            'data-testid="student-project-card"',
            count=len(STUDENT_PROJECTS),
        )
        for cohort in COHORT_ORDER:
            self.assertContains(response, cohort)
        for project in STUDENT_PROJECTS:
            self.assertContains(response, project.get_absolute_url())

    def test_detail_shows_cohort_problem_links_and_course_cta(self):
        for project in STUDENT_PROJECTS:
            with self.subTest(slug=project.slug):
                response = self.client.get(project.get_absolute_url())
                self.assertContains(response, f'{project.cohort} project')
                self.assertContains(response, escape(project.problem))
                if project.repo_url:
                    self.assertContains(response, project.repo_url)
                if project.demo_url:
                    self.assertContains(response, project.demo_url)
                self.assertContains(response, 'href="/courses/ai-buildcamp"')

    def test_cohort_four_gallery_and_details_have_project_images(self):
        showcase = self.client.get('/projects')
        self.assertContains(showcase, 'href="/student-projects#cohort-4-projects"')
        gallery = self.client.get('/student-projects')
        self.assertContains(gallery, 'id="cohort-4-projects"')
        self.assertContains(gallery, '<span class="text-sm text-muted-foreground">21 projects</span>', html=True)
        self.assertEqual(len(COHORT_4_PROJECTS), 21)
        for project in COHORT_4_PROJECTS:
            with self.subTest(slug=project.slug):
                self.assertTrue(project.repo_url or project.demo_url)
                self.assertIsNotNone(finders.find(project.screenshot_path))
                screenshot_src = f'src="{static(project.screenshot_path)}"'
                screenshot_alt = f'alt="{escape(project.screenshot.alt)}"'
                self.assertContains(gallery, screenshot_src)
                self.assertContains(gallery, screenshot_alt)
                detail = self.client.get(project.get_absolute_url())
                self.assertContains(detail, screenshot_src)
                self.assertContains(detail, screenshot_alt)
                self.assertContains(detail, f'by {escape(project.author)}')

    def test_legacy_cohort_1_project_urls_redirect_permanently(self):
        for slug in LEGACY_COHORT_1_PROJECT_SLUGS:
            with self.subTest(slug=slug):
                response = self.client.get(f'/projects/{slug}')
                self.assertEqual(response.status_code, 301)
                self.assertEqual(
                    response['Location'],
                    f'/student-projects/{slug}',
                )

    def test_detail_offers_badge_snippets_linking_to_own_page(self):
        project = STUDENT_PROJECTS[0]
        base = site_base_url().rstrip('/')
        page_url = f'{base}{project.get_absolute_url()}'
        svg_url = f'{base}/static/images/badges/built-in-ai-shipping-labs.svg'
        response = self.client.get(project.get_absolute_url())
        content = response.content.decode()

        def snippet(testid):
            match = re.search(
                rf'data-testid="{testid}"><code>(.*?)</code>', content, re.S,
            )
            self.assertIsNotNone(match, testid)
            return unescape(match.group(1))

        self.assertEqual(
            snippet('student-project-badge-html'),
            f'<a href="{page_url}"><img src="{svg_url}" '
            'alt="Built in AI Shipping Labs" width="180" height="40"></a>',
        )
        self.assertEqual(
            snippet('student-project-badge-markdown'),
            f'[![Built in AI Shipping Labs]({svg_url})]({page_url})',
        )
        self.assertContains(
            response,
            f'{base}/static/images/badges/built-in-ai-shipping-labs.png',
        )
        self.assertNotIn('dofollow', content.lower())
        for name in ('built-in-ai-shipping-labs.svg', 'built-in-ai-shipping-labs.png'):
            self.assertIsNotNone(finders.find(f'images/badges/{name}'))

    def test_unknown_slug_is_404(self):
        self.assertEqual(
            self.client.get('/student-projects/nope').status_code,
            404,
        )

    def test_project_metadata_integrity_and_no_emails(self):
        slugs = [p.slug for p in STUDENT_PROJECTS]
        self.assertEqual(len(slugs), len(set(slugs)))
        for project in STUDENT_PROJECTS:
            self.assertIn(project.cohort, COHORT_ORDER)
            self.assertTrue(project.source, msg=f'{project.slug} missing source')
            self.assertIsNone(re.search(r'\S+@\S+\.\w+', repr(project)))


class StudentProjectPublishConsentRespectTest(TestCase):
    """Public student-projects pages respect learner opt-out on submissions."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            email='showcase-learner@example.com',
            password='pw',
            email_verified=True,
        )
        cls.course = Course.objects.create(
            title='AI Engineering Buildcamp',
            slug='ai-buildcamp',
            status='published',
            peer_review_enabled=True,
        )
        cls.target = next(p for p in COHORT_4_PROJECTS if p.repo_url)

    def test_opted_out_submission_hides_project_from_list_and_detail(self):
        submission = ProjectSubmission.objects.create(
            user=self.user,
            course=self.course,
            project_url=f'{self.target.repo_url}/tree/main',
            publish_consent=False,
            publish_opted_out_at=timezone.now(),
        )
        gallery = self.client.get('/student-projects')
        self.assertNotContains(gallery, self.target.get_absolute_url())
        self.assertEqual(
            self.client.get(self.target.get_absolute_url()).status_code, 404,
        )

        # Re-consenting restores the public listing and detail page.
        submission.publish_consent = True
        submission.publish_consent_at = timezone.now()
        submission.publish_opted_out_at = None
        submission.save()
        restored = self.client.get('/student-projects')
        self.assertContains(restored, self.target.get_absolute_url())
        detail = self.client.get(self.target.get_absolute_url())
        self.assertContains(detail, escape(self.target.title))

    def test_historical_undecided_submission_keeps_curated_project_visible(self):
        ProjectSubmission.objects.create(
            user=self.user,
            course=self.course,
            project_url=self.target.repo_url,
            publish_consent=False,
            publish_consent_at=None,
            publish_opted_out_at=None,
        )
        gallery = self.client.get('/student-projects')
        self.assertContains(gallery, self.target.get_absolute_url())

    def test_opted_out_submission_excluded_from_related_projects(self):
        sibling = COHORT_4_PROJECTS[1]
        self.assertNotEqual(sibling.slug, self.target.slug)
        before = self.client.get(sibling.get_absolute_url())
        self.assertContains(before, self.target.get_absolute_url())
        ProjectSubmission.objects.create(
            user=self.user,
            course=self.course,
            project_url=self.target.repo_url,
            publish_consent=False,
            publish_opted_out_at=timezone.now(),
        )
        after = self.client.get(sibling.get_absolute_url())
        self.assertNotContains(after, self.target.get_absolute_url())
