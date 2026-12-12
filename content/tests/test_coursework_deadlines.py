"""AISL deadline sweep against the site's current learner models."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from community_base.coursework.deadlines import DeadlineAction, DeadlineStage, close_due_deadlines
from django.contrib.auth import get_user_model
from django.test import TestCase

from content.models import Cohort, Course, CourseProject, PeerReview, ProjectSubmission
from content.models.homework import Homework, HomeworkState
from content.models.peer_review import ProjectState
from content.services.coursework_deadlines import run_action
from content.services.deadline_notices import send_relay_project_results
from content.sync_parsers.families.course_projects import _upsert_attempt
from website.settings import COMMUNITY_BASE

NOMINAL = datetime(2026, 12, 14, 22, 59, tzinfo=UTC)
START_AT = NOMINAL - timedelta(hours=12)
GRACE = timedelta(hours=12)


class CourseworkDeadlineAdapterTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.course = Course.objects.create(
            title='Course', slug='test-course', status='published', peer_review_enabled=True,
        )
        cls.cohort = Cohort.objects.create(course=cls.course, name='Current', mode='cohort')
        cls.homework = Homework.objects.create(cohort=cls.cohort, title='Homework', slug='hw', due_date=NOMINAL)
        cls.project = CourseProject.objects.create(
            course=cls.course, cohort=cls.cohort, title='Project', slug='project',
            submission_due_at=NOMINAL, review_due_at=NOMINAL + timedelta(days=7),
        )
        for number in range(2):
            user = get_user_model().objects.create_user(email=f'student{number}@example.com')
            ProjectSubmission.objects.create(
                user=user, course=cls.course, cohort=cls.cohort, course_project=cls.project,
                project_url=f'https://github.com/example/project{number}',
            )

    def setUp(self):
        self.enterContext(self.settings(COMMUNITY_BASE={**COMMUNITY_BASE, 'COURSEWORK_DEADLINE_START_AT': START_AT}))

    @patch('community_base.coursework.deadlines.dispatch_after_commit')
    def test_sweep_preserves_grace_then_transitions_and_enqueues_independent_actions(self, dispatch):
        before_cutoff = NOMINAL + GRACE - timedelta(seconds=1)
        result = close_due_deadlines(now=before_cutoff)
        self.assertEqual(sum(result.values()), 0)
        self.assertTrue(self.project.is_submission_open(before_cutoff))
        dispatch.assert_not_called()

        cutoff = NOMINAL + GRACE
        self.assertFalse(self.project.is_submission_open(cutoff))
        result = close_due_deadlines(now=cutoff)
        self.assertEqual(result[DeadlineStage.HOMEWORK], 1)
        self.assertEqual(result[DeadlineStage.PROJECT_SUBMISSION], 1)
        self.project.refresh_from_db()
        self.homework.refresh_from_db()
        self.assertEqual(self.project.state, ProjectState.PEER_REVIEWING)
        self.assertEqual(self.homework.state, HomeworkState.SCORED)
        self.assertEqual(PeerReview.objects.filter(submission__course_project=self.project).count(), 2)
        self.assertEqual(sum(close_due_deadlines(now=cutoff).values()), 0)

        review_cutoff = self.project.review_due_at + GRACE
        self.assertTrue(self.project.is_review_open(review_cutoff - timedelta(seconds=1)))
        result = close_due_deadlines(now=review_cutoff)
        self.assertEqual(result[DeadlineStage.PROJECT_REVIEW], 1)
        self.project.refresh_from_db()
        self.assertEqual(self.project.state, ProjectState.COMPLETED)
        self.assertEqual(
            [entry.args[2]['action'] for entry in dispatch.call_args_list],
            [DeadlineAction.HOMEWORK_RESULTS, DeadlineAction.PEER_ASSIGNMENTS,
             DeadlineAction.PROJECT_RESULTS, DeadlineAction.ISSUE_CERTIFICATES],
        )

    @patch('community_base.coursework.deadlines.dispatch_after_commit')
    def test_sweep_never_replays_past_deadlines(self, dispatch):
        Homework.objects.filter(pk=self.homework.pk).update(due_date=START_AT - timedelta(days=1))
        CourseProject.objects.filter(pk=self.project.pk).update(submission_due_at=START_AT - timedelta(days=1))
        result = close_due_deadlines(now=NOMINAL + GRACE)
        self.assertEqual(sum(result.values()), 0)
        dispatch.assert_not_called()


    @patch('content.services.deadline_notices.submit_transient_list')
    def test_project_results_uses_one_exact_attempt_batch_and_reuses_its_receipt(self, submit):
        def relay_ack(**call):
            return {
                'idempotency_key': call['idempotency_key'],
                'created_count': 0,
                'idempotent_replay_count': 2,
                'template_key': call['template_key'],
                'enqueued_count': 0,
                'skipped_count': 0,
                'skipped': [{'reason': 'suppressed'}],
            }

        submit.side_effect = relay_ack
        self.project.state = ProjectState.COMPLETED
        self.project.save(update_fields=['state'])
        run_action(DeadlineAction.PROJECT_RESULTS, self.project.pk)
        retry = send_relay_project_results(self.project)
        self.assertTrue(retry.already_sent)
        self.assertEqual(retry.status.enqueued_count, 1)
        self.assertEqual(retry.status.suppressed_count, 1)
        self.assertEqual(submit.call_count, 1)
        self.assertEqual(
            [member['email'] for member in submit.call_args.kwargs['members']],
            ['student0@example.com', 'student1@example.com'],
        )

    @patch('content.services.deadline_notices.submit_transient_list')
    def test_project_results_for_an_empty_attempt_is_a_no_op(self, submit):
        self.project.state = ProjectState.COMPLETED
        self.project.save(update_fields=['state'])
        ProjectSubmission.objects.filter(course_project=self.project).delete()
        run_action(DeadlineAction.PROJECT_RESULTS, self.project.pk)
        submit.assert_not_called()


    @patch('community_base.coursework.deadlines.dispatch_after_commit')
    def test_outage_extension_preserves_a_review_window_and_survives_content_resync(self, dispatch):
        old_due = self.project.review_due_at
        actual_start = old_due + timedelta(days=1)
        changed = close_due_deadlines(now=actual_start)
        self.assertEqual(changed[DeadlineStage.PROJECT_SUBMISSION], 1)
        self.assertEqual(changed[DeadlineStage.PROJECT_REVIEW], 0)
        self.project.refresh_from_db()
        self.assertGreaterEqual(self.project.review_due_at, actual_start + timedelta(days=7))
        self.assertTrue(self.project.is_review_open(actual_start))
        self.assertEqual(self.project.review_deadline_rescheduled_from, old_due)

        extended_due = self.project.review_due_at
        _upsert_attempt(self.course, self.project.slug, {'review_due_at': old_due})
        self.project.refresh_from_db()
        self.assertEqual(self.project.review_due_at, extended_due)
        amended_due = extended_due + timedelta(days=4)
        _upsert_attempt(self.course, self.project.slug, {'review_due_at': amended_due})
        self.project.refresh_from_db()
        self.assertEqual(self.project.review_due_at, amended_due)
        self.assertIsNone(self.project.review_deadline_rescheduled_from)

    @patch('community_base.coursework.deadlines.dispatch_after_commit')
    def test_draft_courses_are_not_automatically_processed(self, dispatch):
        Course.objects.filter(pk=self.course.pk).update(status='draft')
        result = close_due_deadlines(now=NOMINAL + GRACE)
        self.assertEqual(sum(result.values()), 0)
        dispatch.assert_not_called()
