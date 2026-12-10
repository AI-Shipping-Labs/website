from datetime import timedelta
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from integrations.config import get_bool_config, get_config
from payments.models import CheckoutAccountBinding, Membership, Tier
from payments.services.mentorship_cap import get_mentorship_cap_status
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

    if (
        tier.slug == "mentorship"
        and billing_period == CheckoutAccountBinding.PERIOD_ANNUAL
    ):
        return _checkout_recovery_redirect("invalid_interval")

    membership = Membership.for_user(request.user)
    has_active_paid_sub = bool(
        membership.subscription_id
        and membership.tier is not None
        and membership.tier.level > 0
    )
    if has_active_paid_sub:
        return _checkout_recovery_redirect("existing_subscription")

    if tier.slug == "mentorship" and get_mentorship_cap_status()["is_full"]:
        return _checkout_recovery_redirect("mentorship_full")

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
