import json
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from content.models import Course, CourseProject, Module, PeerReview, ProjectCriteriaSet, ProjectSubmission
from content.sync_parsers.common import GitHubSyncError
from content.sync_parsers.families.course_projects import sync_course_projects


def _criterion(slug, title, points):
    return [{
        'id': slug, 'title': title,
        'options': [{'points': 0, 'text': 'Missing'}, {'points': points, 'text': 'Complete'}],
    }]


STANDARD = _criterion('implementation', 'Working system', 2)
RESEARCH = _criterion('hypothesis', 'Research hypothesis', 4)


class ProjectCriteriaSetTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        cls.staff = users.create_user(email='criteria-staff@example.test', is_staff=True)
        cls.learner = users.create_user(email='criteria-learner@example.test')
        cls.peer = users.create_user(email='criteria-peer@example.test')
        cls.course = Course.objects.create(
            title='A course', slug='criteria-sets', status='published',
            required_level=0, peer_review_enabled=True,
        )
        cls.other_course = Course.objects.create(title='Other course', slug='other-criteria')
        cls.module = Module.objects.create(course=cls.course, title='Projects', slug='projects')

    def _entry(self, slug, **extra):
        now = timezone.now()
        return {
            'slug': slug, 'title': slug.replace('-', ' ').title(), 'module_path': self.module.slug,
            'submission_due_at': now + timedelta(days=7), 'review_due_at': now + timedelta(days=14),
            **extra,
        }

    def _definitions(self):
        return {
            'standard': {'title': 'Standard', 'criteria': STANDARD},
            'research': {'title': 'Research', 'criteria': RESEARCH},
        }

    def _import(self, entries, **extra):
        sync_course_projects(self.course, {'projects': entries, **extra}, 'sample')

    def _project(self, slug):
        return CourseProject.objects.get(course=self.course, slug=slug)

    def test_import_selects_course_sets_and_still_accepts_legacy_criteria(self):
        entries = [
            self._entry('standard-one', criteria_set='standard'),
            self._entry('research-one', criteria_set='research'),
            self._entry('research-two', criteria_set='research'),
            self._entry('legacy-default'),
            self._entry('legacy-inline', criteria=RESEARCH),
        ]
        self._import(entries, project_criteria_sets=self._definitions(), project_criteria=STANDARD)
        first = self._project('research-one')
        second = self._project('research-two')
        self.assertEqual(self.course.project_criteria_sets.count(), 2)
        self.assertEqual((first.criteria_set.slug, second.criteria_set_id), ('research', first.criteria_set_id))
        self.assertEqual(first.evaluation_criteria[0]['id'], 'hypothesis')
        self.assertEqual(self._project('standard-one').criteria_set.slug, 'standard')
        self.assertEqual(self._project('legacy-default').evaluation_criteria[0]['id'], 'implementation')
        self.assertEqual(self._project('legacy-inline').evaluation_criteria[0]['id'], 'hypothesis')

    def test_import_rejects_an_undeclared_set_and_rolls_back(self):
        entries = [self._entry('first', criteria_set='standard'), self._entry('second', criteria_set='missing')]
        with self.assertRaisesMessage(GitHubSyncError, 'single declared criteria set'):
            self._import(entries, project_criteria_sets=self._definitions())
        self.assertFalse(self.course.course_projects.exists())
        self.assertFalse(self.course.project_criteria_sets.exists())

    def _create_in_studio(self, slug, title, criteria):
        url = reverse('studio_create_criteria_set', args=[self.course.pk])
        return self.client.post(url, {'slug': slug, 'title': title, 'criteria': json.dumps(criteria)})

    def _choose_in_studio(self, project, slug):
        url = reverse('studio_select_criteria_set', args=[self.course.pk, project.pk])
        return self.client.post(url, {'criteria_set': slug})

    def test_studio_creates_a_set_and_shares_it_across_attempts(self):
        self._import([self._entry('research-one'), self._entry('research-two')])
        self.client.force_login(self.staff)
        self.assertEqual(self._create_in_studio('research', 'Research', RESEARCH).status_code, 302)
        named = self.course.project_criteria_sets.get(slug='research')
        project_ids = []
        for slug in ('research-one', 'research-two'):
            project = self._project(slug)
            self.assertEqual(self._choose_in_studio(project, 'research').status_code, 302)
            project_ids.append(project.pk)
        self.assertCountEqual(named.attempts.values_list('pk', flat=True), project_ids)
        self._import([self._entry('research-one'), self._entry('research-two')], project_criteria=STANDARD)
        self.assertEqual(self._project('research-one').evaluation_criteria, named.criteria)
        page = self.client.get(reverse('studio_peer_review_management', args=[self.course.pk]))
        self.assertContains(page, '<option value="research" selected>Research</option>', count=2, html=True)

    def test_studio_never_assigns_a_set_from_another_course(self):
        self._import([self._entry('research-one')])
        ProjectCriteriaSet.objects.create(course=self.other_course, slug='foreign', title='Foreign', criteria=STANDARD)
        self.client.force_login(self.staff)
        self.assertEqual(self._choose_in_studio(self._project('research-one'), 'foreign').status_code, 404)
        self.assertIsNone(self._project('research-one').criteria_set_id)

    def test_import_preserves_studio_selections_on_repo_authored_attempts(self):
        definitions = self._definitions()
        entries = [
            self._entry('operator-attempt', criteria_set='standard'),
            self._entry('repo-attempt', criteria_set='standard'),
        ]
        self._import(entries, project_criteria_sets=definitions)
        self.client.force_login(self.staff)
        self.assertEqual(self._choose_in_studio(self._project('operator-attempt'), 'research').status_code, 302)
        entries[0]['title'] = 'Updated from GitHub'
        entries[1]['criteria_set'] = 'research'
        self._import(entries, project_criteria_sets=definitions)
        operator_attempt = self._project('operator-attempt')
        self.assertEqual(operator_attempt.title, 'Updated from GitHub')
        self.assertEqual(operator_attempt.criteria_set.slug, 'research')
        self.assertEqual(operator_attempt.evaluation_criteria[0]['id'], 'hypothesis')
        self.assertEqual(self._project('repo-attempt').criteria_set.slug, 'research')

    def _attempt_to_review(self):
        self._import(
            [self._entry('standard-one', criteria_set='standard'), self._entry('research-one', criteria_set='research')],
            project_criteria_sets=self._definitions(),
        )
        project = self._project('research-one')
        CourseProject.objects.filter(pk=project.pk).update(state='PR')
        submission = ProjectSubmission.objects.create(
            user=self.peer, course=self.course, course_project=project,
            project_url='https://github.com/example/research', status='in_review',
        )
        return project, PeerReview.objects.create(submission=submission, reviewer=self.learner)

    @patch('content.views.course_project_attempts.notify_review_received', autospec=True)
    def test_review_and_criteria_page_use_the_selected_schema_and_keep_its_scores(self, notify):
        project, review = self._attempt_to_review()
        self.client.force_login(self.learner)
        criteria = reverse('course_project_attempt_criteria', args=[self.course.slug, project.slug])
        review_form = reverse('course_project_review_form', args=[self.course.slug, project.slug, review.submission_id])
        self.assertContains(self.client.get(criteria), '<h2 id="hypothesis">Research hypothesis</h2>', html=True)
        page = self.client.get(review_form)
        self.assertContains(page, 'name="criterion-hypothesis"')
        self.assertNotContains(page, 'name="criterion-implementation"')
        self.assertEqual(self.client.post(review_form, {'criterion-hypothesis': '1'}).status_code, 302)
        notify.assert_called_once_with(review)
        self.client.force_login(self.staff)
        self.assertEqual(self._choose_in_studio(project, 'standard').status_code, 302)
        review.refresh_from_db()
        self.assertTrue(review.is_complete)
        self.assertEqual(review.criteria_scores, {'hypothesis': 1})
        self.assertEqual(self._project('research-one').criteria_set.slug, 'research')

    def test_import_keeps_named_schemas_immutable(self):
        self._import([], project_criteria_sets=self._definitions())
        changed = {'research': {'title': 'Research', 'criteria': STANDARD}}
        with self.assertRaisesMessage(GitHubSyncError, 'Choose a new slug'):
            self._import([], project_criteria_sets=changed)
        self.assertEqual(self.course.project_criteria_sets.get(slug='research').criteria[0]['id'], 'hypothesis')

    def test_import_preserves_criteria_used_in_legacy_reviews(self):
        entry = self._entry('legacy')
        self._import([entry], project_criteria=STANDARD)
        project = self._project('legacy')
        submission = ProjectSubmission.objects.create(
            user=self.peer, course=self.course, course_project=project,
            project_url='https://github.com/example/legacy', status='review_complete',
        )
        review = PeerReview.objects.create(
            submission=submission, reviewer=self.learner,
            is_complete=True, criteria_scores={'implementation': 1},
        )
        with self.assertRaisesMessage(GitHubSyncError, 'already has reviews'):
            self._import([entry], project_criteria=RESEARCH)
        self.assertEqual(self._project('legacy').evaluation_criteria[0]['id'], 'implementation')
        review.refresh_from_db()
        self.assertEqual(review.criteria_scores, {'implementation': 1})
