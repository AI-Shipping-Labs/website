"""Auditable shared capacity tracking for Project Mentorship."""

from django.utils import timezone

from integrations.config import get_config
from payments.models import Membership, TierOverride

DEFAULT_PROJECT_MENTORSHIP_CAP = 5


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


def get_mentorship_cap_status(*, now=None, exclude_user_id=None):
    """Return shared cap counts across active mentorship memberships and overrides."""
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
    occupied_ids = member_ids | override_ids
    if exclude_user_id is not None:
        occupied_ids.discard(exclude_user_id)
    active_count = len(occupied_ids)
    remaining = max(0, capacity - active_count)
    return {
        "capacity": capacity,
        "active_count": active_count,
        "active_member_count": len(member_ids),
        "active_override_count": len(override_ids),
        "remaining": remaining,
        "is_full": active_count >= capacity,
        "places_label": f"{remaining} of {capacity} places left",
    }
