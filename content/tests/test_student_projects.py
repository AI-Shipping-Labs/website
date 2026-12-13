import re

from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.test import TestCase
from django.utils.html import escape

from content.student_projects import (
    COHORT_4_PROJECTS,
    COHORT_ORDER,
    LEGACY_COHORT_1_PROJECT_SLUGS,
    STUDENT_PROJECTS,
)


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
