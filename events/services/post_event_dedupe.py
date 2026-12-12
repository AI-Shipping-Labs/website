"""Recipient-level delivery history shared by event follow-up emails."""

from django.db.models import Q

from accounts.services.email_resolution import normalize_email
from email_app.models import EmailLog
from notifications.models import EventReminderLog

FOLLOWUP_INTERVALS = ("followup", "recap_email", "workshop_ready")
# ``workshop_announcement`` is the checklist-gated release mail that replaces the
# follow-up for new workshop occurrences (events/services/workshop_announcement.py).
FOLLOWUP_EMAIL_TYPES = (
    "post_event_followup", "event_recap_ready", "event_workshop_ready", "workshop_announcement",
)


def delivered_followup_recipients(event_id):
    """Combine legacy and current audit rows for the exact occurrence."""
    user_ids = set(EventReminderLog.objects.filter(
        event_id=event_id, interval__in=FOLLOWUP_INTERVALS,
    ).values_list("user_id", flat=True))
    email_logs = EmailLog.objects.filter(
        event_id=event_id, email_type__in=FOLLOWUP_EMAIL_TYPES,
    ).values_list("user_id", "recipient_email")
    addresses = set()
    for user_id, email in email_logs.iterator():
        if user_id is not None:
            user_ids.add(user_id)
        addresses.add(normalize_email(email))
    return user_ids, addresses


def followup_already_delivered(event_id, user_id, email):
    if user_id is not None and EventReminderLog.objects.filter(
        event_id=event_id, user_id=user_id, interval__in=FOLLOWUP_INTERVALS,
    ).exists():
        return True
    identity = Q(recipient_email__iexact=normalize_email(email))
    if user_id is not None:
        identity |= Q(user_id=user_id)
    return EmailLog.objects.filter(
        identity, event_id=event_id, email_type__in=FOLLOWUP_EMAIL_TYPES,
    ).exists()
