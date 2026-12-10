from django.db import migrations


def seed_mentorship_tier(apps, schema_editor):
    Tier = apps.get_model("payments", "Tier")
    Tier.objects.update_or_create(
        slug="mentorship",
        defaults={
            "name": "Project Mentorship",
            "level": 40,
            "price_eur_month": 300,
            "price_eur_year": 3000,
            "description": (
                "Monthly private project review with Alexey for one active AI "
                "project. Limited to 5 places across monthly and annual plans."
            ),
            "features": [
                "Everything in Premium",
                (
                    "Monthly private review with Alexey (1 example artifact + "
                    "1 blocker beforehand, 45-min call)"
                ),
                "Limited to 5 places across monthly and annual plans",
            ],
        },
    )


def remove_mentorship_tier(apps, schema_editor):
    Tier = apps.get_model("payments", "Tier")
    Tier.objects.filter(slug="mentorship").delete()


class Migration(migrations.Migration):

    dependencies = [
        ("payments", "0021_tieroverride"),
    ]

    operations = [
        migrations.RunPython(seed_mentorship_tier, remove_mentorship_tier),
    ]
