"""Configurable capacity tracking for Project Mentorship."""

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


def get_mentorship_cap_status(*, now=None):
    """Return capacity, active_count, remaining, and is_full for mentorship."""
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
    active_count = len(member_ids | override_ids)
    remaining = max(0, capacity - active_count)
    return {
        "capacity": capacity,
        "active_count": active_count,
        "remaining": remaining,
        "is_full": active_count >= capacity,
        "places_label": f"{remaining} of {capacity} places left",
    }
