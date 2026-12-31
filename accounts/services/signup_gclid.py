"""Capture first-party Google click attribution for a later signup."""

import re
from datetime import datetime
from datetime import timezone as utc_timezone

from django.utils.cache import add_never_cache_headers
from django.utils.timezone import now

from accounts.models.signup_google_click import GCLID_MAX_LENGTH, SignupGoogleClick

GCLID_COOKIE = "asl_gclid"
GCLID_TIMESTAMP_COOKIE = "asl_gclid_ts"
GCLID_COOKIE_MAX_AGE = 90 * 24 * 60 * 60
_GCLID_VALUE = re.compile(rf"[A-Za-z0-9_-]{{1,{GCLID_MAX_LENGTH}}}")
_UNIX_SECONDS = re.compile(r"[0-9]{1,12}")


def _valid_cookie_click(request, now):
    gclid = request.COOKIES.get(GCLID_COOKIE, "")
    raw_timestamp = request.COOKIES.get(GCLID_TIMESTAMP_COOKIE, "")
    if not _GCLID_VALUE.fullmatch(gclid) or not _UNIX_SECONDS.fullmatch(raw_timestamp):
        return None
    timestamp = int(raw_timestamp)
    if not 0 <= now - timestamp < GCLID_COOKIE_MAX_AGE:
        return None
    return gclid, timestamp


def landing_gclid(request):
    """Read the click before public views normalize their query parameters."""
    if request.method == "GET":
        clicks = request.GET.getlist("gclid")
        if clicks and _GCLID_VALUE.fullmatch(clicks[0]):
            return clicks[0]
    return ""


def capture_landing_gclid(request, response, gclid):
    """Record a click once in host-only cookies on a successful HTML landing."""
    if not gclid or response.status_code != 200:
        return response
    if not response.get("Content-Type", "").lower().startswith("text/html"):
        return response
    # Even a repeat click must stay out of shared caches so a visitor
    # arriving at the same URL can still get their own cookies.
    add_never_cache_headers(response)
    timestamp = int(now().timestamp())
    prior_click = _valid_cookie_click(request, timestamp)
    if prior_click and prior_click[0] == gclid:
        return response
    options = {
        "max_age": GCLID_COOKIE_MAX_AGE,
        "secure": request.is_secure(),
        "httponly": True,
        "samesite": "Lax",
    }
    response.set_cookie(GCLID_COOKIE, gclid, **options)
    response.set_cookie(GCLID_TIMESTAMP_COOKIE, str(timestamp), **options)
    return response


def remember_signup_gclid(request, user):
    """Preserve the first recorded click at ASL signup or AI Hero enrollment."""
    click = _valid_cookie_click(request, int(now().timestamp()))
    if click is None:
        return
    gclid, timestamp = click
    SignupGoogleClick.objects.get_or_create(
        user_id=user.pk,
        defaults={
            "signup_gclid": gclid,
            "signup_gclid_ts": datetime.fromtimestamp(timestamp, utc_timezone.utc),
        },
    )
