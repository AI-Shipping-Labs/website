"""Backfill existing AISL CourseCertificate rows into ``cb_curriculum.Certificate``."""

from django.core.management.base import BaseCommand

from content.services.certificate_unification import backfill_cb_certificates


class Command(BaseCommand):
    help = 'Backfill AISL CourseCertificate records into cb_curriculum.Certificate.'

    def handle(self, *args, **options):
        count = backfill_cb_certificates()
        self.stdout.write(
            self.style.SUCCESS(f'Backfilled {count} cb_curriculum.Certificate row(s).')
        )
