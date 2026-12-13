"""Config-driven challenge registry and copy-slot resolver.

Merges the bundled challenge definitions in ``content.challenge_defaults``
with optional JSON overrides stored in the Studio ``CHALLENGES_CONFIG_JSON``
integration setting, so dates, copy slots, publication status (``draft`` vs
``published``), or brand-new challenge slugs can be updated without redeploy.
"""

import copy
import json
import logging
import uuid

from django.urls import reverse

from content.challenge_defaults import DEFAULT_CHALLENGES
from integrations.config import get_config

logger = logging.getLogger(__name__)

STATUS_DRAFT = "draft"
STATUS_PUBLISHED = "published"
VALID_STATUSES = frozenset({STATUS_DRAFT, STATUS_PUBLISHED})
CHALLENGES_CONFIG_KEY = "CHALLENGES_CONFIG_JSON"


def _deep_merge(base, override):
    """Recursively merge dict ``override`` onto ``base`` without mutating inputs."""
    merged = copy.deepcopy(base)
    for key, value in override.items():
        existing = merged.get(key)
        if isinstance(existing, dict) and isinstance(value, dict):
            merged[key] = _deep_merge(existing, value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _load_runtime_overrides():
    """Parse ``CHALLENGES_CONFIG_JSON`` safely; fall back to ``{}`` on error."""
    raw = (get_config(CHALLENGES_CONFIG_KEY, "") or "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        logger.error("Invalid JSON in %s; using bundled challenge defaults", CHALLENGES_CONFIG_KEY)
        return {}
    if not isinstance(parsed, dict):
        logger.error("%s must be a JSON object keyed by slug; ignoring", CHALLENGES_CONFIG_KEY)
        return {}
    return parsed


def _deterministic_preview_token(slug):
    """Derive a stable UUID preview token for runtime-defined challenges."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"aisl-challenge-preview:{slug}"))


def _normalize_challenge(slug, config):
    """Ensure required identity, status, tags, and URLs are present on ``config``."""
    normalized = copy.deepcopy(config)
    normalized["slug"] = slug
    status = str(normalized.get("status") or STATUS_DRAFT).strip().lower()
    if status not in VALID_STATUSES:
        status = STATUS_DRAFT
    normalized["status"] = status

    raw_token = str(normalized.get("preview_token") or "").strip()
    try:
        normalized["preview_token"] = str(uuid.UUID(raw_token))
    except ValueError:
        normalized["preview_token"] = _deterministic_preview_token(slug)

    tags = normalized.get("signup_tags")
    if not isinstance(tags, list) or not tags:
        normalized["signup_tags"] = [f"challenge-{slug}"]
    return normalized


def _new_challenge_from_template(slug, override):
    """Seed a runtime-only challenge slug from the reusable structure."""
    template = copy.deepcopy(next(iter(DEFAULT_CHALLENGES.values())))
    template["slug"] = slug
    template["status"] = STATUS_DRAFT
    template["preview_token"] = _deterministic_preview_token(slug)
    template["signup_tags"] = [f"challenge-{slug}"]
    template["email_overrides"] = {}
    return _deep_merge(template, override)


def load_all_challenges():
    """Return all configured challenges keyed by slug."""
    challenges = {}
    for slug, base_config in DEFAULT_CHALLENGES.items():
        challenges[slug] = _normalize_challenge(slug, base_config)

    overrides = _load_runtime_overrides()
    for slug, slug_override in overrides.items():
        if not isinstance(slug, str) or not isinstance(slug_override, dict):
            continue
        clean_slug = slug.strip().lower()
        if not clean_slug:
            continue
        if clean_slug in challenges:
            merged = _deep_merge(challenges[clean_slug], slug_override)
        else:
            merged = _new_challenge_from_template(clean_slug, slug_override)
        challenges[clean_slug] = _normalize_challenge(clean_slug, merged)
    return challenges


def get_challenge_by_slug(slug):
    """Return one challenge config dict by slug, or ``None`` if unknown."""
    clean_slug = str(slug or "").strip().lower()
    if not clean_slug:
        return None
    return load_all_challenges().get(clean_slug)


def get_challenge_by_preview_token(preview_token):
    """Return one challenge config dict matching ``preview_token``, or ``None``."""
    target = str(preview_token or "").strip().lower()
    if not target:
        return None
    for challenge in load_all_challenges().values():
        if challenge["preview_token"].lower() == target:
            return challenge
    return None


def list_published_challenges():
    """Return published challenge dicts in deterministic slug order."""
    published = []
    all_challenges = load_all_challenges()
    for slug in sorted(all_challenges):
        challenge = all_challenges[slug]
        if challenge["status"] == STATUS_PUBLISHED:
            published.append(challenge)
    return published


def challenge_public_path(challenge):
    """Return the canonical public path for ``challenge``."""
    return reverse("challenge_detail", kwargs={"slug": challenge["slug"]})


def challenge_preview_path(challenge):
    """Return the token-gated draft preview path for ``challenge``."""
    return reverse(
        "challenge_preview",
        kwargs={"preview_token": challenge["preview_token"]},
    )
