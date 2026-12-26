"""One real signup completion, with independently delivered browser and CAPI events."""

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from integrations.meta.attribution import capture_registration
from integrations.meta.config import ORIGIN, get_meta_config, member_suppressed, request_config
from integrations.meta.transport import hashed_email, send_event
from integrations.models import MetaAttribution, MetaRegistration
from jobs.tasks import async_task

logger = logging.getLogger(__name__)
BROWSER_SESSION_KEY = "meta_registration"
REGISTRATION_EVENT = "CompleteRegistration"
COMPLETION_PATH = "/accounts/registration-complete"
BROWSER_WINDOW = timedelta(minutes=15)
# Meta documents a 48-hour deduplication window. Leave delivery headroom.
RETRY_WINDOW = timedelta(hours=47)


def remember_signup(request, user):
    capture_registration(request, user, request_config(request, member=user))


def _arm_registration(request, user, config):
    user_agent = request.META.get("HTTP_USER_AGENT", "")[:512]
    row, created = MetaRegistration.objects.get_or_create(
        user=user,
        defaults={
            "completed_at": timezone.now(),
            "user_agent": user_agent,
            "dataset_id": config.dataset_id,
            "intercepted": config.intercepted,
        },
    )
    if not created:
        return
    request.session[BROWSER_SESSION_KEY] = row.pk
    transaction.on_commit(lambda: _enqueue_registration(row.pk), robust=True)


def _enqueue_registration(registration_id):
    async_task(
        "integrations.meta.registration.deliver_registration",
        registration_id,
        task_name="meta-complete-registration",
    )


def email_signup_completed(request, user):
    config = request_config(request, member=user)
    if not config:
        return
    if not MetaAttribution.objects.filter(
        user=user, dataset_id=config.dataset_id, intercepted=config.intercepted,
    ).exists():
        return
    _arm_registration(request, user, config)


def oauth_signup_completed(request, user):
    config = request_config(request, member=user)
    if not config:
        return
    capture_registration(request, user, config)
    _arm_registration(request, user, config)


def consume_browser_registration(request, config):
    registration_id = request.session.pop(BROWSER_SESSION_KEY, None)
    if not registration_id:
        return ""
    rows = MetaRegistration.objects.filter(
        pk=registration_id, browser_consumed_at__isnull=True,
        completed_at__gte=timezone.now() - BROWSER_WINDOW,
        dataset_id=config.dataset_id, intercepted=config.intercepted,
    ).select_related("user")
    row = rows.first()
    if not row or member_suppressed(row.user):
        return ""
    if request.user.is_authenticated and request.user.pk != row.user_id:
        return ""
    claimed = rows.update(browser_consumed_at=timezone.now())
    if not claimed:
        return ""
    return str(row.event_id)


def _registration_payload(row, attribution):
    user_data = {"em": [hashed_email(row.user.email)], "client_user_agent": row.user_agent}
    if attribution.fbc:
        user_data["fbc"] = attribution.fbc
    if attribution.fbp:
        user_data["fbp"] = attribution.fbp
    return {
        "event_name": REGISTRATION_EVENT,
        "event_id": str(row.event_id),
        "event_time": int(row.completed_at.timestamp()),
        "action_source": "website",
        "event_source_url": ORIGIN + COMPLETION_PATH,
        "user_data": user_data,
    }


def _finish(row, *, sent=False):
    row.finished_at = timezone.now()
    row.user_agent = ""
    if sent:
        row.sent_at = row.finished_at
    row.save(update_fields=["finished_at", "sent_at", "user_agent"])


def _deliver_locked(row, config):
    if row.completed_at < timezone.now() - RETRY_WINDOW:
        _finish(row)
        return "expired"
    if not config or config.intercepted != row.intercepted or config.dataset_id != row.dataset_id:
        return "blocked"
    if member_suppressed(row.user) or not row.user_agent or not row.user.email:
        _finish(row)
        return "suppressed"
    attribution = MetaAttribution.objects.filter(
        user_id=row.user_id, dataset_id=row.dataset_id, intercepted=row.intercepted,
    ).first()
    if not attribution:
        _finish(row)
        return "suppressed"
    if not send_event(_registration_payload(row, attribution), config):
        return "failed"
    _finish(row, sent=True)
    return "sent"


def deliver_registration(registration_id):
    with transaction.atomic():
        row = MetaRegistration.objects.select_for_update().filter(
            pk=registration_id, finished_at__isnull=True,
        ).first()
        if not row:
            return "finished"
        return _deliver_locked(row, get_meta_config())


def retry_registrations():
    counts = {}
    pending = MetaRegistration.objects.filter(finished_at__isnull=True).order_by("completed_at")
    for registration_id in pending.values_list("pk", flat=True)[:50]:
        status = deliver_registration(registration_id)
        counts[status] = counts.get(status, 0) + 1
    logger.info("Meta registration delivery summary %s", counts)
    return counts
