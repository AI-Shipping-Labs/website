"""Staff review and explicit Relay queue action for issued certificates."""

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from content.models.certificate_email import CertificateEmailBatch
from content.models.peer_review import CourseProject
from content.services.certificate_emails import (
    CertificateEmailReviewError,
    queue_certificate_emails,
    review_certificate_emails,
)
from studio.decorators import staff_required


def _find_attempt(course_id, project_id):
    return get_object_or_404(
        CourseProject.objects.select_related("course", "cohort"),
        pk=project_id,
        course_id=course_id,
    )


@staff_required
@require_safe
@never_cache
def certificate_emails(request, course_id, project_id):
    project = _find_attempt(course_id, project_id)
    return render(request, "studio/courses/certificate_emails.html", {
        "project": project,
        "review": review_certificate_emails(project, request.user),
        "previous_batch": CertificateEmailBatch.objects.filter(project=project).first(),
    })


@staff_required
@require_POST
def certificate_emails_send(request, course_id, project_id):
    project = _find_attempt(course_id, project_id)
    try:
        batch = queue_certificate_emails(project, request.user, request.POST.get("review_token", ""))
    except CertificateEmailReviewError as exc:
        messages.error(request, str(exc))
    else:
        _show_receipt_message(request, batch)
    return redirect("studio_certificate_emails", course_id=course_id, project_id=project_id)


def _show_receipt_message(request, batch):
    if batch.receipt == CertificateEmailBatch.Receipt.ACKNOWLEDGED:
        messages.success(
            request,
            f"Relay queued {batch.queued_count}, skipped {batch.skipped_count}, "
            f"and already recorded {batch.replayed_count} certificate emails.",
        )
    elif batch.receipt == CertificateEmailBatch.Receipt.REJECTED:
        messages.error(request, "Relay rejected the batch. Check the Relay connection before retrying.")
    else:
        messages.warning(
            request,
            "Relay did not confirm the batch. Check email activity in Relay before retrying.",
        )
