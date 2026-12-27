from django.contrib.auth import get_user_model
from django.db import transaction

from accounts.discovery import HEARD_FROM_OTHER_MAX_LENGTH, HeardFrom
from email_app import relay_sync

User = get_user_model()


def discovery_answers(payload):
    """Normalize optional attribution without rejecting a subscription."""
    source = payload.get("heard_from")
    if not isinstance(source, str) or source not in HeardFrom.values:
        source = ""
    other = ""
    if source == HeardFrom.OTHER:
        text = payload.get("heard_from_other")
        if isinstance(text, str):
            # JSON can contain null characters and lone surrogates that
            # PostgreSQL text columns cannot store.
            text = text.encode("utf-8", errors="ignore").decode("utf-8")
            other = text.replace("\x00", "").strip()[:HEARD_FROM_OTHER_MAX_LENGTH]
    return {"heard_from": source, "heard_from_other": other}


@transaction.atomic
def subscribe_verified_member(user_id, email, answers):
    """Subscribe the verified owner and preserve their first valid answer."""
    # Recheck the address in case it changed after the public lookup.
    member = (
        User.objects.select_for_update()
        .filter(pk=user_id, email__iexact=email, email_verified=True)
        .first()
    )
    if member is None:
        return False
    preferences = dict(member.email_preferences or {})
    preferences["newsletter"] = True
    member.email_preferences = preferences
    member.unsubscribed = False
    update_fields = ["email_preferences", "unsubscribed"]
    if answers["heard_from"] and not member.heard_from:
        member.heard_from = answers["heard_from"]
        member.heard_from_other = answers["heard_from_other"]
        update_fields.extend(["heard_from", "heard_from_other"])
    member.save(update_fields=update_fields)
    relay_sync.dispatch_contact_sync(member.pk, allow_subscribe=True)
    return True
