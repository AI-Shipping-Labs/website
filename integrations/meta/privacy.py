"""Suppress Meta matching and erase live attribution for an account."""

from django.db import transaction
from django.utils import timezone

from accounts.services.email_resolution import normalize_email, resolve_user_by_email
from integrations.meta.config import suppression_key
from integrations.models import MetaAttribution, MetaPaidRosterEntry, MetaRegistration, MetaSuppression


def _suppress_emails(emails):
    for email in emails:
        MetaSuppression.objects.get_or_create(email_key=suppression_key(email))
    MetaPaidRosterEntry.objects.filter(email__in=emails).delete()


def suppress_member(user):
    emails = {normalize_email(user.email)}
    for email in user.email_aliases.values_list("email", flat=True).iterator():
        emails.add(normalize_email(email))
    emails.discard("")
    with transaction.atomic():
        _suppress_emails(emails)
        MetaAttribution.objects.filter(user=user).delete()
        MetaRegistration.objects.filter(user=user, finished_at__isnull=True).update(
            user_agent="", finished_at=timezone.now(), browser_consumed_at=timezone.now(),
        )


def suppress_email(email):
    """Apply a staff-processed objection to the account and all its aliases."""
    user = resolve_user_by_email(email)
    if user:
        suppress_member(user)
        return
    with transaction.atomic():
        _suppress_emails({normalize_email(email)})
