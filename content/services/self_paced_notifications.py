"""Notifications and idempotent emails for self-paced peer review mini-batches."""

import logging

from django.urls import reverse
from django.utils.html import format_html

from accounts.services.timezones import format_user_datetime
from email_app.backends.relay import RAW_TRANSACTIONAL_TEMPLATE_KEY
from integrations.config import site_base_url

logger = logging.getLogger(__name__)


def _reviews_path(course, project):
    return reverse(
        'course_project_reviews',
        kwargs={'slug': course.slug, 'attempt_slug': project.slug},
    )


def _create_notification(user, title, body, url):
    # Broad catch: notification failure must not abort batch state transitions.
    try:
        from notifications.models import Notification

        Notification.objects.create(
            user=user,
            title=title,
            body=body,
            url=url,
            notification_type='new_content',
        )
    except Exception:
        logger.exception('Failed to create notification for user %s', user.pk)


def _send_raw_mail(user, kind, context, idempotency_key, related):
    email = (getattr(user, 'email', '') or '').strip()
    if not email:
        return None
    from email_app.package_mail import send_package_mail

    payload = {'kind': kind, **context}
    # Broad catch: mail failure must not abort batch state transitions.
    try:
        return send_package_mail(
            user,
            RAW_TRANSACTIONAL_TEMPLATE_KEY,
            payload,
            idempotency_key=idempotency_key,
            related=related,
            category='coursework',
        )
    except Exception:
        logger.exception('Failed to send %s email for user %s', kind, user.pk)
        return None


def _maybe_send_review_assigned(course, submission, pending_reviews, deadline, project):
    if pending_reviews <= 0:
        return
    from community_base.mail.models import EmailDelivery

    from content.services.peer_review_notifications import (
        REVIEW_ASSIGNED_EMAIL_TYPE,
        notify_batch_ready_email,
    )

    key = f'{REVIEW_ASSIGNED_EMAIL_TYPE}:{submission.pk}'
    if EmailDelivery.objects.filter(idempotency_key=key).exists():
        return
    notify_batch_ready_email(course, submission, pending_reviews, deadline, project=project)


def notify_batch_member_joined(
    batch,
    joined_submission,
    recipient_submission,
    *,
    member_count,
    pending_reviews,
    is_new_member,
    send_email=True,
):
    """Notify a learner when they or a new peer joins an open mini-batch (1..3)."""
    course = batch.course
    project = batch.course_project
    url = _reviews_path(course, project)
    title, body = _joined_copy(course, member_count, pending_reviews, is_new_member)
    _create_notification(recipient_submission.user, title, body, url)
    if not send_email:
        return None
    _maybe_send_review_assigned(course, recipient_submission, pending_reviews, None, project)
    key = (
        f'coursework.self_paced_batch_joined:{batch.pk}:'
        f'{joined_submission.pk}:{recipient_submission.pk}'
    )
    return _send_raw_mail(
        recipient_submission.user,
        'self_paced_batch_joined',
        {
            'course_slug': course.slug,
            'course_title': course.title,
            'project_slug': project.slug,
            'project_title': project.title,
            'member_count': member_count,
            'max_size': batch.max_size,
            'pending_reviews': pending_reviews,
            'is_new_member': is_new_member,
        },
        key,
        recipient_submission,
    )


def _joined_copy(course, member_count, pending_reviews, is_new_member):
    if member_count == 1:
        return (
            f'Mini-batch started: {course.title}',
            'You are first in your mini-batch (1/4). Waiting for peers to join.',
        )
    if is_new_member:
        return (
            f'Mini-batch joined: {course.title}',
            f'You joined a mini-batch ({member_count}/4). '
            f'You have {pending_reviews} peer project(s) ready to review.',
        )
    return (
        f'New peer in your mini-batch: {course.title}',
        f'A new learner joined your mini-batch ({member_count}/4). '
        f'You now have {pending_reviews} review(s) to complete.',
    )


def notify_batch_closed(batch, submissions, *, pending_by_user, send_email=True):
    """Notify all 4 members when the 4th learner closes the mini-batch."""
    course = batch.course
    project = batch.course_project
    url = _reviews_path(course, project)
    due_iso = batch.review_deadline.isoformat()
    for submission in submissions:
        pending = pending_by_user.get(submission.user_id, 0)
        due_str = format_user_datetime(batch.review_deadline, submission.user)
        _create_notification(
            submission.user,
            f'Mini-batch full (4/4): {course.title}',
            f'Your mini-batch is closed with 4 members. Complete your {pending} '
            f'remaining review(s) by {due_str} to earn your certificate.',
            url,
        )
        if send_email:
            _maybe_send_review_assigned(
                course, submission, pending, batch.review_deadline, project,
            )
            key = f'coursework.self_paced_batch_closed:{batch.pk}:{submission.pk}'
            _send_raw_mail(
                submission.user,
                'self_paced_batch_closed',
                {
                    'course_slug': course.slug,
                    'course_title': course.title,
                    'project_slug': project.slug,
                    'project_title': project.title,
                    'pending_reviews': pending,
                    'due_date': due_iso,
                },
                key,
                submission,
            )


def notify_deadline_approaching(batch, submission, pending_reviews, *, send_email=True):
    """Remind a learner who still owes reviews that the 7-day deadline is near."""
    course = batch.course
    project = batch.course_project
    due_str = format_user_datetime(batch.review_deadline, submission.user)
    _create_notification(
        submission.user,
        f'Peer review deadline approaching: {course.title}',
        f'You still have {pending_reviews} peer review(s) to complete by {due_str}.',
        _reviews_path(course, project),
    )
    if not send_email:
        return None
    key = f'coursework.self_paced_deadline_reminder:{batch.pk}:{submission.pk}'
    return _send_raw_mail(
        submission.user,
        'self_paced_deadline_reminder',
        {
            'course_slug': course.slug,
            'course_title': course.title,
            'project_slug': project.slug,
            'project_title': project.title,
            'pending_reviews': pending_reviews,
            'due_date': batch.review_deadline.isoformat(),
        },
        key,
        submission,
    )


def notify_deadline_missed(batch, submission, *, send_email=True):
    """Send coursework.review_window_expired when a learner misses the 7-day deadline."""
    if not send_email:
        return None
    user = submission.user
    email = (getattr(user, 'email', '') or '').strip()
    if not email:
        return None
    from email_app.package_mail import send_package_mail

    course = batch.course
    project = batch.course_project
    key = f'coursework.review_window_expired:{batch.pk}:{submission.pk}'
    # Broad catch: mail failure must not abort batch expiry.
    try:
        return send_package_mail(
            user,
            'coursework.review_window_expired',
            {
                'course_slug': course.slug,
                'project_slug': project.slug,
                'project_title': project.title,
            },
            idempotency_key=key,
            related=submission,
            category='coursework',
        )
    except Exception:
        logger.exception('Failed to send review_window_expired for %s', submission.pk)
        return None


def notify_self_paced_certificate_issued(certificate, submission):
    """Send an idempotent email when a self-paced learner earns their certificate."""
    course = certificate.course
    project = submission.course_project
    project_slug = None
    project_title = course.title
    if project is not None:
        project_slug = project.slug
        project_title = project.title
    key = f'coursework.self_paced_certificate:{certificate.pk}'
    return _send_raw_mail(
        certificate.user,
        'self_paced_certificate_issued',
        {
            'course_slug': course.slug,
            'course_title': course.title,
            'project_slug': project_slug,
            'project_title': project_title,
            'certificate_id': str(certificate.pk),
        },
        key,
        certificate,
    )


def resolve_self_paced_mail_context(delivery, context):
    """Render subject/text_body/html_body for self-paced raw_transactional emails."""
    kind = context.get('kind')
    if kind not in {
        'self_paced_batch_joined',
        'self_paced_batch_closed',
        'self_paced_deadline_reminder',
        'self_paced_certificate_issued',
    }:
        return
    base_url = site_base_url().rstrip('/')
    user = delivery.recipient_user
    course_slug = context.get('course_slug')
    project_slug = context.get('project_slug')
    reviews_url = f'{base_url}/courses/{course_slug}/projects/{project_slug}/reviews'
    if kind == 'self_paced_certificate_issued':
        cert_url = f'{base_url}/certificates/{context.get("certificate_id")}'
        subject, text, cta_label, cta_url = _cert_email_parts(context, cert_url)
    elif kind == 'self_paced_batch_joined':
        subject, text, cta_label, cta_url = _joined_email_parts(context, reviews_url)
    elif kind == 'self_paced_batch_closed':
        due = format_user_datetime(
            _parse_dt(context.get('due_date')), user,
        )
        subject, text, cta_label, cta_url = _closed_email_parts(context, due, reviews_url)
    else:
        due = format_user_datetime(
            _parse_dt(context.get('due_date')), user,
        )
        subject, text, cta_label, cta_url = _reminder_email_parts(context, due, reviews_url)
    context['subject'] = subject
    context['text_body'] = f'{text}\n\n{cta_label}: {cta_url}'
    context['html_body'] = str(format_html(
        '<p>{}</p><p><a href="{}">{}</a></p>',
        text, cta_url, cta_label,
    ))


def _parse_dt(iso_value):
    from datetime import datetime

    return datetime.fromisoformat(iso_value)


def _joined_email_parts(context, reviews_url):
    course_title = context.get('course_title', '')
    project_title = context.get('project_title', '')
    count = context.get('member_count', 1)
    max_size = context.get('max_size', 4)
    pending = context.get('pending_reviews', 0)
    if count == 1:
        return (
            f'You are first in your {course_title} mini-batch (1/{max_size})',
            f'Your submission for {project_title} is in a new mini-batch (1 of {max_size}). '
            'You can start reviewing as soon as the second learner joins.',
            'View peer review status',
            reviews_url,
        )
    if context.get('is_new_member'):
        return (
            f'You joined a {course_title} mini-batch ({count}/{max_size})',
            f'You joined a mini-batch ({count} of {max_size}) for {project_title}. '
            f'You have {pending} peer project(s) ready to review now.',
            'Start reviewing',
            reviews_url,
        )
    return (
        f'New learner joined your {course_title} mini-batch ({count}/{max_size})',
        f'A new learner joined your mini-batch ({count} of {max_size}) for {project_title}. '
        f'You have {pending} review(s) remaining.',
        'Review peer projects',
        reviews_url,
    )


def _closed_email_parts(context, due, reviews_url):
    course_title = context.get('course_title', '')
    project_title = context.get('project_title', '')
    pending = context.get('pending_reviews', 0)
    return (
        f'Your {course_title} mini-batch is full — 7-day review deadline started',
        f'The 4th learner joined your mini-batch for {project_title}. '
        f'You have {pending} review(s) remaining. Complete all 3 reviews by {due} '
        'to earn your certificate.',
        'Complete your reviews',
        reviews_url,
    )


def _reminder_email_parts(context, due, reviews_url):
    course_title = context.get('course_title', '')
    project_title = context.get('project_title', '')
    pending = context.get('pending_reviews', 0)
    return (
        f'Reminder: {pending} peer review(s) due for {course_title}',
        f'Your mini-batch deadline for {project_title} is approaching ({due}). '
        f'Complete your remaining {pending} review(s) before the deadline to earn your certificate.',
        'Complete your reviews',
        reviews_url,
    )


def _cert_email_parts(context, cert_url):
    course_title = context.get('course_title', '')
    return (
        f'Your {course_title} certificate is ready',
        f'Congratulations! You completed all 3 peer reviews for {course_title} '
        'and earned your certificate.',
        'View your certificate',
        cert_url,
    )
