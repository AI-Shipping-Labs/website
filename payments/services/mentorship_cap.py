"""Auditable shared capacity tracking for Project Mentorship."""

from django.db import transaction
from django.utils import timezone

from integrations.config import get_config
from payments.models import CheckoutAccountBinding, Membership, Tier, TierOverride

DEFAULT_PROJECT_MENTORSHIP_CAP = 5
# Stripe requires at least 30 minutes from session creation; allow for request time.
MENTORSHIP_CHECKOUT_HOLD_MINUTES = 35


def get_mentorship_capacity():
    """Return the configured Project Mentorship cap (default 5)."""
    raw = get_config("PROJECT_MENTORSHIP_CAP", DEFAULT_PROJECT_MENTORSHIP_CAP)
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_PROJECT_MENTORSHIP_CAP
    if value < 0:
        return 0
    return value


def _active_mentorship_holds(now):
    return CheckoutAccountBinding.objects.filter(
        tier__slug="mentorship",
        revoked_at__isnull=True,
        expires_at__gt=now,
        fulfillment__isnull=True,
        user_id__isnull=False,
    )


def has_user_mentorship_hold(user, *, now):
    """Check for an existing unpaid Checkout before reserving another."""
    return _active_mentorship_holds(now).filter(user=user).exists()


def get_mentorship_cap_status(*, now=None, exclude_user_id=None):
    """Return shared cap counts across memberships, overrides, and holds."""
    if now is None:
        now = timezone.now()
    capacity = get_mentorship_capacity()
    member_ids = set(
        Membership.objects.filter(tier__slug="mentorship")
        .values_list("user_id", flat=True)
    )
    override_ids = set(
        TierOverride.objects.filter(
            override_tier__slug="mentorship",
            is_active=True,
            expires_at__gt=now,
        ).values_list("user_id", flat=True)
    )
    hold_ids = set(_active_mentorship_holds(now).values_list("user_id", flat=True))
    occupied_ids = member_ids | override_ids | hold_ids
    if exclude_user_id is not None:
        occupied_ids.discard(exclude_user_id)
    active_count = len(occupied_ids)
    remaining = max(0, capacity - active_count)
    return {
        "capacity": capacity,
        "active_count": active_count,
        "active_member_count": len(member_ids),
        "active_override_count": len(override_ids),
        "active_hold_count": len(hold_ids - member_ids - override_ids),
        "remaining": remaining,
        "is_full": active_count >= capacity,
        "places_label": f"{remaining} of {capacity} places left",
    }


def lock_mentorship_tier():
    """Acquire a row lock on the mentorship Tier inside an atomic block."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("lock_mentorship_tier requires transaction.atomic()")
    return Tier.objects.select_for_update().get(slug="mentorship")
