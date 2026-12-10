"""Relay adapters for deadline-triggered homework and assignment notices."""

from functools import partial
from urllib.parse import urlencode, urljoin

from community_base.coursework.project_results_notifications import (
    ProjectResultsNotificationError,
    send_bulk_project_results_notifications,
)
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.urls import reverse
from django.utils.html import format_html

from content.models import PeerReview
from content.models.homework import Homework, HomeworkState, Submission
from content.models.peer_review import ProjectState
from content.services.submissions_on_behalf import homework_page_path
from email_app.backends.relay import RAW_TRANSACTIONAL_TEMPLATE_KEY
from email_app.services.relay_campaigns import (
    RelayCampaignApiError,
    RelayCampaignConfigError,
    get_relay_base_url,
    submit_transient_list,
)
from integrations.config import site_base_url


def _recipient(user, subject, text, url):
    if not user.is_active:
        return None
    email = user.email.strip()
    try:
        validate_email(email)
    except ValidationError:
        return None
    return {
        'email': email,
        'source_object_key': str(user.pk),
        'metadata': {
            'subject': subject,
            'text_body': f'{text}\n\n{url}',
            'html_body': str(format_html('<p>{}</p><p><a href="{}">Open course</a></p>', text, url)),
        },
    }


def send_notice_batch(reference, subject, text, url, users, *, category=""):
    members = []
    for user in users:
        recipient = _recipient(user, subject, text, url)
        if recipient is not None:
            members.append(recipient)
    if not members:
        return 0, 0
    return _submit_batch(reference, subject, members, category=category)


def _submit_batch(reference, subject, members, *, category):
    response = submit_transient_list(
        list_key=reference, idempotency_key=reference, name=subject,
        template_key=RAW_TRANSACTIONAL_TEMPLATE_KEY, members=members, category=category,
    )
    if not isinstance(response, dict) or response.get('idempotency_key') != reference:
        raise RuntimeError(f'Relay has not acknowledged coursework notice {reference}.')
    return _receipt_counts(response, reference, len(members))


def _receipt_counts(response, reference, expected):
    if response.get('template_key') != RAW_TRANSACTIONAL_TEMPLATE_KEY:
        raise RuntimeError(f'Relay returned an unexpected template for coursework notice {reference}.')
    count_keys = ('created_count', 'enqueued_count', 'skipped_count', 'idempotent_replay_count')
    counts = [response.get(key) for key in count_keys]
    skipped = response.get('skipped')
    if any(type(count) is not int or count < 0 for count in counts) or not isinstance(skipped, list):
        raise RuntimeError(f'Relay returned incomplete coursework notice counts for {reference}.')
    created, enqueued, skipped_new, replayed = counts
    acknowledged = created + replayed
    if created != enqueued + skipped_new or acknowledged != expected or not skipped_new <= len(skipped) <= acknowledged:
        raise RuntimeError(f'Relay coursework notice recipient count mismatch for {reference}.')
    # Relay returns skipped rows for both newly created and idempotently replayed records.
    return acknowledged - len(skipped), len(skipped)


def send_homework_results(homework_id):
    homework = Homework.objects.select_related('cohort__course').get(pk=homework_id)
    if homework.state != HomeworkState.SCORED or not homework.cohort.is_active:
        return
    if homework.cohort.course.status != 'published':
        return
    course = homework.cohort.course
    submissions = Submission.objects.filter(homework=homework).select_related('student').order_by('pk')
    url = urljoin(site_base_url(), homework_page_path(homework))
    send_notice_batch(
        f'aisl-homework-results-{homework.pk}', f'Homework results: {homework.title}',
        f'Your results for {homework.title} are available in {course.title}.', url,
        (submission.student for submission in submissions),
    )


def send_peer_assignments(project):
    if project.state != ProjectState.PEER_REVIEWING:
        return
    reviews = PeerReview.objects.filter(submission__course_project=project).select_related('reviewer').order_by('pk')
    users = {}
    for review in reviews:
        users[review.reviewer_id] = review.reviewer
    send_notice_batch(
        f'aisl-peer-assignments-{project.pk}', f'Peer reviews ready: {project.title}',
        f'Your peer review assignments for {project.title} are ready.',
        _project_reviews_url(project), users.values(),
    )


def _project_reviews_url(project):
    path = reverse('course_project_reviews', kwargs={'slug': project.course.slug, 'attempt_slug': project.slug})
    return urljoin(site_base_url(), path)


def project_results_subject(project):
    return f'Project results: {project.title}'


def project_results_relay_url(project):
    base_url = get_relay_base_url()
    if not base_url:
        return ''
    query = urlencode({'type': 'transactional', 'q': project_results_subject(project)})
    return f'{base_url}/email-activity/?{query}'


def _submit_project_results(project, *, reference, recipients):
    subject = project_results_subject(project)
    text = f'Your results for {project.title} are available in {project.course.title}.'
    url = _project_reviews_url(project)
    enqueued, _skipped = send_notice_batch(reference, subject, text, url, (recipient.user for recipient in recipients))
    return enqueued, len(recipients) - enqueued


def send_relay_project_results(project, *, actor=None):
    try:
        return send_bulk_project_results_notifications(
            project, submit=partial(_submit_project_results, project), actor=actor,
        )
    except (RelayCampaignApiError, RelayCampaignConfigError, RuntimeError) as error:
        raise ProjectResultsNotificationError('relay_acknowledgement_unavailable', str(error)) from error
