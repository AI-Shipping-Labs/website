"""Public and token-preview views for config-driven 3-day challenges."""

import json
from urllib.parse import urlencode

from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.cache import patch_cache_control
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET, require_POST

from content.challenges import (
    STATUS_PUBLISHED,
    challenge_preview_path,
    challenge_public_path,
    get_challenge_by_preview_token,
    get_challenge_by_slug,
)
from content.services.challenge_registrations import (
    consume_challenge_registration_rate_limit,
    normalize_challenge_email,
    register_for_challenge,
)

TEMPLATE_NAME = "content/challenge_landing.html"
TRUTHY_FORM_VALUES = frozenset({"1", "true", "on", "yes"})


def _apply_preview_headers(response):
    response["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    response["Referrer-Policy"] = "no-referrer"
    patch_cache_control(response, private=True, no_store=True, max_age=0)
    return response


def _build_landing_context(challenge, *, draft_preview, request, extra=None):
    if draft_preview:
        register_url = reverse(
            "challenge_preview_register",
            kwargs={"preview_token": challenge["preview_token"]},
        )
        page_path = challenge_preview_path(challenge)
    else:
        register_url = reverse(
            "challenge_register",
            kwargs={"slug": challenge["slug"]},
        )
        page_path = challenge_public_path(challenge)

    context = {
        "challenge": challenge,
        "draft_preview": draft_preview,
        "canonical_path": challenge_public_path(challenge),
        "page_path": page_path,
        "register_url": register_url,
        "registered": request.GET.get("registered") == "1",
        "registered_test": request.GET.get("test") == "1",
        "hide_footer_newsletter": True,
    }
    if extra:
        context.update(extra)
    return context


def _render_landing(request, challenge, *, draft_preview, status=200, extra=None):
    context = _build_landing_context(
        challenge,
        draft_preview=draft_preview,
        request=request,
        extra=extra,
    )
    response = render(request, TEMPLATE_NAME, context, status=status)
    if draft_preview:
        return _apply_preview_headers(response)
    return response


def _wants_json(request):
    content_type = (request.content_type or "").lower()
    accept = (request.headers.get("Accept") or "").lower()
    return content_type == "application/json" or "application/json" in accept


def _parse_registration_payload(request):
    if (request.content_type or "").lower() == "application/json":
        try:
            payload = json.loads(request.body)
        except (TypeError, ValueError) as exc:
            raise ValueError("Invalid JSON request body.") from exc
        if not isinstance(payload, dict):
            raise ValueError("Invalid JSON request body.")
        raw_email = str(payload.get("email") or "").strip()
        raw_test = payload.get("is_test")
        is_test = raw_test is True or str(raw_test or "").strip().lower() in TRUTHY_FORM_VALUES
        return raw_email, is_test

    raw_email = (request.POST.get("email") or "").strip()
    raw_test = (request.POST.get("is_test") or "").strip().lower()
    return raw_email, raw_test in TRUTHY_FORM_VALUES


def _error_response(request, challenge, *, draft_preview, message, status, raw_email="", is_test=False):
    if _wants_json(request):
        response = JsonResponse({"error": message}, status=status)
        if draft_preview:
            return _apply_preview_headers(response)
        return response
    return _render_landing(
        request,
        challenge,
        draft_preview=draft_preview,
        status=status,
        extra={
            "registration_error": message,
            "submitted_email": raw_email,
            "submitted_is_test": is_test,
        },
    )


def _landing_path(challenge, *, draft_preview):
    if draft_preview:
        return challenge_preview_path(challenge)
    return challenge_public_path(challenge)


def _success_response(request, challenge, *, draft_preview, result):
    reg_copy = challenge["registration"]
    if _wants_json(request):
        response = JsonResponse({
            "status": "ok",
            "registered": True,
            "marked_as_test": result.marked_as_test,
            "message": reg_copy["success_body"],
        })
        if draft_preview:
            return _apply_preview_headers(response)
        return response

    params = {"registered": "1"}
    if result.marked_as_test:
        params["test"] = "1"
    target_base = _landing_path(challenge, draft_preview=draft_preview)
    redirect_response = HttpResponseRedirect(f"{target_base}?{urlencode(params)}#register")
    if draft_preview:
        return _apply_preview_headers(redirect_response)
    return redirect_response


def _validate_registration_request(request, challenge, *, draft_preview):
    try:
        raw_email, is_test = _parse_registration_payload(request)
    except ValueError as exc:
        return None, False, _error_response(
            request, challenge, draft_preview=draft_preview, message=str(exc), status=400,
        )

    try:
        normalized_email = normalize_challenge_email(raw_email)
    except ValueError as exc:
        return None, False, _error_response(
            request, challenge, draft_preview=draft_preview,
            message=str(exc), status=400, raw_email=raw_email, is_test=is_test,
        )

    if consume_challenge_registration_rate_limit(request, normalized_email, challenge["slug"]):
        return None, False, _error_response(
            request, challenge, draft_preview=draft_preview,
            message="Too many registration attempts. Please try again later.",
            status=429, raw_email=raw_email, is_test=is_test,
        )
    return normalized_email, is_test, None


def _handle_registration(request, challenge, *, draft_preview):
    normalized_email, is_test, error_response = _validate_registration_request(
        request, challenge, draft_preview=draft_preview,
    )
    if error_response is not None:
        return error_response

    staff_caller = bool(getattr(request.user, "is_authenticated", False) and request.user.is_staff)
    result = register_for_challenge(
        normalized_email,
        challenge,
        is_test=is_test,
        allow_existing_test_tag=staff_caller,
    )
    return _success_response(request, challenge, draft_preview=draft_preview, result=result)


@require_GET
@ensure_csrf_cookie
def challenge_detail(request, slug):
    """Render a published challenge landing page; draft challenges return 404."""
    challenge = get_challenge_by_slug(slug)
    if challenge is None or challenge["status"] != STATUS_PUBLISHED:
        raise Http404("Challenge not found")
    return _render_landing(request, challenge, draft_preview=False)


@require_GET
@ensure_csrf_cookie
def challenge_preview(request, preview_token):
    """Render a draft challenge landing page by bearer preview token."""
    challenge = get_challenge_by_preview_token(preview_token)
    if challenge is None:
        raise Http404("Challenge preview not found")
    if challenge["status"] == STATUS_PUBLISHED:
        return _apply_preview_headers(redirect(challenge_public_path(challenge)))
    return _render_landing(request, challenge, draft_preview=True)


@require_POST
def challenge_register(request, slug):
    """Store an email registration for a published challenge."""
    challenge = get_challenge_by_slug(slug)
    if challenge is None or challenge["status"] != STATUS_PUBLISHED:
        raise Http404("Challenge not found")
    return _handle_registration(request, challenge, draft_preview=False)


@require_POST
def challenge_preview_register(request, preview_token):
    """Store an email registration on a draft preview page (supports test signups)."""
    challenge = get_challenge_by_preview_token(preview_token)
    if challenge is None:
        raise Http404("Challenge preview not found")
    return _handle_registration(request, challenge, draft_preview=True)
