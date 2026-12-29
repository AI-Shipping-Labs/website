"""Signed broadcast links for starting course emails at Day 1."""

from urllib.parse import urlencode

from django.contrib.auth import get_user_model
from django.core import signing
from django.db import transaction
from django.urls import reverse
from django.utils.crypto import constant_time_compare, salted_hmac

from email_app.services.aihero_sequence import start_for_past_enrollment
from integrations.config import site_base_url

TOKEN_SALT = "aihero-sequence-reactivation"
TOKEN_MAX_AGE = 30 * 24 * 60 * 60


def _email_proof(email):
    return salted_hmac(TOKEN_SALT, email, algorithm="sha256").hexdigest()


def reactivation_base_url():
    return f"{site_base_url()}{reverse('aihero_reactivate')}"


def reactivation_url(user):
    token = signing.dumps([user.pk, _email_proof(user.email)], salt=TOKEN_SALT)
    return f"{reactivation_base_url()}?{urlencode({'token': token})}"


def personalize_reactivation_link(body, user, recipient):
    destination = f"]({reactivation_base_url()})"
    if destination not in body or user.email != recipient:
        return body
    return body.replace(destination, f"]({reactivation_url(user)})")


@transaction.atomic
def redeem_reactivation(token):
    try:
        user_id, email_proof = signing.loads(token, salt=TOKEN_SALT, max_age=TOKEN_MAX_AGE)
    except signing.BadSignature:
        return
    user = get_user_model().objects.select_for_update().filter(pk=user_id).first()
    if user is not None and constant_time_compare(email_proof, _email_proof(user.email)):
        start_for_past_enrollment(user)
