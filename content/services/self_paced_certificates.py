"""Certificate rules for self-paced peer review before and after mini-batches."""

from django.utils import timezone

from content.services.project_results import project_result
from content.services.self_paced_batches import required_reviews_for_batch


def _legacy_reviews_complete(course, submission, assigned, received, criteria):
    required = submission.course_project.peer_review_count or course.peer_review_count
    if len(assigned) < required or len(received) < required or not received:
        return False
    if not all(review.is_complete for review in (*assigned, *received)):
        return False
    if course.project_passing_score <= 0:
        return True
    result = project_result(criteria, received, course.project_passing_score)
    return result is not None and result.passed is True


def _enough_on_time_reviews(submission, assigned, required, now):
    done = 0
    deadline = submission.review_deadline
    for review in assigned:
        if not review.is_complete:
            continue
        if deadline is None or (review.completed_at or now) <= deadline:
            done += 1
    return done >= required


def self_paced_reviews_complete(course, submission, assigned, received, criteria, *, now=None):
    batch = submission.review_batch
    if batch is None:
        return _legacy_reviews_complete(course, submission, assigned, received, criteria)

    required = required_reviews_for_batch(batch)
    now = now or timezone.now()
    if not _enough_on_time_reviews(submission, assigned, required, now):
        return False
    passing = course.project_passing_score or 0
    if passing <= 0 or not criteria:
        return True

    completed_received = [review for review in received if review.is_complete]
    if len(completed_received) < required and batch.is_review_open(now):
        return False
    result = project_result(criteria, completed_received, passing, True, no_review_strategy='max')
    return result is not None and result.passed is True
