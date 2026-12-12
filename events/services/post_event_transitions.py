"""Reconcile committed changes to either of the attendee email's required assets."""

from django.db import transaction
from django.db.models.signals import post_save, pre_save
from django.dispatch import receiver

from content.models import Workshop
from events.models import Event
from events.services.post_event_mail import followup_readiness_error
from events.services.workshop_announcement import (
    enqueue_workshop_announcement,
    is_gated_workshop_release,
)
from events.tasks.send_post_event_followup import enqueue_post_event_followup

_EVENT_FIELDS = {
    "published", "status", "kind", "start_datetime", "end_datetime", "external_host",
    "recording_s3_url", "recap_notes", "recap_notes_html", "recap_markdown", "recap_html",
}
_WORKSHOP_FIELDS = {"event", "event_id", "status"}
_EVENT_BEFORE = "_followup_was_ready"
_WORKSHOP_BEFORE = "_followup_previous_workshop"


def maybe_enqueue_ready_followup(event_id):
    """Read fresh committed data, including writes from the other asset path."""
    event = Event.objects.select_related("workshop").filter(pk=event_id).first()
    if event is not None and followup_readiness_error(event) is None:
        if is_gated_workshop_release(event):
            # New workshop releases announce once, after the DataOps checklist.
            enqueue_workshop_announcement(event_id)
        else:
            enqueue_post_event_followup(event_id)


def schedule_followup_check(event_id):
    """Keep enqueuing isolated from archive and content persistence."""
    transaction.on_commit(lambda: maybe_enqueue_ready_followup(event_id), robust=True)


@receiver(pre_save, sender=Event)
def remember_followup_readiness(sender, instance, raw=False, update_fields=None, **kwargs):
    if raw or instance.pk is None:
        return
    if update_fields is not None and _EVENT_FIELDS.isdisjoint(update_fields):
        return
    stored = Event.objects.select_related("workshop").filter(pk=instance.pk).first()
    instance.__dict__[_EVENT_BEFORE] = stored is None or followup_readiness_error(stored) is None


@receiver(post_save, sender=Event)
def check_followup_on_event_save(sender, instance, created, raw=False, **kwargs):
    if raw or created or instance.__dict__.pop(_EVENT_BEFORE, True):
        return
    schedule_followup_check(instance.pk)


@receiver(pre_save, sender=Workshop)
def remember_workshop_publication(sender, instance, raw=False, update_fields=None, **kwargs):
    if raw or instance.pk is None:
        return
    if update_fields is not None and _WORKSHOP_FIELDS.isdisjoint(update_fields):
        return
    instance.__dict__[_WORKSHOP_BEFORE] = (
        Workshop.objects.filter(pk=instance.pk).values_list("event_id", "status").first()
    )


@receiver(post_save, sender=Workshop)
def check_followup_on_workshop_save(sender, instance, created, raw=False, update_fields=None, **kwargs):
    if raw or getattr(instance, "_defer_followup_for_content_sync", False):
        return
    if not instance.event_id or instance.status != "published":
        return
    if update_fields is not None and _WORKSHOP_FIELDS.isdisjoint(update_fields):
        return
    previous = instance.__dict__.pop(_WORKSHOP_BEFORE, None)
    if not created and previous == (instance.event_id, "published"):
        return
    event_id = instance.event_id
    workshop_id = instance.pk
    transaction.on_commit(lambda: _check_workshop_link(workshop_id, event_id), robust=True)


def _check_workshop_link(workshop_id, event_id):
    if Workshop.objects.filter(pk=workshop_id, event_id=event_id, status="published").exists():
        maybe_enqueue_ready_followup(event_id)
