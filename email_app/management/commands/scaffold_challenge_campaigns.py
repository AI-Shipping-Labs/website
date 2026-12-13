"""Inspect or materialize unscheduled draft campaigns for a 3-day challenge."""

from django.core.management.base import BaseCommand, CommandError

from email_app.services.challenge_sequences import (
    build_challenge_email_sequence,
    scaffold_challenge_campaign_drafts,
)


class Command(BaseCommand):
    help = (
        "Preview or create unscheduled status='draft' EmailCampaign rows for a "
        "configured challenge email sequence. Never schedules or sends any email."
    )

    def add_arguments(self, parser):
        parser.add_argument("challenge_slug", help="Configured challenge slug (e.g. product-shipping).")
        parser.add_argument(
            "--step",
            action="append",
            dest="steps",
            default=None,
            help="Optional step_key filter (repeatable).",
        )
        parser.add_argument(
            "--apply",
            action="store_true",
            default=False,
            help="Write status='draft' (unscheduled) EmailCampaign rows to the database.",
        )

    def handle(self, *args, **options):
        slug = options["challenge_slug"]
        steps = options["steps"]
        try:
            sequence = build_challenge_email_sequence(slug)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        if not options["apply"]:
            self._write_preview(sequence, steps)
            return

        try:
            results = scaffold_challenge_campaign_drafts(slug, step_keys=steps)
        except ValueError as exc:
            raise CommandError(str(exc)) from exc

        for campaign, created in results:
            verb = "Created"
            if not created:
                verb = "Updated"
            self.stdout.write(
                f"{verb} draft EmailCampaign #{campaign.pk} "
                f"(status={campaign.status}, scheduled_at={campaign.scheduled_at}): "
                f"{campaign.subject}"
            )

    def _write_preview(self, sequence, steps):
        wanted = None
        if steps is not None:
            wanted = set(steps)
        self.stdout.write("Dry-run preview (pass --apply to create unscheduled draft rows; nothing is sent):")
        for step in sequence:
            if wanted is not None and step.step_key not in wanted:
                continue
            self.stdout.write(
                f"  [{step.order}] {step.step_key} ({step.category}) | "
                f"tags={list(step.target_tags_any)} exclude={list(step.target_tags_none)} | "
                f"planned={step.planned_timing_note} | subject={step.subject}"
            )
