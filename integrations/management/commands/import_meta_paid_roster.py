"""Trusted operator intake for a normalized Maven paid-roster snapshot."""

import json
import sys
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from integrations.meta.roster_input import MAX_ROSTER_BYTES, RosterInput, aware_datetime, parse_roster_csv
from integrations.meta.roster_store import replace_roster_snapshot


class Command(BaseCommand):
    help = "Validate or import a verified Maven Buildcamp cohort 5 payment roster. Prints aggregate status only."

    def add_arguments(self, parser):
        parser.add_argument("source", help="Path to normalized UTF-8 CSV, or - for stdin.")
        parser.add_argument("--captured-at", required=True, help="Authoritative source timestamp with timezone.")
        parser.add_argument("--check", action="store_true", help="Validate without changing the saved roster.")

    def handle(self, *args, **options):
        captured_at = aware_datetime(options["captured_at"])
        if captured_at is None or captured_at > timezone.now():
            raise CommandError("Source timestamp must include a timezone and cannot be in the future.")

        try:
            raw_csv = _read_csv(options["source"])
        except CommandError:
            if not options["check"]:
                summary = replace_roster_snapshot(RosterInput(invalid_count=1), captured_at)
                self.stdout.write(json.dumps(summary, sort_keys=True))
            raise
        roster = parse_roster_csv(raw_csv, captured_at)
        if options["check"]:
            summary = roster.summary()
        else:
            summary = replace_roster_snapshot(roster, captured_at)
        self.stdout.write(json.dumps(summary, sort_keys=True))
        if summary["status"] != "ready":
            raise CommandError("Paid roster source is not ready. See the aggregate validation status.")


def _read_csv(source):
    try:
        if source == "-":
            raw_csv = sys.stdin.read(MAX_ROSTER_BYTES + 1)
        else:
            with Path(source).open(encoding="utf-8-sig", newline="") as stream:
                raw_csv = stream.read(MAX_ROSTER_BYTES + 1)
    except (OSError, UnicodeError):
        raise CommandError("Unable to read paid roster as UTF-8 CSV.") from None
    if len(raw_csv.encode("utf-8")) > MAX_ROSTER_BYTES:
        raise CommandError("Paid roster CSV exceeds the supported size.")
    return raw_csv.removeprefix("\ufeff")
