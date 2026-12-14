"""Record recording pipeline evidence on DataOps Tasks without closing reviews."""

import hashlib
import json
import logging
import re
from urllib.parse import urlsplit

from django.conf import settings

from events.services import dataops_deferral
from events.services.dataops_completion_client import (
    CompletionError,
    DataOpsCompletionClient,
    DeferredCompletionError,
    RetryableCompletionError,
)
from integrations.config import get_config, site_base_url

logger = logging.getLogger(__name__)

RECORDING_READY = 'recording-ready'
PREPARATION_FINISHED = 'preparation-finished'
WORKSHOP_DRAFT_CREATED = 'workshop-draft-created'
ANNOUNCEMENT_SENT = 'announcement-sent'

# Established AISHL Workshop template refs. Older cards can have only the
# review Task. A dedicated automation Task, when present, can close on proof.
REVIEW_REFS = {
    RECORDING_READY: 'upload-video',
    PREPARATION_FINISHED: 'prepare-workshop-chapters',
    WORKSHOP_DRAFT_CREATED: 'prepare-workshop-draft',
    ANNOUNCEMENT_SENT: 'announce-published-workshop',
}
AUTOMATION_REFS = {
    RECORDING_READY: 'recording-ready-automated',
    PREPARATION_FINISHED: 'recording-preparation-automated',
    WORKSHOP_DRAFT_CREATED: 'workshop-draft-created-automated',
    ANNOUNCEMENT_SENT: 'workshop-announcement-sent-automated',
}
TOKEN_KEY = 'DATAOPS_COMPLETION_TOKEN'
URL_KEY = 'DATAOPS_COMPLETION_URL'
DEFAULT_URL = 'https://ops.dtcdev.click'
EVENT_PATH = re.compile(r'/events/([1-9][0-9]*)/[^/]+/?')
TEST_CARD_PREFIX = 'TEST ONLY - AISL DataOps completion'
WORKSHOP_TEMPLATE_ID = 'a7549440-c861-409f-906d-23e2661e2fb1'


def _hash(value):
    canonical = json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _receipt_key(event_id, stage, delivery_id):
    return _hash([event_id, delivery_id, stage])


def _linked_event_ids(card, origin):
    event_ids = set()
    links = (card.get('cardLinks') or []) + (card.get('references') or [])
    for link in links:
        try:
            url = urlsplit(link.get('url') or '')
        except ValueError:
            continue
        if (url.scheme, url.netloc) != origin:
            continue
        match = EVENT_PATH.fullmatch(url.path)
        if match:
            event_ids.add(match[1])
    return event_ids


def _find_card(client, base_url, event_id, fixture_card_id):
    origin = urlsplit(base_url)
    matching = []
    for card in client.cards():
        event_ids = _linked_event_ids(card, (origin.scheme, origin.netloc))
        if str(event_id) not in event_ids:
            continue
        if len(event_ids) > 1:
            raise CompletionError(f'DataOps card {card["id"]} links to multiple AISL events')
        matching.append(card)
        if len(matching) > 1:
            break
    if len(matching) != 1:
        raise CompletionError(f'Expected one DataOps card with AISL event {event_id}; found {len(matching)}')
    card = matching[0]
    _validate_card(card, fixture_card_id)
    return card


def _validate_card(card, fixture_card_id):
    is_fixture = card.get('title', '').startswith(TEST_CARD_PREFIX)
    if fixture_card_id:
        if not is_fixture or card['id'] != fixture_card_id:
            raise CompletionError('DataOps fixture must target the specified labelled test card')
        return
    if is_fixture:
        raise CompletionError('Production completion matched a DataOps test card')
    snapshot = card.get('templateDefinitionSnapshot') or {}
    if card.get('templateId') != WORKSHOP_TEMPLATE_ID and snapshot.get('type') != 'aishl-workshop':
        raise CompletionError(f'DataOps card {card["id"]} does not use the AISL Workshop template')


def _find_task(client, card, stage):
    template_id = card.get('templateId')
    tasks = client.card_tasks(card['id'])
    automation_ref, review_ref = AUTOMATION_REFS[stage], REVIEW_REFS[stage]
    candidates = {automation_ref: [], review_ref: []}
    for task in tasks:
        if not template_id or task.get('templateId') != template_id:
            continue
        ref = task.get('templateTaskRef')
        if ref in candidates:
            candidates[ref].append(task)
    for ref, matches in candidates.items():
        if len(matches) > 1:
            raise CompletionError(f'DataOps card {card["id"]} has ambiguous Task ref {ref}')
        if matches:
            return matches[0]
    raise CompletionError(f'DataOps card {card["id"]} has no Task ref {automation_ref} or {review_ref}')


def _write_once(client, target, card_id, marker, note, allow_close):
    current = client.task(target['id'])
    for field in ('id', 'templateId', 'templateTaskRef'):
        if current[field] != target[field]:
            raise CompletionError(f'DataOps Task {target["id"]} changed identity')
    if current.get('cardId') != card_id:
        raise CompletionError(f'DataOps Task {target["id"]} moved to another card')
    for entry in current.get('notesLog', []):
        if entry['text'].partition('\n')[0] == marker:
            return
    mark_done = allow_close and current.get('status') == 'todo'
    client.write(current, note, mark_done=mark_done)


def _record_note(client, target, card_id, marker, note, allow_close):
    for attempt in range(3):
        try:
            _write_once(client, target, card_id, marker, note, allow_close)
            return
        except RetryableCompletionError:
            if attempt == 2:
                raise
            # Re-read both version and note log after a conflict or ambiguous response.


def record_completion(
    client, *, base_url, event_id, stage, delivery_id, commit_sha, manifest_hash, fixture_card_id=None, receipt_details='',
):
    if stage not in REVIEW_REFS or not re.fullmatch(r'[\x21-\x7e]{1,255}', delivery_id):
        raise CompletionError('DataOps completion requires a known stage and a valid delivery ID')
    if not re.fullmatch(r'[0-9a-f]{40}', commit_sha) or not re.fullmatch(r'[0-9a-f]{64}', manifest_hash):
        raise CompletionError('DataOps completion requires a commit SHA and artifact manifest hash')
    card = _find_card(client, base_url, event_id, fixture_card_id)
    task = _find_task(client, card, stage)
    marker = f'AISL pipeline completion {_receipt_key(event_id, stage, delivery_id)}'
    note = (
        f'{marker}\nStage: {stage}\nCommit SHA: {commit_sha}\n'
        f'Delivery ID: {delivery_id}\nArtifact manifest SHA-256: {manifest_hash}'
    )
    if receipt_details:
        note = f'{note}\n{receipt_details}'
    allow_close = task['templateTaskRef'] == AUTOMATION_REFS[stage]
    _record_note(client, task, card['id'], marker, note, allow_close)
    return {'card_id': card['id'], 'task_id': task['id'], 'stage': stage, 'manifest_hash': manifest_hash}


def enqueue_completion(event, stage, delivery_id, manifest, *, commit_sha=None):
    """Persist only evidence identifiers in the existing Django-Q ORM queue."""
    if event.kind != 'workshop' or not get_config(TOKEN_KEY):
        return
    from jobs.tasks import async_task, build_task_name

    if not manifest:
        raise CompletionError(f'Missing artifact manifest for {stage}')
    if commit_sha is None:
        commit_sha = settings.VERSION
    return async_task(
        dataops_deferral.WORKER,
        event.pk, stage, delivery_id, commit_sha, _hash(manifest),
        task_name=build_task_name('Record completion in DataOps', f'event #{event.pk}', stage),
    )


def deliver_completion(event_id, stage, delivery_id, commit_sha, manifest_hash, *, deadline=None, scheduled_for=None):
    from events.models import Event

    name = f'dataops-{_receipt_key(event_id, stage, delivery_id)}'
    if scheduled_for and not dataops_deferral.is_current(name, scheduled_for):
        return
    event = Event.objects.get(pk=event_id)
    try:
        client = DataOpsCompletionClient(get_config(URL_KEY, DEFAULT_URL), get_config(TOKEN_KEY))
        result = record_completion(
            client, base_url=site_base_url(), event_id=event_id, stage=stage,
            delivery_id=delivery_id, commit_sha=commit_sha, manifest_hash=manifest_hash,
        )
    except DeferredCompletionError:
        args = (event_id, stage, delivery_id, commit_sha, manifest_hash)
        return dataops_deferral.defer_completion(event, name, args, deadline, scheduled_for)
    except (CompletionError, KeyError, TypeError, ValueError) as error:
        _report_failure(event, event_id, stage, error)
    dataops_deferral.completed(name)
    return result


def _report_failure(event, event_id, stage, error):
    from events.services.recording_pipeline_alerts import deliver_pipeline_alert

    # Remote schema errors may contain arbitrary user-controlled field values.
    detail = 'Unexpected DataOps response shape'
    if isinstance(error, CompletionError):
        detail = str(error)
    logger.error('DataOps completion failed for event %s stage %s: %s', event_id, stage, detail)
    deliver_pipeline_alert(
        event, f'DataOps completion failed for event {event_id}',
        f'Stage {stage}: {detail}. Check the AISL event link and template Task on the DataOps card.',
    )
    raise CompletionError(detail) from None
