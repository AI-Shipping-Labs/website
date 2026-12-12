"""Verify Project Mentorship live Stripe catalog and VAT-inclusive previews.

Runs read-only Stripe API checks (no charges created) to validate:
1. Active Stripe secret key matches the expected AISL merchant account ID.
2. Project Mentorship monthly (EUR 300) and yearly (EUR 3,000) prices exist,
   are active, use EUR, and have ``tax_behavior="inclusive"``.
3. Non-charging ``invoices.create_preview`` returns totals equal to EUR 300.00
   and EUR 3,000.00 (VAT included, not added on top).
4. Webhook ``resolve_subscription_tier`` maps both prices to ``mentorship``.

Usage:
    uv run python manage.py verify_mentorship_stripe [--country DE]
"""

import stripe
from django.core.management.base import BaseCommand, CommandError

from integrations.config import get_config
from payments.models import Tier
from payments.services.stripe_client import stripe_get
from payments.services.tier_resolution import resolve_subscription_tier


def _validate_price(client, price_id, expected_cents, expected_interval):
    price = client.prices.retrieve(price_id)
    if not stripe_get(price, "active", False):
        raise CommandError(f"Price {price_id} is not active.")
    currency = str(stripe_get(price, "currency", "") or "").lower()
    if currency != "eur":
        raise CommandError(f"Price {price_id} currency is {currency!r}, expected 'eur'.")
    unit_amount = stripe_get(price, "unit_amount")
    if unit_amount != expected_cents:
        raise CommandError(
            f"Price {price_id} unit_amount is {unit_amount}, expected {expected_cents}."
        )
    recurring = stripe_get(price, "recurring") or {}
    interval = stripe_get(recurring, "interval")
    if interval != expected_interval:
        raise CommandError(
            f"Price {price_id} interval is {interval!r}, expected {expected_interval!r}."
        )
    tax_behavior = stripe_get(price, "tax_behavior")
    if tax_behavior != "inclusive":
        raise CommandError(
            f"Price {price_id} tax_behavior is {tax_behavior!r}, expected 'inclusive'."
        )
    return price


def _preview_tax_inclusive(client, price_id, expected_cents, country):
    invoice = client.invoices.create_preview(
        params={
            "automatic_tax": {"enabled": True},
            "customer_details": {
                "address": {"country": country, "postal_code": "10115"},
            },
            "subscription_details": {
                "items": [{"price": price_id, "quantity": 1}],
            },
        }
    )
    total = stripe_get(invoice, "total")
    if total != expected_cents:
        raise CommandError(
            f"Preview total for {price_id} ({country}) is {total}, "
            f"expected {expected_cents} (VAT must be inclusive)."
        )
    return invoice


def _verify_webhook_mapping(price, price_id, mentorship_tier):
    fake_sub = {"items": {"data": [{"price": price}]}}
    resolved = resolve_subscription_tier(
        fake_sub,
        price_id,
        {price_id: mentorship_tier},
    )
    if resolved != mentorship_tier:
        raise CommandError(
            f"Webhook resolver mapped {price_id} to {resolved!r}, expected mentorship."
        )


class Command(BaseCommand):
    help = "Verify AISL merchant account, VAT-inclusive mentorship prices, and non-charging previews."

    def add_arguments(self, parser):
        parser.add_argument(
            "--expected-account-id",
            default="",
            help="Override expected Stripe account ID (defaults to STRIPE_DASHBOARD_ACCOUNT_ID).",
        )
        parser.add_argument(
            "--country",
            default="DE",
            help="ISO-2 country code for tax-inclusive invoice preview (default: DE).",
        )

    def handle(self, *args, **options):
        secret_key = get_config("STRIPE_SECRET_KEY", "")
        if not secret_key:
            raise CommandError("STRIPE_SECRET_KEY is not set.")

        expected_account = (
            options["expected_account_id"]
            or get_config("STRIPE_DASHBOARD_ACCOUNT_ID", "")
            or ""
        ).strip()
        if not expected_account:
            raise CommandError(
                "Expected Stripe account ID is required (--expected-account-id "
                "or STRIPE_DASHBOARD_ACCOUNT_ID)."
            )

        tier = Tier.objects.filter(slug="mentorship").first()
        if tier is None:
            raise CommandError("Mentorship Tier row does not exist.")
        if tier.price_eur_month != 300 or tier.price_eur_year != 3000:
            raise CommandError(
                f"Mentorship Tier prices are {tier.price_eur_month}/{tier.price_eur_year}, "
                "expected 300/3000."
            )
        if not tier.stripe_price_id_monthly or not tier.stripe_price_id_yearly:
            raise CommandError(
                "Mentorship Tier must have both stripe_price_id_monthly and "
                "stripe_price_id_yearly configured."
            )

        client = stripe.StripeClient(secret_key)
        account = client.accounts.retrieve()
        actual_account = stripe_get(account, "id", "")
        if actual_account != expected_account:
            raise CommandError(
                f"Stripe account mismatch: {actual_account!r} != {expected_account!r}."
            )
        self.stdout.write(f"Account verified: {actual_account}")

        country = options["country"].strip().upper()
        checks = (
            ("monthly", tier.stripe_price_id_monthly, 30000, "month"),
            ("yearly", tier.stripe_price_id_yearly, 300000, "year"),
        )
        for label, price_id, expected_cents, interval in checks:
            price = _validate_price(client, price_id, expected_cents, interval)
            _preview_tax_inclusive(client, price_id, expected_cents, country)
            _verify_webhook_mapping(price, price_id, tier)
            self.stdout.write(
                f"  {label}: {price_id} verified (EUR {expected_cents // 100}, "
                f"tax_behavior=inclusive, preview total={expected_cents} in {country})"
            )

        self.stdout.write(
            self.style.SUCCESS("All Project Mentorship Stripe checks passed.")
        )
