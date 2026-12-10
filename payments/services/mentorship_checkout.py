"""Server-gated Stripe Checkout and upgrade services for Project Mentorship."""

import logging
from dataclasses import dataclass
from datetime import timedelta

import stripe
from django.db import transaction
from django.utils import timezone

from integrations.config import get_config
from payments.models import CheckoutAccountBinding, Tier
from payments.services.mentorship_cap import (
    MENTORSHIP_CHECKOUT_HOLD_MINUTES,
    get_mentorship_cap_status,
    lock_mentorship_tier,
    revoke_user_mentorship_holds,
)
from payments.services.stripe_client import (
    _first_subscription_item,
    _get_stripe_client,
    stripe_get,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MentorshipCheckoutResult:
    checkout_url: str = ""
    session_id: str = ""
    error_code: str = ""


@dataclass(frozen=True)
class MentorshipUpgradePreview:
    amount_due_cents: int
    total_cents: int
    tax_cents: int
    currency: str
    price_id: str
    subscription_item_id: str


@dataclass(frozen=True)
class MentorshipUpgradeResult:
    upgraded: bool = False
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
    if now is None:
        now = timezone.now()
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
        price_id = resolve_mentorship_price_id(tier, billing_period)
        if not price_id:
            return MentorshipCheckoutResult(error_code="tier_unavailable")
        cap = get_mentorship_cap_status(now=now, exclude_user_id=user.pk)
        if cap["is_full"]:
            return MentorshipCheckoutResult(error_code="mentorship_full")
        revoke_user_mentorship_holds(user, now=now)
        expires_at = now + timedelta(minutes=MENTORSHIP_CHECKOUT_HOLD_MINUTES)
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
            session = _get_stripe_client().checkout.sessions.create(params=params)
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


def _extract_subscription_target(subscription):
    item = _first_subscription_item(subscription)
    item_id = stripe_get(item, "id", "") if item is not None else ""
    customer = stripe_get(subscription, "customer", "")
    if isinstance(customer, dict):
        customer = customer.get("id", "")
    return item_id, customer


def _sum_invoice_tax_cents(invoice):
    total_taxes = stripe_get(invoice, "total_taxes")
    if isinstance(total_taxes, list):
        total = 0
        for entry in total_taxes:
            amount = stripe_get(entry, "amount", 0)
            if isinstance(amount, int):
                total += amount
        return total
    tax_value = stripe_get(invoice, "tax", 0)
    if isinstance(tax_value, int):
        return tax_value
    return 0


def preview_mentorship_upgrade(*, user, membership, billing_period):
    """Fetch a non-charging Stripe invoice preview for a gated upgrade."""
    if not get_config("STRIPE_SECRET_KEY", ""):
        return None, "tier_unavailable"
    tier = Tier.objects.filter(slug="mentorship").first()
    if tier is None:
        return None, "tier_unavailable"
    price_id = resolve_mentorship_price_id(tier, billing_period)
    if not price_id:
        return None, "tier_unavailable"
    if get_mentorship_cap_status(exclude_user_id=user.pk)["is_full"]:
        return None, "mentorship_full"
    try:
        client = _get_stripe_client()
        sub = client.subscriptions.retrieve(membership.subscription_id)
        item_id, customer_id = _extract_subscription_target(sub)
        if not item_id or not customer_id:
            return None, "temporarily_unavailable"
        invoice = client.invoices.create_preview(
            params={
                "customer": customer_id,
                "subscription": membership.subscription_id,
                "subscription_details": {
                    "items": [{"id": item_id, "price": price_id}],
                    "proration_behavior": "create_prorations",
                },
            }
        )
    except stripe.StripeError:
        logger.exception(
            "Stripe upgrade preview failed for mentorship user=%s",
            user.pk,
        )
        return None, "temporarily_unavailable"
    return (
        MentorshipUpgradePreview(
            amount_due_cents=int(stripe_get(invoice, "amount_due", 0) or 0),
            total_cents=int(stripe_get(invoice, "total", 0) or 0),
            tax_cents=_sum_invoice_tax_cents(invoice),
            currency=str(stripe_get(invoice, "currency", "eur") or "eur").upper(),
            price_id=price_id,
            subscription_item_id=item_id,
        ),
        "",
    )


def execute_mentorship_upgrade(*, user, membership, billing_period, now=None):
    """Upgrade an existing paid subscription under the shared mentorship cap."""
    if not get_config("STRIPE_SECRET_KEY", ""):
        return MentorshipUpgradeResult(error_code="tier_unavailable")
    if now is None:
        now = timezone.now()
    with transaction.atomic():
        tier = lock_mentorship_tier()
        price_id = resolve_mentorship_price_id(tier, billing_period)
        if not price_id:
            return MentorshipUpgradeResult(error_code="tier_unavailable")
        if get_mentorship_cap_status(now=now, exclude_user_id=user.pk)["is_full"]:
            return MentorshipUpgradeResult(error_code="mentorship_full")
        try:
            client = _get_stripe_client()
            sub = client.subscriptions.retrieve(membership.subscription_id)
            item_id, _customer_id = _extract_subscription_target(sub)
            if not item_id:
                return MentorshipUpgradeResult(error_code="temporarily_unavailable")
            client.subscriptions.update(
                membership.subscription_id,
                params={
                    "items": [{"id": item_id, "price": price_id}],
                    "proration_behavior": "create_prorations",
                    "metadata": {
                        "tier_slug": "mentorship",
                        "billing_period": billing_period,
                        "user_id": str(user.pk),
                    },
                },
            )
        except stripe.StripeError:
            logger.exception(
                "Stripe subscription upgrade failed for mentorship user=%s",
                user.pk,
            )
            return MentorshipUpgradeResult(error_code="temporarily_unavailable")
        membership.tier = tier
        membership.save(update_fields=["tier"])
        revoke_user_mentorship_holds(user, now=now)
        return MentorshipUpgradeResult(upgraded=True)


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
