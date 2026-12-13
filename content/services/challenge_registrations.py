"""Email registration storage for reusable 3-day challenges.

Stores challenge signups in the existing ``accounts.User`` + ``ContactTag``
infrastructure without dispatching any verification, welcome, or reminder
email. Keeping ``verification_expires_at=None`` on newly created challenge
signups ensures neither the 24-hour unverified-reminder job nor the unverified
purge task sends mail or deletes signups before operator approval.
"""

import hashlib
from dataclasses import dataclass

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction

from accounts.models.user import SIGNUP_SOURCE_NEWSLETTER
from accounts.services.user_creation import create_user_conflict_safe
from accounts.utils.tags import add_tag
from website.request_ip import client_ip_from_request

User = get_user_model()

REGISTER_IP_LIMIT = 15
REGISTER_EMAIL_LIMIT = 5
REGISTER_WINDOW_SECONDS = 3600
TEST_SIGNUP_TAGS = ("test", "challenge-test")


@dataclass(frozen=True)
class ChallengeRegistrationResult:
    user: object
    created: bool
    marked_as_test: bool
    tags: tuple[str, ...]


def normalize_challenge_email(raw_value):
    """Validate and normalize an email address for challenge signup."""
    cleaned = str(raw_value or "").strip().lower()
    email = User.objects.normalize_email(cleaned).lower()
    try:
        validate_email(email)
    except ValidationError as exc:
        raise ValueError("Enter a valid email address.") from exc
    return email


def _counter_exceeded(cache_key, limit):
    if cache.add(cache_key, 1, REGISTER_WINDOW_SECONDS):
        return False
    try:
        count = cache.incr(cache_key)
    except ValueError:
        cache.add(cache_key, 1, REGISTER_WINDOW_SECONDS)
        count = 1
    return count > limit


def consume_challenge_registration_rate_limit(request, email, slug):
    """Rate-limit challenge signups by hashed client IP and hashed email."""
    email_digest = hashlib.sha256(email.encode("utf-8")).hexdigest()
    ip_digest = hashlib.sha256(
        client_ip_from_request(request).encode("utf-8"),
    ).hexdigest()
    ip_exceeded = _counter_exceeded(
        f"challenge-register:ip:{slug}:{ip_digest}",
        REGISTER_IP_LIMIT,
    )
    email_exceeded = _counter_exceeded(
        f"challenge-register:email:{slug}:{email_digest}",
        REGISTER_EMAIL_LIMIT,
    )
    return ip_exceeded or email_exceeded


def _can_apply_test_tags(user, *, created, allow_existing_test_tag):
    """Prevent anonymous callers from tagging an existing real member as test."""
    if created or allow_existing_test_tag:
        return True
    current_tags = set(user.tags or [])
    return bool(current_tags.intersection(TEST_SIGNUP_TAGS))


def _get_or_create_signup_user(normalized_email):
    existing = User.objects.filter(email__iexact=normalized_email).first()
    if existing is not None:
        return existing, False
    return create_user_conflict_safe(
        email=normalized_email,
        signup_source=SIGNUP_SOURCE_NEWSLETTER,
        verification_expires_at=None,
    )


def register_for_challenge(
    email,
    challenge,
    *,
    is_test=False,
    allow_existing_test_tag=False,
):
    """Record a challenge signup on ``User`` + ``ContactTag`` and send no mail."""
    normalized_email = normalize_challenge_email(email)
    with transaction.atomic():
        user, created = _get_or_create_signup_user(normalized_email)
        for signup_tag in challenge.get("signup_tags", ()):
            add_tag(user, signup_tag)

        marked_as_test = False
        if is_test and _can_apply_test_tags(
            user, created=created, allow_existing_test_tag=allow_existing_test_tag,
        ):
            for test_tag in TEST_SIGNUP_TAGS:
                add_tag(user, test_tag)
            marked_as_test = True

    return ChallengeRegistrationResult(
        user=user, created=created, marked_as_test=marked_as_test, tags=tuple(user.tags or ()),
    )
