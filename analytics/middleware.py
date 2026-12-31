"""Middleware for capturing UTM campaign visits.

Captures `utm_*` query params, persists first-touch in a long-lived cookie,
last-touch in the session, assigns a stable anonymous_id cookie, and writes
one CampaignVisit row per UTM-bearing request.

Also stashes the active request on a thread-local so downstream code that
runs inside a request (e.g. signal handlers fired during ORM operations)
can reach `request.COOKIES`, `request.session`, and `request.path` without
having them threaded through manually. See `analytics.request_context` for
the public accessor.
"""

import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone
from urllib.parse import urlparse

from django.conf import settings

from accounts.services.signup_gclid import capture_landing_gclid, landing_gclid
from analytics.bots import is_bot
from analytics.consent import analytics_consent_granted
from analytics.course_experiment import aihero_control_signup_campaign
from analytics.referrer_source import normalize_referrer
from analytics.request_context import (
    clear_current_request,
    set_current_request,
)
from analytics.signup_context import (
    is_oauth_login_path,
    stash_oauth_signup_attribution,
    visit_referrer_without_meta_ids,
)
from website.request_ip import client_ip_from_request
from website.request_paths import is_recording_intake_post

logger = logging.getLogger(__name__)


# --- Constants -----------------------------------------------------------

UTM_PARAMS = ('utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term')

FIRST_TOUCH_COOKIE = 'aslab_ft'
ANON_ID_COOKIE = 'aslab_aid'
SESSION_LAST_TOUCH = 'aslab_lt'

# Organic referrer attribution (no UTM). See #772.
FIRST_TOUCH_REFERRER_COOKIE = 'aslab_ft_ref'
SESSION_LAST_TOUCH_REFERRER = 'aslab_lt_ref'
ANALYTICS_COOKIES = (
    ANON_ID_COOKIE,
    FIRST_TOUCH_COOKIE,
    FIRST_TOUCH_REFERRER_COOKIE,
)

# Path prefixes whose referrer we deliberately ignore. The user often
# arrives at signup via the login page; treating that as a referrer would
# tag every signup as `internal` even on direct landings.
REFERRER_SKIP_PATH_PREFIXES = (
    '/accounts/login',
    '/accounts/register',
)

COOKIE_MAX_AGE = 60 * 60 * 24 * 90  # 90 days
COOKIE_SAMESITE = 'Lax'

# Paths excluded from tracking. Match by `startswith`.
SKIP_PATH_PREFIXES = (
    '/admin/',
    '/static/',
    '/media/',
    '/api/webhooks/',
    '/healthz',
    '/favicon.ico',
    '/sitemap.xml',
    '/robots.txt',
)

# Field max-lengths come from the model. Kept here to avoid a model import in
# the hot path.
_MAX_LENS = {
    'utm_source': 100,
    'utm_medium': 100,
    'utm_campaign': 200,
    'utm_content': 200,
    'utm_term': 200,
}
_PATH_MAX = 500
_REFERRER_MAX = 500
_USER_AGENT_MAX = 500


def _cookie_secure():
    return not settings.DEBUG


def _cookie_domain():
    """Return the domain to use for analytics cookies.

    Reuses `SESSION_COOKIE_DOMAIN` so analytics cookies share scope with
    Django's session cookie. None / empty means default (current host only).
    """
    domain = (
        getattr(settings, 'ANALYTICS_COOKIE_DOMAIN', None)
        or getattr(settings, 'SESSION_COOKIE_DOMAIN', None)
    )
    return domain or None


def delete_analytics_cookies(response, *, cookie_names=ANALYTICS_COOKIES):
    """Expire optional analytics cookies using their configured scope."""
    for cookie_name in cookie_names:
        response.delete_cookie(
            cookie_name,
            path='/',
            domain=_cookie_domain(),
            samesite=COOKIE_SAMESITE,
        )


# --- Helpers -------------------------------------------------------------

def _client_ip(request):
    """Return the client IP via the single trusted-proxy hop extractor."""
    return client_ip_from_request(request)


def _hash_ip(ip):
    """Return SHA-256(ip + IP_HASH_SALT). Empty if salt not configured."""
    salt = getattr(settings, 'IP_HASH_SALT', '') or ''
    if not salt:
        return ''
    if not ip:
        return ''
    return hashlib.sha256((ip + salt).encode('utf-8')).hexdigest()


def _normalize_utm_value(raw, max_len):
    """Lowercase, strip leading/trailing whitespace, and truncate."""
    if raw is None:
        return ''
    value = str(raw).strip().lower()
    if len(value) > max_len:
        value = value[:max_len]
    return value


def _extract_utms(request):
    """Pull utm_* params from request.GET and normalize each value."""
    utms = {}
    for key in UTM_PARAMS:
        utms[key] = _normalize_utm_value(request.GET.get(key, ''), _MAX_LENS[key])
    return utms


def _is_valid_uuid(value):
    if not value:
        return False
    try:
        uuid.UUID(str(value))
        return True
    except (ValueError, TypeError):
        return False


def _should_skip(request):
    """Fast-path filter: drop requests we never want to track."""
    if request.method not in ('GET', 'HEAD'):
        return True
    path = request.path or ''
    for prefix in SKIP_PATH_PREFIXES:
        if path.startswith(prefix):
            return True
    if is_bot(request.META.get('HTTP_USER_AGENT', '')):
        return True
    return False


def _enqueue_visit(**kwargs):
    """Enqueue record_visit via jobs.async_task. Falls back to inline call.

    When `Q_CLUSTER['sync'] = True` (test mode, set via env `Q_SYNC=true`),
    we call the task inline so the visit row exists before the response is
    returned — assertions in TestCase can run immediately afterwards.
    If for some reason the queue layer is unavailable, fall back to a direct
    synchronous call so we never lose attribution data.
    """
    q_config = getattr(settings, 'Q_CLUSTER', {}) or {}
    if q_config.get('sync'):
        from analytics.tasks import record_visit
        try:
            record_visit(**kwargs)
        except Exception:  # pragma: no cover — defensive
            logger.exception('Inline record_visit failed')
        return

    try:
        from jobs.tasks import async_task, build_task_name
        async_task(
            'analytics.tasks.record_visit',
            task_name=build_task_name(
                'Record analytics visit',
                'campaign attribution',
                'analytics middleware',
            ),
            **kwargs,
        )
    except Exception:  # pragma: no cover — defensive only
        logger.exception('Failed to enqueue record_visit; running inline')
        from analytics.tasks import record_visit
        record_visit(**kwargs)


def _track_campaign_visit(request, anon_id, **utms):
    user = getattr(request, 'user', None)
    user_id = None
    if getattr(user, 'is_authenticated', False):
        user_id = getattr(user, 'pk', None)
    _enqueue_visit(
        **utms,
        path=(request.path or '')[:_PATH_MAX],
        referrer=visit_referrer_without_meta_ids(request.META.get('HTTP_REFERER') or '')[:_REFERRER_MAX],
        user_agent=(request.META.get('HTTP_USER_AGENT', '') or '')[:_USER_AGENT_MAX],
        ip_hash=_hash_ip(_client_ip(request)),
        anonymous_id=anon_id,
        user_id=user_id,
    )


# --- Middleware ----------------------------------------------------------

class CampaignTrackingMiddleware:
    """Capture UTM params, persist first/last touch, log a CampaignVisit row."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if is_recording_intake_post(request):
            return self.get_response(request)
        # Stash the request on a thread-local so downstream code (e.g. the
        # `User` post_save signal that creates a UserAttribution row) can
        # read cookies/session/path without them being threaded through
        # manually. We do this even for skipped paths so a signup POST
        # (skipped because POST != GET) still has access to UTM cookies.
        set_current_request(request)
        try:
            gclid = landing_gclid(request)
            return capture_landing_gclid(request, self._dispatch(request), gclid)
        finally:
            clear_current_request()

    def _dispatch(self, request):
        # Capture signup-time UTM/referrer across OAuth provider redirects
        # even when optional browsing analytics cookies are not enabled.
        if is_oauth_login_path(request.path or ''):
            stash_oauth_signup_attribution(request)

        # Optional analytics fail closed. Before an affirmative choice we do
        # not create a visitor identity, persist attribution, or enqueue a
        # visit. Expiring legacy cookies also handles visitors who arrived
        # before the consent gate shipped or who later withdrew consent.
        if not analytics_consent_granted(request):
            # Loading a database-backed session on every anonymous request
            # adds avoidable work to unrelated paths such as failed login.
            # Legacy attribution sessions were paired with at least one of
            # these cookies, while explicit withdrawal clears the session in
            # the consent endpoint itself.
            if any(request.COOKIES.get(name) for name in ANALYTICS_COOKIES):
                request.session.pop(SESSION_LAST_TOUCH, None)
                request.session.pop(SESSION_LAST_TOUCH_REFERRER, None)
                response = self.get_response(request)
                delete_analytics_cookies(response)
                return response
            # No analytics cookies to withdraw (the common crawler case):
            # emitting deletion Set-Cookie headers anyway would mark every
            # response as Set-Cookie-bearing, which both the CDN cache
            # contract (PublicCachePolicyMiddleware) and CloudFront treat
            # as uncacheable — for nothing.
            return self.get_response(request)

        # Fast-path skip: bots, non-GET, system paths.
        if _should_skip(request):
            return self.get_response(request)

        # 1. Ensure anonymous_id (cookie) — set on response if missing/invalid.
        existing_aid = request.COOKIES.get(ANON_ID_COOKIE, '')
        if _is_valid_uuid(existing_aid):
            anon_id = existing_aid
            set_anon_cookie = False
        else:
            anon_id = str(uuid.uuid4())
            set_anon_cookie = True

        # 2. Extract UTMs.
        utms = _extract_utms(request)
        has_any_utm = any(utms.values())

        first_touch_payload = None  # JSON to set on response if first-touch missing
        if has_any_utm:
            now_iso = datetime.now(timezone.utc).isoformat()
            current_touch = {
                'source': utms['utm_source'],
                'medium': utms['utm_medium'],
                'campaign': utms['utm_campaign'],
                'content': utms['utm_content'],
                'term': utms['utm_term'],
                'ts': now_iso,
            }

            # 3. First-touch: only set if not already present (sticky).
            if not request.COOKIES.get(FIRST_TOUCH_COOKIE):
                first_touch_payload = current_touch

            # 4. Last-touch: always overwrite session value.
            try:
                request.session[SESSION_LAST_TOUCH] = current_touch
            except Exception:  # pragma: no cover — defensive
                logger.exception('Failed to set last-touch on session')

            _track_campaign_visit(request, anon_id, **utms)

        # Count opted-in control signup clicks without changing attribution cookies.
        control_campaign = aihero_control_signup_campaign(request, utms['utm_campaign'])
        if control_campaign:
            _track_campaign_visit(request, anon_id, utm_campaign=control_campaign)

        # 6. Capture organic referrer (no UTM required). See #772.
        first_touch_referrer_payload = None
        try:
            first_touch_referrer_payload = self._capture_referrer(request)
        except Exception:  # pragma: no cover — defensive
            # Middleware must never break the request.
            logger.exception('Referrer capture failed')

        # 7. Get the response.
        response = self.get_response(request)

        # 8. Set cookies on the response.
        cookie_kwargs = {
            'max_age': COOKIE_MAX_AGE,
            'samesite': COOKIE_SAMESITE,
            'httponly': True,
            'secure': _cookie_secure(),
            'domain': _cookie_domain(),
        }

        if set_anon_cookie:
            response.set_cookie(ANON_ID_COOKIE, anon_id, **cookie_kwargs)

        if first_touch_payload is not None:
            response.set_cookie(
                FIRST_TOUCH_COOKIE,
                json.dumps(first_touch_payload),
                **cookie_kwargs,
            )

        if first_touch_referrer_payload is not None:
            response.set_cookie(
                FIRST_TOUCH_REFERRER_COOKIE,
                json.dumps(first_touch_referrer_payload),
                **cookie_kwargs,
            )

        return response

    def _capture_referrer(self, request):
        """Capture organic referrer into cookie + session.

        Returns the JSON dict to set as `aslab_ft_ref` cookie on the
        response, or None if no first-touch write is needed (cookie already
        present, same-origin, login-page nav, no referrer header).

        Always overwrites the session last-touch when an external referrer
        survives the filters.
        """
        raw = request.META.get('HTTP_REFERER', '') or ''
        if not raw:
            return None

        try:
            host = (urlparse(raw).hostname or '').lower()
        except (ValueError, TypeError):
            return None
        if not host:
            return None

        # Same-origin filter: internal navigations (including /accounts/login
        # and /accounts/register) must not pollute first or last touch, while
        # external referrers landing directly on /accounts/register are kept.
        own_host = request.get_host().split(':')[0].lower()
        if host == own_host:
            return None

        source = normalize_referrer(host)
        now_iso = datetime.now(timezone.utc).isoformat()
        payload = {
            'host': host[:255],
            'source': source,
            'ts': now_iso,
        }

        # Last-touch: always overwrite when an external referrer survived.
        try:
            request.session[SESSION_LAST_TOUCH_REFERRER] = payload
        except Exception:  # pragma: no cover — defensive
            logger.exception('Failed to set last-touch referrer on session')

        # First-touch: only set if cookie is missing (sticky).
        if request.COOKIES.get(FIRST_TOUCH_REFERRER_COOKIE):
            return None
        return payload
