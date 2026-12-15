"""Prepare deadline verification links and resume interrupted Relay list uploads."""

from datetime import timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from email_app.services.relay_campaigns import RelayCampaignApiError, _campaign_api_request, _member_batches


def deadline_members(campaign, deliveries):
    from email_app.services.campaign_repermission import verify_deadline_url_for_user
    from integrations.config import site_base_url
    base_url = site_base_url()
    members = []
    included_delivery_ids = []
    source_deliveries = deliveries.select_related("user").order_by("recipient_user_pk")
    for delivery in source_deliveries:
        user = delivery.user
        if user is None or not user.is_active or user.unsubscribed:
            continue
        if user.bounce_state == user.BounceState.PERMANENT:
            continue
        if user.email_verified or user.email.casefold() != delivery.recipient_email.casefold():
            continue
        verification_url = verify_deadline_url_for_user(
            user, campaign.verify_deadline_days, base_url=base_url
        )
        members.append({
            "source_object_key": f"website-user-{delivery.recipient_user_pk}",
            "email": delivery.recipient_email,
            "metadata": {
                "relay_campaign_context": {
                    "verify_email_url": verification_url,
                    "client_recipient_key": str(delivery.pk),
                },
            },
            "subscribe_if_missing": True,
        })
        included_delivery_ids.append(delivery.pk)
    return members, [], included_delivery_ids


def _matches(remote, member):
    if remote.get("email", "").lower() != member.get("email", "").lower():
        return False
    if not remote.get("active", False):
        return False
    remote_meta = remote.get("metadata") or {}
    member_meta = member.get("metadata") or {}
    if remote_meta.get("wave_delivery_id") != member_meta.get("wave_delivery_id"):
        return False
    updated = remote.get("updated_at")
    if not updated:
        return False
    parsed = parse_datetime(updated)
    if parsed is None:
        return False
    if timezone.is_naive(parsed):
        return False
    return timedelta(0) <= timezone.now() - parsed < timedelta(hours=1)


def _remote_members(path, scope, session):
    response = _campaign_api_request(
        "GET", path, params=scope | {"limit": 10000}, allow_not_found=True, session=session,
    )
    if response is None:
        return {}
    if not isinstance(response, dict) or response.get("has_more") is not False or not isinstance(response.get("members"), list):
        raise RelayCampaignApiError("Incomplete Relay member list")
    remote = {}
    for row in response["members"]:
        if not isinstance(row, dict) or not row.get("source_object_key") or row["source_object_key"] in remote:
            raise RelayCampaignApiError("Invalid Relay member list")
        remote[row["source_object_key"]] = row
    return remote


def sync_wave_members(key, scope, list_defaults, members, session):
    """Reuse recent uploads only when Relay carries this delivery's marker."""
    path = f"/api/recipient-lists/{key}/members"
    remote = _remote_members(path, scope, session)
    changed = []
    for member in members:
        metadata = member["metadata"]
        metadata["wave_delivery_id"] = metadata["relay_campaign_context"]["client_recipient_key"]
        existing = remote.pop(member["source_object_key"], None)
        if existing is None or not _matches(existing, member):
            changed.append(member)
    payload = scope | {"list": list_defaults}
    for batch in _member_batches(list(remote)):
        _campaign_api_request(
            "POST", f"{path}/bulk-remove", payload=payload | {"source_object_keys": batch}, session=session,
        )
    for batch in _member_batches(changed):
        _campaign_api_request(
            "POST", f"{path}/bulk-upsert", payload=payload | {"members": batch}, session=session,
        )
