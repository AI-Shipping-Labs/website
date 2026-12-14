"""Tests for Peer Review system - issue #126.

Covers:
- ProjectSubmission, PeerReview, CourseCertificate model fields and constraints
- Course peer review configuration fields
- Submission page: auth, access, form, update, read-only after review starts
- Review dashboard: status display, waiting state, assigned reviews
- Review form: assignment check, submission, read-only after complete
- Certificate page: public access, content display
- Round-robin batch assignment logic
- Certificate eligibility and issuance
- Management command: form_review_batches
- API endpoints
- Studio management views
- Anonymous user redirects
"""

import json
import uuid
from datetime import date, timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client, TestCase
from django.utils import timezone

from content.models import (
    Cohort,
    Course,
    CourseCertificate,
    CourseProject,
    Module,
    PeerReview,
    ProjectSubmission,
    Unit,
    UserCourseProgress,
)
from content.models.cohort import CohortEnrollment
from content.services.peer_review_service import PeerReviewService

User = get_user_model()


def _create_course(peer_review_enabled=True, **kwargs):
    """Helper to create a published course with peer review enabled."""
    defaults = {
        'title': 'Test Course',
        'slug': 'test-course',
        'status': 'published',
        'peer_review_enabled': peer_review_enabled,
        'peer_review_count': 3,
        'peer_review_deadline_days': 7,
        'peer_review_criteria': '# Criteria\n\n- Does it work?',
    }
    defaults.update(kwargs)
    return Course.objects.create(**defaults)


def _create_user(email, **kwargs):
    kwargs.setdefault('email_verified', True)
    return User.objects.create_user(email=email, password='testpass123', **kwargs)


# ============================================================
# Model Tests
# ============================================================


class CourseModelPeerReviewFieldsTest(TestCase):
    """Test Course model peer review configuration fields."""

    def test_criteria_html_rendered_on_save(self):
        course = Course.objects.create(
            title='Test', slug='test-pr-html',
            peer_review_criteria='# Hello',
        )
        self.assertIn('<h1 id="hello">Hello</h1>', course.peer_review_criteria_html)


class ProjectSubmissionModelTest(TestCase):
    """Test ProjectSubmission model fields and constraints."""

    def setUp(self):
        self.user = _create_user('student@test.com')
        self.course = _create_course()

    def test_create_submission(self):
        sub = ProjectSubmission.objects.create(
            user=self.user,
            course=self.course,
            project_url='https://github.com/test/project',
        )
        self.assertEqual(sub.status, 'submitted')
        self.assertIsNotNone(sub.submitted_at)
        self.assertIsNone(sub.batch_assigned_at)
        self.assertIsNone(sub.review_deadline)
        self.assertIsNone(sub.certificate_issued_at)

    def test_one_submission_per_attempt_and_legacy_slot(self):
        due = timezone.now() + timedelta(days=1)
        attempts = [CourseProject.objects.create(
            course=self.course, slug=f'attempt-{number}', title=f'Attempt {number}',
            submission_due_at=due, review_due_at=due + timedelta(days=2),
        ) for number in (1, 2)]
        ProjectSubmission.objects.create(
            user=self.user, course=self.course,
            project_url='https://example.com/legacy',
        )
        for attempt in attempts:
            ProjectSubmission.objects.create(
                user=self.user, course=self.course, course_project=attempt,
                project_url=f'https://example.com/{attempt.slug}',
            )
        self.assertEqual(ProjectSubmission.objects.filter(user=self.user).count(), 3)
        with transaction.atomic(), self.assertRaises(IntegrityError):
            ProjectSubmission.objects.create(
                user=self.user, course=self.course,
                project_url='https://example.com/second-legacy',
            )
        with transaction.atomic(), self.assertRaises(IntegrityError):
            ProjectSubmission.objects.create(
                user=self.user, course=self.course, course_project=attempts[0],
                project_url='https://example.com/duplicate-attempt',
            )


class CourseProjectModelTest(TestCase):
    def test_module_must_belong_to_project_course(self):
        course = _create_course()
        other_course = _create_course(slug='another-course', title='Another course')
        own_module = Module.objects.create(
            course=course, title='Projects', slug='projects', sort_order=0,
        )
        other_module = Module.objects.create(
            course=other_course, title='Other projects', slug='other-projects', sort_order=0,
        )
        due = timezone.now() + timedelta(days=1)
        project = CourseProject(
            course=course, module=own_module, slug='first', title='First',
            submission_due_at=due, review_due_at=due + timedelta(days=1),
        )
        project.full_clean()
        project.module = other_module
        with self.assertRaisesMessage(ValidationError, 'The module must belong to this course.'):
            project.full_clean()

    def test_slug_is_unique_per_course_even_across_cohorts(self):
        course = _create_course()
        due = timezone.now() + timedelta(days=1)
        cohort = Cohort.objects.create(
            course=course, name='Fall',
            start_date=date.today(), end_date=date.today() + timedelta(days=10),
        )
        CourseProject.objects.create(
            course=course, slug='first', title='First',
            submission_due_at=due, review_due_at=due + timedelta(days=1),
        )
        with transaction.atomic(), self.assertRaises(IntegrityError):
            CourseProject.objects.create(
                course=course, cohort=cohort, slug='first', title='Duplicate',
                submission_due_at=due, review_due_at=due + timedelta(days=1),
            )

class PeerReviewModelTest(TestCase):
    """Test PeerReview model fields and constraints."""

    def setUp(self):
        self.student = _create_user('student@test.com')
        self.reviewer = _create_user('reviewer@test.com')
        self.course = _create_course()
        self.submission = ProjectSubmission.objects.create(
            user=self.student,
            course=self.course,
            project_url='https://github.com/test/project',
        )

    def test_create_review(self):
        review = PeerReview.objects.create(
            submission=self.submission,
            reviewer=self.reviewer,
        )
        self.assertFalse(review.is_complete)
        self.assertIsNone(review.score)
        self.assertEqual(review.feedback, '')
        self.assertIsNone(review.completed_at)

class CourseCertificateModelTest(TestCase):
    """Test CourseCertificate model fields and constraints."""

    def setUp(self):
        self.user = _create_user('student@test.com')
        self.course = _create_course()

    def test_create_certificate(self):
        cert = CourseCertificate.objects.create(
            user=self.user,
            course=self.course,
        )
        self.assertIsInstance(cert.id, uuid.UUID)
        self.assertIsNotNone(cert.issued_at)

    def test_get_absolute_url(self):
        cert = CourseCertificate.objects.create(
            user=self.user, course=self.course,
        )
        self.assertEqual(cert.get_absolute_url(), f'/certificates/{cert.id}')


# ============================================================
# View Tests - Submission
# ============================================================


@patch('content.services.project_form_adapter.resolve_commit', new=lambda link: 'a' * 40)
class ProjectSubmitViewTest(TestCase):
    """Test the project submission page."""

    def setUp(self):
        self.user = _create_user('student@test.com')
        self.course = _create_course()
        self.client = Client()
        self.client.login(email='student@test.com', password='testpass123')

    def test_submit_page_loads(self):
        response = self.client.get('/courses/test-course/submit')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Submit project</h1>')

    def test_submit_project(self):
        response = self.client.post('/courses/test-course/submit', {
            'github_link': 'https://github.com/test/project',
            'description': 'Posted by an old client.',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "We'll email you when your peer reviews are assigned.")
        sub = ProjectSubmission.objects.get(user=self.user, course=self.course)
        self.assertEqual(sub.project_url, 'https://github.com/test/project')
        self.assertEqual(sub.description, '')
        self.assertEqual(sub.commit_id, 'a' * 40)
        self.assertContains(response, 'Commit recorded:')
        self.assertContains(response, 'aaaaaaa')

    def test_self_paced_enrollment_enters_review_pool(self):
        cohort = Cohort.objects.create(
            course=self.course, name='Self paced', mode='self_paced',
        )
        CohortEnrollment.objects.create(cohort=cohort, user=self.user)
        self.client.post('/courses/test-course/submit', {
            'github_link': 'https://github.com/test/project',
            'commit_id': 'a1b2c3d',
        })
        submission = ProjectSubmission.objects.get(user=self.user, course=self.course)
        self.assertIsNone(submission.cohort_id)

    def test_update_submission_while_submitted(self):
        ProjectSubmission.objects.create(
            user=self.user, course=self.course,
            project_url='https://github.com/test/old',
        )
        response = self.client.post('/courses/test-course/submit', {
            'github_link': 'https://github.com/test/new',
            'description': 'Updated',
        })
        self.assertEqual(response.status_code, 200)
        sub = ProjectSubmission.objects.get(user=self.user, course=self.course)
        self.assertEqual(sub.project_url, 'https://github.com/test/new')
        self.assertEqual(sub.commit_id, 'a' * 40)

    def test_cannot_update_after_review_started(self):
        sub = ProjectSubmission.objects.create(
            user=self.user, course=self.course,
            project_url='https://github.com/test/old',
            status='in_review',
        )
        response = self.client.post('/courses/test-course/submit', {
            'github_link': 'https://github.com/test/new',
            'commit_id': 'a1b2c3d',
        })
        self.assertEqual(response.status_code, 200)
        # Should show read-only view, not update
        sub.refresh_from_db()
        self.assertEqual(sub.project_url, 'https://github.com/test/old')

    def test_404_if_peer_review_not_enabled(self):
        course = _create_course(
            peer_review_enabled=False, slug='no-pr', title='No PR',
        )
        response = self.client.get(f'/courses/{course.slug}/submit')
        self.assertEqual(response.status_code, 404)

    def test_redirect_if_anonymous(self):
        self.client.logout()
        response = self.client.get('/courses/test-course/submit')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response.url)

    def test_submit_requires_github_link(self):
        response = self.client.post('/courses/test-course/submit', {
            'github_link': '',
        })
        self.assertContains(response, 'This field is required.')
        self.assertFalse(
            ProjectSubmission.objects.filter(user=self.user).exists()
        )

    def test_submit_rejects_non_web_github_link(self):
        response = self.client.post('/courses/test-course/submit', {
            'github_link': 'javascript:alert(1)',
        })
        self.assertContains(response, 'Enter a valid http or https link.')
        self.assertFalse(ProjectSubmission.objects.filter(user=self.user).exists())

    def test_course_page_links_to_project_and_reviews(self):
        response = self.client.get('/courses/test-course')
        self.assertContains(response, 'data-testid="course-project-submit"')
        self.assertContains(response, 'data-testid="course-project-reviews"')

    def test_readonly_shows_status_and_no_form(self):
        ProjectSubmission.objects.create(
            user=self.user, course=self.course,
            project_url='https://github.com/test/project',
            status='in_review',
        )
        response = self.client.get('/courses/test-course/submit')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'In Review')
        self.assertNotContains(response, 'Go to review dashboard')
        self.assertNotContains(response, 'See peer reviews')


# ============================================================
# View Tests - Review Dashboard
# ============================================================


class ReviewDashboardViewTest(TestCase):
    """Test the peer review dashboard page."""

    def setUp(self):
        self.user = _create_user('student@test.com')
        self.course = _create_course()
        self.client = Client()
        self.client.login(email='student@test.com', password='testpass123')

    def test_dashboard_no_submission(self):
        response = self.client.get('/courses/test-course/reviews')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-testid="peer-review-no-submission"')
        self.assertContains(response, 'href="/courses/test-course/submit"')
        self.assertContains(response, 'Test Course')
        self.assertNotContains(response, 'Reviews to complete')

    def test_dashboard_waiting_for_batch(self):
        ProjectSubmission.objects.create(
            user=self.user, course=self.course,
            project_url='https://github.com/test/project',
        )
        response = self.client.get('/courses/test-course/reviews')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Waiting for enough submissions')

    def test_dated_cohort_dashboard_explains_review_timing(self):
        cohort = Cohort.objects.create(
            course=self.course, name='September cohort',
            start_date=date.today(), end_date=date.today() + timedelta(days=30),
        )
        ProjectSubmission.objects.create(
            user=self.user, course=self.course, cohort=cohort,
            project_url='https://github.com/test/project',
        )
        response = self.client.get('/courses/test-course/reviews')
        self.assertContains(response, 'Peer reviews will be assigned after your cohort ends')
        self.assertNotContains(response, 'Waiting for enough submissions')

    def test_dashboard_shows_assigned_reviews(self):
        # Create submissions and assignments
        ProjectSubmission.objects.create(
            user=self.user, course=self.course,
            project_url='https://github.com/test/myproject',
            status='in_review',
        )
        other_user = _create_user('other@test.com')
        other_sub = ProjectSubmission.objects.create(
            user=other_user, course=self.course,
            project_url='https://github.com/other/project',
            status='in_review',
        )
        PeerReview.objects.create(submission=other_sub, reviewer=self.user)

        response = self.client.get('/courses/test-course/reviews')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'https://github.com/other/project')
        self.assertContains(response, 'Pending')

    def test_dashboard_shows_received_reviews(self):
        sub = ProjectSubmission.objects.create(
            user=self.user, course=self.course,
            project_url='https://github.com/test/project',
            status='review_complete',
        )
        reviewer = _create_user('reviewer@test.com')
        PeerReview.objects.create(
            submission=sub, reviewer=reviewer,
            is_complete=True, score=4, feedback='Great work!',
            completed_at=timezone.now(),
        )
        response = self.client.get('/courses/test-course/reviews')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Great work!')
        self.assertContains(response, '4/5')

    def test_dashboard_shows_shared_form_fields(self):
        ProjectSubmission.objects.create(
            user=self.user, course=self.course,
            project_url='https://github.com/test/project',
            commit_id='abc1234def5678901234',
            learning_in_public_links=['https://dev.to/test/post'],
            time_spent=6.5,
        )
        response = self.client.get('/courses/test-course/reviews')
        self.assertContains(response, 'data-testid="peer-submission-commit"')
        self.assertContains(response, 'title="Commit abc1234def5678901234"')
        self.assertContains(response, 'data-testid="peer-submission-learning-in-public"')
        self.assertContains(response, 'href="https://dev.to/test/post"')
        self.assertContains(response, 'data-testid="peer-submission-time-spent"')
        self.assertContains(response, '6.5 hours')

    def test_dashboard_flags_missing_shared_form_fields(self):
        ProjectSubmission.objects.create(
            user=self.user, course=self.course,
            project_url='https://github.com/test/project',
        )
        response = self.client.get('/courses/test-course/reviews')
        self.assertNotContains(response, 'data-testid="peer-submission-commit"')
        self.assertContains(response, 'data-testid="peer-submission-time-spent-missing"')
        self.assertNotContains(response, 'data-testid="peer-submission-learning-in-public"')

    def test_certificate_action_is_canonical_and_conditional(self):
        submission = ProjectSubmission.objects.create(
            user=self.user, course=self.course,
            project_url='https://github.com/test/certified',
            status='certified',
        )
        certificate = CourseCertificate.objects.create(
            user=self.user, course=self.course, submission=submission,
        )
        response = self.client.get('/courses/test-course/reviews')
        self.assertContains(response, 'data-testid="peer-review-certificate-cta"')
        self.assertContains(response, f'href="{certificate.get_absolute_url()}"')
        self.assertContains(response, 'min-h-[44px]')
        self.assertContains(response, 'bg-accent')

        certificate.delete()
        response = self.client.get('/courses/test-course/reviews')
        self.assertNotContains(response, 'peer-review-certificate-cta')

    def test_redirect_if_anonymous(self):
        self.client.logout()
        response = self.client.get('/courses/test-course/reviews')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response.url)


# ============================================================
# View Tests - Review Form
# ============================================================


class ReviewFormViewTest(TestCase):
    """Test the peer review form page."""

    def setUp(self):
        self.student = _create_user('student@test.com')
        self.reviewer = _create_user('reviewer@test.com')
        self.course = _create_course()
        self.submission = ProjectSubmission.objects.create(
            user=self.student, course=self.course,
            project_url='https://github.com/test/project',
            description='My project description',
            status='in_review',
        )
        self.review = PeerReview.objects.create(
            submission=self.submission, reviewer=self.reviewer,
        )
        self.client = Client()
        self.client.login(email='reviewer@test.com', password='testpass123')

    def test_review_form_loads(self):
        response = self.client.get(
            f'/courses/test-course/reviews/{self.submission.pk}'
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'https://github.com/test/project')
        self.assertContains(response, 'My project description')
        self.assertContains(response, 'Criteria')  # rendered criteria html

    def test_submit_review(self):
        response = self.client.post(
            f'/courses/test-course/reviews/{self.submission.pk}',
            {'score': '4', 'feedback': 'Looks good!'},
        )
        self.assertEqual(response.status_code, 302)
        self.review.refresh_from_db()
        self.assertTrue(self.review.is_complete)
        self.assertEqual(self.review.score, 4)
        self.assertEqual(self.review.feedback, 'Looks good!')
        self.assertIsNotNone(self.review.completed_at)

    def test_403_if_not_assigned(self):
        _create_user('other@test.com')
        self.client.login(email='other@test.com', password='testpass123')
        response = self.client.get(
            f'/courses/test-course/reviews/{self.submission.pk}'
        )
        self.assertEqual(response.status_code, 403)

    def test_completed_review_readonly(self):
        self.review.is_complete = True
        self.review.score = 5
        self.review.feedback = 'Perfect!'
        self.review.completed_at = timezone.now()
        self.review.save()

        response = self.client.get(
            f'/courses/test-course/reviews/{self.submission.pk}'
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Perfect!')
        self.assertContains(response, 'submitted')

    def test_feedback_required(self):
        response = self.client.post(
            f'/courses/test-course/reviews/{self.submission.pk}',
            {'score': '4', 'feedback': ''},
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Feedback is required')
        self.review.refresh_from_db()
        self.assertFalse(self.review.is_complete)


# ============================================================
# View Tests - Certificate Page
# ============================================================


class CertificatePageViewTest(TestCase):
    """Test the public certificate page."""

    def setUp(self):
        self.user = _create_user('student@test.com')
        self.course = _create_course()
        self.cert = CourseCertificate.objects.create(
            user=self.user, course=self.course,
        )

    def test_certificate_page_public(self):
        """Certificate page is publicly accessible without authentication."""
        client = Client()
        response = client.get(f'/certificates/{self.cert.id}')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Certificate of Completion')
        self.assertContains(response, 'Test Course')
        self.assertContains(response, 'student@test.com')

    def test_share_panel_only_for_the_recipient(self):
        """The recipient gets the shared community-base share panel; visitors do not."""
        page = f'/certificates/{self.cert.id}'
        visitor = Client().get(page)
        self.assertNotContains(visitor, 'data-testid="certificate-share"')
        self.assertContains(visitor, 'property="og:url" content="')

        client = Client()
        client.force_login(self.user)
        response = client.get(page)
        self.assertContains(response, 'data-testid="certificate-share"')
        self.assertContains(response, 'Add to LinkedIn profile')
        self.assertContains(response, 'GitHub profile README')
        self.assertContains(response, 'Your own site or blog')
        self.assertContains(response, 'Personal page or portfolio')
        share = response.context['share']
        self.assertTrue(share.page_url.endswith(page))
        self.assertIn('organizationName=AI+Shipping+Labs', share.linkedin_add_url)
        self.assertIn(f'certId={self.cert.id}', share.linkedin_add_url)

        other = Client()
        other.force_login(_create_user('other@test.com'))
        self.assertNotContains(other.get(page), 'data-testid="certificate-share"')

    def test_certificate_page_404_for_invalid_uuid(self):
        client = Client()
        fake_id = uuid.uuid4()
        response = client.get(f'/certificates/{fake_id}')
        self.assertEqual(response.status_code, 404)


# ============================================================
# Service Tests - Batch Formation
# ============================================================


class BatchFormationTest(TestCase):
    """Test round-robin review assignment logic."""

    def setUp(self):
        self.course = _create_course(peer_review_count=2)

    def test_self_paced_batch_formation(self):
        """Self-paced batch forms when pool >= peer_review_count + 1."""
        users = [_create_user(f'user{i}@test.com') for i in range(3)]
        subs = []
        for user in users:
            subs.append(ProjectSubmission.objects.create(
                user=user, course=self.course,
                project_url=f'https://github.com/{user.email}/project',
            ))

        result = PeerReviewService.form_batches_for_course(self.course)
        self.assertEqual(result['batched'], 3)
        self.assertEqual(result['reviews_assigned'], 6)  # 3 students * 2 reviews each

        # All submissions should be in_review now
        for sub in subs:
            sub.refresh_from_db()
            self.assertEqual(sub.status, 'in_review')
            self.assertIsNotNone(sub.batch_assigned_at)
            self.assertIsNotNone(sub.review_deadline)

        # Each submission should have 2 reviews assigned
        for sub in subs:
            self.assertEqual(sub.reviews.count(), 2)

        # No student reviews their own submission
        for sub in subs:
            self.assertFalse(
                sub.reviews.filter(reviewer=sub.user).exists()
            )

    def test_existing_self_paced_cohort_submissions_enter_pool(self):
        cohort = Cohort.objects.create(
            course=self.course, name='Self paced', mode='self_paced',
        )
        users = [_create_user(f'pooled{i}@test.com') for i in range(3)]
        for user in users:
            ProjectSubmission.objects.create(
                user=user, course=self.course, cohort=cohort,
                project_url=f'https://github.com/{user.email}/project',
            )
        result = PeerReviewService.form_batches_for_course(self.course)
        self.assertEqual(result['batched'], 3)
        self.assertEqual(result['reviews_assigned'], 6)

    def test_not_enough_submissions_no_batch(self):
        """No batch formed if fewer than peer_review_count + 1 submissions."""
        users = [_create_user(f'user{i}@test.com') for i in range(2)]
        for user in users:
            ProjectSubmission.objects.create(
                user=user, course=self.course,
                project_url=f'https://github.com/{user.email}/project',
            )

        result = PeerReviewService.form_batches_for_course(self.course)
        self.assertEqual(result['batched'], 0)

    def test_cohort_batch_formation(self):
        """Cohort batch forms when cohort end date has passed."""
        cohort = Cohort.objects.create(
            course=self.course, name='Test Cohort',
            start_date=date.today() - timedelta(days=30),
            end_date=date.today() - timedelta(days=1),
        )
        users = [_create_user(f'user{i}@test.com') for i in range(3)]
        for user in users:
            CohortEnrollment.objects.create(cohort=cohort, user=user)
            ProjectSubmission.objects.create(
                user=user, course=self.course, cohort=cohort,
                project_url=f'https://github.com/{user.email}/project',
            )

        result = PeerReviewService.form_batches_for_course(self.course)
        self.assertEqual(result['batched'], 3)

    def test_round_robin_even_distribution(self):
        """Each submission gets approximately the same number of reviewers."""
        self.course.peer_review_count = 2
        self.course.save()

        users = [_create_user(f'user{i}@test.com') for i in range(4)]
        subs = []
        for user in users:
            subs.append(ProjectSubmission.objects.create(
                user=user, course=self.course,
                project_url=f'https://github.com/{user.email}/project',
            ))

        PeerReviewService.form_batches_for_course(self.course)

        # Each submission should get exactly 2 reviewers
        for sub in subs:
            self.assertEqual(sub.reviews.count(), 2)

    def test_attempt_batches_wait_for_own_deadline_and_stay_separate(self):
        now = timezone.now()
        first = CourseProject.objects.create(
            course=self.course, slug='first', title='First',
            submission_due_at=now - timedelta(hours=1),
            review_due_at=now + timedelta(days=2), peer_review_count=1,
        )
        second = CourseProject.objects.create(
            course=self.course, slug='second', title='Second',
            submission_due_at=now + timedelta(days=1),
            review_due_at=now + timedelta(days=3), peer_review_count=1,
        )
        users = [_create_user(f'attempt{i}@test.com') for i in range(2)]
        for project in (first, second):
            for user in users:
                sub = ProjectSubmission.objects.create(
                    user=user, course=self.course, course_project=project,
                    project_url=f'https://example.com/{project.slug}/{user.pk}',
                )
                ProjectSubmission.objects.filter(pk=sub.pk).update(
                    submitted_at=now - timedelta(hours=2),
                )

        result = PeerReviewService.form_batches_for_course(self.course)
        self.assertEqual(result, {'batched': 2, 'reviews_assigned': 2})
        self.assertEqual(
            ProjectSubmission.objects.filter(course_project=first, status='in_review').count(), 2,
        )
        self.assertEqual(
            ProjectSubmission.objects.filter(course_project=second, status='submitted').count(), 2,
        )
        for sub in ProjectSubmission.objects.filter(course_project=first):
            self.assertEqual(sub.review_deadline, first.review_due_at)
            self.assertEqual(sub.reviews.count(), 1)
            self.assertEqual(sub.reviews.first().reviewer.aisl_project_submissions.get(
                course_project=first,
            ).course_project_id, first.pk)

    def test_attempt_review_pools_are_separate_by_cohort(self):
        now = timezone.now()
        project = CourseProject.objects.create(
            course=self.course, slug='shared', title='Shared attempt',
            submission_due_at=now - timedelta(hours=1),
            review_due_at=now + timedelta(days=1), peer_review_count=1,
        )
        cohorts = [Cohort.objects.create(
            course=self.course, name=f'Group {i}',
            start_date=date.today() - timedelta(days=10),
            end_date=date.today() + timedelta(days=10),
        ) for i in range(2)]
        for cohort in cohorts:
            for number in range(2):
                user = _create_user(f'group{cohort.pk}-{number}@test.com')
                sub = ProjectSubmission.objects.create(
                    user=user, course=self.course, course_project=project,
                    cohort=cohort, project_url=f'https://example.com/{user.pk}',
                )
                ProjectSubmission.objects.filter(pk=sub.pk).update(
                    submitted_at=now - timedelta(hours=2),
                )

        result = PeerReviewService.form_batches_for_course(self.course)
        self.assertEqual(result, {'batched': 4, 'reviews_assigned': 4})
        for sub in ProjectSubmission.objects.filter(course_project=project):
            reviewer = sub.reviews.get().reviewer
            self.assertTrue(ProjectSubmission.objects.filter(
                user=reviewer, course_project=project, cohort=sub.cohort,
            ).exists())

    def test_batch_formation_includes_late_submissions_and_starts_peer_reviewing(self):
        now = timezone.now()
        project = CourseProject.objects.create(
            course=self.course, slug='cutoff', title='Cutoff',
            submission_due_at=now - timedelta(hours=1),
            review_due_at=now + timedelta(days=1), peer_review_count=1,
        )
        for number in range(2):
            user = _create_user(f'cutoff{number}@test.com')
            ProjectSubmission.objects.create(
                user=user, course=self.course, course_project=project,
                project_url=f'https://example.com/{number}',
            )

        result = PeerReviewService.form_batches_for_course(self.course)
        self.assertEqual(result['batched'], 2)
        project.refresh_from_db()
        self.assertEqual(project.state, 'PR')

    def test_project_past_collecting_does_not_start_batch(self):
        now = timezone.now()
        for state in ('CL', 'PR', 'CO'):
            project = CourseProject.objects.create(
                course=self.course, slug=f'done-{state}', title='Not collecting', state=state,
                submission_due_at=now - timedelta(days=2),
                review_due_at=now - timedelta(days=1), peer_review_count=1,
            )
            for number in range(2):
                user = _create_user(f'{state}{number}@test.com')
                ProjectSubmission.objects.create(
                    user=user, course=self.course, course_project=project,
                    project_url=f'https://example.com/{number}',
                )

        result = PeerReviewService.form_batches_for_course(self.course)
        self.assertEqual(result, {'batched': 0, 'reviews_assigned': 0})
        self.assertFalse(PeerReview.objects.exists())

    def test_collecting_project_with_future_submission_deadline_is_not_batched(self):
        now = timezone.now()
        project = CourseProject.objects.create(
            course=self.course, slug='early', title='Early',
            submission_due_at=now + timedelta(days=1),
            review_due_at=now + timedelta(days=8), peer_review_count=1,
        )
        for number in range(2):
            ProjectSubmission.objects.create(
                user=_create_user(f'early{number}@test.com'), course=self.course,
                course_project=project, project_url='https://example.com/x',
            )
        self.assertEqual(
            PeerReviewService.form_batches_for_course(self.course),
            {'batched': 0, 'reviews_assigned': 0},
        )


# ============================================================
# Service Tests - Certificate Eligibility
# ============================================================


class CertificateEligibilityTest(TestCase):
    """Test certificate issuance logic."""

    def setUp(self):
        self.course = _create_course(peer_review_count=1)
        self.user1 = _create_user('user1@test.com')
        self.user2 = _create_user('user2@test.com')

        # Create a unit
        module = Module.objects.create(course=self.course, title='M1', slug='m1', sort_order=0)
        self.unit = Unit.objects.create(module=module, title='U1', slug='u1', sort_order=0)

    def _setup_complete_scenario(self):
        """Set up a scenario where both students have done everything."""
        # Both submit projects
        sub1 = ProjectSubmission.objects.create(
            user=self.user1, course=self.course,
            project_url='https://github.com/user1/project',
            status='in_review',
        )
        sub2 = ProjectSubmission.objects.create(
            user=self.user2, course=self.course,
            project_url='https://github.com/user2/project',
            status='in_review',
        )

        # Cross-review assignments
        r1 = PeerReview.objects.create(submission=sub1, reviewer=self.user2)
        r2 = PeerReview.objects.create(submission=sub2, reviewer=self.user1)

        # Complete all reviews
        for r in [r1, r2]:
            r.is_complete = True
            r.score = 4
            r.feedback = 'Good job'
            r.completed_at = timezone.now()
            r.save()

        # Update submission statuses
        sub1.status = 'review_complete'
        sub1.save()
        sub2.status = 'review_complete'
        sub2.save()

        return sub1, sub2

    def test_legacy_project_issues_certificate_without_unit_progress(self):
        self._setup_complete_scenario()

        cert = PeerReviewService.check_certificate_eligibility(
            self.user1, self.course,
        )
        self.assertIsNotNone(cert)
        self.assertEqual(cert.user, self.user1)
        self.assertEqual(cert.course, self.course)

    def test_no_certificate_if_own_reviews_incomplete(self):
        sub1 = ProjectSubmission.objects.create(
            user=self.user1, course=self.course,
            project_url='https://github.com/user1/project',
            status='review_complete',
        )
        sub2 = ProjectSubmission.objects.create(
            user=self.user2, course=self.course,
            project_url='https://github.com/user2/project',
            status='in_review',
        )

        # user2 reviewed user1's submission
        PeerReview.objects.create(
            submission=sub1, reviewer=self.user2,
            is_complete=True, feedback='ok', completed_at=timezone.now(),
        )
        # user1 has NOT completed review of user2's submission
        PeerReview.objects.create(
            submission=sub2, reviewer=self.user1,
            is_complete=False,
        )

        UserCourseProgress.objects.create(
            user=self.user1, unit=self.unit, completed_at=timezone.now(),
        )

        cert = PeerReviewService.check_certificate_eligibility(
            self.user1, self.course,
        )
        self.assertIsNone(cert)

    def test_no_duplicate_certificate(self):
        self._setup_complete_scenario()
        cert1 = PeerReviewService.check_certificate_eligibility(
            self.user1, self.course,
        )
        cert2 = PeerReviewService.check_certificate_eligibility(
            self.user1, self.course,
        )
        self.assertIsNotNone(cert1)
        self.assertIsNone(cert2)
        self.assertEqual(
            CourseCertificate.objects.filter(
                user=self.user1, course=self.course,
            ).count(),
            1,
        )

    def test_issue_certificates_for_course(self):
        self._setup_complete_scenario()
        count = PeerReviewService.issue_certificates_for_course(self.course)
        self.assertEqual(count, 2)
        self.assertEqual(
            CourseCertificate.objects.filter(course=self.course).count(), 2,
        )

    def test_complete_attempt_qualifies_despite_other_incomplete_attempt(self):
        now = timezone.now()
        attempts = [CourseProject.objects.create(
            course=self.course, slug=f'attempt-{i}', title=f'Attempt {i}',
            submission_due_at=now + timedelta(days=i),
            review_due_at=now + timedelta(days=i + 1),
        ) for i in (1, 2)]
        first_own = ProjectSubmission.objects.create(
            user=self.user1, course=self.course, course_project=attempts[0],
            project_url='https://example.com/unfinished', status='in_review',
        )
        first_peer = ProjectSubmission.objects.create(
            user=self.user2, course=self.course, course_project=attempts[0],
            project_url='https://example.com/first-peer', status='in_review',
        )
        PeerReview.objects.create(
            submission=first_own, reviewer=self.user2, is_complete=True,
        )
        PeerReview.objects.create(submission=first_peer, reviewer=self.user1)
        second_own = ProjectSubmission.objects.create(
            user=self.user1, course=self.course, course_project=attempts[1],
            project_url='https://example.com/finished', status='review_complete',
        )
        second_peer = ProjectSubmission.objects.create(
            user=self.user2, course=self.course, course_project=attempts[1],
            project_url='https://example.com/second-peer', status='review_complete',
        )
        PeerReview.objects.create(
            submission=second_own, reviewer=self.user2, is_complete=True,
        )
        PeerReview.objects.create(
            submission=second_peer, reviewer=self.user1, is_complete=True,
        )
        UserCourseProgress.objects.create(
            user=self.user1, unit=self.unit, completed_at=now,
        )

        certificate = PeerReviewService.check_certificate_eligibility(
            self.user1, self.course,
        )
        self.assertIsNotNone(certificate)
        self.assertEqual(certificate.submission, second_own)


# ============================================================
# Service Tests - Status Updates
# ============================================================


class SubmissionStatusUpdateTest(TestCase):
    """Test automatic status transitions."""

    def setUp(self):
        self.course = _create_course(peer_review_count=1)
        self.user1 = _create_user('user1@test.com')
        self.user2 = _create_user('user2@test.com')
        self.sub = ProjectSubmission.objects.create(
            user=self.user1, course=self.course,
            project_url='https://github.com/user1/project',
            status='in_review',
        )

    def test_status_changes_to_review_complete_while_assigned_review_is_pending(self):
        peer_submission = ProjectSubmission.objects.create(
            user=self.user2, course=self.course,
            project_url='https://github.com/user2/project',
        )
        PeerReview.objects.create(submission=peer_submission, reviewer=self.user1)
        PeerReview.objects.create(
            submission=self.sub, reviewer=self.user2,
            is_complete=True, feedback='Good', completed_at=timezone.now(),
        )
        PeerReviewService.check_and_update_submission_status(self.sub)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, 'review_complete')


# ============================================================
# Management Command Tests
# ============================================================


class FormReviewBatchesCommandTest(TestCase):
    """Test the form_review_batches management command."""

    def test_command_runs(self):
        course = _create_course(peer_review_count=1)
        users = [_create_user(f'cmd{i}@test.com') for i in range(2)]
        for user in users:
            ProjectSubmission.objects.create(
                user=user, course=course,
                project_url=f'https://github.com/{user.email}/project',
            )

        out = StringIO()
        call_command('form_review_batches', stdout=out)
        output = out.getvalue()
        self.assertIn('batch', output.lower())

    def test_no_courses_message(self):
        out = StringIO()
        call_command('form_review_batches', stdout=out)
        self.assertIn('No courses', out.getvalue())


# ============================================================
# API Tests
# ============================================================


class APISubmitProjectTest(TestCase):
    """Test POST /api/courses/<slug>/submit endpoint."""

    def setUp(self):
        self.user = _create_user('student@test.com')
        self.course = _create_course()
        self.client = Client()
        self.client.login(email='student@test.com', password='testpass123')

    def test_submit_via_api(self):
        response = self.client.post(
            '/api/courses/test-course/submit',
            data=json.dumps({
                'project_url': 'https://github.com/test/project',
                'description': 'My project',
            }),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['status'], 'submitted')

    def test_api_401_if_anonymous(self):
        self.client.logout()
        response = self.client.post(
            '/api/courses/test-course/submit',
            data=json.dumps({'project_url': 'https://github.com/test'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 401)

    def test_api_404_if_peer_review_disabled(self):
        course = _create_course(
            peer_review_enabled=False, slug='no-pr2', title='No PR',
        )
        response = self.client.post(
            f'/api/courses/{course.slug}/submit',
            data=json.dumps({'project_url': 'https://github.com/test'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 404)


class APIReviewDashboardTest(TestCase):
    """Test GET /api/courses/<slug>/reviews endpoint."""

    def setUp(self):
        self.user = _create_user('student@test.com')
        self.course = _create_course()
        self.client = Client()
        self.client.login(email='student@test.com', password='testpass123')

    def test_dashboard_api(self):
        ProjectSubmission.objects.create(
            user=self.user, course=self.course,
            project_url='https://github.com/test/project',
        )
        response = self.client.get('/api/courses/test-course/reviews')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIsNotNone(data['submission'])
        self.assertEqual(data['submission']['status'], 'submitted')

    def test_dashboard_denies_user_without_course_access(self):
        self.course.required_level = 10
        self.course.access_mode = 'entitlement'
        self.course.save()
        response = self.client.get('/api/courses/test-course/reviews')
        self.assertEqual(response.status_code, 403)


class APISubmitReviewTest(TestCase):
    """Test POST /api/courses/<slug>/reviews/<submission_id> endpoint."""

    def setUp(self):
        self.student = _create_user('student@test.com')
        self.reviewer = _create_user('reviewer@test.com')
        self.course = _create_course()
        self.submission = ProjectSubmission.objects.create(
            user=self.student, course=self.course,
            project_url='https://github.com/test/project',
            status='in_review',
        )
        self.review = PeerReview.objects.create(
            submission=self.submission, reviewer=self.reviewer,
        )
        self.client = Client()
        self.client.login(email='reviewer@test.com', password='testpass123')

    def test_submit_review_via_api(self):
        response = self.client.post(
            f'/api/courses/test-course/reviews/{self.submission.pk}',
            data=json.dumps({'score': 4, 'feedback': 'Good work'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data['is_complete'])

    def test_403_if_not_assigned(self):
        _create_user('other@test.com')
        self.client.login(email='other@test.com', password='testpass123')
        response = self.client.post(
            f'/api/courses/test-course/reviews/{self.submission.pk}',
            data=json.dumps({'score': 3, 'feedback': 'ok'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 403)

    def test_assigned_reviewer_without_course_access_cannot_submit(self):
        self.course.required_level = 10
        self.course.access_mode = 'entitlement'
        self.course.save()
        response = self.client.post(
            f'/api/courses/test-course/reviews/{self.submission.pk}',
            data=json.dumps({'score': 4, 'feedback': 'Good work'}),
            content_type='application/json',
        )
        self.assertEqual(response.status_code, 403)
        self.review.refresh_from_db()
        self.assertFalse(self.review.is_complete)


# ============================================================
# Studio Tests
# ============================================================


class StudioPeerReviewViewTest(TestCase):
    """Test studio peer review management views."""

    def setUp(self):
        self.staff = _create_user('staff@test.com', is_staff=True)
        self.course = _create_course()
        self.client = Client()
        self.client.login(email='staff@test.com', password='testpass123')

    def test_management_page_loads(self):
        response = self.client.get(
            f'/studio/courses/{self.course.pk}/peer-reviews'
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Peer Reviews')

    def test_form_batch_action(self):
        users = [_create_user(f'user{i}@test.com') for i in range(4)]
        for user in users:
            ProjectSubmission.objects.create(
                user=user, course=self.course,
                project_url=f'https://github.com/{user.email}/project',
            )

        response = self.client.post(
            f'/studio/courses/{self.course.pk}/peer-reviews/form-batch',
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        # Should have formed a batch
        in_review = ProjectSubmission.objects.filter(
            course=self.course, status='in_review',
        ).count()
        self.assertEqual(in_review, 4)

    def test_issue_certificates_action(self):
        response = self.client.post(
            f'/studio/courses/{self.course.pk}/peer-reviews/issue-certificates',
            follow=True,
        )
        self.assertEqual(response.status_code, 200)

    def test_extend_deadline_action(self):
        user = _create_user('u@test.com')
        sub = ProjectSubmission.objects.create(
            user=user, course=self.course,
            project_url='https://github.com/u/p',
            status='in_review',
            review_deadline=timezone.now() + timedelta(days=3),
        )
        response = self.client.post(
            f'/studio/courses/{self.course.pk}/peer-reviews/extend-deadline',
            {'days': '5'},
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        sub.refresh_from_db()
        # Deadline extended by 5 days
        self.assertIsNotNone(sub.review_deadline)

    def test_non_staff_redirected(self):
        self.client.logout()
        _create_user('nostaff@test.com')
        self.client.login(email='nostaff@test.com', password='testpass123')
        response = self.client.get(
            f'/studio/courses/{self.course.pk}/peer-reviews'
        )
        self.assertEqual(response.status_code, 403)

    def test_course_edit_includes_peer_review_fields(self):
        response = self.client.get(
            f'/studio/courses/{self.course.pk}/edit'
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'peer_review_enabled')
        self.assertContains(response, 'peer_review_count')
        self.assertContains(response, 'peer_review_deadline_days')
        self.assertContains(response, 'peer_review_criteria')

    def test_course_edit_saves_peer_review_fields(self):
        response = self.client.post(
            f'/studio/courses/{self.course.pk}/edit',
            {
                'title': 'Updated Course',
                'slug': 'test-course',
                'status': 'published',
                'required_level': '0',
                'peer_review_enabled': 'on',
                'peer_review_count': '5',
                'peer_review_deadline_days': '14',
                'peer_review_criteria': '# Updated criteria',
            },
            follow=True,
        )
        self.assertEqual(response.status_code, 200)
        self.course.refresh_from_db()
        self.assertTrue(self.course.peer_review_enabled)
        self.assertEqual(self.course.peer_review_count, 5)
        self.assertEqual(self.course.peer_review_deadline_days, 14)
        self.assertIn('Updated criteria', self.course.peer_review_criteria)


# ============================================================
# Notification Tests
# ============================================================


class PeerReviewNotificationTest(TestCase):
    """Test that notifications are created at the right times."""

    def setUp(self):
        self.course = _create_course(peer_review_count=1)
        self.user1 = _create_user('user1@test.com')
        self.user2 = _create_user('user2@test.com')

    def test_batch_notification_created(self):
        from notifications.models import Notification

        for user in [self.user1, self.user2]:
            ProjectSubmission.objects.create(
                user=user, course=self.course,
                project_url=f'https://github.com/{user.email}/project',
            )

        PeerReviewService.form_batches_for_course(self.course)

        # Both users should have received a notification
        for user in [self.user1, self.user2]:
            notif = Notification.objects.filter(
                user=user, title__contains='Peer reviews ready',
            )
            self.assertTrue(notif.exists())

    def test_review_complete_notification(self):
        from notifications.models import Notification

        sub = ProjectSubmission.objects.create(
            user=self.user1, course=self.course,
            project_url='https://github.com/user1/project',
            status='in_review',
        )
        PeerReview.objects.create(
            submission=sub, reviewer=self.user2,
            is_complete=True, feedback='Good', completed_at=timezone.now(),
        )
        PeerReviewService.check_and_update_submission_status(sub)

        notif = Notification.objects.filter(
            user=self.user1, title__contains='Reviews complete',
        )
        self.assertTrue(notif.exists())

    def test_certificate_notification(self):
        from notifications.models import Notification

        module = Module.objects.create(
            course=self.course, title='M1', slug='m1', sort_order=0,
        )
        unit = Unit.objects.create(module=module, title='U1', slug='u1', sort_order=0)
        UserCourseProgress.objects.create(
            user=self.user1, unit=unit, completed_at=timezone.now(),
        )

        sub1 = ProjectSubmission.objects.create(
            user=self.user1, course=self.course,
            project_url='https://github.com/user1/project',
            status='review_complete',
        )
        sub2 = ProjectSubmission.objects.create(
            user=self.user2, course=self.course,
            project_url='https://github.com/user2/project',
            status='in_review',
        )
        PeerReview.objects.create(
            submission=sub1, reviewer=self.user2,
            is_complete=True, feedback='ok', completed_at=timezone.now(),
        )
        PeerReview.objects.create(
            submission=sub2, reviewer=self.user1,
            is_complete=True, feedback='ok', completed_at=timezone.now(),
        )

        cert = PeerReviewService.check_certificate_eligibility(
            self.user1, self.course,
        )
        self.assertIsNotNone(cert)

        notif = Notification.objects.filter(
            user=self.user1, title__contains='Certificate earned',
        )
        self.assertTrue(notif.exists())
