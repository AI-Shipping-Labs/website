"""Create Stripe products and prices for all paid tiers.

Creates a Stripe Product for each paid tier, with monthly and yearly
recurring prices. Project Mentorship prices are created with
``tax_behavior="inclusive"`` (EUR 300/month and EUR 3,000/year, VAT included).
Saves the Stripe Price IDs back to the Tier model.

Usage:
    uv run python manage.py stripe_create_products
"""

import stripe
from django.core.management.base import BaseCommand, CommandError

from integrations.config import get_config
from payments.models import Tier
from payments.services.stripe_client import stripe_get


def _verify_expected_account(client, expected_account_id):
    if not expected_account_id:
        return ""
    account = client.accounts.retrieve()
    actual_id = stripe_get(account, "id", "")
    if actual_id != expected_account_id:
        raise CommandError(
            f"Stripe account mismatch: key belongs to {actual_id!r}, "
            f"expected {expected_account_id!r}."
        )
    return actual_id


def _build_price_params(product_id, tier, billing_period, amount_eur, interval):
    params = {
        "product": product_id,
        "unit_amount": amount_eur * 100,
        "currency": "eur",
        "recurring": {"interval": interval},
        "metadata": {"tier_slug": tier.slug, "billing_period": billing_period},
    }
    if tier.slug == "mentorship":
        params["tax_behavior"] = "inclusive"
    return params


class Command(BaseCommand):
    help = "Create Stripe products and prices for all paid tiers."

    def handle(self, *args, **options):
        secret_key = get_config("STRIPE_SECRET_KEY", "")
        if not secret_key:
            self.stderr.write("STRIPE_SECRET_KEY is not set.")
            return

        client = stripe.StripeClient(secret_key)
        expected_account = (get_config("STRIPE_DASHBOARD_ACCOUNT_ID", "") or "").strip()
        verified_account = _verify_expected_account(client, expected_account)
        if verified_account:
            self.stdout.write(f"Verified Stripe merchant account: {verified_account}")

        paid_tiers = Tier.objects.exclude(slug="free").order_by("level")
        if not paid_tiers.exists():
            self.stdout.write("No paid tiers found.")
            return

        for tier in paid_tiers:
            needs_monthly = bool(
                tier.price_eur_month and not tier.stripe_price_id_monthly
            )
            needs_yearly = bool(
                tier.price_eur_year and not tier.stripe_price_id_yearly
            )
            if not needs_monthly and not needs_yearly:
                self.stdout.write(f"  {tier.name}: already has price IDs, skipping")
                continue

            product = client.products.create(params={
                "name": f"AI Shipping Labs - {tier.name}",
                "metadata": {"tier_slug": tier.slug, "tier_level": str(tier.level)},
            })
            self.stdout.write(f"  {tier.name}: created product {product.id}")

            if needs_monthly:
                monthly = client.prices.create(
                    params=_build_price_params(
                        product.id, tier, "monthly", tier.price_eur_month, "month",
                    )
                )
                tier.stripe_price_id_monthly = monthly.id
                self.stdout.write(
                    f"    monthly: {monthly.id} (EUR {tier.price_eur_month}/mo)"
                )

            if needs_yearly:
                yearly = client.prices.create(
                    params=_build_price_params(
                        product.id, tier, "yearly", tier.price_eur_year, "year",
                    )
                )
                tier.stripe_price_id_yearly = yearly.id
                self.stdout.write(
                    f"    yearly:  {yearly.id} (EUR {tier.price_eur_year}/yr)"
                )

            tier.save(update_fields=["stripe_price_id_monthly", "stripe_price_id_yearly"])

        self.stdout.write(self.style.SUCCESS("Done."))
