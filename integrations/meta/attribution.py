"""Validate browser identifiers and preserve them for eligible signups."""

import re
from time import time

from django.utils.cache import add_never_cache_headers

from content.canonical_paths import BUILDCAMP_LANDING_ROUTE_NAME
from integrations.models import MetaAttribution

FBC = re.compile(r"fb\.[0-9]{1,2}\.[0-9]{13}\.[A-Za-z0-9_-]{1,256}")
FBP = re.compile(r"fb\.[0-9]{1,2}\.[0-9]{13}\.[0-9]{1,32}")
CLICK = re.compile(r"[A-Za-z0-9_-]{1,256}")
COURSES = frozenset({"ai-buildcamp", "aihero"})
VISIT_COOKIE = "aslab_meta_landing"
COOKIE_MAX_AGE = 90 * 24 * 60 * 60
VISIT_SALT = "aslab.meta.landing"


def landing_slug(request):
    match = getattr(request, "resolver_match", None)
    if match is None or match.url_name not in ("course_detail", BUILDCAMP_LANDING_ROUTE_NAME):
        return ""
    slug = match.kwargs.get("slug")
    if slug in COURSES:
        return slug
    return ""


def _cookie(request, name, pattern):
    value = request.COOKIES.get(name, "")
    if pattern.fullmatch(value):
        return value
    return ""


def _put_cookie(response, request, name, value, *, signed=False):
    put = response.set_cookie
    kwargs = {}
    if signed:
        put = response.set_signed_cookie
        kwargs = {"salt": VISIT_SALT, "httponly": True}
    put(
        name, value, secure=request.is_secure(), samesite="Lax",
        max_age=COOKIE_MAX_AGE, **kwargs,
    )


def capture_landing(request, response, config):
    add_never_cache_headers(response)
    lane = _lane(config)
    if request.get_signed_cookie(VISIT_COOKIE, "", salt=VISIT_SALT, max_age=COOKIE_MAX_AGE) != lane:
        _put_cookie(response, request, VISIT_COOKIE, lane, signed=True)
    fbclid = request.GET.get("fbclid", "")
    previous_click = _cookie(request, "_fbc", FBC).rsplit(".", 1)[-1]
    if CLICK.fullmatch(fbclid) and fbclid != previous_click:
        # The cookie is host-scoped. The apex has index 1 and dev has 2.
        index = 1
        if request.get_host().startswith("dev."):
            index = 2
        _put_cookie(response, request, "_fbc", f"fb.{index}.{int(time() * 1000)}.{fbclid}")


def _lane(config):
    if config.intercepted:
        return "intercepted"
    return "live"


def capture_registration(request, user, config):
    if not config:
        return
    values = {
        "fbc": "", "fbp": "",
        "dataset_id": config.dataset_id, "intercepted": config.intercepted,
    }
    if request.get_signed_cookie(VISIT_COOKIE, "", salt=VISIT_SALT, max_age=COOKIE_MAX_AGE) == _lane(config):
        values["fbc"] = _cookie(request, "_fbc", FBC)
        values["fbp"] = _cookie(request, "_fbp", FBP)
    MetaAttribution.objects.get_or_create(user=user, defaults=values)
