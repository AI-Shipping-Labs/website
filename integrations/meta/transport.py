"""Minimal Meta Graph API delivery with no sensitive payload logging."""

import hashlib
import logging

import requests

from accounts.services.email_resolution import normalize_email

logger = logging.getLogger(__name__)


def hashed_email(email):
    return hashlib.sha256(normalize_email(email).encode()).hexdigest()


def hashed_external_id(user_id):
    return hashlib.sha256(str(user_id).encode()).hexdigest()


def send_event(event, config):
    """Report acceptance of one event. An ambiguous response is retryable."""
    if config.intercepted:
        return True
    payload = {"data": [event]}
    if config.test_event_code:
        payload["test_event_code"] = config.test_event_code
    try:
        response = requests.post(
            f"https://graph.facebook.com/v25.0/{config.dataset_id}/events",
            headers={"Authorization": f"Bearer {config.token}"},
            json=payload,
            timeout=(3, 10),
            allow_redirects=False,
        )
        if response.status_code == 200 and _accepted(response):
            return True
        logger.warning("Meta CAPI did not acknowledge the event (HTTP %s)", response.status_code)
    except requests.RequestException:
        logger.warning("Meta CAPI transport failed")
    return False


def _accepted(response):
    try:
        result = response.json()
    except ValueError:
        return False
    return isinstance(result, dict) and result.get("events_received") == 1
