"""Issue an AI Hero self-paced certificate when the learner submits a project."""

from django.db import transaction

from content.models import CourseCertificate, ProjectSubmission

AI_HERO_SLUG = 'aihero'


@transaction.atomic
def submit_aihero_project(user, course, *, project_url, recipient_name):
    certificate, created = CourseCertificate.objects.get_or_create(
        user=user, course=course, defaults={'recipient_name': recipient_name},
    )
    if not created:
        return certificate

    submission, _ = ProjectSubmission.objects.get_or_create(
        user=user, course=course, course_project=None,
        defaults={'project_url': project_url},
    )
    submission.status = 'certified'
    submission.certificate_issued_at = certificate.issued_at
    submission.save(update_fields=['status', 'certificate_issued_at'])
    certificate.submission = submission
    certificate.save(update_fields=['submission'])
    return certificate


def legacy_project_submit_enabled(course):
    """True while AI Hero still issues certificates without peer review."""
    return course.slug == AI_HERO_SLUG and not course.peer_review_enabled
