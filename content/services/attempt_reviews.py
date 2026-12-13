"""Data for the learner's reviews page of one attempt (CMP's eval + results)."""

from django.urls import reverse

from content.models import CourseCertificate, PeerReview, ProjectSubmission
from content.services.peer_pseudonym import peer_pseudonym
from content.services.peer_review_form import evaluation_form
from content.services.project_criteria import settle_completion
from content.services.project_phase import attempt_phase
from content.services.project_results import project_result


def assigned_reviews_for(user, project):
    return settle_completion(PeerReview.objects.filter(
        reviewer=user, submission__course_project=project,
    ).select_related('submission').order_by('pk'), project.evaluation_criteria)


def _evaluation_rows(assigned, course):
    rows = []
    for review in assigned:
        status_key, status_label = 'pending', 'To review'
        if review.is_complete:
            status_key, status_label = 'review_complete', 'Reviewed'
        rows.append({
            'review': review,
            'submission_id': review.submission_id,
            'author_label': peer_pseudonym(review.submission.user_id, course.pk),
            'status_key': status_key,
            'status_label': status_label,
        })
    return rows


def reviewer_label(number):
    """Anonymous incoming reviewer labels shared with the member API."""
    return f'Reviewer {number}'


def peer_feedback_rows(received):
    """Non-empty comments as "Reviewer 1..n" in review order."""
    rows = []
    for number, review in enumerate(received, start=1):
        if review.feedback.strip():
            rows.append({'label': reviewer_label(number), 'feedback': review.feedback})
    return rows


def _certificate(user, course, submission):
    if submission is None or submission.status != 'certified':
        return None
    return CourseCertificate.objects.filter(user=user, course=course).first()


def _deadline_countdown(deadline, now):
    if deadline is None:
        return ''
    delta = deadline - now
    total_seconds = int(delta.total_seconds())
    if total_seconds <= 0:
        return 'Deadline passed'
    days = total_seconds // 86400
    hours = (total_seconds % 86400) // 3600
    if days > 0:
        return f'{days}d {hours}h remaining'
    minutes = (total_seconds % 3600) // 60
    if hours > 0:
        return f'{hours}h {minutes}m remaining'
    return f'{max(1, minutes)}m remaining'


def _batch_member_slots(batch, user, course):
    subs = list(
        batch.submissions.select_related('user').order_by('batch_position', 'pk')
    )
    members = []
    for sub in subs:
        is_self = sub.user_id == user.pk
        if is_self:
            label = 'You'
        else:
            label = peer_pseudonym(sub.user_id, course.pk)
        members.append({
            'position': sub.batch_position or (len(members) + 1),
            'label': label,
            'is_self': is_self,
            'joined': True,
        })
    while len(members) < batch.max_size:
        members.append({
            'position': len(members) + 1,
            'label': 'Waiting for learner',
            'is_self': False,
            'joined': False,
        })
    return subs, members


def _mini_batch_context(user, course, project, submission, reviews_done, received, now):
    if not project.is_self_paced or submission is None or submission.review_batch_id is None:
        return None
    from content.services.self_paced_batches import required_reviews_for_batch

    batch = submission.review_batch
    subs, members = _batch_member_slots(batch, user, course)
    required = required_reviews_for_batch(batch)
    is_open = batch.is_review_open(now)
    feedback_unlocked = reviews_done >= required or not is_open
    return {
        'batch': batch,
        'member_count': len(subs),
        'max_size': batch.max_size,
        'status': batch.status,
        'is_closed': batch.status in ('closed', 'expired'),
        'is_expired': not is_open,
        'review_deadline': batch.review_deadline,
        'deadline_countdown': _deadline_countdown(batch.review_deadline, now),
        'members': members,
        'required_reviews': required,
        'reviews_done': reviews_done,
        'reviews_remaining': max(0, required - reviews_done),
        'received_count': len(received),
        'feedback_unlocked': feedback_unlocked,
        'deadline_missed': (not is_open) and (reviews_done < required),
    }


def _is_review_open(project, submission, now):
    if not project.is_review_open(now):
        return False
    if project.is_self_paced and submission is not None and submission.review_batch_id is not None:
        return submission.review_batch.is_review_open(now)
    return True


def attempt_reviews_context(user, course, project, now):
    submission = (
        ProjectSubmission.objects.filter(user=user, course_project=project)
        .select_related('review_batch')
        .first()
    )
    assigned = assigned_reviews_for(user, project)
    received = []
    if submission is not None:
        received = [
            review for review in settle_completion(
                submission.reviews.filter(is_complete=True).order_by('pk'),
                project.evaluation_criteria,
            ) if review.is_complete
        ]
    reviews_done = sum(1 for review in assigned if review.is_complete)
    reviewed_enough = bool(assigned) and reviews_done == len(assigned)
    no_review_strategy = 'median'
    if project.is_self_paced and submission is not None and submission.review_batch_id:
        from content.services.self_paced_batches import required_reviews_for_batch

        reviewed_enough = reviews_done >= required_reviews_for_batch(submission.review_batch)
        no_review_strategy = 'max'
    result = None
    if submission is not None:
        result = project_result(
            project.evaluation_criteria, received,
            course.project_passing_score or 0, reviewed_enough,
            no_review_strategy=no_review_strategy,
        )
    phase = attempt_phase(project, submission, assigned, now, result)
    mini_batch = _mini_batch_context(
        user, course, project, submission, reviews_done, received, now,
    )
    return {
        'submission': submission,
        'phase': phase,
        'mini_batch': mini_batch,
        'evaluation_rows': _evaluation_rows(assigned, course),
        'next_pending_url': next_pending_url(course, project, assigned),
        'project_result': result,
        'peer_feedback': peer_feedback_rows(received),
        'certificate': _certificate(user, course, submission),
        'review_open': _is_review_open(project, submission, now),
    }


def _evaluation_url(course, project, review):
    return reverse('course_project_review_form', kwargs={
        'slug': course.slug, 'attempt_slug': project.slug,
        'submission_id': review.submission_id,
    })


def _reviews_url(course, project):
    return reverse('course_project_reviews', kwargs={
        'slug': course.slug, 'attempt_slug': project.slug,
    })


def next_pending_url(course, project, assigned):
    """The first unfinished evaluation, else the attempt's reviews page."""
    for review in assigned:
        if not review.is_complete:
            return _evaluation_url(course, project, review)
    return _reviews_url(course, project)


def after_save_url(course, project, assigned, review):
    """Where Save & continue goes: the next pending review, else the list."""
    position = [r.pk for r in assigned].index(review.pk)
    ordered = assigned[position + 1:] + assigned[:position]
    for other in ordered:
        if not other.is_complete:
            return _evaluation_url(course, project, other)
    return _reviews_url(course, project)


def _step_urls(course, project, assigned, review):
    """Previous / next review in assignment order ('' at either end)."""
    position = [r.pk for r in assigned].index(review.pk)
    previous_url, next_url = '', ''
    if position > 0:
        previous_url = _evaluation_url(course, project, assigned[position - 1])
    if position + 1 < len(assigned):
        next_url = _evaluation_url(course, project, assigned[position + 1])
    return {
        'previous_review_url': previous_url,
        'next_review_url': next_url,
        'reviews_url': _reviews_url(course, project),
        'has_next_pending': after_save_url(course, project, assigned, review)
        != _reviews_url(course, project),
    }


def review_form_context(user, course, project, review, now):
    """The evaluation form: peer pseudonym, progress, prefilled choices."""
    submission = review.submission
    own_submission = ProjectSubmission.objects.filter(user=user, course_project=project).first()
    assigned = assigned_reviews_for(user, project)
    review_open = project.is_review_open(now)
    return {
        **_step_urls(course, project, assigned, review),
        'assigned_reviews': assigned,
        'submission': submission,
        'review': review,
        'phase': attempt_phase(project, own_submission, assigned, now),
        'author_label': peer_pseudonym(submission.user_id, course.pk),
        'evaluation': evaluation_form(
            project.evaluation_criteria, review.criteria_scores,
            readonly=not review_open,
        ),
        'feedback_value': review.feedback,
        'review_open': review_open,
        'deadline_passed': not review_open,
    }
