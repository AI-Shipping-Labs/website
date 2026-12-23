"""Backfill existing ``CourseCertificate`` rows into ``cb_curriculum.Certificate``."""

from django.db import migrations


def backfill_certificates(apps, schema_editor):
    del apps, schema_editor
    from content.services.certificate_unification import backfill_cb_certificates

    count = backfill_cb_certificates()
    print(f'  [backfill_cb_certificates] backfilled {count} certificates', flush=True)


class Migration(migrations.Migration):

    dependencies = [
        ('content', '0108_rerender_unit_code_blocks'),
        ('cb_curriculum', '0006_courseenrollment'),
    ]

    operations = [
        migrations.RunPython(
            backfill_certificates,
            migrations.RunPython.noop,
        ),
    ]
