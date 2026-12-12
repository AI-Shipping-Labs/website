"""Tests for coursework.review_assigned emails during peer-review batching."""

from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from community_base.jobs.models import JobIntent
from community_base.mail.models import EmailDelivery
from community_base.mail.service import MailError
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from content.models import (
    Cohort,
    CohortEnrollment,
    Course,
    CourseProject,
    PeerReview,
    ProjectSubmission,
)
from content.models.peer_review import ProjectState
from content.services.peer_review_service import PeerReviewService
from notifications.models import Notification

User = get_user_model()

SITE = 'https://aishippinglabs.com'


@override_settings(SITE_BASE_URL=SITE)
class PeerReviewAssignedEmailTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.course = Course.objects.create(
            title='AI Buildcamp',
            slug='ai-buildcamp', status='published',
            peer_review_enabled=True,
            peer_review_count=2,
            peer_review_deadline_days=7,
        )
        now = timezone.now()
        cls.cohort = Cohort.objects.create(
            course=cls.course,
            name='Cohort 4',
            external_key='4',
            start_date=(now - timedelta(days=20)).date(),
            end_date=(now + timedelta(days=10)).date(),
        )
        cls.project = CourseProject.objects.create(
            course=cls.course,
            cohort=cls.cohort,
            slug='attempt-1',
            title='Attempt 1',
            state=ProjectState.COLLECTING_SUBMISSIONS,
            submission_due_at=now - timedelta(hours=2),
            review_due_at=now + timedelta(days=5),
            peer_review_count=2,
        )
        cls.learners = [
            User.objects.create_user(
                email=f'learner-{idx}@test.com',
                first_name=f'Learner{idx}',
                preferred_timezone='Europe/Berlin',
            )
            for idx in range(3)
        ]
        cls.submissions = []
        for learner in cls.learners:
            CohortEnrollment.objects.create(cohort=cls.cohort, user=learner)
            cls.submissions.append(
                ProjectSubmission.objects.create(
                    user=learner,
                    course=cls.course,
                    cohort=cls.cohort,
                    course_project=cls.project,
                    project_url=f'https://github.com/{learner.first_name.lower()}/repo',
                )
            )

    def _assignment_intents(self):
        return JobIntent.objects.filter(handler='coursework.deadline_action', payload__action='peer_assignments')

    def test_dated_batch_queues_one_bulk_review_assignment_intent(self):
        result = PeerReviewService.form_batches_for_course(self.course)
        self.assertEqual(result['batched'], 3)
        self.assertEqual(result['reviews_assigned'], 6)
        self.assertEqual(list(self._assignment_intents().values_list('payload__target_id', flat=True)), [self.project.pk])
        self.assertFalse(EmailDelivery.objects.filter(purpose='coursework.review_assigned').exists())
        self.assertEqual(Notification.objects.filter(user__in=self.learners).count(), 3)

    def test_rerunning_assignment_does_not_duplicate_bulk_notice(self):
        PeerReviewService.form_batches_for_course(self.course)
        PeerReviewService.form_batches_for_course(self.course)
        self.assertEqual(self._assignment_intents().count(), 1)

    def test_legacy_unscoped_notice_failure_does_not_block_batch_or_peers(self):
        CourseProject.objects.filter(pk=self.project.pk).update(cohort=None)
        failing_email = self.learners[0].email

        def fail_first_learner(user, *args, **kwargs):
            if user.email == failing_email:
                raise MailError('simulated failure')
            return EmailDelivery.objects.create(
                purpose='coursework.review_assigned',
                recipient_user=user,
                recipient_email=user.email,
                idempotency_key=kwargs['idempotency_key'],
            )

        with patch('email_app.package_mail.send_package_mail', side_effect=fail_first_learner):
            result = PeerReviewService.form_batches_for_course(self.course)

        self.assertEqual(result['batched'], 3)
        self.assertEqual(Notification.objects.filter(user__in=self.learners).count(), 3)
        self.assertEqual(
            EmailDelivery.objects.filter(purpose='coursework.review_assigned').count(),
            2,
        )

    def test_studio_assignment_queues_bulk_notice(self):
        staff = User.objects.create_user(email='staff@test.com', is_staff=True)
        self.client.force_login(staff)
        response = self.client.post(
            reverse('studio_peer_review_form_batch', kwargs={'course_id': self.course.pk}),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self._assignment_intents().count(), 1)

    def test_management_command_queues_bulk_notice(self):
        out = StringIO()
        call_command('form_review_batches', stdout=out)
        self.assertEqual(self._assignment_intents().count(), 1)


@override_settings(SITE_BASE_URL=SITE)
class SelfPacedReviewAssignedEmailTests(TestCase):
    def test_self_paced_batch_sends_email_without_due_date(self):
        course = Course.objects.create(
            title='Self Paced Course',
            slug='self-paced-course',
            peer_review_enabled=True,
            peer_review_count=1,
        )
        cohort = Cohort.objects.create(
            course=course, name='Self-paced', mode='self_paced', is_active=True,
        )
        project = CourseProject.objects.create(
            course=course,
            cohort=cohort,
            slug='capstone',
            title='Capstone',
            submission_due_at=None,
            review_due_at=None,
            peer_review_count=1,
        )
        learners = []
        for idx in range(2):
            user = User.objects.create_user(email=f'sp-{idx}@test.com', first_name=f'SP{idx}')
            CohortEnrollment.objects.create(cohort=cohort, user=user)
            ProjectSubmission.objects.create(
                user=user,
                course=course,
                cohort=cohort,
                course_project=project,
                project_url=f'https://example.com/{idx}',
            )
            learners.append(user)

        result = PeerReviewService.form_self_paced_batches_for_project(project)
        self.assertEqual(result['batched'], 2)
        deliveries = EmailDelivery.objects.filter(
            purpose='coursework.review_assigned',
            recipient_user__in=learners,
        )
        self.assertEqual(deliveries.count(), 2)
        self.assertIsNone(deliveries.first().context_data['due_date'])


@override_settings(SITE_BASE_URL=SITE)
class ReviewReceivedEmailTests(TestCase):
    """coursework.review_received fires once per completed AISL review."""

    CRITERIA = [
        {'id': 'readme', 'title': 'Problem description', 'description': '', 'type': 'scale', 'options': [
            {'points': 0, 'text': 'Not described'}, {'points': 2, 'text': 'Clearly described'},
        ]},
        {'id': 'tests', 'title': 'Testing', 'description': '', 'type': 'scale', 'options': [
            {'points': 0, 'text': 'No tests'}, {'points': 1, 'text': 'Unit tests'},
        ]},
    ]

    @classmethod
    def setUpTestData(cls):
        cls.course = Course.objects.create(
            title='AI Buildcamp', slug='ai-buildcamp', status='published',
            peer_review_enabled=True, peer_review_count=1,
        )
        now = timezone.now()
        cls.cohort = Cohort.objects.create(
            course=cls.course,
            name='Cohort 4',
            external_key='4',
            start_date=(now - timedelta(days=20)).date(),
            end_date=(now + timedelta(days=10)).date(),
        )
        cls.project = CourseProject.objects.create(
            course=cls.course,
            cohort=cls.cohort,
            slug='attempt-1',
            title='Attempt 1',
            state='PR',
            submission_due_at=now - timedelta(days=1),
            review_due_at=now + timedelta(days=6),
            peer_review_count=1,
            evaluation_criteria=cls.CRITERIA,
        )
        cls.author = User.objects.create_user(email='author@test.com', first_name='Author')
        cls.reviewer = User.objects.create_user(email='reviewer@test.com', first_name='Reviewer')
        for user in (cls.author, cls.reviewer):
            CohortEnrollment.objects.create(cohort=cls.cohort, user=user)
        cls.submission = ProjectSubmission.objects.create(
            user=cls.author,
            course=cls.course,
            cohort=cls.cohort,
            course_project=cls.project,
            project_url='https://github.com/author/repo',
            status='in_review',
        )
        cls.review = PeerReview.objects.create(submission=cls.submission, reviewer=cls.reviewer)

    def _received_deliveries(self):
        return EmailDelivery.objects.filter(purpose='coursework.review_received')

    def test_attempt_submit_queues_review_received_for_the_author(self):
        self.client.force_login(self.reviewer)
        response = self.client.post(
            f'/courses/ai-buildcamp/projects/attempt-1/reviews/{self.submission.pk}',
            {'criterion-readme': '1', 'criterion-tests': '1', 'feedback': 'Great work!'},
        )
        self.assertEqual(response.status_code, 302)
        (delivery,) = self._received_deliveries()
        self.assertEqual(delivery.recipient_email, 'author@test.com')
        self.assertEqual(delivery.idempotency_key, f'coursework.review_received:{self.review.pk}')
        self.assertEqual(delivery.context_data['course_slug'], 'ai-buildcamp')
        self.assertEqual(delivery.context_data['project_title'], 'Attempt 1')

    def test_attempt_draft_queues_no_review_received(self):
        self.client.force_login(self.reviewer)
        response = self.client.post(
            f'/courses/ai-buildcamp/projects/attempt-1/reviews/{self.submission.pk}',
            {'criterion-readme': '1', 'feedback': 'Missing one criterion.'},
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(self._received_deliveries().exists())

    def test_attempt_resubmit_does_not_duplicate_review_received(self):
        self.client.force_login(self.reviewer)
        url = f'/courses/ai-buildcamp/projects/attempt-1/reviews/{self.submission.pk}'
        data = {'criterion-readme': '1', 'criterion-tests': '1', 'feedback': 'Great work!'}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(self._received_deliveries().count(), 1)

    def test_review_received_failure_does_not_block_submit(self):
        self.client.force_login(self.reviewer)
        with patch(
            'email_app.package_mail.send_package_mail',
            side_effect=MailError('simulated failure'),
        ):
            response = self.client.post(
                f'/courses/ai-buildcamp/projects/attempt-1/reviews/{self.submission.pk}',
                {'criterion-readme': '1', 'criterion-tests': '1', 'feedback': 'Great work!'},
            )
        self.assertEqual(response.status_code, 302)
        self.review.refresh_from_db()
        self.assertTrue(self.review.is_complete)
        self.assertFalse(self._received_deliveries().exists())

    def test_legacy_review_form_submit_queues_review_received(self):
        legacy = ProjectSubmission.objects.create(
            user=self.author, course=self.course,
            project_url='https://github.com/author/legacy',
            description='Legacy project', status='in_review',
        )
        PeerReview.objects.create(submission=legacy, reviewer=self.reviewer)
        self.client.force_login(self.reviewer)
        response = self.client.post(
            f'/courses/ai-buildcamp/reviews/{legacy.pk}',
            {'score': '4', 'feedback': 'Looks good!'},
        )
        self.assertEqual(response.status_code, 302)
        (delivery,) = self._received_deliveries()
        self.assertEqual(delivery.recipient_email, 'author@test.com')
        self.assertEqual(delivery.context_data['course_slug'], 'ai-buildcamp')
        self.assertIsNone(delivery.context_data['project_slug'])

    def test_api_review_submit_queues_review_received(self):
        import json as jsonlib

        legacy = ProjectSubmission.objects.create(
            user=self.author, course=self.course,
            project_url='https://github.com/author/api',
            status='in_review',
        )
        PeerReview.objects.create(submission=legacy, reviewer=self.reviewer)
        self.client.force_login(self.reviewer)
        response = self.client.post(
            f'/api/courses/ai-buildcamp/reviews/{legacy.pk}',
            data=jsonlib.dumps({'score': 4, 'feedback': 'Good work'}),
            content_type='application/json',
        )
        self.assertTrue(response.json()['is_complete'])
        (delivery,) = self._received_deliveries()
        self.assertEqual(delivery.recipient_email, 'author@test.com')


@override_settings(SITE_BASE_URL=SITE)
class AssignmentNoticeBackfillTests(TestCase):
    """Re-running assignment on a batched attempt queues nothing; backfill is explicit."""

    @classmethod
    def setUpTestData(cls):
        cls.course = Course.objects.create(
            title='AI Buildcamp', slug='ai-buildcamp', status='published',
            peer_review_enabled=True, peer_review_count=2,
            peer_review_deadline_days=7,
        )
        now = timezone.now()
        cls.cohort = Cohort.objects.create(
            course=cls.course,
            name='Cohort 4',
            external_key='4',
            start_date=(now - timedelta(days=20)).date(),
            end_date=(now + timedelta(days=10)).date(),
            is_active=True,
        )
        cls.project = CourseProject.objects.create(
            course=cls.course,
            cohort=cls.cohort,
            slug='attempt-1',
            title='Attempt 1',
            state='CS',
            submission_due_at=now - timedelta(hours=2),
            review_due_at=now + timedelta(days=5),
            peer_review_count=2,
        )
        cls.learners = [
            User.objects.create_user(email=f'learner-{idx}@test.com', first_name=f'Learner{idx}')
            for idx in range(3)
        ]
        for learner in cls.learners:
            CohortEnrollment.objects.create(cohort=cls.cohort, user=learner)
            ProjectSubmission.objects.create(
                user=learner,
                course=cls.course,
                cohort=cls.cohort,
                course_project=cls.project,
                project_url=f'https://github.com/{learner.first_name.lower()}/repo',
            )

    def _assignment_intents(self):
        return JobIntent.objects.filter(handler='coursework.deadline_action', payload__action='peer_assignments')

    def test_rerun_after_full_batch_queues_no_new_notice(self):
        first = PeerReviewService.form_batches_for_project(self.project, allow_early=True)
        self.assertEqual(first['reviews_assigned'], 6)
        intents_after_first = self._assignment_intents().count()
        second = PeerReviewService.form_batches_for_project(self.project, allow_early=True)
        self.assertEqual(second['batched'], 0)
        self.assertEqual(second['reviews_assigned'], 0)
        self.assertEqual(self._assignment_intents().count(), intents_after_first)

    def test_requeue_assignment_notices_queues_for_open_attempt(self):
        PeerReviewService.form_batches_for_project(self.project, allow_early=True)
        CourseProject.objects.filter(pk=self.project.pk).update(state='PR')
        self.project.refresh_from_db()
        # The notice went missing after batching; the backfill restores it.
        self._assignment_intents().delete()
        result = PeerReviewService.requeue_assignment_notices(self.project)
        self.assertEqual(result, {'queued': True, 'assignments': 6})
        self.assertEqual(self._assignment_intents().count(), 1)
        # Repeating the backfill creates no duplicate intent.
        result = PeerReviewService.requeue_assignment_notices(self.project)
        self.assertEqual(result, {'queued': True, 'assignments': 6})
        self.assertEqual(self._assignment_intents().count(), 1)

    def test_requeue_assignment_notices_refuses_completed_attempt(self):
        PeerReviewService.form_batches_for_project(self.project, allow_early=True)
        CourseProject.objects.filter(pk=self.project.pk).update(state='CO')
        self.project.refresh_from_db()
        before = self._assignment_intents().count()
        result = PeerReviewService.requeue_assignment_notices(self.project)
        self.assertEqual(result, {'queued': False, 'reason': 'unexpected_state:CO'})
        self.assertEqual(self._assignment_intents().count(), before)

    def test_requeue_assignment_notices_refuses_attempt_without_assignments(self):
        before = self._assignment_intents().count()
        result = PeerReviewService.requeue_assignment_notices(self.project)
        self.assertEqual(result, {'queued': False, 'reason': 'no_assignments'})
        self.assertEqual(self._assignment_intents().count(), before)

    def test_backfill_command_queues_for_open_attempt(self):
        PeerReviewService.form_batches_for_project(self.project, allow_early=True)
        CourseProject.objects.filter(pk=self.project.pk).update(state='PR')
        self._assignment_intents().delete()
        out = StringIO()
        call_command(
            'backfill_peer_assignment_notices',
            '--course', 'ai-buildcamp', '--project', 'attempt-1', '--cohort', '4',
            stdout=out,
        )
        self.assertIn('Queued peer-assignment notices', out.getvalue())
        self.assertEqual(self._assignment_intents().count(), 1)

    def test_backfill_command_refuses_completed_attempt(self):
        PeerReviewService.form_batches_for_project(self.project, allow_early=True)
        CourseProject.objects.filter(pk=self.project.pk).update(state='CO')
        from django.core.management.base import CommandError

        before = self._assignment_intents().count()
        with self.assertRaises(CommandError):
            call_command(
                'backfill_peer_assignment_notices',
                '--course', 'ai-buildcamp', '--project', 'attempt-1',
                stdout=StringIO(),
            )
        self.assertEqual(self._assignment_intents().count(), before)
