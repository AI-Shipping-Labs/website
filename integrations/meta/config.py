"""Meta configuration and request/worker eligibility."""

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from django.conf import settings
from django.core import signing
from django.utils.crypto import salted_hmac

from accounts.services.email_resolution import normalize_email
from analytics.consent import ANALYTICS_CONSENT_DENIED, analytics_consent_state
from integrations.config import get_config, is_enabled
from integrations.models import MetaSuppression
from website.search_indexing import DEV_SITE_HOST, PRODUCTION_SITE_HOST

DATASET_ID_PATTERN = re.compile(r"[1-9][0-9]{0,23}")
ORIGIN = f"https://{PRODUCTION_SITE_HOST}"
INTERCEPT_COOKIE = "aslab_meta_intercept"
INTERCEPT_SALT = "aslab.meta.synthetic-browser"
INTERCEPT_MAX_AGE = 3600
INTERCEPT_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", DEV_SITE_HOST})


@dataclass(frozen=True)
class MetaConfig:
    dataset_id: str
    token: str = field(default="", repr=False)
    test_event_code: str = field(default="", repr=False)
    intercepted: bool = False


def _hostname(url):
    try:
        return urlsplit(url).hostname
    except ValueError:
        return None


def get_meta_config():
    """Only allow live collection after the operator attests the approved basis."""
    if not is_enabled("META_CONVERSIONS_ENABLED"):
        return None
    dataset_id = str(get_config("META_DATASET_ID")).strip()
    if not DATASET_ID_PATTERN.fullmatch(dataset_id):
        return None
    mode = get_config("META_CONVERSIONS_MODE")
    hostname = _hostname(settings.SITE_BASE_URL)
    isolated_dev = settings.DATABASES["default"]["NAME"] == "aisl_dev"
    if mode == "intercepted" and (hostname in INTERCEPT_HOSTS or isolated_dev):
        return MetaConfig(dataset_id=dataset_id, intercepted=True)
    if mode != "live" or hostname != PRODUCTION_SITE_HOST or isolated_dev:
        return None
    if not is_enabled("META_POLICY_PUBLISHED"):
        return None
    if get_config("META_APPROVED_BASIS") != "legitimate-interests":
        return None
    token = str(get_config("META_CAPI_ACCESS_TOKEN")).strip()
    if not token:
        return None
    return MetaConfig(dataset_id=dataset_id, token=token, test_event_code=str(get_config("META_TEST_EVENT_CODE")).strip())


def _request_host_allowed(request, config):
    hostname = _hostname(f"//{request.get_host()}")
    if not config.intercepted:
        return request.is_secure() and hostname == PRODUCTION_SITE_HOST
    if hostname not in INTERCEPT_HOSTS:
        return False
    try:
        return request.get_signed_cookie(
            INTERCEPT_COOKIE, salt=INTERCEPT_SALT, max_age=INTERCEPT_MAX_AGE,
        ) == "synthetic"
    except (KeyError, signing.BadSignature):
        return False


def request_config(request, *, member=None):
    if analytics_consent_state(request) == ANALYTICS_CONSENT_DENIED:
        return None
    if request.session.get("_impersonator_id"):
        return None
    config = get_meta_config()
    if not config or not _request_host_allowed(request, config):
        return None
    user = member or request.user
    if user.is_authenticated and (user.is_staff or member_suppressed(user)):
        return None
    return config


def suppression_key(email):
    return salted_hmac(
        "aslab.meta.objection", normalize_email(email), algorithm="sha256",
    ).hexdigest()


def email_suppressed(email):
    return bool(email) and MetaSuppression.objects.filter(email_key=suppression_key(email)).exists()


def member_suppressed(user):
    if not user.is_active:
        return True
    keys = [suppression_key(user.email)]
    for email in user.email_aliases.values_list("email", flat=True).iterator():
        keys.append(suppression_key(email))
    return MetaSuppression.objects.filter(email_key__in=keys).exists()
