"""Service for peer review batch formation, assignment, and certificate issuance."""

import logging
from datetime import timedelta
from functools import partial

from community_base.coursework.deadlines import DeadlineStage, queue_deadline_followups
from django.db import transaction
from django.utils import timezone

from content.models import (
    CourseCertificate,
    PeerReview,
    ProjectSubmission,
)
from content.models.cohort import COHORT_MODE_COHORT
from content.models.peer_review import ProjectState
from content.services.deadline_scope import is_live_cohort
from content.services.peer_review_batches import (
    form_course_batches,
    form_dated_project_batch,
    form_self_paced_project_batches,
)
from content.services.peer_review_notifications import (
    notify_batch_ready,
    notify_reviews_complete,
)
from content.services.project_criteria import settle_completion
from content.services.project_results import project_result

logger = logging.getLogger(__name__)


def _criteria(submission):
    project = submission.course_project
    return project.evaluation_criteria if project else []


def _uses_attempt_certificate_issuance(course, project):
    """Use Studio's finalized, PDF-backed issuance for scored dated attempts."""
    if project is None or project.is_self_paced:
        return False
    if course.project_passing_score > 0:
        return True
    return (
        course.slug == 'ai-buildcamp'
        and project.cohort_id is not None
        and project.cohort.mode == COHORT_MODE_COHORT
    )


class PeerReviewService:
    """Handles batch formation, review assignment, and certificate issuance."""

    @staticmethod
    def form_batches_for_course(course):
        """Form dated, legacy, and self-paced batches for a course."""
        return form_course_batches(
            course, PeerReviewService._assign_reviews, PeerReviewService.form_batches_for_project,
        )

    @staticmethod
    @transaction.atomic
    def form_batches_for_project(project, *, send_email=True, now=None, allow_early=False):
        """Form reviews and queue one bulk notice for a dated cohort attempt."""
        if project.is_self_paced:
            return PeerReviewService.form_self_paced_batches_for_project(project)
        assign = PeerReviewService._assign_reviews
        dated = project.cohort_id is not None
        bulk_delivery = send_email and is_live_cohort(project.cohort)
        if dated or not send_email:
            assign = partial(assign, send_email=False)
        result = form_dated_project_batch(project.course, project, assign, now=now, allow_early=allow_early)
        if result['reviews_assigned'] and bulk_delivery:
            queue_deadline_followups(DeadlineStage.PROJECT_SUBMISSION, project.pk)
        return result

    @staticmethod
    def form_self_paced_batches_for_project(project):
        """Form complete rolling microbatches for one self-paced project."""
        return form_self_paced_project_batches(
            project, PeerReviewService._assign_reviews,
        )

    @staticmethod
    def _assign_reviews(course, submissions, project=None, *, no_deadline=False, send_email=True):
        """Assign peer reviews using round-robin.

        Each student gets assigned `peer_review_count` other submissions to
        review (or fewer if there aren't enough peers).

        Returns:
            Number of PeerReview records created.
        """
        now = timezone.now()
        deadline = None if no_deadline else (
            project.review_due_at if project else
            now + timedelta(days=course.peer_review_deadline_days)
        )
        n = len(submissions)
        configured_count = (
            project.peer_review_count
            if project and project.peer_review_count is not None
            else course.peer_review_count
        )
        review_count = min(configured_count, n - 1)

        PeerReviewService._prepare_submissions(submissions, now, deadline)
        reviews_created = PeerReviewService._create_review_assignments(
            submissions, review_count,
        )
        PeerReviewService._notify_batch_ready(
            course, submissions, deadline, project, send_email=send_email,
        )
        return reviews_created

    @staticmethod
    def _prepare_submissions(submissions, now, deadline):
        for submission in submissions:
            submission.status = 'in_review'
            submission.batch_assigned_at = now
            submission.review_deadline = deadline
            submission.save(update_fields=[
                'status', 'batch_assigned_at', 'review_deadline',
            ])

    @staticmethod
    def _create_review_assignments(submissions, review_count):
        reviews_created = 0
        n = len(submissions)
        for i, submission in enumerate(submissions):
            for offset in range(1, review_count + 1):
                reviewer_idx = (i + offset) % n
                reviewer_submission = submissions[reviewer_idx]
                reviewer_user = reviewer_submission.user

                _, created = PeerReview.objects.get_or_create(
                    submission=submission,
                    reviewer=reviewer_user,
                )
                if created:
                    reviews_created += 1
        return reviews_created

    @staticmethod
    def _notify_batch_ready(course, submissions, deadline, project=None, *, send_email=True):
        """Send on-platform notifications and emails when a batch is formed."""
        notify_batch_ready(
            course,
            submissions,
            deadline,
            PeerReviewService._batch_ready_body,
            project=project,
            send_email=send_email,
        )

    @staticmethod
    def _batch_ready_body(review_count, deadline):
        if deadline is None:
            return (
                f'Your review group is ready. You have {review_count} '
                'submissions to review. Reviews remain open until completed.'
            )
        return (
            f'Your review batch has been formed. You have {review_count} '
            f'submissions to review by {deadline.strftime("%B %d, %Y")}.'
        )

    @staticmethod
    @transaction.atomic
    def requeue_assignment_notices(project):
        """Queue the peer-assignment bulk notice for an already-batched attempt.

        Re-running assignment is a no-op once every waiting submission is
        batched (notices are only queued alongside new assignments), so a
        missed notice needs this explicit path. Safe to repeat: the Relay
        notice reference is idempotent and duplicate intents are deduped.

        Returns ``{'queued': True}``, or ``{'queued': False, 'reason': ...}``
        when the attempt has no assignments or its review window is not open.
        """
        assignment_count = PeerReview.objects.filter(
            submission__course_project=project,
        ).count()
        if not assignment_count:
            return {'queued': False, 'reason': 'no_assignments'}
        if project.state != ProjectState.PEER_REVIEWING:
            return {'queued': False, 'reason': f'unexpected_state:{project.state}'}
        queue_deadline_followups(DeadlineStage.PROJECT_SUBMISSION, project.pk)
        return {'queued': True, 'assignments': assignment_count}

    @staticmethod
    def check_and_update_submission_status(submission):
        """Update review status and check project-scoped certificate eligibility."""
        if submission.status not in ('in_review', 'review_complete'):
            return
        all_reviews = submission.reviews.all()
        if not all_reviews.exists():
            return
        criteria = _criteria(submission)
        all_complete = all(r.is_complete for r in settle_completion(all_reviews, criteria))
        if all_complete and submission.status == 'in_review':
            submission.status = 'review_complete'
            submission.save(update_fields=['status'])
            notify_reviews_complete(submission)
        PeerReviewService.check_certificate_eligibility(
            submission.user, submission.course, submission.course_project,
        )

    @staticmethod
    def check_certificate_eligibility(user, course, course_project=None, *, now=None):
        """Issue a certificate for completed project work in the review workflow."""
        if CourseCertificate.objects.filter(user=user, course=course).exists():
            return None
        submission = PeerReviewService._qualifying_submission(
            user, course, course_project, now=now,
        )
        if submission is None:
            return None
        return PeerReviewService._issue_certificate(user, course, submission)

    @staticmethod
    def _issue_certificate(user, course, submission):
        certificate = CourseCertificate.objects.create(
            user=user,
            course=course,
            submission=submission,
        )

        # Update submission status
        submission.status = 'certified'
        submission.certificate_issued_at = timezone.now()
        submission.save(update_fields=['status', 'certificate_issued_at'])

        # Notify
        try:
            from notifications.models import Notification
            Notification.objects.create(
                user=user,
                title=f'Certificate earned: {course.title}',
                body='Congratulations! You have earned your certificate of completion.',
                url=certificate.get_absolute_url(),
                notification_type='new_content',
            )
        except Exception:
            logger.exception('Failed to send certificate notification')

        if submission.course_project and submission.course_project.is_self_paced:
            from content.services.self_paced_notifications import (
                notify_self_paced_certificate_issued,
            )
            notify_self_paced_certificate_issued(certificate, submission)

        return certificate

    @staticmethod
    def _qualifying_submission(user, course, course_project, *, now=None):
        submissions = ProjectSubmission.objects.filter(
            user=user, course=course,
        ).select_related('course_project', 'course_project__cohort', 'review_batch')
        if course_project is not None:
            submissions = submissions.filter(course_project=course_project)
        for submission in submissions.order_by('submitted_at', 'pk'):
            if _uses_attempt_certificate_issuance(course, submission.course_project):
                continue
            if PeerReviewService._reviews_complete(user, course, submission, now=now):
                return submission
        return None

    @staticmethod
    def _reviews_complete(user, course, submission, *, now=None):
        assigned = PeerReview.objects.filter(
            reviewer=user,
            submission__course=course,
            submission__course_project=submission.course_project,
        )
        received = submission.reviews.all()
        project = submission.course_project
        criteria = _criteria(submission)
        assigned = settle_completion(assigned, criteria)
        received = settle_completion(received, criteria)
        if project and project.is_self_paced:
            return PeerReviewService._self_paced_reviews_complete(
                course, submission, assigned, received, criteria, now=now,
            )
        if not all(r.is_complete for r in assigned):
            return False
        if not received or not all(r.is_complete for r in received):
            return False
        return True

    @staticmethod
    def _self_paced_reviews_complete(
        course, submission, assigned, received, criteria, *, now=None,
    ):
        from content.services.self_paced_batches import required_reviews_for_batch

        required = required_reviews_for_batch(submission.review_batch)
        done_reviews = [r for r in assigned if r.is_complete]
        if len(done_reviews) < required:
            return False
        deadline = submission.review_deadline
        if deadline is not None:
            current = now or timezone.now()
            for review in done_reviews[:required]:
                finished_at = review.completed_at or current
                if finished_at > deadline:
                    return False
        passing = course.project_passing_score or 0
        if passing <= 0 or not criteria:
            return True
        batch = submission.review_batch
        batch_expired = batch is not None and not batch.is_review_open(now)
        completed_received = [r for r in received if r.is_complete]
        if len(completed_received) < required and not batch_expired:
            return False
        result = project_result(
            criteria, completed_received, passing, True, no_review_strategy='max',
        )
        return result is not None and result.passed is True

    @staticmethod
    def issue_certificates_for_course(course):
        """Manually issue certificates for every eligible course learner."""
        count = 0
        submissions = ProjectSubmission.objects.filter(
            course=course,
        ).exclude(status='certified')

        for submission in submissions:
            cert = PeerReviewService.check_certificate_eligibility(
                submission.user, course, submission.course_project,
            )
            if cert:
                count += 1

        return count
