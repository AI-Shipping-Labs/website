"""Certificate eligibility for completed project work across attempt types."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from content.models import (
    Cohort,
    CohortEnrollment,
    Course,
    CourseCertificate,
    CourseProject,
    Module,
    PeerReview,
    ProjectSubmission,
    Unit,
)
from content.services.peer_review_service import PeerReviewService

User = get_user_model()


class SelfPacedProjectCertificateTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.course = Course.objects.create(
            title='Certificate units', slug='certificate-units-1979',
            peer_review_count=1,
        )
        cls.cohort = Cohort.objects.create(
            course=cls.course, name='Self-paced', mode='self_paced',
            is_active=True,
        )
        cls.module = Module.objects.create(
            course=cls.course, title='Core', slug='core', sort_order=0,
        )
        cls._create_units()
        cls.project = CourseProject.objects.create(
            course=cls.course, cohort=cls.cohort, slug='project',
            title='Project', submission_due_at=None,
            review_due_at=None, peer_review_count=1,
        )
        cls.user = User.objects.create_user(email='certificate-units@test.com')

    @classmethod
    def _create_units(cls):
        cls.lesson = Unit.objects.create(
            module=cls.module, title='Lesson', slug='lesson',
            sort_order=0, kind='lesson',
        )
        cls.homework = Unit.objects.create(
            module=cls.module, title='Homework', slug='homework',
            sort_order=1, kind='homework',
        )
        cls.checklist = Unit.objects.create(
            module=cls.module, title='Checklist', slug='checklist',
            sort_order=2, kind='checklist_item',
        )
        cls.event = Unit.objects.create(
            module=cls.module, title='Live session', slug='live-session',
            sort_order=3, kind='event', session_position=1,
        )

    def _review_scenario(self, *, received_complete=True):
        own = ProjectSubmission.objects.create(
            user=self.user, course=self.course, cohort=self.cohort,
            course_project=self.project, project_url='https://example.com/own',
            status='in_review',
        )
        peer = User.objects.create_user(email='certificate-peer@test.com')
        peer_submission = ProjectSubmission.objects.create(
            user=peer, course=self.course, cohort=self.cohort,
            course_project=self.project, project_url='https://example.com/peer',
            status='in_review',
        )
        received = PeerReview.objects.create(
            submission=own, reviewer=peer, is_complete=received_complete,
        )
        PeerReview.objects.create(
            submission=peer_submission, reviewer=self.user, is_complete=True,
        )
        return own, received

    def test_scored_project_requires_passing_result(self):
        own, received = self._review_scenario()
        self.course.project_passing_score = 1
        self.course.save(update_fields=['project_passing_score'])
        self.assertIsNone(PeerReviewService.check_certificate_eligibility(
            self.user, self.course, self.project,
        ))

        self.project.evaluation_criteria = [{
            'id': 'quality', 'title': 'Quality', 'type': 'scale',
            'options': [{'text': 'Incomplete', 'points': 0}, {'text': 'Complete', 'points': 1}],
        }]
        self.project.save(update_fields=['evaluation_criteria'])
        received.criteria_scores = {'quality': 0}
        received.save(update_fields=['criteria_scores'])
        PeerReview.objects.filter(reviewer=self.user).update(criteria_scores={'quality': 1})

        self.assertIsNone(PeerReviewService.check_certificate_eligibility(
            self.user, self.course, self.project,
        ))

        received.criteria_scores = {'quality': 1}
        received.save(update_fields=['criteria_scores'])
        PeerReviewService.check_and_update_submission_status(own)
        self.assertEqual(CourseCertificate.objects.get(user=self.user).submission, own)

    def _dated_reviewed_attempt(self):
        today = timezone.localdate()
        dated_cohort = Cohort.objects.create(
            course=self.course, name='Dated', mode='cohort', is_active=True,
            start_date=today - timedelta(days=1),
            end_date=today + timedelta(days=1),
        )
        now = timezone.now()
        dated_project = CourseProject.objects.create(
            course=self.course, cohort=dated_cohort, slug='dated-project',
            title='Dated project', submission_due_at=now,
            review_due_at=now + timedelta(days=1), peer_review_count=1,
        )
        dated_own = ProjectSubmission.objects.create(
            user=self.user, course=self.course, cohort=dated_cohort,
            course_project=dated_project, project_url='https://example.com/dated',
            status='review_complete',
        )
        dated_peer = User.objects.create_user(email='dated-peer@test.com')
        dated_peer_submission = ProjectSubmission.objects.create(
            user=dated_peer, course=self.course, cohort=dated_cohort,
            course_project=dated_project, project_url='https://example.com/dated-peer',
        )
        PeerReview.objects.create(
            submission=dated_own, reviewer=dated_peer, is_complete=True,
        )
        PeerReview.objects.create(
            submission=dated_peer_submission, reviewer=self.user, is_complete=True,
        )

    def test_final_review_uses_self_paced_attempt_not_earlier_dated_attempt(self):
        self._dated_reviewed_attempt()
        self_paced_own, final_review = self._review_scenario(received_complete=False)

        final_review.is_complete = True
        final_review.save(update_fields=['is_complete'])
        PeerReviewService.check_and_update_submission_status(self_paced_own)

        certificate = CourseCertificate.objects.get(user=self.user, course=self.course)
        self.assertEqual(certificate.submission, self_paced_own)
        self.assertEqual(CourseCertificate.objects.filter(user=self.user).count(), 1)


class DatedAndLegacyProjectCertificateTest(TestCase):
    def _course_and_user(self, attempt_kind):
        course = Course.objects.create(
            title=f'{attempt_kind} certificate',
            slug=f'{attempt_kind}-certificate', peer_review_count=1,
        )
        user = User.objects.create_user(email=f'{attempt_kind}@test.com')
        self_paced = Cohort.objects.create(
            course=course, name='Unrelated Self-paced', mode='self_paced',
            is_active=True,
        )
        CohortEnrollment.objects.create(user=user, cohort=self_paced)
        return course, user

    def _review_scenario(self, course, user, project, cohort, attempt_kind):
        own = ProjectSubmission.objects.create(
            user=user, course=course, cohort=cohort, course_project=project,
            project_url='https://example.com/own', status='review_complete',
        )
        peer = User.objects.create_user(email=f'{attempt_kind}-peer@test.com')
        peer_submission = ProjectSubmission.objects.create(
            user=peer, course=course, cohort=cohort, course_project=project,
            project_url='https://example.com/peer', status='review_complete',
        )
        PeerReview.objects.create(submission=own, reviewer=peer, is_complete=True)
        PeerReview.objects.create(
            submission=peer_submission, reviewer=user, is_complete=True,
        )
        return own

    def _assert_reviewed_completion_eligible(self, attempt_kind):
        course, user = self._course_and_user(attempt_kind)
        project, cohort = self._project_scope(course, attempt_kind)
        own = self._review_scenario(course, user, project, cohort, attempt_kind)

        certificate = PeerReviewService.check_certificate_eligibility(
            user, course, course_project=project,
        )

        self.assertEqual(certificate.submission, own)

    def _project_scope(self, course, attempt_kind):
        if attempt_kind == 'legacy':
            return None, None
        today = timezone.localdate()
        cohort = Cohort.objects.create(
            course=course, name='Dated', mode='cohort', is_active=True,
            start_date=today - timedelta(days=1),
            end_date=today + timedelta(days=1),
        )
        now = timezone.now()
        project = CourseProject.objects.create(
            course=course, cohort=cohort, slug='project', title='Project',
            submission_due_at=now, review_due_at=now + timedelta(days=1),
            peer_review_count=1,
        )
        return project, cohort

    def test_reviewed_project_completion_qualifies_without_curriculum_units(self):
        for attempt_kind in ('dated', 'legacy'):
            with self.subTest(attempt_kind=attempt_kind):
                self._assert_reviewed_completion_eligible(attempt_kind)
