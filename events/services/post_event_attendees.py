"""Resolve recipients who can watch an occurrence's protected recording."""

from accounts.services.email_resolution import normalize_email
from content.access import can_access
from events.services.event_audience import email_skip_status
from events.services.post_event_dedupe import delivered_followup_recipients
from events.services.series_entitlement import is_entitled_for_series


def can_watch_event_recording(event, user):
    if not can_access(user, event):
        return False
    workshop = getattr(event, "workshop", None)
    return workshop is None or workshop.user_can_access_recording(user)


def _can_receive_followup(event, user):
    if event.event_series and event.event_series.is_hidden:
        if not is_entitled_for_series(user, event.event_series):
            return False
    return can_watch_event_recording(event, user) and not email_skip_status(user, signed_up=True)


def eligible_followup_recipients(event):
    sent_users, seen_addresses = delivered_followup_recipients(event.pk)
    registrations = event.registrations.filter(user__is_active=True).select_related(
        "user", "user__tier",
    ).order_by("user_id")
    recipients = []
    for registration in registrations.iterator():
        user = registration.user
        address = normalize_email(user.email)
        if user.pk in sent_users or address in seen_addresses:
            continue
        if _can_receive_followup(event, user):
            recipients.append(user)
            seen_addresses.add(address)
    return recipients
