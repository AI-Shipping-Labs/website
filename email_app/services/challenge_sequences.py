"""Email sequence scaffolding for reusable 3-day challenges.

Prepares the full sequence of challenge email templates (confirmation,
day-before, daily mornings, daily recordings, and cohort application deadline)
and optionally materializes them as unscheduled ``status='draft'``
``EmailCampaign`` rows in Studio.

Safety contract:
- Never sends any email.
- Never schedules any campaign (``scheduled_at`` is always ``None``).
- Never mutates a campaign whose ``status`` is not ``'draft'``.
- Always excludes ``test`` and ``challenge-test`` contact tags from recipients.
"""

from dataclasses import dataclass

from django.db import transaction

from content.challenges import challenge_public_path, get_challenge_by_slug
from content.services.challenge_registrations import TEST_SIGNUP_TAGS
from email_app.models import EmailCampaign
from email_app.services.challenge_sequence_templates import build_raw_sequence_dicts
from integrations.config import site_base_url

REQUIRED_CATEGORIES = (
    "confirmation",
    "day_before",
    "mornings",
    "recordings",
    "deadline",
)


@dataclass(frozen=True)
class ChallengeEmailStep:
    challenge_slug: str
    step_key: str
    category: str
    order: int
    label: str
    planned_timing_note: str
    subject: str
    body: str
    target_min_level: int
    target_tags_any: tuple[str, ...]
    target_tags_none: tuple[str, ...]
    audience_verification: str


def _resolve_landing_url(challenge):
    base = site_base_url().rstrip("/")
    path = challenge_public_path(challenge)
    return f"{base}{path}"


def _apply_step_override(raw_step, overrides):
    step_override = overrides.get(raw_step["step_key"])
    if not isinstance(step_override, dict):
        return raw_step
    merged = dict(raw_step)
    for field_name in ("subject", "body", "label", "planned_timing_note"):
        custom_val = step_override.get(field_name)
        if isinstance(custom_val, str) and custom_val.strip():
            merged[field_name] = custom_val.strip()
    return merged


def _build_step_instance(slug, primary_tag, order, resolved):
    return ChallengeEmailStep(
        challenge_slug=slug,
        step_key=resolved["step_key"],
        category=resolved["category"],
        order=order,
        label=resolved["label"],
        planned_timing_note=resolved["planned_timing_note"],
        subject=resolved["subject"],
        body=resolved["body"],
        target_min_level=0,
        target_tags_any=(primary_tag,),
        target_tags_none=tuple(TEST_SIGNUP_TAGS),
        audience_verification=EmailCampaign.AUDIENCE_VERIFICATION_EVERYONE,
    )


def build_challenge_email_sequence(challenge_slug):
    """Return the ordered tuple of ``ChallengeEmailStep`` objects for ``challenge_slug``."""
    challenge = get_challenge_by_slug(challenge_slug)
    if challenge is None:
        raise ValueError(f"Unknown challenge slug: {challenge_slug!r}")

    landing_url = _resolve_landing_url(challenge)
    overrides = challenge.get("email_overrides") or {}
    primary_tag = challenge["signup_tags"][0]
    raw_steps = build_raw_sequence_dicts(challenge, landing_url=landing_url)

    steps = []
    for index, raw_step in enumerate(raw_steps, start=1):
        resolved = _apply_step_override(raw_step, overrides)
        steps.append(_build_step_instance(challenge["slug"], primary_tag, index, resolved))
    return tuple(steps)


def _select_steps(sequence, step_keys):
    if step_keys is None:
        return sequence
    wanted = set(step_keys)
    known = set()
    for step in sequence:
        known.add(step.step_key)
    unknown = sorted(wanted - known)
    if unknown:
        raise ValueError(f"Unknown challenge email step(s): {', '.join(unknown)}")
    selected = []
    for step in sequence:
        if step.step_key in wanted:
            selected.append(step)
    return tuple(selected)


def _update_existing_draft(existing, step):
    existing.body = step.body
    existing.target_min_level = step.target_min_level
    existing.target_tags_none = list(step.target_tags_none)
    existing.audience_verification = step.audience_verification
    existing.scheduled_at = None
    existing.scheduled_timezone = None
    existing.save(
        update_fields=[
            "body", "target_min_level", "target_tags_none",
            "audience_verification", "scheduled_at", "scheduled_timezone",
        ],
    )
    return existing


def _upsert_single_draft(step):
    existing = EmailCampaign.objects.filter(
        status="draft",
        subject=step.subject,
        target_tags_any=list(step.target_tags_any),
    ).first()
    if existing is not None:
        return _update_existing_draft(existing, step), False

    campaign = EmailCampaign.objects.create(
        subject=step.subject,
        body=step.body,
        target_min_level=step.target_min_level,
        target_tags_any=list(step.target_tags_any),
        target_tags_none=list(step.target_tags_none),
        audience_verification=step.audience_verification,
        status="draft",
        scheduled_at=None,
        scheduled_timezone=None,
    )
    return campaign, True


def scaffold_challenge_campaign_drafts(challenge_slug, *, step_keys=None):
    """Create or update unscheduled ``status='draft'`` campaigns for a challenge.

    Never schedules or dispatches any email. Returns ``(campaign, created)`` pairs.
    """
    sequence = build_challenge_email_sequence(challenge_slug)
    selected = _select_steps(sequence, step_keys)
    results = []
    with transaction.atomic():
        for step in selected:
            results.append(_upsert_single_draft(step))
    return tuple(results)
