"""Site policy for the single-recipient AI Hero email sequence."""

from pathlib import Path

from community_base.mail import sequences
from community_base.mail.models import SequenceEnrollment
from community_base.mail.sequences import Eligibility, Step
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils import timezone

from accounts.services.email_resolution import normalize_email
from content.models.enrollment import Enrollment
from email_app.services.email_buttons import prepare_campaign_body_markdown
from email_app.services.email_classification import (
    get_sender_for_email_type,
    relay_sender_id,
)
from integrations.config import get_config

COURSE_SLUG = "aihero"
SEQUENCE_KEY = "aihero"
PURPOSE = "aihero_sequence"
PILOT_SETTING = "AIHERO_SEQUENCE_PILOT_EMAIL"
COPY_DIRECTORY = Path(__file__).resolve().parent.parent / "aihero_emails"


def _single_email(value):
    if not isinstance(value, str) or "," in value or ";" in value:
        return ""
    email = normalize_email(value)
    try:
        validate_email(email)
    except ValidationError:
        return ""
    return email


def _pilot_email():
    return _single_email(get_config(PILOT_SETTING, database_only=True))


def _active_enrollments():
    return Enrollment.objects.filter(course__slug=COURSE_SLUG, unenrolled_at__isnull=True)


def _account_eligibility(user, pilot_email):
    if not pilot_email or user is None or normalize_email(user.email) != pilot_email:
        return Eligibility.STOP
    if not user.is_active or user.unsubscribed:
        return Eligibility.STOP
    if not user.email_verified:
        return Eligibility.WAIT
    return Eligibility.READY


def eligibility(*, key, user):
    """Recheck the current account and active course enrollment before queuing and sending."""
    if key != SEQUENCE_KEY:
        return Eligibility.STOP
    decision = _account_eligibility(user, _pilot_email())
    if decision is Eligibility.READY and not _active_enrollments().filter(user=user).exists():
        return Eligibility.STOP
    return decision


def mail_preference(*, purpose, category, to, user):
    if purpose == PURPOSE:
        pilot_email = _pilot_email()
        if category != "newsletter" or not pilot_email or _single_email(to) != pilot_email:
            return "sequence_ineligible"
        if _account_eligibility(user, pilot_email) is not Eligibility.READY:
            return "sequence_ineligible"

    from email_app.hooks import preference_resolver

    return preference_resolver(purpose=purpose, category=category, to=to, user=user)


def _approved_steps():
    sender = relay_sender_id(get_sender_for_email_type(PURPOSE))
    for day in range(1, 9):
        source = (COPY_DIRECTORY / f"day-{day}.md").read_text(encoding="utf-8")
        subject, body = source.strip().split("\n\n", 1)
        yield Step(
            purpose=PURPOSE,
            template_key="campaign-broadcast",
            category="newsletter",
            sender=sender,
            context={"subject": subject, "body_markdown": prepare_campaign_body_markdown(body)},
        )


def _start(user, started_at):
    return sequences.enroll(
        user=user, key=SEQUENCE_KEY, started_at=started_at, steps=tuple(_approved_steps()),
    )


def start_for_new_enrollment(enrollment):
    if enrollment.course.slug != COURSE_SLUG:
        return
    pilot_email = _pilot_email()
    if _account_eligibility(enrollment.user, pilot_email) is Eligibility.STOP:
        return
    user = get_user_model().objects.select_for_update().get(pk=enrollment.user_id)
    if _account_eligibility(user, pilot_email) is not Eligibility.STOP:
        _start(user, enrollment.enrolled_at)


def authorized_email(recipient):
    pilot_email = _pilot_email()
    if pilot_email and _single_email(recipient) == pilot_email:
        return pilot_email
    return ""


@transaction.atomic
def start_pilot(recipient):
    enrollment = (
        _active_enrollments()
        .select_related("user")
        .select_for_update()
        .filter(user__email__iexact=recipient)
        .first()
    )
    if enrollment is None or eligibility(key=SEQUENCE_KEY, user=enrollment.user) is not Eligibility.READY:
        return None
    return _start(enrollment.user, timezone.now())


def get_sequence(recipient):
    return SequenceEnrollment.objects.filter(user__email__iexact=recipient, key=SEQUENCE_KEY).first()


def stop_for_user(user_id):
    sequences.stop(user_id=user_id, key=SEQUENCE_KEY)


def dispatch_due():
    return sequences.dispatch_due(SEQUENCE_KEY)
