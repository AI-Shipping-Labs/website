"""Payment-owned state exposed to the public Membership composition."""

from django.urls import reverse

from content.access import get_active_override
from integrations.config import get_config
from payments.models import Membership, Tier
from payments.services.mentorship_cap import get_mentorship_cap_status
from payments.stripe_links import get_stripe_payment_links
from payments.tier_state import build_tier_state, format_period_end

CHECKOUT_ERRORS = {
    'temporarily_unavailable': (
        'Checkout is temporarily unavailable. Please choose a membership '
        'tier and try again later, or contact support.'
    ),
    'invalid_interval': (
        'That billing interval is unavailable. Please choose monthly or '
        'annual billing for a membership tier, or contact support.'
    ),
    'tier_unavailable': (
        'Checkout is not configured for that membership tier. Please choose '
        'another tier or contact support.'
    ),
    'mentorship_full': (
        'All initial Project Mentorship places are currently taken. Please '
        'choose another tier or contact support to join the waitlist.'
    ),
    'mentorship_checkout_open': (
        'You already started a Project Mentorship checkout. Complete it in '
        'the original Stripe window or wait for it to expire before trying again.'
    ),
    'existing_subscription': (
        'You already have an active subscription. Manage or cancel it in '
        'Manage Subscription first, then join after your current term ends.'
    ),
}


def _apply_mentorship_state(tier_state, mentorship_cap, user, membership):
    """Apply cap-reached state and server-gated upgrade action for mentorship."""
    is_current_mentorship = (
        user.is_authenticated
        and membership is not None
        and membership.tier is not None
        and membership.tier.slug == 'mentorship'
    )
    if is_current_mentorship:
        return tier_state
    if mentorship_cap['is_full']:
        active = mentorship_cap['active_count']
        capacity = mentorship_cap['capacity']
        return {
            **tier_state,
            'action_kind': 'disabled',
            'action_label': f'Full ({active}/{capacity} places taken)',
            'note': (
                f'All {capacity} places are taken. '
                'Contact support to join the waitlist.'
            ),
        }
    has_active_paid_sub = (
        user.is_authenticated
        and membership is not None
        and bool(membership.subscription_id)
        and membership.tier is not None
        and membership.tier.level > 0
    )
    if has_active_paid_sub and tier_state['action_kind'] == 'portal':
        is_pending_cancel = (
            membership.pending_tier is not None
            and membership.pending_tier.slug == 'free'
        )
        if is_pending_cancel:
            end_label = format_period_end(membership.billing_period_end)
            if end_label:
                note = (
                    f'Your current plan ends on {end_label}. '
                    'Join Project Mentorship after your current term ends.'
                )
            else:
                note = (
                    'Your current plan is scheduled to end. '
                    'Join Project Mentorship after your current term ends.'
                )
        else:
            note = (
                'Your current plan continues until it ends. Cancel in '
                'Manage Subscription first, then join Project Mentorship '
                'after your current term ends.'
            )
        return {
            **tier_state,
            'action_kind': 'portal',
            'action_label': 'Manage Subscription',
            'note': note,
        }
    return tier_state


def _normalize_tier_state(tier, user, membership, tier_state, mentorship_cap):
    """Apply free-tier copy overrides and mentorship cap state."""
    if (
        tier.slug == 'free'
        and tier_state['action_kind'] == 'disabled'
        and tier_state['action_label'] == 'Current plan'
    ):
        tier_state = {**tier_state, 'badge': '', 'note': ''}

    if (
        tier.slug == 'free'
        and user.is_authenticated
        and membership.subscription_id
        and tier_state['action_label'] == 'Included'
    ):
        tier_state = _membership_state_without_helper_copy(
            tier_state,
            badge='',
            action_label='Downgrade',
            action_kind='portal',
        )
    elif tier_state['note'] in {
        'Included with every paid membership.',
        'Manage your subscription to switch to this tier.',
    }:
        tier_state = {**tier_state, 'note': ''}

    if tier.slug == 'mentorship':
        return _apply_mentorship_state(
            tier_state, mentorship_cap, user, membership,
        )
    return tier_state


def _resolve_mentorship_links(tier_state, prefilled_email):
    """Return server-gated links for Project Mentorship (never static links)."""
    if prefilled_email:
        monthly_link = reverse(
            'checkout_binding_create',
            kwargs={'tier_slug': 'mentorship', 'billing_period': 'monthly'},
        )
        annual_link = reverse(
            'checkout_binding_create',
            kwargs={'tier_slug': 'mentorship', 'billing_period': 'annual'},
        )
        return monthly_link, annual_link, True
    register_url = reverse('account_register')
    monthly_link = f'{register_url}?next=/membership%3Fbilling%3Dmonthly'
    annual_link = f'{register_url}?next=/membership%3Fbilling%3Dannual'
    return monthly_link, annual_link, False


def _resolve_tier_links(
    tier, stripe_links, prefilled_email, is_monthly_only, tier_state,
):
    """Return (monthly_link, annual_link, checkout_is_bound) for a tier."""
    if tier.slug == 'mentorship':
        return _resolve_mentorship_links(tier_state, prefilled_email)

    checkout_is_bound = bool(prefilled_email and tier.level > 0)
    if checkout_is_bound:
        monthly_link = reverse(
            'checkout_binding_create',
            kwargs={'tier_slug': tier.slug, 'billing_period': 'monthly'},
        )
        if is_monthly_only:
            return monthly_link, monthly_link, True
        annual_link = reverse(
            'checkout_binding_create',
            kwargs={'tier_slug': tier.slug, 'billing_period': 'annual'},
        )
        return monthly_link, annual_link, True

    payment_links = stripe_links.get(tier.slug, {})
    monthly_link = payment_links.get('monthly', '#')
    annual_link = payment_links.get('annual', '#')
    if is_monthly_only:
        annual_link = monthly_link
    return monthly_link, annual_link, False


def _build_tier_entry(
    tier,
    user,
    membership,
    active_override,
    stripe_links,
    prefilled_email,
    mentorship_cap,
):
    """Build one tier entry dict for the public Membership context."""
    is_monthly_only = (
        tier.price_eur_month is not None and tier.price_eur_year is None
    )
    tier_state = _normalize_tier_state(
        tier,
        user,
        membership,
        build_tier_state(tier, user, active_override),
        mentorship_cap,
    )
    monthly_link, annual_link, checkout_is_bound = _resolve_tier_links(
        tier, stripe_links, prefilled_email, is_monthly_only, tier_state,
    )
    cap_context = None
    if tier.slug == 'mentorship':
        cap_context = mentorship_cap

    return {
        'tier': tier,
        'payment_link_monthly': monthly_link,
        'payment_link_annual': annual_link,
        'checkout_is_bound': checkout_is_bound,
        'is_monthly_only': is_monthly_only,
        'mentorship_cap': cap_context,
        'state': tier_state,
    }


def build_membership_payment_context(user, *, checkout_error_code=''):
    """Return tier, subscription-action, and checkout context for Membership."""
    stripe_links = get_stripe_payment_links()
    active_override = get_active_override(user)
    prefilled_email = user.email if user.is_authenticated else ''
    # Issue #1579: the tier/subscription state lives on payments.Membership.
    membership = Membership.for_user(user) if user.is_authenticated else None
    is_paid_member = (
        user.is_authenticated
        and membership.tier is not None
        and membership.tier.level > 0
    )
    mentorship_cap = get_mentorship_cap_status()

    tiers_data = []
    for tier in Tier.objects.exclude(slug='basic'):
        tiers_data.append(
            _build_tier_entry(
                tier,
                user,
                membership,
                active_override,
                stripe_links,
                prefilled_email,
                mentorship_cap,
            )
        )

    return {
        'tiers_data': tiers_data,
        'mentorship_cap': mentorship_cap,
        'stripe_checkout_enabled': False,
        'is_paid_member': is_paid_member,
        'prefilled_email': prefilled_email,
        'stripe_customer_portal_url': get_config(
            'STRIPE_CUSTOMER_PORTAL_URL',
            '',
        ),
        'checkout_error': CHECKOUT_ERRORS.get(checkout_error_code, ''),
    }


def _membership_state_without_helper_copy(
    tier_state,
    *,
    badge,
    action_label,
    action_kind,
):
    return {
        **tier_state,
        'badge': badge,
        'note': '',
        'action_label': action_label,
        'action_kind': action_kind,
    }
