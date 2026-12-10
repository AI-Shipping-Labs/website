"""Server-gated Stripe Checkout and upgrade services for Project Mentorship."""

import logging
from dataclasses import dataclass
from datetime import timedelta

import stripe
from django.db import transaction
from django.utils import timezone

from integrations.config import get_config
from payments.models import CheckoutAccountBinding
from payments.services.mentorship_cap import (
    MENTORSHIP_CHECKOUT_HOLD_MINUTES,
    get_mentorship_cap_status,
    has_user_mentorship_hold,
    lock_mentorship_tier,
)
from payments.services.stripe_client import (
    _get_stripe_client,
    stripe_get,
)

logger = logging.getLogger(__name__)

# The shared Stripe client still defaults to Clover. Checkout's payment
# method allowlist requires the Endive API without changing other calls.
MENTORSHIP_CHECKOUT_STRIPE_VERSION = "2026-11-18.endive"


@dataclass(frozen=True)
class MentorshipCheckoutResult:
    checkout_url: str = ""
    session_id: str = ""
    error_code: str = ""


class _StripeSessionAbort(Exception):
    """Internal rollback signal when Stripe Checkout creation fails."""


def resolve_mentorship_price_id(tier, billing_period):
    """Return the configured Stripe Price ID for the selected interval."""
    if billing_period == CheckoutAccountBinding.PERIOD_MONTHLY:
        return (tier.stripe_price_id_monthly or "").strip()
    if billing_period == CheckoutAccountBinding.PERIOD_ANNUAL:
        return (tier.stripe_price_id_yearly or "").strip()
    return ""


def _build_checkout_params(
    *,
    user,
    membership,
    billing_period,
    price_id,
    reference,
    expires_at,
    success_url,
    cancel_url,
):
    metadata = {
        "tier_slug": "mentorship",
        "billing_period": billing_period,
        "user_id": str(user.pk),
    }
    params = {
        "mode": "subscription",
        "line_items": [{"price": price_id, "quantity": 1}],
        "automatic_tax": {"enabled": True},
        "tax_id_collection": {"enabled": True},
        "billing_address_collection": "required",
        "adaptive_pricing": {"enabled": False},
        # Delayed payments can finish after the shared place hold expires.
        "allowed_payment_method_types": ["card"],
        "integration_identifier": "aisl-mentorship-luefpxed",
        "allow_promotion_codes": False,
        "client_reference_id": reference,
        "expires_at": int(expires_at.timestamp()),
        "success_url": success_url,
        "cancel_url": cancel_url,
        "metadata": metadata,
        "subscription_data": {"metadata": metadata},
    }
    if membership.stripe_customer_id:
        params["customer"] = membership.stripe_customer_id
        params["customer_update"] = {"address": "auto", "name": "auto"}
    else:
        params["customer_email"] = user.email
    return params


def create_mentorship_checkout_session(
    *,
    user,
    membership,
    billing_period,
    success_url,
    cancel_url,
    now=None,
):
    """Reserve a shared mentorship slot and create a single-use Checkout."""
    if not get_config("STRIPE_SECRET_KEY", ""):
        return MentorshipCheckoutResult(error_code="tier_unavailable")
    try:
        return _reserve_and_create_session(
            user=user,
            membership=membership,
            billing_period=billing_period,
            success_url=success_url,
            cancel_url=cancel_url,
            now=now,
        )
    except _StripeSessionAbort:
        return MentorshipCheckoutResult(error_code="temporarily_unavailable")


def _checkout_unavailable_reason(user, membership, *, now):
    if has_user_mentorship_hold(user, now=now):
        return "mentorship_checkout_open"

    # Webhook fulfillment can finish after the view loaded the Membership.
    # Check again after checking the hold, which fulfillment consumes.
    membership.refresh_from_db(fields=["subscription_id"])
    if membership.subscription_id:
        return "existing_subscription"

    cap = get_mentorship_cap_status(now=now, exclude_user_id=user.pk)
    if cap["is_full"]:
        return "mentorship_full"
    return ""


def _reserve_and_create_session(
    *,
    user,
    membership,
    billing_period,
    success_url,
    cancel_url,
    now,
):
    with transaction.atomic():
        tier = lock_mentorship_tier()
        if now is None:
            now = timezone.now()
        price_id = resolve_mentorship_price_id(tier, billing_period)
        if not price_id:
            return MentorshipCheckoutResult(error_code="tier_unavailable")
        unavailable_reason = _checkout_unavailable_reason(user, membership, now=now)
        if unavailable_reason:
            return MentorshipCheckoutResult(error_code=unavailable_reason)
        expires_at = (now + timedelta(minutes=MENTORSHIP_CHECKOUT_HOLD_MINUTES)).replace(
            microsecond=0,
        )
        _binding, reference = CheckoutAccountBinding.issue(
            user=user,
            tier=tier,
            billing_period=billing_period,
            expires_at=expires_at,
        )
        params = _build_checkout_params(
            user=user,
            membership=membership,
            billing_period=billing_period,
            price_id=price_id,
            reference=reference,
            expires_at=expires_at,
            success_url=success_url,
            cancel_url=cancel_url,
        )
        try:
            session = _get_stripe_client().checkout.sessions.create(
                params=params,
                options={"stripe_version": MENTORSHIP_CHECKOUT_STRIPE_VERSION},
            )
        except stripe.StripeError as exc:
            logger.exception(
                "Stripe Checkout session creation failed for mentorship user=%s",
                user.pk,
            )
            raise _StripeSessionAbort from exc
        session_url = stripe_get(session, "url", "")
        session_id = stripe_get(session, "id", "")
        if not session_url:
            raise _StripeSessionAbort
        return MentorshipCheckoutResult(
            checkout_url=session_url,
            session_id=session_id,
        )


def handle_checkout_expired(session_data):
    """Release an unfulfilled CheckoutAccountBinding when Stripe expires it."""
    reference = session_data.get("client_reference_id")
    if not reference:
        return
    binding = CheckoutAccountBinding.from_reference(str(reference))
    if binding is None or binding.revoked_at is not None:
        return
    if hasattr(binding, "fulfillment"):
        return
    binding.revoked_at = timezone.now()
    binding.save(update_fields=["revoked_at"])
