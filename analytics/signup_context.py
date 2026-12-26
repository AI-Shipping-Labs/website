"""Signup-time UTM and external referrer extraction and persistence.

Captures real acquisition channel metadata at signup time across email +
password registration, OAuth login/signup, newsletter subscribe, download
requests, and challenge registrations — even when optional browsing
analytics cookies are not set.
"""

import json
import logging
import re
from urllib.parse import parse_qs, unquote_plus, urlparse, urlsplit

from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.utils import timezone

from analytics.referrer_source import ReferrerSource, normalize_referrer

logger = logging.getLogger(__name__)

UTM_KEYS = (
    'utm_source',
    'utm_medium',
    'utm_campaign',
    'utm_content',
    'utm_term',
)
SESSION_OAUTH_SIGNUP_ATTR = 'aslab_oauth_signup_attr'
_OAUTH_LOGIN_PATH_RE = re.compile(r'^/accounts/(google|github|slack)/login/?$')
_UTM_MAX_LEN = 255
_REFERRER_MAX_LEN = 500
_ALLOWED_SCHEMES = frozenset({'http', 'https'})


def is_oauth_login_path(path):
    """Return True when ``path`` initiates a supported OAuth login flow."""
    return bool(_OAUTH_LOGIN_PATH_RE.match(path or ''))


def _normalize_utm(raw):
    if raw is None:
        return ''
    value = str(raw).strip().lower()
    return value[:_UTM_MAX_LEN]


def _own_host_for_request(request):
    if request is None:
        return ''
    try:
        host = request.get_host()
    except Exception:
        return ''
    return (host or '').split(':')[0].lower()


def visit_referrer_without_meta_ids(raw):
    """Keep campaign referrer reports free of separate Meta identifiers."""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return ""
    safe_params = []
    for field in parts.query.split("&"):
        key = unquote_plus(field.partition("=")[0]).lower()
        if key not in {"fbclid", "fbc", "_fbc", "fbp", "_fbp"}:
            safe_params.append(field)
    return parts._replace(query="&".join(safe_params)).geturl()


def sanitize_external_referrer(raw, own_host=''):
    """Return ``(clean_url, host, source)`` for an external HTTP(S) referrer.

    Drops credentials, query string, and fragment so sensitive tokens in
    referrer URLs are never persisted. Returns empty strings and ``direct``
    for missing, malformed, non-HTTP(S), or same-origin URLs.
    """
    value = str(raw or '').strip()
    if not value:
        return '', '', ReferrerSource.DIRECT.value

    try:
        parsed = urlparse(value)
    except (ValueError, TypeError):
        return '', '', ReferrerSource.DIRECT.value

    scheme = (parsed.scheme or '').lower()
    host = (parsed.hostname or '').lower()
    if scheme not in _ALLOWED_SCHEMES or not host:
        return '', '', ReferrerSource.DIRECT.value
    if own_host and host == own_host.lower():
        return '', '', ReferrerSource.DIRECT.value

    path = parsed.path or ''
    clean_url = f'{scheme}://{host}{path}'[:_REFERRER_MAX_LEN]
    return clean_url, host[:_UTM_MAX_LEN], normalize_referrer(host)


def referrer_host_and_source(raw, own_host=''):
    """Extract ``(host, source)`` from a stored referrer URL or bare host."""
    value = str(raw or '').strip()
    if not value:
        return '', ReferrerSource.DIRECT.value
    if '://' in value:
        _url, host, source = sanitize_external_referrer(value, own_host=own_host)
        return host, source
    host = value.lower().split('/', 1)[0][:_UTM_MAX_LEN]
    if own_host and host == own_host.lower():
        return '', ReferrerSource.DIRECT.value
    return host, normalize_referrer(host)


def _json_body_dict(request):
    content_type = (getattr(request, 'content_type', '') or '').lower()
    if not content_type.startswith('application/json'):
        return {}
    try:
        raw_body = request.body
    except Exception:
        return {}
    if not raw_body:
        return {}
    try:
        payload = json.loads(raw_body)
    except (ValueError, TypeError):
        return {}
    if isinstance(payload, dict):
        return payload
    return {}


def _utms_from_mapping(mapping):
    result = {}
    for key in UTM_KEYS:
        result[key] = _normalize_utm(mapping.get(key, ''))
    return result


def _same_origin_referer_utms(request, own_host):
    meta = getattr(request, 'META', None) or {}
    raw_referer = meta.get('HTTP_REFERER', '') or ''
    if not raw_referer:
        return {}
    try:
        parsed = urlparse(raw_referer)
    except (ValueError, TypeError):
        return {}
    host = (parsed.hostname or '').lower()
    if not host or (own_host and host != own_host):
        return {}
    params = parse_qs(parsed.query)
    result = {}
    for key in UTM_KEYS:
        values = params.get(key)
        if values:
            result[key] = _normalize_utm(values[0])
        else:
            result[key] = ''
    return result


def extract_request_signup_attribution(request):
    """Extract signup-time UTMs and external referrer from an HTTP request."""
    empty = {
        'utm_source': '',
        'utm_medium': '',
        'utm_campaign': '',
        'utm_content': '',
        'utm_term': '',
        'referrer': '',
        'referrer_host': '',
        'referrer_source': ReferrerSource.DIRECT.value,
    }
    if request is None:
        return empty

    own_host = _own_host_for_request(request)
    body = _json_body_dict(request)
    post_data = getattr(request, 'POST', None) or {}
    get_data = getattr(request, 'GET', None) or {}
    meta = getattr(request, 'META', None) or {}
    sources = (
        _utms_from_mapping(body),
        _utms_from_mapping(post_data),
        _utms_from_mapping(get_data),
        _same_origin_referer_utms(request, own_host),
    )
    for key in UTM_KEYS:
        for mapping in sources:
            value = mapping.get(key, '')
            if value:
                empty[key] = value
                break

    referrer_candidates = (
        body.get('referrer', ''),
        post_data.get('referrer', ''),
        get_data.get('referrer', ''),
        meta.get('HTTP_REFERER', ''),
    )
    for candidate in referrer_candidates:
        clean_url, host, source = sanitize_external_referrer(
            candidate,
            own_host=own_host,
        )
        if clean_url:
            empty['referrer'] = clean_url
            empty['referrer_host'] = host
            empty['referrer_source'] = source
            break
    return empty


def _has_any_attribution(data):
    if not isinstance(data, dict):
        return False
    if data.get('referrer'):
        return True
    for key in UTM_KEYS:
        if data.get(key):
            return True
    return False


def stash_oauth_signup_attribution(request):
    """Persist signup attribution in session across an OAuth provider redirect."""
    if request is None or not hasattr(request, 'session'):
        return
    extracted = extract_request_signup_attribution(request)
    if not _has_any_attribution(extracted):
        return
    try:
        request.session[SESSION_OAUTH_SIGNUP_ATTR] = extracted
    except Exception:
        logger.exception('Failed to stash OAuth signup attribution in session')


def consume_oauth_signup_attribution(request):
    """Pop stashed OAuth signup attribution from session, if present."""
    if request is None or not hasattr(request, 'session'):
        return {}
    try:
        data = request.session.pop(SESSION_OAUTH_SIGNUP_ATTR, None)
    except Exception:
        return {}
    if isinstance(data, dict):
        return data
    return {}


def _merge_signup_sources(direct, oauth, user):
    merged = {}
    for key in UTM_KEYS:
        user_val = _normalize_utm(getattr(user, f'signup_{key}', ''))
        merged[key] = direct.get(key) or oauth.get(key) or user_val
    merged['referrer'] = (
        direct.get('referrer')
        or oauth.get('referrer')
        or str(getattr(user, 'signup_referrer', '') or '').strip()[:_REFERRER_MAX_LEN]
    )
    if direct.get('referrer_host'):
        merged['referrer_host'] = direct['referrer_host']
        merged['referrer_source'] = direct['referrer_source']
    elif oauth.get('referrer_host'):
        merged['referrer_host'] = oauth['referrer_host']
        merged['referrer_source'] = oauth['referrer_source']
    elif merged['referrer']:
        host, source = referrer_host_and_source(merged['referrer'])
        merged['referrer_host'] = host
        merged['referrer_source'] = source
    else:
        merged['referrer_host'] = ''
        merged['referrer_source'] = ReferrerSource.DIRECT.value
    return merged


def _touch_has_utm(touch):
    for key in ('source', 'medium', 'campaign', 'content', 'term'):
        if touch.get(key):
            return True
    return False


def _signup_touch_dict(merged, now_iso):
    return {
        'source': merged['utm_source'],
        'medium': merged['utm_medium'],
        'campaign': merged['utm_campaign'],
        'content': merged['utm_content'],
        'term': merged['utm_term'],
        'ts': now_iso,
    }


def resolve_signup_attribution(
    request,
    user,
    first_touch,
    last_touch,
    first_touch_ref,
    last_touch_ref,
):
    """Merge cookie/session attribution with direct signup-time capture."""
    direct = extract_request_signup_attribution(request)
    oauth = consume_oauth_signup_attribution(request)
    merged = _merge_signup_sources(direct, oauth, user)
    now_iso = timezone.now().isoformat()
    signup_touch = _signup_touch_dict(merged, now_iso)
    has_signup_utm = _touch_has_utm(signup_touch)

    if _touch_has_utm(first_touch):
        resolved_first = first_touch
    elif has_signup_utm:
        resolved_first = signup_touch
    else:
        resolved_first = {}

    if has_signup_utm:
        resolved_last = signup_touch
    else:
        resolved_last = last_touch

    signup_ref = {}
    if merged['referrer_host']:
        signup_ref = {
            'host': merged['referrer_host'],
            'source': merged['referrer_source'],
        }

    if first_touch_ref.get('host'):
        resolved_first_ref = first_touch_ref
    else:
        resolved_first_ref = signup_ref

    if signup_ref:
        resolved_last_ref = signup_ref
    else:
        resolved_last_ref = last_touch_ref

    user_fields = _build_user_fields(
        user,
        merged,
        resolved_first,
        resolved_last,
        resolved_first_ref,
        resolved_last_ref,
    )
    return (
        resolved_first,
        resolved_last,
        resolved_first_ref,
        resolved_last_ref,
        user_fields,
    )


def _build_user_fields(
    user,
    merged,
    resolved_first,
    resolved_last,
    resolved_first_ref,
    resolved_last_ref,
):
    utm_map = (
        ('signup_utm_source', 'source'),
        ('signup_utm_medium', 'medium'),
        ('signup_utm_campaign', 'campaign'),
        ('signup_utm_content', 'content'),
        ('signup_utm_term', 'term'),
    )
    updates = {}
    for field_name, touch_key in utm_map:
        existing = getattr(user, field_name, '') or ''
        if existing:
            continue
        candidate = (
            resolved_first.get(touch_key)
            or resolved_last.get(touch_key)
            or ''
        )
        if candidate:
            updates[field_name] = str(candidate)[:_UTM_MAX_LEN]

    if not (getattr(user, 'signup_referrer', '') or ''):
        ref_value = (
            merged.get('referrer')
            or resolved_first_ref.get('host')
            or resolved_last_ref.get('host')
            or ''
        )
        if ref_value:
            updates['signup_referrer'] = str(ref_value)[:_REFERRER_MAX_LEN]
    return updates


def persist_user_signup_attribution(user, updates):
    """Write resolved signup attribution fields onto ``User`` without re-signaling."""
    if not updates or not getattr(user, 'pk', None):
        return
    user_model = get_user_model()
    try:
        user_model.objects.filter(pk=user.pk).update(**updates)
    except DatabaseError:
        logger.exception(
            'Failed to persist signup attribution fields on user_id=%s',
            user.pk,
        )
        return
    for field_name, value in updates.items():
        setattr(user, field_name, value)


__all__ = [
    'SESSION_OAUTH_SIGNUP_ATTR',
    'UTM_KEYS',
    'consume_oauth_signup_attribution',
    'extract_request_signup_attribution',
    'is_oauth_login_path',
    'persist_user_signup_attribution',
    'referrer_host_and_source',
    'resolve_signup_attribution',
    'sanitize_external_referrer',
    'stash_oauth_signup_attribution',
]
