"""Scheduled rolling review group formation, reminders, and expiry for self-paced attempts."""

from content.models import CourseProject
from content.services.peer_review_service import PeerReviewService
from content.services.self_paced_batches import (
    expire_self_paced_batches,
    send_self_paced_deadline_reminders,
)


def form_self_paced_review_batches():
    """Form ready groups, send deadline reminders, and expire overdue mini-batches."""
    summary = {'batched': 0, 'reviews_assigned': 0, 'reminded': 0, 'expired': 0}
    projects = CourseProject.objects.select_related('course', 'cohort').filter(
        course__aisl_extension__peer_review_enabled=True,
        cohort__mode='self_paced',
        cohort__is_active=True,
    )
    for project in projects:
        result = PeerReviewService.form_self_paced_batches_for_project(project)
        summary['batched'] += result['batched']
        summary['reviews_assigned'] += result['reviews_assigned']
    summary['reminded'] = send_self_paced_deadline_reminders()
    summary['expired'] = expire_self_paced_batches()
    return summary
