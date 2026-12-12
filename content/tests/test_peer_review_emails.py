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
