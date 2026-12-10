"""Runtime resolver for the public Stripe Payment Link matrix."""

import json
import logging

from django.conf import settings

from integrations.config import get_config

logger = logging.getLogger(__name__)

_REQUIRED_TIER_PERIODS = {
    'main': {'monthly', 'annual'},
    'premium': {'monthly', 'annual'},
    'mentorship': {'monthly'},
}
_OPTIONAL_TIERS = {'basic'}
_ALLOWED_PERIODS = {'monthly', 'annual'}


def _valid_tier_links(tier_slug, links):
    if not isinstance(links, dict):
        return False
    if not set(links).issubset(_ALLOWED_PERIODS):
        return False
    required_periods = _REQUIRED_TIER_PERIODS.get(tier_slug)
    if required_periods is not None and not required_periods.issubset(set(links)):
        return False
    for period, link in links.items():
        if tier_slug == 'mentorship' and period == 'annual' and (link is None or link == ''):
            continue
        if not isinstance(link, str) or not link.strip():
            return False
    return True


def _valid_payment_links(value):
    """Return whether *value* is a valid supported payment link matrix."""
    if not isinstance(value, dict):
        return False
    allowed_tiers = set(_REQUIRED_TIER_PERIODS) | _OPTIONAL_TIERS
    if not set(_REQUIRED_TIER_PERIODS).issubset(set(value)):
        return False
    if not set(value).issubset(allowed_tiers):
        return False
    for tier_slug, links in value.items():
        if not _valid_tier_links(tier_slug, links):
            return False
    return True


def get_stripe_payment_links():
    """Resolve Stripe links through IntegrationSetting with a safe fallback."""
    resolved = get_config('STRIPE_PAYMENT_LINKS', settings.STRIPE_PAYMENT_LINKS)
    if isinstance(resolved, str):
        try:
            resolved = json.loads(resolved)
        except (TypeError, ValueError):
            resolved = None

    if _valid_payment_links(resolved):
        return resolved

    logger.warning(
        'Invalid STRIPE_PAYMENT_LINKS override; using Django settings fallback',
    )
    return settings.STRIPE_PAYMENT_LINKS
