import re

from django.test import TestCase

from content.student_projects import STUDENT_PROJECTS


class StudentProjectPagesTest(TestCase):
    def test_list_links_every_project(self):
        response = self.client.get('/student-projects')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-testid="student-project-card"', count=5)
        for project in STUDENT_PROJECTS:
            self.assertContains(response, project.get_absolute_url())

    def test_detail_shows_problem_repo_and_course_cta(self):
        for project in STUDENT_PROJECTS:
            with self.subTest(slug=project.slug):
                response = self.client.get(project.get_absolute_url())
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, project.problem)
                self.assertContains(response, project.repo_url)
                self.assertContains(response, 'href="/courses/ai-buildcamp"')

    def test_unknown_slug_is_404(self):
        self.assertEqual(self.client.get('/student-projects/nope').status_code, 404)

    def test_no_email_addresses_in_public_data(self):
        for project in STUDENT_PROJECTS:
            self.assertIsNone(re.search(r'\S+@\S+\.\w+', repr(project)))
