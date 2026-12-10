from datetime import timedelta
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from integrations.config import get_bool_config, get_config
from payments.models import CheckoutAccountBinding, Membership, Tier
from payments.services.mentorship_checkout import (
    create_mentorship_checkout_session,
)
from payments.stripe_links import get_stripe_payment_links


def _binding_checkout_enabled():
    return get_bool_config("AUTHENTICATED_CHECKOUT_BINDING_ENABLED", default=True)


def _checkout_recovery_redirect(error_code):
    """Return members to the product UI with a safe, allowlisted error."""
    query = urlencode({"checkout_error": error_code})
    return redirect(f"{reverse('pricing')}?{query}#pricing-section")


@login_required
@require_POST
def create_checkout_binding(request, tier_slug, billing_period):
    """Issue an opaque checkout authorization and redirect to Stripe."""
    if not _binding_checkout_enabled():
        return _checkout_recovery_redirect("temporarily_unavailable")

    if billing_period not in {
        CheckoutAccountBinding.PERIOD_MONTHLY,
        CheckoutAccountBinding.PERIOD_ANNUAL,
    }:
        return _checkout_recovery_redirect("invalid_interval")

    tier = get_object_or_404(Tier, slug=tier_slug, level__gt=0)
    if tier.slug == "basic":
        return _checkout_recovery_redirect("tier_unavailable")

    membership = Membership.for_user(request.user)
    has_existing_contract = bool(
        membership.subscription_id
        or (
            membership.tier is not None
            and membership.tier.slug == "mentorship"
        )
    )
    if has_existing_contract:
        return _checkout_recovery_redirect("existing_subscription")

    if tier.slug == "mentorship":
        success_url = f"{request.build_absolute_uri(reverse('account'))}?checkout=success"
        cancel_url = (
            f"{request.build_absolute_uri(reverse('pricing'))}"
            "?checkout=cancelled#pricing-section"
        )
        result = create_mentorship_checkout_session(
            user=request.user,
            membership=membership,
            billing_period=billing_period,
            success_url=success_url,
            cancel_url=cancel_url,
        )
        if result.error_code:
            return _checkout_recovery_redirect(result.error_code)
        return redirect(result.checkout_url)

    payment_link = (
        get_stripe_payment_links()
        .get(tier.slug, {})
        .get(billing_period, "")
    )
    if not payment_link or payment_link == "#":
        return _checkout_recovery_redirect("tier_unavailable")

    try:
        ttl_minutes = int(get_config("CHECKOUT_BINDING_TTL_MINUTES", "120"))
    except (TypeError, ValueError):
        ttl_minutes = 120
    ttl_minutes = min(max(ttl_minutes, 5), 1440)
    _binding, reference = CheckoutAccountBinding.issue(
        user=request.user,
        tier=tier,
        billing_period=billing_period,
        expires_at=timezone.now() + timedelta(minutes=ttl_minutes),
    )
    query = urlencode({
        "client_reference_id": reference,
        "locked_prefilled_email": request.user.email,
    })
    separator = "&" if "?" in payment_link else "?"
    return redirect(f"{payment_link}{separator}{query}")
