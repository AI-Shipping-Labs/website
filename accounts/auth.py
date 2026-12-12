"""Token authentication decorators for JSON API endpoints.

Reads the ``Authorization: Token <key>`` header, verifies the submitted key
against hashed ``accounts.models.Token`` rows, sets ``request.user`` to the
token's owner, and bumps ``last_used_at``. Returns a JSON 401 (NOT a redirect
to /accounts/login/) when the header is missing or invalid; clients are
scripts that should never be redirected to a browser login page.
"""

from functools import wraps

from django.contrib.auth.decorators import user_passes_test
from django.http import HttpResponseForbidden, JsonResponse
from django.utils import timezone

from accounts.models import MemberAPIKey, Token
from accounts.services.staff_api_throttle import staff_api_slot
from accounts.utils.user_checks import is_authenticated_user, is_staff_user


def _json_auth_error(message, code, details=None):
    body = {"error": message, "code": code}
    if details:
        body["details"] = details
    return JsonResponse(body, status=401)


def record_token_use(token):
    """Update usage without saving unrelated credential fields."""
    token.last_used_at = timezone.now()
    Token.objects.filter(pk=token.pk).update(last_used_at=token.last_used_at)


def _authenticate_request(request, token, *, track_usage=True):
    """Attach the staff token owner and optionally record its use."""
    if track_usage:
        record_token_use(token)

    request.user = token.user
    # Issue #764: stash the token on the request so audit-logging views
    # (e.g. User Management API writes) can attribute the action to the
    # bearer without re-parsing the ``Authorization`` header. Existing
    # views ignore this attribute, so this is a non-breaking addition.
    request.auth_token = token


def token_required(view_func=None, *, structured_errors=False, read_only=False):
    """Require a valid ``Authorization: Token <key>`` header.

    On success: sets ``request.user`` to the token's owner and updates
    ``last_used_at`` via ``update_fields=['last_used_at']`` to avoid touching
    unrelated columns (and to skip the User.save() free-tier branch on every
    API call).

    ``read_only`` skips the usage update and reads throttle settings without
    the database cache, which can delete expired entries on a cache read.

    The token owner must still be staff. Non-staff tokens intentionally return
    the same invalid-token shape as unknown tokens so callers cannot discover
    whether a submitted credential maps to a row.

    ``structured_errors`` is opt-in for new API surfaces that document the
    canonical ``error``/``code`` envelope. The legacy default remains the
    established ``{"error": ...}`` shape used by existing callers.
    """

    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            def auth_error(message, code):
                if structured_errors:
                    return _json_auth_error(message, code)
                return JsonResponse({"error": message}, status=401)

            header = request.headers.get("Authorization", "")
            if not header:
                return auth_error(
                    "Authentication token required",
                    "authentication_required",
                )

            # Accept the literal "Token <key>" prefix. Anything else (e.g.
            # "Bearer", or a key with no scheme) is treated as missing rather
            # than invalid -- the client almost certainly forgot the scheme.
            parts = header.split(" ", 1)
            if len(parts) != 2 or parts[0] != "Token" or not parts[1]:
                return auth_error(
                    "Authentication token required",
                    "authentication_required",
                )

            key = parts[1].strip()
            # Admission is keyed by a one-way digest of the complete submitted
            # credential. This rejects repeated parallel work before the
            # expensive password-hash verifier while retaining no raw secret.
            with staff_api_slot(key, use_config_cache=not read_only) as rejection:
                if rejection is not None:
                    return rejection
                token = Token.authenticate(key)
                if token is None or not is_staff_user(token.user):
                    return auth_error("Invalid token", "invalid_token")
                _authenticate_request(request, token, track_usage=not read_only)
                return view_func(request, *args, **kwargs)

        return wrapper

    if view_func is None:
        return decorator
    return decorator(view_func)


def token_required_any_user(view_func):
    """Require a valid token row but do not require the owner to be staff.

    This is intentionally narrow. Most operator API endpoints use
    ``token_required`` and stay staff-only. A small member-owned API surface can
    use this helper, then apply its own object-level queryset permission gate.
    """

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        header = request.headers.get("Authorization", "")
        if not header:
            return JsonResponse(
                {"error": "Authentication token required"},
                status=401,
            )

        parts = header.split(" ", 1)
        if len(parts) != 2 or parts[0] != "Token" or not parts[1]:
            return JsonResponse(
                {"error": "Authentication token required"},
                status=401,
            )

        key = parts[1].strip()
        token = Token.authenticate(key)
        if token is None or not is_authenticated_user(token.user):
            return JsonResponse({"error": "Invalid token"}, status=401)

        token.last_used_at = timezone.now()
        Token.objects.filter(pk=token.pk).update(last_used_at=token.last_used_at)

        request.user = token.user
        request.auth_token = token
        return view_func(request, *args, **kwargs)

    return wrapper


def staff_session_or_token_required(view_func):
    """Allow EITHER a staff session OR a staff-owned API token.

    Composes ``token_required`` (staff-owned token, JSON 401 on failure)
    with the staff-session gate used by the API-docs routes (browser
    callers redirect to login when anonymous, get a flat 403 when
    authenticated but not staff).

    Dispatch rule:

    - If the request carries an ``Authorization`` header, route the
      caller through ``token_required``. That helper already enforces
      staff-owned tokens (see ``token_required`` lines 55-56) and bumps
      ``last_used_at`` on success. A missing ``Token`` scheme, an
      unknown key, or a non-staff token all surface the existing JSON
      401 shape; we never fall back to the session path because the
      client clearly intended to authenticate as an API caller and
      should not be silently redirected to a browser login page.
    - Otherwise, fall back to the staff-session gate: anonymous callers
      receive a 302 to ``LOGIN_URL`` with ``next=`` (so the browser-only
      UI flow keeps working); authenticated but non-staff callers
      receive a flat 403 (the user IS authenticated, they just lack the
      right role).

    Pick this helper for the OpenAPI spec route, where the same URL must
    serve both Swagger UI's in-browser fetch (staff session, no token)
    and external tooling like Postman or ``openapi-generator`` (token
    header, no session). Prefer ``token_required`` for pure API
    endpoints (no session path) and ``api.utils.token_or_session_required``
    for endpoints that intentionally accept any authenticated session
    plus CSRF (e.g. browser-driven mutations that share a route with
    scripted callers); that helper does NOT require staff on the
    session path, which is the wrong default for the docs surface.
    """
    token_view = token_required(view_func)

    @user_passes_test(is_authenticated_user)
    def _session_view(request, *args, **kwargs):
        if not is_staff_user(request.user):
            return HttpResponseForbidden("Staff access required.")
        return view_func(request, *args, **kwargs)

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if request.headers.get("Authorization"):
            return token_view(request, *args, **kwargs)
        return _session_view(request, *args, **kwargs)

    return wrapper


def _authenticate_member_or_staff(request, raw_key, required_scopes):
    """Authenticate a MemberAPIKey or a staff operator Token for member APIs."""
    member_key = MemberAPIKey.authenticate(raw_key)
    if member_key is not None and is_authenticated_user(member_key.user):
        missing = member_key.missing_scopes(required_scopes)
        if missing:
            return _json_auth_error(
                "Member API key is missing the required scope",
                "insufficient_scope",
                details={"required_scope": missing[0]},
            )
        member_key.mark_used(request)
        request.user = member_key.user
        request.member_api_key = member_key
        request.member_api_scopes = set(member_key.scopes or [])
        return None

    token = Token.authenticate(raw_key)
    if token is not None and is_staff_user(token.user):
        _authenticate_request(request, token)
        request.member_api_scopes = set(MemberAPIKey.SUPPORTED_SCOPES)
        return None

    return _json_auth_error(
        "Invalid member API key",
        "invalid_member_api_key",
    )


def member_api_key_required(*required_scopes):
    """Require a valid MemberAPIKey (with scopes) or a staff operator Token.

    Member keys are scoped: a key that does not carry ``required_scopes`` is
    rejected with ``insufficient_scope``. Staff operator tokens
    (``accounts.Token`` owned by a staff user) are also accepted and granted
    all member API scopes so admins can use their admin API key against user
    API endpoints. Member keys still cannot access staff ``/api/`` routes.
    """

    def decorator(view_func):
        @wraps(view_func)
        def wrapper(request, *args, **kwargs):
            header = request.headers.get("Authorization", "")
            parts = header.split(" ", 1)
            if len(parts) != 2 or parts[0] != "Token" or not parts[1].strip():
                return _json_auth_error(
                    "Member API key required",
                    "member_api_key_required",
                )

            error = _authenticate_member_or_staff(
                request, parts[1].strip(), required_scopes,
            )
            if error is not None:
                return error
            return view_func(request, *args, **kwargs)

        return wrapper

    return decorator
