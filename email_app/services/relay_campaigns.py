"""Relay campaign queueing, aggregate stats, and transactional delivery."""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import time
import uuid
from dataclasses import replace
from email.utils import parseaddr
from typing import Any

import requests
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from email_app.services.email_buttons import prepare_campaign_body_markdown
from email_app.services.email_classification import get_sender_for_email_type
from email_app.services.relay_campaign_alerts import alert_relay_campaign_failure
from email_app.services.relay_campaign_progress import (  # noqa: F401 - stable import path
    refresh_campaign_relay_stats,
    refresh_campaign_relay_stats_loud,
)
from email_app.services.relay_payload import build_campaign_payload
from integrations.config import get_config

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_TEMPLATE_KEY = "campaign-broadcast"
DEFAULT_CATEGORY = "newsletter"
DEFAULT_TEMPLATE_VERSION = 2
RELAY_CAMPAIGN_TIMEOUT_SECONDS = 30.0
RELAY_CAMPAIGN_API_USER_AGENT = "aishl-website/1.0"
RELAY_CAMPAIGN_GET_MAX_RETRIES = 2
RELAY_CAMPAIGN_GET_BACKOFF_BASE_SECONDS = 0.5
RELAY_CAMPAIGN_RETRYABLE_GET_STATUSES = frozenset({429, 502, 503, 504})
RELAY_CAMPAIGN_AUDIENCE = "aisl"
RELAY_CAMPAIGN_CLIENT = "aisl-website"
RELAY_CAMPAIGN_MEMBER_BATCH_SIZE = 50
RELAY_CONTACT_IMPORT_BATCH_SIZE = 200
RELAY_TEST_CAMPAIGN_MIN_RECIPIENTS = 200
RELAY_TEST_CAMPAIGN_MAX_RECIPIENTS = 500
RELAY_TEST_CAMPAIGN_ALLOWED_DOMAINS = frozenset({
    "aishippinglabs.com", "datatalks.club", "dtcdev.click",
})
RELAY_TEST_CAMPAIGN_RESERVED_SUFFIXES = (".test", ".example", ".invalid", ".localhost")


class RelayCampaignError(Exception):
    """Base exception for Relay campaign delivery issues."""


class RelayCampaignDeliveryRejected(RelayCampaignError):
    """Definitive rejection by Relay (e.g. contact suppressed, opt-out, bad request)."""

    def __init__(self, message: str, *, status_code: int = 409, reason: str = ""):
        self.status_code = status_code
        self.reason = reason
        super().__init__(message)


class RelayCampaignDeliveryAmbiguous(RelayCampaignError):
    """Indeterminate transport outcome (e.g. 5xx, timeout, dropped connection)."""

    def __init__(self, message: str, *, status_code: int | None = None):
        self.status_code = status_code
        super().__init__(message)


class RelayCampaignConfigError(RelayCampaignError):
    """Missing or invalid Relay configuration."""


class RelayCampaignApiError(RelayCampaignError):
    """Relay campaign API failed or returned an invalid response."""

    def __init__(self, message: str, *, status_code: int | None = None):
        self.status_code = status_code
        super().__init__(message)


class RelayCampaignEdgeBlocked(RelayCampaignApiError):
    """The edge (CDN/WAF) refused the call with a non-Relay 403 page.

    Relay answers its own rejections with JSON. An HTML 403 means the request
    never reached Relay, so nothing was accepted and the send is retryable.
    """

    def __init__(self, message: str, *, status_code: int = 403):
        super().__init__(message, status_code=status_code)


class RelayProofRejected(RelayCampaignApiError):
    """A guard refused the internal bulk proof before any Relay write."""


class RelayProofKeyUsed(RelayCampaignApiError):
    """Relay already holds a campaign for this proof key."""


def get_relay_base_url() -> str:
    url = get_config("RELAY_BASE_URL", getattr(settings, "RELAY_BASE_URL", ""))
    if not url:
        cb_conf = getattr(settings, "COMMUNITY_BASE", {})
        url = cb_conf.get("RELAY_BASE_URL", "")
    return (url or "").strip().rstrip("/")


def get_relay_api_key() -> str:
    key = get_config("RELAY_API_KEY", getattr(settings, "RELAY_API_KEY", ""))
    if not key:
        cb_conf = getattr(settings, "COMMUNITY_BASE", {})
        key = cb_conf.get("RELAY_API_KEY", "")
    return (key or "").strip()


def get_relay_template_key() -> str:
    key = get_config("RELAY_CAMPAIGN_TEMPLATE_KEY", DEFAULT_TEMPLATE_KEY)
    return (key or DEFAULT_TEMPLATE_KEY).strip()


def get_relay_from_email() -> str:
    """Resolve the campaign's configured mailbox to its registered Relay ID."""
    sender = get_sender_for_email_type("campaign")
    _name, address = parseaddr(sender)
    return (address or sender).strip().split("@", 1)[0].lower()


def build_relay_unsubscribe_headers(unsubscribe_url: str | None) -> dict[str, str]:
    if not unsubscribe_url:
        return {}
    parts = [f"<{unsubscribe_url}>"]
    mailto = get_config("RELAY_UNSUBSCRIBE_EMAIL", "").strip()
    if mailto:
        parts.append(f"<mailto:{mailto}>")
    return {
        "List-Unsubscribe": ", ".join(parts),
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }


def send_campaign_delivery_to_relay(
    recipient_email: str,
    subject: str,
    body_markdown: str,
    *,
    idempotency_key: str,
    unsubscribe_url: str | None = None,
    verify_email_url: str | None = None,
    footer_note: str | None = None,
    metadata: dict[str, Any] | None = None,
    category: str = DEFAULT_CATEGORY,
    template_version: int = DEFAULT_TEMPLATE_VERSION,
    dry_run: bool | None = None,
    session: Any = None,
    timeout: float | None = None,
    cc: list[str] | None = None,
    bcc: list[str] | None = None,
) -> str:
    """Send one rendered campaign email via Relay transactional send API.

    Returns the Relay message_id string.
    Raises RelayCampaignDeliveryRejected or RelayCampaignDeliveryAmbiguous on error.
    """
    base_url = get_relay_base_url()
    api_key = get_relay_api_key()
    if not base_url or not api_key:
        raise RelayCampaignConfigError("RELAY_BASE_URL and RELAY_API_KEY must be configured")

    template_key = get_relay_template_key()
    headers = build_relay_unsubscribe_headers(unsubscribe_url)

    if dry_run is None:
        dry_run = bool(get_config("RELAY_TRANSACTIONAL_DRY_RUN", False))

    payload = build_campaign_payload(
        recipient_email, template_key, template_version, idempotency_key, category,
        context={
            "subject": subject,
            "body_markdown": prepare_campaign_body_markdown(body_markdown),
            "footer_note": footer_note or "",
            "verify_email_url": verify_email_url or "",
            "unsubscribe_url": unsubscribe_url or "",
        },
        options={
            "headers": headers, "metadata": metadata,
            "cc": cc, "bcc": bcc, "from_email": get_relay_from_email(),
            "dry_run": dry_run,
        },
    )

    http_client = session or requests.Session()
    req_headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    request_timeout = timeout or get_config("RELAY_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_SECONDS)
    try:
        request_timeout = float(request_timeout)
    except (TypeError, ValueError):
        request_timeout = DEFAULT_TIMEOUT_SECONDS

    send_url = f"{base_url}/api/transactional/send"
    try:
        response = http_client.request(
            "POST",
            send_url,
            json=payload,
            headers=req_headers,
            timeout=request_timeout,
        )
    except requests.exceptions.Timeout as exc:
        raise RelayCampaignDeliveryAmbiguous(
            f"Relay request timed out after {request_timeout}s: {exc}"
        ) from exc
    except requests.exceptions.RequestException as exc:
        raise RelayCampaignDeliveryAmbiguous(
            f"Relay network connection failed: {exc}"
        ) from exc

    if response.status_code in (200, 202):
        try:
            data = response.json()
        except Exception as exc:
            raise RelayCampaignDeliveryAmbiguous(
                f"Relay returned 200/202 with non-JSON content: {exc}"
            ) from exc

        msg_obj = data.get("message") or {}
        raw_id = msg_obj.get("id")
        if raw_id is not None:
            return str(raw_id)
        if dry_run:
            return f"relay-dry-run-{idempotency_key}"
        raise RelayCampaignDeliveryAmbiguous("Relay send succeeded but returned no message ID")

    if response.status_code == 409:
        try:
            err_data = response.json()
        except Exception:
            err_data = {}
        err_obj = err_data.get("error") or {}
        reason = err_obj.get("reason") or err_obj.get("code") or "suppressed"
        raise RelayCampaignDeliveryRejected(
            f"Relay suppressed send: {reason}",
            status_code=409,
            reason=str(reason),
        )

    if response.status_code in (400, 422):
        try:
            err_data = response.json()
        except Exception:
            err_data = response.text[:200]
        raise RelayCampaignDeliveryRejected(
            f"Relay rejected payload (HTTP {response.status_code}): {err_data}",
            status_code=response.status_code,
        )

    if response.status_code == 403 and _is_edge_html_page(response):
        raise RelayCampaignEdgeBlocked(
            "Relay edge returned an HTML 403; request never reached Relay",
        )

    # 408, 425, 429, 500, 502, 503, 504 or any other unexpected code
    raise RelayCampaignDeliveryAmbiguous(
        f"Relay returned HTTP {response.status_code}: {getattr(response, 'text', '')[:200]}",
        status_code=response.status_code,
    )


def _is_edge_html_page(response) -> bool:
    """True when a response is an edge error page instead of a Relay JSON body."""
    content_type = str((getattr(response, "headers", None) or {}).get("Content-Type", ""))
    if "json" in content_type.lower():
        return False
    try:
        response.json()
    except Exception:
        return True
    return False


def _response_diagnostic_summary(response) -> tuple[bool, str]:
    """Return ``(is_edge_html_403, safe_detail)`` for non-2xx Relay API calls."""
    headers = getattr(response, "headers", None)
    if not isinstance(headers, dict) and hasattr(headers, "get"):
        pass
    content_type = headers.get("Content-Type", "") if headers is not None else ""
    if not isinstance(content_type, str):
        content_type = ""
    server = headers.get("Server", "") if headers is not None else ""
    if not isinstance(server, str):
        server = ""
    cf_id = headers.get("x-amz-cf-id", "") if headers is not None else ""
    if not isinstance(cf_id, str):
        cf_id = ""
    is_edge_403 = response.status_code == 403 and _is_edge_html_page(response)
    raw_text = getattr(response, "text", "")
    snippet = ""
    if isinstance(raw_text, str) and raw_text.strip():
        snippet = re.sub(r"\s+", " ", raw_text[:200]).strip()
    parts = []
    if is_edge_403:
        parts.append("edge_blocked=true")
    if content_type:
        parts.append(f"content_type={content_type}")
    if server:
        parts.append(f"server={server}")
    if cf_id:
        parts.append(f"cf_id={cf_id}")
    if snippet:
        parts.append(f"body={snippet!r}")
    return is_edge_403, ", ".join(parts)


def _is_retryable_campaign_api_response(method: str, response) -> bool:
    """Retry only idempotent GET calls on transient edge-403 or 429/5xx."""
    if method.upper() != "GET":
        return False
    if response.status_code in RELAY_CAMPAIGN_RETRYABLE_GET_STATUSES:
        return True
    return response.status_code == 403 and _is_edge_html_page(response)


def _campaign_api_retry_delay(attempt: int, response) -> float:
    headers = getattr(response, "headers", None)
    retry_after = headers.get("Retry-After", "") if headers is not None else ""
    if isinstance(retry_after, str) and retry_after.strip().isdigit():
        return min(max(float(retry_after.strip()), 0.1), 5.0)
    return RELAY_CAMPAIGN_GET_BACKOFF_BASE_SECONDS * (2 ** attempt)


def _campaign_api_request(
    method, path, *, payload=None, params=None, session=None, allow_not_found=False,
):
    """Call Relay's campaign API and fail without a provider fallback."""
    base_url = get_relay_base_url()
    api_key = get_relay_api_key()
    if not base_url or not api_key:
        raise RelayCampaignConfigError("RELAY_BASE_URL and RELAY_API_KEY must be configured")
    timeout = get_config("RELAY_TIMEOUT_SECONDS", RELAY_CAMPAIGN_TIMEOUT_SECONDS)
    try:
        timeout = float(timeout)
    except (TypeError, ValueError):
        timeout = RELAY_CAMPAIGN_TIMEOUT_SECONDS
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
        "User-Agent": RELAY_CAMPAIGN_API_USER_AGENT,
    }
    if payload is not None:
        headers["Content-Type"] = "application/json"
    client = session or requests.Session()
    max_attempts = 1
    if method.upper() == "GET":
        max_attempts = 1 + RELAY_CAMPAIGN_GET_MAX_RETRIES
    response = None
    for attempt in range(max_attempts):
        try:
            response = client.request(
                method,
                f"{base_url}{path}",
                json=payload,
                params=params,
                headers=headers,
                timeout=timeout,
            )
        except requests.RequestException as exc:
            raise RelayCampaignApiError(
                f"Relay campaign API {method} {path} timed out or was unavailable: {type(exc).__name__}"
            ) from exc
        if allow_not_found and response.status_code == 404:
            return None
        if 200 <= response.status_code < 300:
            break
        if attempt + 1 < max_attempts and _is_retryable_campaign_api_response(method, response):
            is_edge, detail = _response_diagnostic_summary(response)
            logger.warning(
                "Retrying Relay campaign API %s %s after HTTP %s (attempt %s/%s): %s",
                method, path, response.status_code, attempt + 1, max_attempts, detail,
            )
            time.sleep(_campaign_api_retry_delay(attempt, response))
            continue
        is_edge, detail = _response_diagnostic_summary(response)
        logger.warning(
            "Relay campaign API %s %s failed with HTTP %s: %s",
            method, path, response.status_code, detail,
        )
        suffix = ""
        if detail:
            suffix = f" ({detail})"
        if is_edge:
            raise RelayCampaignEdgeBlocked(
                f"Relay campaign API {method} {path} hit an edge HTML 403{suffix}",
                status_code=403,
            )
        raise RelayCampaignApiError(
            f"Relay campaign API {method} {path} returned HTTP {response.status_code}{suffix}",
            status_code=response.status_code,
        )
    try:
        return response.json()
    except (TypeError, ValueError) as exc:
        raise RelayCampaignApiError(
            f"Relay campaign API {method} {path} returned invalid JSON"
        ) from exc


def _member_batches(members):
    for offset in range(0, len(members), RELAY_CAMPAIGN_MEMBER_BATCH_SIZE):
        yield members[offset:offset + RELAY_CAMPAIGN_MEMBER_BATCH_SIZE]


def validate_native_campaign_recipient_counts(
    expected_count,
    recipient_count,
    skipped_count,
    *,
    stage,
    max_skipped=0,
):
    valid_ints = (
        isinstance(recipient_count, int)
        and not isinstance(recipient_count, bool)
        and isinstance(skipped_count, int)
        and not isinstance(skipped_count, bool)
    )
    if not valid_ints or skipped_count < 0 or skipped_count > max_skipped:
        raise RelayCampaignApiError(
            f"Relay campaign {stage} recipient count mismatch: expected {expected_count}, "
            f"Relay reported {recipient_count!r} recipients and {skipped_count!r} skipped."
        )
    if recipient_count + skipped_count != expected_count or (expected_count > 0 and recipient_count <= 0):
        raise RelayCampaignApiError(
            f"Relay campaign {stage} recipient count mismatch: expected {expected_count}, "
            f"Relay reported {recipient_count!r} recipients and {skipped_count!r} skipped."
        )


def _confirmed_delivery_ids_for_queued_campaign(key, scope, expected_delivery_ids, *, session):
    response = _campaign_api_request(
        "GET",
        f"/api/campaigns/{key}/recipients",
        params=scope,
        session=session,
    )
    recipients = response.get("recipients")
    if not isinstance(recipients, list):
        raise RelayCampaignApiError("Relay campaign recipients response omitted recipients")
    confirmed = {
        str(recipient.get("client_recipient_key"))
        for recipient in recipients
        if isinstance(recipient, dict)
        and recipient.get("client_recipient_key")
        and recipient.get("status") not in {"skipped", "failed", "cancelled"}
    }
    expected = {str(delivery_id) for delivery_id in expected_delivery_ids}
    matched = expected & confirmed
    if matched != expected:
        missing = len(expected - matched)
        raise RelayCampaignApiError(
            f"Relay queued campaign recovery could not confirm {missing} local recipients."
        )
    return [delivery_id for delivery_id in expected_delivery_ids if str(delivery_id) in matched]


def _import_verified_contact_batch(batch, scope, *, session=None):
    """Mark up to 200 contacts verified via Relay's bulk import endpoint."""
    contacts = [
        {"email": address, "verified": True, "status": "subscribed"}
        for address in batch
    ]
    delays = (1, 2, 4)
    for attempt in range(len(delays) + 1):
        try:
            return _campaign_api_request(
                "POST",
                "/api/contacts/imports",
                payload=scope | {"contacts": contacts},
                session=session,
            )
        except RelayCampaignEdgeBlocked:
            if attempt >= len(delays):
                raise
            time.sleep(delays[attempt])
        except RelayCampaignApiError as exc:
            if exc.status_code == 429 and attempt < len(delays):
                time.sleep(delays[attempt])
                continue
            raise
    return {}


def _mark_campaign_contacts_verified(emails, scope, *, session=None):
    """Mirror ``email_verified`` onto Relay contacts via bulk import (<=200/call).

    Returns the set of lowercase emails that Relay rejected in ``errors`` so
    preflight/queue can account for real suppressions without tripping WAF
    rate limits on large campaigns.
    """
    suppressed_emails = set()
    max_suppressed = max(10, len(emails) // 10)
    for offset in range(0, len(emails), RELAY_CONTACT_IMPORT_BATCH_SIZE):
        batch = emails[offset:offset + RELAY_CONTACT_IMPORT_BATCH_SIZE]
        try:
            response = _import_verified_contact_batch(batch, scope, session=session)
        except RelayCampaignError as exc:
            raise RelayCampaignApiError(
                "Relay could not mark every verified campaign contact verified; "
                f"nothing was queued. ({exc})"
            ) from exc
        for item in response.get("errors") or []:
            address = str((item or {}).get("email") or "").strip().lower()
            if address:
                suppressed_emails.add(address)
        if len(suppressed_emails) > max_suppressed or (emails and len(suppressed_emails) >= len(emails)):
            raise RelayCampaignApiError(
                "Relay could not mark every verified campaign contact verified; "
                f"nothing was queued. ({len(suppressed_emails)} contacts rejected)"
            )
    return suppressed_emails


def _replace_native_members(list_key, scope, list_defaults, members, session):
    list_path = f"/api/recipient-lists/{list_key}/members/reconcile"
    _campaign_api_request(
        "POST",
        list_path,
        payload=scope | {
            "list": list_defaults,
            "members": [],
            "remove_absent": True,
        },
        session=session,
    )
    bulk_upsert_path = f"/api/recipient-lists/{list_key}/members/bulk-upsert"
    for member_batch in _member_batches(members):
        _campaign_api_request(
            "POST",
            bulk_upsert_path,
            payload=scope | {
                "list": list_defaults,
                "members": member_batch,
            },
            session=session,
        )


def _native_members(campaign, deliveries):
    from email_app.services.campaign_message import prepare_campaign_message
    from email_app.services.campaign_repermission import (
        REPERMISSION_EMAIL_TYPE,
        confirmation_url_for_user,
    )

    members = []
    verified_emails = []
    included_delivery_ids = []
    source_deliveries = deliveries.select_related("user").order_by("recipient_user_pk")
    for delivery in source_deliveries:
        user = delivery.user
        if user is None or not user.is_active or user.unsubscribed:
            continue
        if user.bounce_state == user.BounceState.PERMANENT:
            continue
        monitored = campaign.audience_verification == "unverified_only"
        if monitored and user.email_verified:
            continue
        if not monitored and campaign.audience_verification == "verified_only" and not user.email_verified:
            continue
        email_type = "campaign"
        if monitored:
            email_type = REPERMISSION_EMAIL_TYPE
        prepared = prepare_campaign_message(
            user,
            campaign.subject,
            campaign.body,
            email_type=email_type,
        )
        if prepared.skip_reason:
            continue
        if monitored:
            verification_url = confirmation_url_for_user(user)
            prepared = replace(prepared, verify_email_url=verification_url)
        members.append({
            "source_object_key": f"website-user-{delivery.recipient_user_pk}",
            "email": delivery.recipient_email,
            "metadata": {
                "relay_campaign_context": {
                    "verify_email_url": prepared.verify_email_url,
                    "client_recipient_key": str(delivery.pk),
                },
            },
            "subscribe_if_missing": True,
        })
        included_delivery_ids.append(delivery.pk)
        if user.email_verified:
            verified_emails.append(delivery.recipient_email)

    return members, verified_emails, included_delivery_ids


def queue_native_campaign(campaign, deliveries, *, external_key=None, session=None):
    """Reconcile one immutable website snapshot and queue it as a Relay campaign.

    ``deliveries`` may be the full campaign snapshot or one monitored wave.
    Per-recipient verification links travel as private Relay list metadata and
    are copied into Relay's immutable campaign-recipient context at queue time.
    """
    from email_app.services.campaign_repermission import REPERMISSION_COPY, VERIFY_DEADLINE_CTA
    from email_app.services.wave_upload import deadline_members, sync_wave_members

    key = external_key or f"aishl-campaign-{campaign.pk}"
    list_key = key
    deadline_wave = campaign.audience_verification == "unverified_only" and campaign.verify_deadline_days
    if deadline_wave:
        members, verified_emails, included_delivery_ids = deadline_members(campaign, deliveries)
    else:
        members, verified_emails, included_delivery_ids = _native_members(campaign, deliveries)

    if session is None:
        session = requests.Session()
    scope = {"audience": RELAY_CAMPAIGN_AUDIENCE, "client": RELAY_CAMPAIGN_CLIENT}
    existing = _campaign_api_request(
        "GET",
        f"/api/campaigns/{key}",
        params=scope,
        session=session,
        allow_not_found=True,
    )
    if existing and isinstance(existing.get("campaign"), dict):
        native = existing["campaign"]
        if native.get("status") in {"queued", "snapshotting", "sending", "sent"}:
            confirmed_ids = _confirmed_delivery_ids_for_queued_campaign(
                key, scope, included_delivery_ids, session=session,
            )
            return {
                "campaign": native,
                "queued": True,
                "already_queued": True,
                "recipient_count": native.get("recipient_count"),
                "skipped_count": native.get("skipped_count"),
                "included_delivery_ids": confirmed_ids,
            }
        if native.get("status") != "draft":
            raise RelayCampaignApiError(
                f"Relay campaign {key} is in terminal state {native.get('status')!r}; refusing send."
            )
    list_defaults = {
        "type": "custom",
        "name": f"AISHL campaign {campaign.pk} snapshot",
    }
    if deadline_wave:
        sync_wave_members(key, scope, list_defaults, members, session)
    else:
        _replace_native_members(list_key, scope, list_defaults, members, session)
    suppressed_emails = _mark_campaign_contacts_verified(
        verified_emails, scope, session=session,
    )
    # Bulk contact import does not report already-unsubscribed/suppressed Relay
    # contacts in ``errors``, so Relay's recount/queue can legitimately skip a
    # small share (up to 10%, min 10) while still accounting for every member.
    allowed_skipped = max(
        len(suppressed_emails),
        max(10, len(included_delivery_ids) // 10),
    )
    campaign_payload = scope | {
        "subject": campaign.subject,
        "preview_text": "",
        "template_key": get_relay_template_key(),
        "template_version": DEFAULT_TEMPLATE_VERSION,
        "context": {
            "subject": campaign.subject,
            "body_markdown": prepare_campaign_body_markdown(campaign.body),
            "footer_note": (
                VERIFY_DEADLINE_CTA
                if campaign.verify_deadline_days
                else REPERMISSION_COPY
                if campaign.audience_verification == "unverified_only"
                else ""
            ),
            "verify_email_url": "",
            "unsubscribe_url": "",
        },
        "sender_id": get_relay_from_email(),
        "recipient_list_key": list_key,
        "allow_unverified": campaign.audience_verification != "verified_only",
        "metadata": {"website_campaign_id": campaign.pk},
    }
    _campaign_api_request(
        "PUT",
        f"/api/campaigns/{key}",
        payload=campaign_payload,
        session=session,
    )
    recount = _campaign_api_request(
        "POST",
        f"/api/campaigns/{key}/recount",
        payload=scope,
        session=session,
    )
    validate_native_campaign_recipient_counts(
        len(included_delivery_ids),
        recount.get("recipient_count"),
        recount.get("skipped_count"),
        stage="preflight",
        max_skipped=allowed_skipped,
    )
    queued = _campaign_api_request(
        "POST",
        f"/api/campaigns/{key}/queue",
        payload=scope,
        session=session,
    )
    validate_native_campaign_recipient_counts(
        len(included_delivery_ids),
        queued.get("recipient_count"),
        queued.get("skipped_count"),
        stage="queue",
        max_skipped=allowed_skipped,
    )
    queued["included_delivery_ids"] = included_delivery_ids
    queued["suppressed_emails"] = sorted(suppressed_emails)
    queued["allowed_skipped_count"] = allowed_skipped
    return queued


def _configured_test_campaign_recipients():
    raw = get_config("CAMPAIGN_TEST_RECIPIENTS", "")
    if not isinstance(raw, str):
        raise RelayProofRejected("CAMPAIGN_TEST_RECIPIENTS must be a delimited address list.")
    recipients = []
    seen = set()
    for item in re.split(r"[,;\s]+", raw.strip()):
        if not item:
            continue
        address = item.strip().lower()
        try:
            validate_email(address)
        except ValidationError as exc:
            raise RelayProofRejected(
                "CAMPAIGN_TEST_RECIPIENTS contains an invalid address; no addresses were sent."
            ) from exc
        if address in seen:
            continue
        domain = address.rsplit("@", 1)[1]
        is_reserved_test_domain = any(
            domain == suffix[1:] or domain.endswith(suffix)
            for suffix in RELAY_TEST_CAMPAIGN_RESERVED_SUFFIXES
        )
        is_internal_domain = domain in RELAY_TEST_CAMPAIGN_ALLOWED_DOMAINS or any(
            domain.endswith(f".{allowed_domain}")
            for allowed_domain in RELAY_TEST_CAMPAIGN_ALLOWED_DOMAINS
        )
        if not is_internal_domain and not is_reserved_test_domain:
            raise RelayProofRejected(
                "CAMPAIGN_TEST_RECIPIENTS contains a domain outside the internal/test allowlist."
            )
        recipients.append(address)
        seen.add(address)
    if not RELAY_TEST_CAMPAIGN_MIN_RECIPIENTS <= len(recipients) <= RELAY_TEST_CAMPAIGN_MAX_RECIPIENTS:
        raise RelayProofRejected(
            "Native Relay test campaigns require 200–500 unique addresses from the internal/test allowlist."
        )
    return recipients


def native_test_campaign_key_match(campaign_id, campaign_key):
    """Match the exact proof key shape for one campaign, or return None."""
    return re.fullmatch(
        rf"aishl-test-{campaign_id}-([0-9a-f]{{32}})-([0-9a-f]{{32}})",
        campaign_key,
    )


def preview_native_test_campaign(campaign, *, campaign_key=None):
    """Validate and summarize a configured bulk test without contacting Relay."""
    recipients = _configured_test_campaign_recipients()
    digest = hashlib.sha256("\n".join(sorted(recipients)).encode()).hexdigest()
    nonce = uuid.uuid4().hex
    signature_payload = f"{campaign.pk}:{len(recipients)}:{digest}:{nonce}"
    signature = hmac.new(
        str(settings.SECRET_KEY).encode(), signature_payload.encode(), hashlib.sha256,
    ).hexdigest()[:32]
    expected_key = f"aishl-test-{campaign.pk}-{nonce}-{signature}"
    if campaign_key is None:
        key = expected_key
    else:
        match = native_test_campaign_key_match(campaign.pk, campaign_key)
        if match is None:
            raise RelayProofRejected("Test campaign key is invalid or belongs to another campaign.")
        nonce = match.group(1)
        signature_payload = f"{campaign.pk}:{len(recipients)}:{digest}:{nonce}"
        expected_signature = hmac.new(
            str(settings.SECRET_KEY).encode(), signature_payload.encode(), hashlib.sha256,
        ).hexdigest()[:32]
        if not hmac.compare_digest(match.group(2), expected_signature):
            raise RelayProofRejected(
                "Configured test recipients changed after preflight; run dry-run again."
            )
        key = campaign_key
    domain_counts = {}
    for address in recipients:
        domain = address.rsplit("@", 1)[1]
        domain_counts[domain] = domain_counts.get(domain, 0) + 1
    return {
        "campaign_key": key,
        "recipient_count": len(recipients),
        "domain_counts": domain_counts,
        "recipient_digest": digest,
        "_recipients": recipients,
    }


def _verify_proof_contacts(recipients, scope, *, session=None):
    """Mark the proof list members verified at Relay, failing closed.

    The dispatch-time suppression recheck skips unverified contacts even when
    the campaign was queued with ``allow_unverified``, so the proof marks each
    contact verified through the contacts upsert endpoint before queueing. Any
    failed verification aborts the queue: a partially verified list would
    silently send to only part of the reviewed list.
    """
    for address in recipients:
        try:
            _campaign_api_request(
                "POST",
                "/api/contacts",
                payload=scope | {
                    "email": address,
                    "verified": True,
                    "status": "subscribed",
                },
                session=session,
            )
        except RelayCampaignError as exc:
            raise RelayProofRejected(
                "Relay could not mark every proof contact verified; the queue was "
                "aborted and no campaign was queued. Check the Relay API and run "
                "dry-run again."
            ) from exc


def queue_native_test_campaign(campaign, *, campaign_key=None, session=None):
    """Queue a test-only Relay campaign from an exact configured address list.

    This deliberately does not call the website campaign audience resolver or
    create local CampaignDelivery rows. It is reachable only through the
    explicit management command and the staff API
    ``POST /api/campaigns/<id>/relay-proof/confirm``, both of which need a
    reviewed dry-run key, and it cannot fall back to an audience/list key.

    The list members are also marked verified at Relay: the dispatch worker's
    suppression recheck ignores ``allow_unverified`` and skips unverified
    contacts, so an unverified proof list would silently send to nobody.
    """
    plan = preview_native_test_campaign(campaign, campaign_key=campaign_key)
    recipients = plan["_recipients"]
    key = plan["campaign_key"]
    if session is None:
        session = requests.Session()
    scope = {"audience": RELAY_CAMPAIGN_AUDIENCE, "client": RELAY_CAMPAIGN_CLIENT}
    list_defaults = {"type": "custom", "name": f"AISHL test campaign {campaign.pk}"}
    list_key = key
    try:
        existing = _campaign_api_request(
            "GET",
            f"/api/campaigns/{key}",
            params=scope,
            session=session,
            allow_not_found=True,
        )
        if existing:
            raise RelayProofKeyUsed(
                "This preflight key has already been used; run dry-run to create a new key."
            )
        _campaign_api_request(
            "POST",
            f"/api/recipient-lists/{list_key}/members/reconcile",
            payload=scope | {"list": list_defaults, "members": [], "remove_absent": True},
            session=session,
        )
        bulk_path = f"/api/recipient-lists/{list_key}/members/bulk-upsert"
        members = []
        for index, address in enumerate(recipients, start=1):
            members.append({
                "source_object_key": f"aishl-test-recipient-{index:03d}",
                "email": address,
                "status": "active",
                "subscribe_if_missing": True,
                "metadata": {
                    "relay_campaign_context": {
                        "verify_email_url": "",
                        "client_recipient_key": f"test-{index:03d}",
                    },
                },
            })
        for member_batch in _member_batches(members):
            _campaign_api_request(
                "POST",
                bulk_path,
                payload=scope | {"list": list_defaults, "members": member_batch},
                session=session,
            )
        _verify_proof_contacts(recipients, scope, session=session)
        payload = scope | {
            "subject": f"[TEST] {campaign.subject}",
            "preview_text": "AISHL Relay tracking test",
            "template_key": get_relay_template_key(),
            "template_version": DEFAULT_TEMPLATE_VERSION,
            "context": {
                "subject": f"[TEST] {campaign.subject}",
                "body_markdown": prepare_campaign_body_markdown(campaign.body),
                "footer_note": "Test-only Relay campaign tracking check.",
                "verify_email_url": "",
                "unsubscribe_url": "",
            },
            "sender_id": get_relay_from_email(),
            "recipient_list_key": list_key,
            "allow_unverified": True,
            "metadata": {"website_campaign_id": campaign.pk, "is_test_campaign": True},
        }
        _campaign_api_request("PUT", f"/api/campaigns/{key}", payload=payload, session=session)
        recount = _campaign_api_request(
            "POST", f"/api/campaigns/{key}/recount", payload=scope, session=session,
        )
        validate_native_campaign_recipient_counts(
            len(recipients), recount.get("recipient_count"), recount.get("skipped_count"),
            stage="test preflight",
        )
        queued = _campaign_api_request(
            "POST", f"/api/campaigns/{key}/queue", payload=scope, session=session,
        )
        validate_native_campaign_recipient_counts(
            len(recipients), queued.get("recipient_count"), queued.get("skipped_count"),
            stage="test queue",
        )
        return {
            "campaign_key": key,
            "recipient_list_key": list_key,
            "recipient_count": len(recipients),
            "domain_counts": plan["domain_counts"],
            "queued": True,
        }
    except Exception as exc:
        alert_relay_campaign_failure(campaign, "test campaign queue", exc)
        raise


def get_native_campaign_stats(external_key, *, session=None, allow_not_found=False):
    """Read aggregate campaign metrics from Relay, failing on any API error.

    With ``allow_not_found`` a Relay 404 returns ``None`` instead of raising.
    """
    from urllib.parse import urlencode

    query = urlencode({"audience": RELAY_CAMPAIGN_AUDIENCE, "client": RELAY_CAMPAIGN_CLIENT})
    response = _campaign_api_request(
        "GET",
        f"/api/campaigns/{external_key}?{query}",
        session=session,
        allow_not_found=allow_not_found,
    )
    if response is None:
        return None
    campaign = response.get("campaign")
    if not isinstance(campaign, dict):
        raise RelayCampaignApiError("Relay campaign stats response did not contain a campaign")
    required = (
        "sent_count", "delivered_count", "unique_open_count", "open_count",
        "unique_click_count", "click_count", "unsubscribe_count", "bounce_count",
        "complaint_count",
    )
    if any(not isinstance(campaign.get(field), int) for field in required):
        raise RelayCampaignApiError("Relay campaign stats response omitted aggregate metrics")
    if not isinstance(campaign.get("pending_count"), int):
        recipient_count = campaign.get("recipient_count") or 0
        sent_count = campaign.get("sent_count") or 0
        skipped_count = campaign.get("skipped_count") or 0
        campaign["pending_count"] = max(recipient_count - sent_count - skipped_count, 0)
    return campaign


def submit_native_campaign(
    *,
    external_key: str,
    subject: str,
    template_key: str,
    recipients: list[dict],
    context: dict | None = None,
    sender_id: str | None = None,
    metadata: dict | None = None,
    allow_unverified: bool = True,
    audience: str = RELAY_CAMPAIGN_AUDIENCE,
    client: str = RELAY_CAMPAIGN_CLIENT,
    session=None,
) -> dict:
    """Create, reconcile recipients, and queue a Relay campaign in one request."""
    payload = {
        "audience": audience,
        "client": client,
        "subject": (subject or template_key)[:255],
        "template_key": template_key,
        "context": context or {},
        "sender_id": sender_id or get_relay_from_email(),
        "allow_unverified": allow_unverified,
        "include_tags": [],
        "exclude_tags": [],
        "recipients": recipients,
        "metadata": metadata or {},
    }
    return _campaign_api_request(
        "POST",
        f"/api/campaigns/{external_key}/submit",
        payload=payload,
        session=session,
    )


def submit_transient_list(
    *,
    list_key: str,
    name: str,
    template_key: str,
    idempotency_key: str,
    members: list[dict],
    context: dict | None = None,
    category: str = "",
    audience: str = RELAY_CAMPAIGN_AUDIENCE,
    session=None,
) -> dict:
    """Submit a transient recipient list and all members in ONE request to Relay."""
    payload = {
        "audience": audience,
        "client": RELAY_CAMPAIGN_CLIENT,
        "list": {"key": list_key, "name": name},
        "template_key": template_key,
        "idempotency_key": idempotency_key,
        "context": context or {},
        "members": members,
    }
    if category:
        payload["category_tag"] = category
    return _campaign_api_request(
        "POST",
        "/api/transient-recipient-lists/transactional-send",
        payload=payload,
        session=session,
    )


def retry_native_campaign_delivery(external_key, delivery_id, *, session=None):
    """Retry one recipient through Relay's campaign recipient retry route."""
    from urllib.parse import urlencode

    if session is None:
        session = requests.Session()
    scope = {"audience": RELAY_CAMPAIGN_AUDIENCE, "client": RELAY_CAMPAIGN_CLIENT}
    query = urlencode(scope)
    response = _campaign_api_request(
        "GET",
        f"/api/campaigns/{external_key}/recipients?{query}",
        session=session,
    )
    recipient = next(
        (
            row for row in response.get("recipients", [])
            if row.get("client_recipient_key") == str(delivery_id)
        ),
        None,
    )
    if recipient is None:
        raise RelayCampaignApiError(
            f"Relay campaign {external_key} has no recipient for local delivery {delivery_id}"
        )
    return _campaign_api_request(
        "POST",
        f"/api/campaigns/{external_key}/recipients/{recipient['id']}/retry",
        payload=scope,
        session=session,
    )
