"""AISL reminder audiences are resolved from current coursework at send time."""

from datetime import timedelta
from unittest.mock import patch

from community_base.coursework.deadline_reminders import ReminderCheckpoint
from community_base.coursework.deadlines import DeadlineStage
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from content.models import Cohort, CohortEnrollment, Course, CourseProject, PeerReview, ProjectSubmission
from content.models.homework import Homework, Submission
from content.models.peer_review import ProjectState
from content.services.coursework_reminders import candidates, send_reminder
from email_app.services.relay_campaigns import submit_transient_list


class CourseworkReminderAudienceTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        course = Course.objects.create(title='Buildcamp fixture', slug='buildcamp-fixture', status='published',
                                       maven_course_key='maven-fixture', peer_review_enabled=True)
        cls.cohort = Cohort.objects.create(course=course, name='Live cohort')
        cls.deadline = timezone.now() + timedelta(hours=12)
        cls.homework = Homework.objects.create(cohort=cls.cohort, title='Homework', slug='hw', due_date=cls.deadline)
        cls.project = CourseProject.objects.create(
            course=course, cohort=cls.cohort, title='Project', slug='p', submission_due_at=cls.deadline,
            review_due_at=cls.deadline + timedelta(days=4),
        )
        cls.learner1 = get_user_model().objects.create_user(email='learner1@example.com')
        cls.learner2 = get_user_model().objects.create_user(email='learner2@example.com')
        cls.opted_out = get_user_model().objects.create_user(
            email='opted-out@example.com', email_preferences={'maven_emails': False},
        )
        for user in (cls.learner1, cls.learner2, cls.opted_out):
            CohortEnrollment.objects.create(cohort=cls.cohort, user=user)

    def _project_submission(self, user):
        return ProjectSubmission.objects.create(
            course=self.project.course, cohort=self.cohort, course_project=self.project, user=user,
            project_url='https://github.com/example/project',
        )

    def _relay_ack(self, **payload):
        total = len(payload['members'])
        return {
            'idempotency_key': payload['idempotency_key'], 'template_key': payload['template_key'],
            'created_count': total, 'enqueued_count': total, 'skipped_count': 0,
            'idempotent_replay_count': 0, 'skipped': [],
        }

    @patch('content.services.deadline_notices.submit_transient_list')
    def test_homework_and_project_exclude_submitted_and_maven_opt_out(self, send):
        send.side_effect = self._relay_ack
        enrollment = CohortEnrollment.objects.get(cohort=self.cohort, user=self.learner1)
        Submission.objects.create(homework=self.homework, student=self.learner1, enrollment=enrollment)
        self._project_submission(self.learner2)
        for stage, item_id, expected in (
            (DeadlineStage.HOMEWORK, self.homework.pk, self.learner2),
            (DeadlineStage.PROJECT_SUBMISSION, self.project.pk, self.learner1),
        ):
            with self.subTest(stage=stage):
                send_reminder(stage, item_id, self.deadline, ReminderCheckpoint.DAY_BEFORE, f'test-{stage}')
                payload = send.call_args.kwargs
                self.assertEqual(payload['category'], 'deadline-reminders')
                self.assertEqual(payload['idempotency_key'], f'test-{stage}')
                self.assertEqual([member['email'] for member in payload['members']], [expected.email])
        self.assertEqual(send.call_count, 2)

    @patch('content.services.deadline_notices.submit_transient_list')
    def test_review_uses_actual_assignment_midpoint_and_only_unfinished_reviewers(self, send):
        send.side_effect = self._relay_ack
        self.project.state = ProjectState.PEER_REVIEWING
        self.project.save(update_fields=['state'])
        submission = self._project_submission(self.learner1)
        pending = PeerReview.objects.create(submission=submission, reviewer=self.learner2)
        PeerReview.objects.create(submission=submission, reviewer=self.learner1, is_complete=True)
        PeerReview.objects.create(submission=submission, reviewer=self.opted_out)
        (target,) = candidates(DeadlineStage.PROJECT_REVIEW, timezone.now())
        self.assertEqual(target.opened_at, pending.assigned_at)
        send_reminder(DeadlineStage.PROJECT_REVIEW, self.project.pk, target.deadline, ReminderCheckpoint.MIDPOINT, 'midpoint')
        payload = send.call_args.kwargs
        self.assertEqual([member['email'] for member in payload['members']], [self.learner2.email])
        self.assertIn('reviews', payload['members'][0]['metadata']['text_body'])
        pending.is_complete = True
        pending.save(update_fields=['is_complete'])
        send_reminder(DeadlineStage.PROJECT_REVIEW, self.project.pk, target.deadline, ReminderCheckpoint.DAY_BEFORE, 'day-before')
        self.assertEqual(send.call_count, 1)

    @patch('content.services.deadline_notices.submit_transient_list')
    def test_rescheduled_or_closed_work_is_skipped(self, send):
        send_reminder(DeadlineStage.HOMEWORK, self.homework.pk, self.deadline - timedelta(hours=1),
                      ReminderCheckpoint.DAY_BEFORE, 'stale')
        CourseProject.objects.filter(pk=self.project.pk).update(state=ProjectState.COMPLETED)
        send_reminder(DeadlineStage.PROJECT_SUBMISSION, self.project.pk, self.deadline,
                      ReminderCheckpoint.DAY_BEFORE, 'closed')
        send.assert_not_called()


class CourseworkReminderTransportTest(SimpleTestCase):
    @patch('email_app.services.relay_campaigns._campaign_api_request')
    def test_category_is_sent_in_relay_field_that_applies_recipient_preferences(self, request):
        submit_transient_list(
            list_key='deadline-reference', name='Deadline reminder', template_key='raw_transactional',
            idempotency_key='deadline-reference', members=[], category='deadline-reminders',
        )
        self.assertEqual(request.call_args.args, ('POST', '/api/transient-recipient-lists/transactional-send'))
        body = request.call_args.kwargs['payload']
        self.assertEqual(body['category_tag'], 'deadline-reminders')
        self.assertNotIn('category', body)
