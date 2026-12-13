"""Progressive mini-batch formation, reminders, and expiry for self-paced peer review."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from content.models import CohortEnrollment, PeerReview, ProjectSubmission
from content.models.peer_review import CourseProject
from content.models.peer_review_batch import (
    BATCH_STATUS_CLOSED,
    BATCH_STATUS_EXPIRED,
    BATCH_STATUS_OPEN,
    SELF_PACED_BATCH_SIZE,
    SELF_PACED_REVIEW_DAYS,
    PeerReviewBatch,
)
from content.services.self_paced_notifications import (
    notify_batch_closed,
    notify_batch_member_joined,
    notify_deadline_approaching,
    notify_deadline_missed,
)

DEADLINE_REMINDER_HOURS = 48


def required_reviews_for_batch(batch=None):
    """Return the number of peer reviews required in a mini-batch (3 for batch of 4)."""
    if batch is not None and batch.max_size > 1:
        return batch.max_size - 1
    return SELF_PACED_BATCH_SIZE - 1


def is_submission_eligible(submission):
    """Return True if a submission can enter a self-paced mini-batch."""
    project = submission.course_project
    if project is None or not project.is_self_paced:
        return False
    if not project.course.peer_review_enabled:
        return False
    if not project.cohort or not project.cohort.is_active:
        return False
    return CohortEnrollment.objects.filter(
        user_id=submission.user_id,
        cohort_id=project.cohort_id,
    ).exists()


def _find_or_create_open_batch(project):
    open_batches = PeerReviewBatch.objects.select_for_update().filter(
        course_project=project,
        status=BATCH_STATUS_OPEN,
    ).order_by('created_at', 'pk')
    for batch in open_batches:
        if batch.submissions.count() < batch.max_size:
            return batch
    return PeerReviewBatch.objects.create(
        course=project.course,
        course_project=project,
        cohort=project.cohort,
        max_size=SELF_PACED_BATCH_SIZE,
    )


def _create_bidirectional_reviews(new_sub, existing_subs):
    created_count = 0
    for other in existing_subs:
        _, created_a = PeerReview.objects.get_or_create(
            submission=other,
            reviewer=new_sub.user,
        )
        _, created_b = PeerReview.objects.get_or_create(
            submission=new_sub,
            reviewer=other.user,
        )
        if created_a:
            created_count += 1
        if created_b:
            created_count += 1
    return created_count


def _pending_count_for_user(batch, user_id):
    return PeerReview.objects.filter(
        reviewer_id=user_id,
        submission__review_batch=batch,
        is_complete=False,
    ).count()


def _done_count_for_user(batch, user_id):
    return PeerReview.objects.filter(
        reviewer_id=user_id,
        submission__review_batch=batch,
        is_complete=True,
    ).count()


def _close_batch(batch, all_subs, current, send_email):
    deadline = current + timedelta(days=SELF_PACED_REVIEW_DAYS)
    batch.status = BATCH_STATUS_CLOSED
    batch.closed_at = current
    batch.review_deadline = deadline
    batch.save(update_fields=['status', 'closed_at', 'review_deadline', 'updated_at'])
    ProjectSubmission.objects.filter(review_batch=batch).update(review_deadline=deadline)
    for sub in all_subs:
        sub.review_deadline = deadline
    pending_by_user = {
        sub.user_id: _pending_count_for_user(batch, sub.user_id)
        for sub in all_subs
    }
    notify_batch_closed(batch, all_subs, pending_by_user=pending_by_user, send_email=send_email)


def _notify_open_batch_join(batch, new_sub, existing_subs, member_count, send_email):
    required = required_reviews_for_batch(batch)
    notify_batch_member_joined(
        batch,
        new_sub,
        new_sub,
        member_count=member_count,
        pending_reviews=_pending_count_for_user(batch, new_sub.user_id),
        is_new_member=True,
        send_email=send_email,
    )
    for other in existing_subs:
        if _done_count_for_user(batch, other.user_id) >= required:
            continue
        notify_batch_member_joined(
            batch,
            new_sub,
            other,
            member_count=member_count,
            pending_reviews=_pending_count_for_user(batch, other.user_id),
            is_new_member=False,
            send_email=send_email,
        )


def _attach_first_member(batch, locked_sub, current, send_email):
    locked_sub.review_batch = batch
    locked_sub.batch_assigned_at = current
    locked_sub.batch_position = 1
    locked_sub.save(update_fields=['review_batch', 'batch_assigned_at', 'batch_position'])
    notify_batch_member_joined(
        batch,
        locked_sub,
        locked_sub,
        member_count=1,
        pending_reviews=0,
        is_new_member=True,
        send_email=send_email,
    )
    return batch, 0


def _attach_next_member(batch, locked_sub, existing_subs, current, send_email):
    member_count = len(existing_subs) + 1
    locked_sub.review_batch = batch
    locked_sub.batch_assigned_at = current
    locked_sub.batch_position = member_count
    locked_sub.status = 'in_review'
    locked_sub.save(update_fields=[
        'review_batch', 'batch_assigned_at', 'batch_position', 'status',
    ])
    for other in existing_subs:
        if other.status == 'submitted':
            other.status = 'in_review'
            other.save(update_fields=['status'])
    reviews_created = _create_bidirectional_reviews(locked_sub, existing_subs)
    all_subs = existing_subs + [locked_sub]
    if member_count >= batch.max_size:
        _close_batch(batch, all_subs, current, send_email)
    else:
        _notify_open_batch_join(batch, locked_sub, existing_subs, member_count, send_email)
    return batch, reviews_created


def join_self_paced_batch(submission, *, now=None, send_email=True):
    """Place an eligible self-paced submission into a progressive mini-batch of 4."""
    if not is_submission_eligible(submission):
        return None, 0
    current = now or timezone.now()
    with transaction.atomic():
        project = CourseProject.objects.select_for_update().get(pk=submission.course_project_id)
        locked_sub = ProjectSubmission.objects.select_for_update().select_related('user').get(
            pk=submission.pk,
        )
        if locked_sub.review_batch_id is not None:
            return locked_sub.review_batch, 0
        batch = _find_or_create_open_batch(project)
        existing_subs = list(
            batch.submissions.select_for_update()
            .select_related('user')
            .order_by('batch_position', 'pk')
        )
        if not existing_subs:
            return _attach_first_member(batch, locked_sub, current, send_email)
        return _attach_next_member(batch, locked_sub, existing_subs, current, send_email)


def form_self_paced_mini_batches(project, *, now=None, send_email=True):
    """Assign any unbatched eligible self-paced submissions into mini-batches."""
    summary = {'batched': 0, 'reviews_assigned': 0}
    if not project.is_self_paced or not project.course.peer_review_enabled:
        return summary
    if not project.cohort or not project.cohort.is_active:
        return summary
    waiting = list(
        ProjectSubmission.objects.filter(
            course=project.course,
            course_project=project,
            cohort=project.cohort,
            status='submitted',
            review_batch__isnull=True,
            batch_assigned_at__isnull=True,
            reviews__isnull=True,
            user__cohort_enrollments__cohort=project.cohort,
        ).order_by('submitted_at', 'pk')
    )
    for sub in waiting:
        batch, reviews_created = join_self_paced_batch(sub, now=now, send_email=send_email)
        if batch is not None:
            summary['batched'] += 1
            summary['reviews_assigned'] += reviews_created
    return summary


def send_self_paced_deadline_reminders(*, now=None, hours=DEADLINE_REMINDER_HOURS, send_email=True):
    """Remind learners in closed mini-batches who still owe reviews near the deadline."""
    current = now or timezone.now()
    cutoff = current + timedelta(hours=hours)
    batches = PeerReviewBatch.objects.select_related('course', 'course_project').filter(
        status=BATCH_STATUS_CLOSED,
        review_deadline__gt=current,
        review_deadline__lte=cutoff,
    )
    sent = 0
    for batch in batches:
        required = required_reviews_for_batch(batch)
        for sub in batch.submissions.select_related('user').order_by('batch_position', 'pk'):
            done = _done_count_for_user(batch, sub.user_id)
            if done >= required:
                continue
            pending = _pending_count_for_user(batch, sub.user_id)
            if pending > 0:
                notify_deadline_approaching(batch, sub, pending, send_email=send_email)
                sent += 1
    return sent


def expire_self_paced_batches(*, now=None, send_email=True):
    """Expire closed mini-batches past their 7-day deadline and settle certificates."""
    from content.services.peer_review_service import PeerReviewService

    current = now or timezone.now()
    batches = PeerReviewBatch.objects.select_related('course', 'course_project').filter(
        status=BATCH_STATUS_CLOSED,
        review_deadline__lte=current,
    )
    expired_count = 0
    for batch in batches:
        with transaction.atomic():
            locked = PeerReviewBatch.objects.select_for_update().get(pk=batch.pk)
            if locked.status != BATCH_STATUS_CLOSED:
                continue
            locked.status = BATCH_STATUS_EXPIRED
            locked.save(update_fields=['status', 'updated_at'])
            expired_count += 1
            subs = list(locked.submissions.select_related('user').order_by('batch_position', 'pk'))
            required = required_reviews_for_batch(locked)
            for sub in subs:
                PeerReviewService.check_certificate_eligibility(
                    sub.user, locked.course, course_project=locked.course_project, now=current,
                )
                sub.refresh_from_db()
                done = _done_count_for_user(locked, sub.user_id)
                if sub.status != 'certified' and done < required:
                    notify_deadline_missed(locked, sub, send_email=send_email)
    return expired_count
