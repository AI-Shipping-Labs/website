"""Staff-reviewed Relay submission for issued certificate holders of one attempt."""

import hashlib
import json
from dataclasses import dataclass
from urllib.parse import urlencode

from django.core import signing
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator, validate_email
from django.db.models import F
from django.utils.html import format_html

from content.models.certificate_email import CertificateEmailBatch
from content.models.peer_review import CourseCertificate
from email_app.backends.relay import RAW_TRANSACTIONAL_TEMPLATE_KEY
from email_app.services.relay_campaigns import (
    RelayCampaignApiError,
    RelayCampaignConfigError,
    get_relay_base_url,
    submit_transient_list,
)
from integrations.config import site_base_url
from integrations.services.banner_generator.certificates import certificate_display_title

_REVIEW_SALT = "studio.certificate-email-review"
_validate_pdf_url = URLValidator(schemes=["http", "https"])


class CertificateEmailReviewError(ValueError):
    """The reviewed set is empty, unavailable, or has changed."""


@dataclass(frozen=True)
class Recipient:
    certificate_id: str
    email: str
    verification_url: str
    pdf_url: str

    def relay_member(self, subject, opening):
        return {
            "source_object_key": self.certificate_id,
            "email": self.email,
            "metadata": {
                "subject": subject,
                "text_body": f"{opening}\n\n{self.verification_url}",
                "html_body": str(format_html(
                    '<p>{}</p><p><a href="{}">{}</a></p>',
                    opening, self.verification_url, self.verification_url,
                )),
            },
        }


@dataclass(frozen=True)
class CertificateEmailReview:
    recipients: tuple[Recipient, ...]
    subject: str
    opening: str
    token: str
    digest: str
    reference: str
    relay_activity_url: str


def _recipient_certificates(project):
    return CourseCertificate.objects.filter(
        course_id=project.course_id,
        submission__course_id=project.course_id,
        submission__course_project_id=project.pk,
        submission__user_id=F("user_id"),
        user__is_active=True,
        revoked_at__isnull=True,
    ).exclude(pdf_url="").select_related("user").order_by("user__email", "pk")


def _issued_recipients(project):
    if not project.is_completed():
        return ()
    base_url = site_base_url().rstrip("/")
    recipients = []
    for certificate in _recipient_certificates(project):
        email = certificate.user.email.strip()
        try:
            validate_email(email)
            _validate_pdf_url(certificate.pdf_url)
        except ValidationError:
            continue
        recipients.append(Recipient(
            str(certificate.pk), email, f"{base_url}{certificate.get_absolute_url()}", certificate.pdf_url,
        ))
    return tuple(recipients)


def _review_digest(recipients, subject, opening):
    snapshot = [subject, opening]
    for recipient in recipients:
        snapshot.append([
            recipient.certificate_id, recipient.email, recipient.verification_url, recipient.pdf_url,
        ])
    return hashlib.sha256(json.dumps(snapshot, ensure_ascii=False).encode()).hexdigest()


def _relay_activity_url(subject):
    base_url = get_relay_base_url()
    if not base_url:
        return ""
    return f"{base_url}/email-activity/?{urlencode({'type': 'transactional', 'q': subject})}"


def review_certificate_emails(project, actor):
    recipients = _issued_recipients(project)
    course_title = " ".join(certificate_display_title(project.course).split())
    subject = f"Your {course_title} certificate is ready"
    opening = f"Congratulations on completing {course_title}. You can view and download your certificate below."
    digest = _review_digest(recipients, subject, opening)
    return CertificateEmailReview(
        recipients=recipients,
        subject=subject,
        opening=opening,
        digest=digest,
        token=signing.dumps([getattr(actor, "pk", None), project.pk, digest], salt=_REVIEW_SALT),
        reference=f"aisl-certificate-notice-{project.pk}",
        relay_activity_url=_relay_activity_url(subject),
    )


def _check_review(project, actor, token, review):
    if not review.recipients:
        raise CertificateEmailReviewError("There are no issued certificates ready to email for this attempt.")
    try:
        reviewed = signing.loads(token, salt=_REVIEW_SALT, max_age=3600)
    except signing.BadSignature as exc:
        raise CertificateEmailReviewError("Review the certificate emails before queueing them.") from exc
    if reviewed != [actor.pk, project.pk, review.digest]:
        raise CertificateEmailReviewError("The reviewed batch has changed. Review it again before queueing emails.")


def _apply_receipt(batch, response):
    if not isinstance(response, dict) or response.get("idempotency_key") != batch.reference:
        return
    if response.get("template_key") != RAW_TRANSACTIONAL_TEMPLATE_KEY:
        return
    counters = [response.get(name) for name in (
        "created_count", "enqueued_count", "skipped_count", "idempotent_replay_count",
    )]
    if any(type(value) is not int or value < 0 for value in counters):
        return
    created, queued, skipped, replayed = counters
    if created != queued + skipped or created + replayed != batch.recipient_count:
        return
    batch.queued_count, batch.skipped_count, batch.replayed_count = queued, skipped, replayed
    batch.receipt = CertificateEmailBatch.Receipt.ACKNOWLEDGED
    batch.save(update_fields=["receipt", "queued_count", "skipped_count", "replayed_count"])


def _submit_review(batch, review):
    members = [recipient.relay_member(review.subject, review.opening) for recipient in review.recipients]
    try:
        response = submit_transient_list(
            list_key=batch.reference,
            idempotency_key=batch.reference,
            name="Course certificate notices",
            template_key=RAW_TRANSACTIONAL_TEMPLATE_KEY,
            members=members,
        )
    except RelayCampaignConfigError:
        batch.receipt = CertificateEmailBatch.Receipt.REJECTED
    except RelayCampaignApiError as exc:
        if exc.status_code and 400 <= exc.status_code < 500:
            batch.receipt = CertificateEmailBatch.Receipt.REJECTED
    else:
        _apply_receipt(batch, response)
    if batch.receipt == CertificateEmailBatch.Receipt.REJECTED:
        batch.save(update_fields=["receipt"])


def queue_certificate_emails(project, actor, token):
    review = review_certificate_emails(project, actor)
    _check_review(project, actor, token, review)
    return _queue_review(project, review, actor=actor)


def _queue_review(project, review, *, actor=None):
    batch = CertificateEmailBatch.objects.create(
        project=project,
        actor=actor,
        reference=review.reference,
        snapshot_digest=review.digest,
        recipient_count=len(review.recipients),
    )
    _submit_review(batch, review)
    return batch


def queue_automatic_certificate_emails(project):
    """Submit the issued recipient set with the same Relay keys used by Studio."""
    review = review_certificate_emails(project, None)
    if not review.recipients:
        return
    if CertificateEmailBatch.objects.filter(
        project=project, snapshot_digest=review.digest,
        receipt=CertificateEmailBatch.Receipt.ACKNOWLEDGED,
    ).exists():
        return
    batch = _queue_review(project, review)
    if batch.receipt != CertificateEmailBatch.Receipt.ACKNOWLEDGED:
        raise RuntimeError(f'Relay has not acknowledged certificate notices for project {project.pk}.')
