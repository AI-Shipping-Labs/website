"""Print email pipeline stall status as JSON; exit 1 when stalled (read-only)."""
import json

from django.core.management.base import BaseCommand

from email_app.services.pipeline_stall import pipeline_status


class Command(BaseCommand):
    help = 'Alert source: announcements email_queued_at IS NULL >15m; failed payment/signup email jobs in 15m.'

    def handle(self, *args, **options):
        status = pipeline_status()
        self.stdout.write(json.dumps(status))
        if status['status'] != 'OK':
            raise SystemExit(1)
