"""Persist newsletter consent and stop any pending AI Hero sequence."""

from django.db import transaction

from email_app import relay_sync
from email_app.services.aihero_sequence import stop_for_user


@transaction.atomic
def save_account_preferences(user, update_fields, *, newsletter):
    user.save(update_fields=update_fields)
    if newsletter is False:
        stop_for_user(user.pk)
    relay_sync.dispatch_contact_sync(user.pk)


@transaction.atomic
def unsubscribe(user):
    preferences = dict(user.email_preferences or {})
    if not user.unsubscribed or preferences.get("newsletter") is not False:
        preferences["newsletter"] = False
        user.unsubscribed = True
        user.email_preferences = preferences
        user.save(update_fields=["unsubscribed", "email_preferences"])
        relay_sync.dispatch_unsubscribe(user.pk)
    stop_for_user(user.pk)
