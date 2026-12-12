"""Load the AISL rollout date without letting malformed settings disrupt learners."""

import logging
from functools import lru_cache

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from integrations.config import get_config

logger = logging.getLogger(__name__)


def configured_deadline_start():
    value = get_config('COURSEWORK_DEADLINE_START_AT', '').strip()
    if not value:
        return None
    return _parse_start(value)


@lru_cache(maxsize=8)
def _parse_start(value):
    try:
        parsed = parse_datetime(value)
    except ValueError:
        parsed = None
    if parsed is None or timezone.is_naive(parsed):
        logger.error('AISL deadline automation is paused. Set COURSEWORK_DEADLINE_START_AT to a timezone-aware ISO 8601 timestamp.')
        return None
    return parsed
