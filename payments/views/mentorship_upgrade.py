"""Server-gated upgrade confirmation view for existing paid subscribers."""

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from payments.models import CheckoutAccountBinding, Membership, Tier
from payments.services.mentorship_cap import get_mentorship_cap_status
from payments.services.mentorship_checkout import (
    execute_mentorship_upgrade,
    preview_mentorship_upgrade,
)
from payments.views.pricing import _checkout_recovery_redirect

_VALID_PERIODS = {
    CheckoutAccountBinding.PERIOD_MONTHLY,
    CheckoutAccountBinding.PERIOD_ANNUAL,
}


def _eligible_for_mentorship_upgrade(membership):
    if not membership.subscription_id:
        return False
    if membership.tier is None or membership.tier.level <= 0:
        return False
    return membership.tier.slug != "mentorship"


def _format_eur(cents):
    return f"€{cents / 100:,.2f}"


def _build_upgrade_context(*, tier, billing_period, membership, preview, cap):
    if billing_period == CheckoutAccountBinding.PERIOD_ANNUAL:
        interval_label = "Annual"
        price_display = f"€{tier.price_eur_year}/year"
    else:
        interval_label = "Monthly"
        price_display = f"€{tier.price_eur_month}/month"
    return {
        "tier": tier,
        "billing_period": billing_period,
        "interval_label": interval_label,
        "price_display": price_display,
        "current_tier": membership.tier,
        "mentorship_cap": cap,
        "preview": preview,
        "amount_due_display": _format_eur(preview.amount_due_cents),
        "total_display": _format_eur(preview.total_cents),
        "tax_display": _format_eur(preview.tax_cents),
    }


@login_required
@require_http_methods(["GET", "POST"])
def mentorship_upgrade_view(request, billing_period):
    """Preview (GET) or execute (POST) a cap-gated upgrade to Mentorship."""
    if billing_period not in _VALID_PERIODS:
        return _checkout_recovery_redirect("invalid_interval")
    membership = Membership.for_user(request.user)
    if not _eligible_for_mentorship_upgrade(membership):
        return redirect(reverse("pricing"))
    tier = Tier.objects.filter(slug="mentorship").first()
    if tier is None:
        return _checkout_recovery_redirect("tier_unavailable")
    if request.method == "POST":
        result = execute_mentorship_upgrade(
            user=request.user,
            membership=membership,
            billing_period=billing_period,
        )
        if not result.upgraded:
            return _checkout_recovery_redirect(result.error_code)
        messages.success(
            request,
            "Your membership has been upgraded to Project Mentorship.",
        )
        return redirect(reverse("account"))
    preview, error_code = preview_mentorship_upgrade(
        user=request.user,
        membership=membership,
        billing_period=billing_period,
    )
    if error_code:
        return _checkout_recovery_redirect(error_code)
    cap = get_mentorship_cap_status(exclude_user_id=request.user.pk)
    context = _build_upgrade_context(
        tier=tier,
        billing_period=billing_period,
        membership=membership,
        preview=preview,
        cap=cap,
    )
    return render(request, "payments/mentorship_upgrade.html", context)
