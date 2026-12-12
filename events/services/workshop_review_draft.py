"""Linked workshop review draft from a finished recording preparation.

Stage 2 (Hub workshop preparation) ends with two hand-offs (intake 2bbe5d11,
parent 1f596393 AC 13):

1. The Hub job commits verified workshop code to a review branch of the
   workshop code repository (``scripts/workshop_code_handoff.py``).
2. The website holds one *unpublished* Workshop linked to the event as the
   review draft. This module owns that draft.

Idempotency: the draft's ``content_id`` is derived from ``(event id, Hub
delivery id)``. Replays of the same delivery find the same row; a different
delivery for an event that already has a linked workshop returns that
workshop unchanged. ``Workshop.event`` is one-to-one, so an event can never
get two workshops.

Nothing here publishes, changes event state, or emails attendees or
operators. Publication stays the separate, checklist-gated release step: the
draft carries the workshops content repo as ``source_repo`` and its
``content_id`` is meant to be copied into the reviewed ``workshop.yaml``, so
the normal content sync adopts this row instead of creating a second one.
"""

import logging
import re
import uuid

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from content.access import LEVEL_MAIN
from content.models import Workshop
from events.services.dataops_completion import WORKSHOP_DRAFT_CREATED, enqueue_completion
from integrations.config import site_base_url

logger = logging.getLogger(__name__)

# Parent AC 23: event, workshop and recording are Main (20) unless the owner
# explicitly specifies another tier.
REVIEW_DRAFT_LEVEL = LEVEL_MAIN
DRAFT_NAMESPACE = uuid.UUID('6f1f3a4e-2bbe-4d11-9c1a-1f596393ac13')
CODE_REPO_PREFIX = 'https://github.com/AI-Shipping-Labs/workshops/tree/'
SLUG_RE = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
MAX_DESCRIPTION = 20000
ALERT_TTL_SECONDS = 7 * 24 * 3600
# ``source_path`` marker: the content sync releases the event link from such a
# row when a reviewed workshop.yaml with a different content_id claims it.
REVIEW_DRAFT_PATH_PREFIX = 'review-draft/'


class ReviewDraftError(Exception):
    def __init__(self, code, message, status=422):
        super().__init__(message)
        self.code = code
        self.status = status


def draft_content_id(event_id, delivery_id):
    """Stable idempotency key for one (event, delivery) review draft."""
    return uuid.uuid5(DRAFT_NAMESPACE, f'aisl-workshop-review-draft:{event_id}:{delivery_id}')


def _workshops_repo_name():
    from content.sync_parsers.families.classify import resolve_workshops_repo_name

    return resolve_workshops_repo_name(None)


def _validated_fields(event, fields):
    fields = fields or {}
    slug = (fields.get('slug') or event.slug or '').strip()
    if not SLUG_RE.match(slug) or len(slug) > 300:
        raise ReviewDraftError('invalid_slug', 'slug must be lowercase words joined by hyphens')
    title = (fields.get('title') or event.title or '').strip()
    if not title or len(title) > 300:
        raise ReviewDraftError('invalid_title', 'title must contain 1 to 300 characters')
    description = fields.get('description')
    if description is None:
        description = event.description or ''
    if not isinstance(description, str) or len(description) > MAX_DESCRIPTION:
        raise ReviewDraftError('invalid_description', 'description must be markdown text up to 20000 characters')
    code_repo_url = (fields.get('code_repo_url') or '').strip()
    if code_repo_url and (not code_repo_url.startswith(CODE_REPO_PREFIX) or len(code_repo_url) > 500):
        raise ReviewDraftError(
            'invalid_code_repo_url', f'code_repo_url must start with {CODE_REPO_PREFIX}',
        )
    return {'slug': slug, 'title': title, 'description': description, 'code_repo_url': code_repo_url}


def _check_delivery(event, delivery_id):
    from events.models import RecordingPreparation

    if not isinstance(delivery_id, str) or not delivery_id.strip() or len(delivery_id) > 255:
        raise ReviewDraftError('invalid_delivery_id', 'delivery_id is required')
    preparation = RecordingPreparation.objects.filter(event=event).first()
    if preparation is None or not preparation.delivery_id:
        raise ReviewDraftError('preparation_not_dispatched', 'event has no dispatched preparation', status=409)
    if preparation.delivery_id != delivery_id:
        raise ReviewDraftError('delivery_mismatch', 'delivery_id does not match the event preparation', status=409)
    if getattr(event, 'kind', 'workshop') != 'workshop':
        raise ReviewDraftError('not_a_workshop', 'event is not a workshop', status=409)


def describe(workshop, *, created, content_id):
    base = site_base_url()
    return {
        'workshop_id': workshop.pk,
        'slug': workshop.slug,
        'title': workshop.title,
        'status': workshop.status,
        'content_id': str(workshop.content_id) if workshop.content_id else None,
        'idempotency_key': str(content_id),
        'is_review_draft': workshop.content_id == content_id and workshop.status == 'draft',
        'created': created,
        'landing_required_level': workshop.landing_required_level,
        'pages_required_level': workshop.pages_required_level,
        'recording_required_level': workshop.recording_required_level,
        'code_repo_url': workshop.code_repo_url,
        'studio_url': f'{base}{workshop.get_studio_edit_url()}',
        'preview_url': f'{base}{workshop.get_preview_url()}' if workshop.get_preview_url() else '',
    }


def ensure_review_draft(event, delivery_id, fields=None):
    """Create or return the event's linked workshop review draft.

    Returns ``(workshop, created, content_id)``. Never publishes; never alters
    a workshop that this pipeline did not create or that is no longer a draft.
    """
    _check_delivery(event, delivery_id)
    content_id = draft_content_id(event.pk, delivery_id)
    values = _validated_fields(event, fields)
    with transaction.atomic():
        existing = Workshop.objects.select_for_update().filter(event=event).first()
        if existing is None:
            existing = Workshop.objects.select_for_update().filter(content_id=content_id).first()
        if existing is not None:
            ours = existing.content_id == content_id and existing.status == 'draft'
            if ours and fields:
                _enrich(existing, values)
            return existing, False, content_id
        if Workshop.objects.filter(slug=values['slug']).exists():
            raise ReviewDraftError('slug_taken', f"workshop slug '{values['slug']}' already exists", status=409)
        start = event.start_datetime
        try:
            workshop = Workshop.objects.create(
                slug=values['slug'],
                title=values['title'],
                description=values['description'],
                date=timezone.localtime(start).date() if start else timezone.localdate(),
                status='draft',
                landing_required_level=REVIEW_DRAFT_LEVEL,
                pages_required_level=REVIEW_DRAFT_LEVEL,
                recording_required_level=REVIEW_DRAFT_LEVEL,
                code_repo_url=values['code_repo_url'],
                event=event,
                content_id=content_id,
                source_repo=_workshops_repo_name(),
                source_path=f'{REVIEW_DRAFT_PATH_PREFIX}event-{event.pk}',
            )
        except IntegrityError as exc:
            raise ReviewDraftError('conflict', 'concurrent draft creation; retry', status=409) from exc
    logger.info('Created workshop review draft %s for event %s (delivery %s)', workshop.pk, event.pk, delivery_id)
    return workshop, True, content_id


def _pushed_commit(fields, handoff):
    if not handoff or handoff['status'] != 'pushed' or 'commit' not in handoff:
        return None
    commit = handoff['commit']
    if not isinstance(commit, str) or not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ReviewDraftError('invalid_code_commit', 'code_handoff.commit must be a full Git SHA')
    repo_url = fields.get('code_repo_url')
    if not isinstance(repo_url, str) or not repo_url.strip():
        raise ReviewDraftError('missing_code_repo_url', 'Pushed code requires a review branch folder URL')
    return commit


@transaction.atomic
def record_review_draft_handoff(event, delivery_id, fields, handoff):
    """Keep the linked draft and its queued evidence in one transaction."""
    commit = _pushed_commit(fields, handoff)
    workshop, created, content_id = ensure_review_draft(event, delivery_id, fields)
    if commit and workshop.status == 'draft' and workshop.content_id == content_id and workshop.event_id == event.pk:
        manifest = {
            'workshop_id': workshop.pk,
            'content_id': str(content_id),
            'code_repo_url': workshop.code_repo_url,
            'code_commit': commit,
        }
        enqueue_completion(event, WORKSHOP_DRAFT_CREATED, delivery_id, manifest, commit_sha=commit)
    return workshop, created, content_id


def _enrich(workshop, values):
    changed = []
    for field in ('title', 'description', 'code_repo_url'):
        if values[field] and getattr(workshop, field) != values[field]:
            setattr(workshop, field, values[field])
            changed.append(field)
    if changed:
        workshop.save(update_fields=[*changed, 'updated_at'])


def ensure_review_draft_after_preparation(preparation):
    """Hook for the finished Hub receipt; failures are logged, never raised."""
    try:
        ensure_review_draft(preparation.event, preparation.delivery_id)
    except ReviewDraftError as exc:
        logger.warning(
            'Workshop review draft not created for event %s: %s', preparation.event_id, exc.code,
        )
    except Exception:  # noqa: BLE001 - the receipt must still be stored
        logger.exception('Workshop review draft failed for event %s', preparation.event_id)


def alert_code_handoff_blocked(event, delivery_id, detail):
    """Loud staff alert (Slack, dev mailbox fallback) once per delivery and detail."""
    from events.services.recording_pipeline_alerts import deliver_pipeline_alert

    detail = str(detail or 'verification failed')[:2000]
    key = f'workshop-code-handoff-alert:{event.pk}:{delivery_id}:{uuid.uuid5(DRAFT_NAMESPACE, detail)}'
    if cache.get(key):
        return False
    subject = f'Workshop code push blocked (event {event.pk})'
    body = (
        f'The verified-code hand-off for delivery {delivery_id} did not push: {detail}. '
        'The workshop code repository was not changed. Fix the workshop code or the '
        'checks, then re-run the hand-off; the review draft is unaffected. '
        f'Studio: {site_base_url()}{event.get_studio_edit_url()}'
    )
    delivered = deliver_pipeline_alert(event, subject, body)
    if delivered:
        cache.set(key, 1, ALERT_TTL_SECONDS)
    return delivered
