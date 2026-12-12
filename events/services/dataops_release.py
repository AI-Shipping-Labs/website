"""Read the DataOps workshop release checklist and record announcement evidence.

Every AISL workshop has a DataOps Card built from the ``aishl-workshop``
template. Its Tasks carry the template step in ``templateTaskRef``. The
publication announcement may only go out once the release checklist steps in
``RELEASE_GATE_STEPS`` are ``done`` (the write-up repository checklist holds
the judgment pass, fact-check and pre-publication checks), and the delivery
receipt is written as a note on the ``announce-published-workshop`` Task.

The Card is matched through its links: one of them ("Event page" or
"Recording") points at ``/events/<event id>/...`` on this site.

Configuration: ``DATAOPS_API_URL`` (portal base, e.g.
``https://ops.dtcdev.click``) and ``DATAOPS_API_TOKEN`` (a DataOps API token
with the ``cards:write`` scope). The ad-hoc queue token cannot read Cards.
Without both values the gate fails closed: nothing is sent.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

import requests
from django.conf import settings

logger = logging.getLogger(__name__)

WORKSHOP_TEMPLATE_TYPE = 'aishl-workshop'
WORKSHOP_TEMPLATE_ID = 'a7549440-c861-409f-906d-23e2661e2fb1'
RELEASE_GATE_STEPS = ('prepare-workshop-draft',)
ANNOUNCE_STEP = 'announce-published-workshop'
REQUEST_TIMEOUT_SECONDS = 10
MAX_CARD_PAGES = 20
NOTE_MAX_CHARS = 500


class DataOpsUnavailable(RuntimeError):
    """DataOps could not be asked; the caller must hold, never send."""


@dataclass
class GateResult:
    passed: bool
    reason: str = ''
    card_id: str = ''
    announce_task_id: str = ''
    steps: dict = field(default_factory=dict)

    def as_detail(self):
        return {
            'passed': self.passed,
            'reason': self.reason,
            'card_id': self.card_id,
            'announce_task_id': self.announce_task_id,
            'steps': self.steps,
        }


def is_configured():
    return bool(_base_url() and _token())


def _base_url():
    return (getattr(settings, 'DATAOPS_API_URL', '') or '').rstrip('/')


def _token():
    return getattr(settings, 'DATAOPS_API_TOKEN', '') or ''


def _request(method, path, *, params=None, payload=None, session=None):
    if not is_configured():
        raise DataOpsUnavailable('DATAOPS_API_URL / DATAOPS_API_TOKEN are not configured')
    client = session or requests
    try:
        response = client.request(
            method,
            f'{_base_url()}{path}',
            params=params,
            json=payload,
            headers={'Authorization': f'Bearer {_token()}'},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
    except requests.RequestException as exc:
        raise DataOpsUnavailable(f'{type(exc).__name__}: {exc}') from exc
    if response.status_code >= 400:
        raise DataOpsUnavailable(
            f'DataOps {method} {path} answered {response.status_code}: {response.text[:200]}'
        )
    try:
        return response.json()
    except ValueError as exc:
        raise DataOpsUnavailable(f'DataOps {method} {path} returned non-JSON') from exc


def _event_path_re(event_id):
    return re.compile(rf'^/events/{int(event_id)}(?:/|$)')


def _card_links_event(card, event_id, site_host):
    pattern = _event_path_re(event_id)
    for link in (card.get('cardLinks') or []) + (card.get('references') or []):
        url = (link or {}).get('url') or ''
        parsed = urlparse(url)
        if site_host and parsed.netloc and parsed.netloc.lower() != site_host:
            continue
        if pattern.match(parsed.path or ''):
            return True
    return False


def _is_workshop_card(card):
    if card.get('templateId') == WORKSHOP_TEMPLATE_ID:
        return True
    snapshot = card.get('templateDefinitionSnapshot') or {}
    return snapshot.get('type') == WORKSHOP_TEMPLATE_TYPE


def _site_host():
    from integrations.config import site_base_url  # noqa: PLC0415

    return urlparse(site_base_url()).netloc.lower()


def find_workshop_cards(event_id, *, session=None):
    """Return every workshop Card whose links point at this event."""
    host = _site_host()
    matches = []
    cursor = None
    for _ in range(MAX_CARD_PAGES):
        params = {'limit': 100}
        if cursor:
            params['cursor'] = cursor
        page = _request('GET', '/api/cards', params=params, session=session)
        cards = (page or {}).get('cards') or {}
        for card in cards.get('items') or []:
            if card.get('status') == 'archived':
                continue
            if _is_workshop_card(card) and _card_links_event(card, event_id, host):
                matches.append(card)
        cursor = cards.get('nextCursor')
        if not cursor:
            break
    return matches


def card_tasks(card_id, *, session=None):
    data = _request('GET', '/api/tasks', params={'cardId': card_id}, session=session)
    return (data or {}).get('tasks') or []


def check_release_gate(event, *, session=None):
    """Return a ``GateResult``; raise ``DataOpsUnavailable`` when DataOps can't answer."""
    cards = find_workshop_cards(event.pk, session=session)
    if not cards:
        return GateResult(False, 'dataops_card_not_found')
    if len(cards) > 1:
        ids = ', '.join(sorted(str(card.get('id')) for card in cards))
        return GateResult(False, f'dataops_card_ambiguous: {ids}')
    card = cards[0]
    tasks = card_tasks(card['id'], session=session)
    by_ref = {}
    for task in tasks:
        ref = task.get('templateTaskRef')
        if ref:
            by_ref.setdefault(ref, task)
    steps = {ref: (by_ref.get(ref) or {}).get('status', 'missing') for ref in RELEASE_GATE_STEPS}
    announce = by_ref.get(ANNOUNCE_STEP) or {}
    result = GateResult(
        passed=all(status == 'done' for status in steps.values()),
        card_id=str(card['id']),
        announce_task_id=str(announce.get('id') or ''),
        steps=steps,
    )
    if not result.passed:
        pending = ', '.join(f'{ref}={status}' for ref, status in steps.items() if status != 'done')
        result.reason = f'release_checklist_incomplete: {pending}'
    return result


def add_task_note(task_id, text, *, session=None):
    """Append ``text`` to a Task's notes log, retrying once on a version race."""
    note = text[:NOTE_MAX_CHARS]
    last_error = None
    for _ in range(2):
        task = _request('GET', f'/api/tasks/{task_id}', session=session)
        task = (task or {}).get('task', task) or {}
        try:
            return _request(
                'POST',
                f'/api/tasks/{task_id}/actions/add-note',
                payload={'expectedVersion': task.get('version'), 'note': note},
                session=session,
            )
        except DataOpsUnavailable as exc:
            last_error = exc
            if 'answered 409' not in str(exc):
                raise
    raise last_error
