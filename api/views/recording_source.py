"""Authenticated source material for the draft-only Hub job; no storage URLs."""

from botocore.exceptions import BotoCoreError, ClientError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import csrf_exempt

from accounts.auth import token_required
from api.openapi import openapi_spec
from api.safety import error_response
from api.serializers.datetime import isoformat_or_none
from api.utils import parse_json_body, require_methods
from events.models import Event
from jobs.tasks.recordings_s3 import (
    build_transcript_s3_key,
    get_recordings_s3_client,
    get_recordings_s3_config,
)


@token_required
@require_methods('GET')
@openapi_spec(tag='Events', methods={'GET': {'summary': 'Read workshop preparation source subject to occurrence transcript policy'}})
def recording_preparation_source(request, slug):
    event = get_object_or_404(Event, slug=slug)
    source = {
        'event_id': event.pk, 'title': event.title,
        'start_datetime': event.start_datetime.isoformat(), 'description': event.description,
        'no_transcript': event.recording_no_transcript, 'draft_only': True,
    }
    if event.recording_no_transcript:
        source['task_id'] = event.recording_task_id
        source['edit_instructions_path'] = event.recording_edit_instructions_path
        return JsonResponse(source)
    return _transcript_source(event, source)


def _transcript_source(event, source):
    if not event.transcript_s3_url or not event.transcript_text:
        return error_response('Transcript capture has not finished', 'transcript_not_ready', status=409)
    config = get_recordings_s3_config()
    try:
        result = get_recordings_s3_client(config).get_object(
            Bucket=config.bucket, Key=build_transcript_s3_key(event),
        )
        raw = result['Body'].read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            return error_response('Transcript exceeds preparation source size limit', 'transcript_too_large', status=413)
        transcript = raw.decode('utf-8-sig')
    except (BotoCoreError, ClientError, UnicodeError):
        return error_response('Transcript source is temporarily unavailable', 'transcript_unavailable', status=503)
    return JsonResponse({**source, 'transcript_vtt': transcript, 'transcript_text': event.transcript_text})


@token_required
@require_methods('GET')
@openapi_spec(tag='Events', methods={'GET': {'summary': 'Read the Hub draft preparation receipt and progress'}})
def recording_preparation_status(request, slug):
    from events.models import RecordingPreparation

    event = get_object_or_404(Event, slug=slug)
    preparation = RecordingPreparation.objects.filter(event=event).first()
    if preparation is None:
        return JsonResponse({'status': 'not_requested', 'event_id': event.pk})
    return JsonResponse({
        'event_id': event.pk, 'status': preparation.status,
        'delivery_id': preparation.delivery_id,
        'ready_at': preparation.ready_at.isoformat(),
        'started_at': isoformat_or_none(preparation.started_at),
        'finished_at': isoformat_or_none(preparation.finished_at),
        'alerted_at': isoformat_or_none(preparation.alerted_at),
        'error_code': preparation.error_code,
        'artifacts': preparation.artifacts,
    })


_HANDOFF_STATUSES = {'pushed', 'blocked', 'no_code'}


@csrf_exempt
@token_required
@require_methods('POST')
@openapi_spec(
    tag='Events', summary='Create the linked workshop review draft for a prepared recording',
    methods={'POST': {
        'summary': 'Create the linked workshop review draft for a prepared recording',
        'request_body': {
            'required': ['delivery_id'],
            'properties': {
                'delivery_id': {'type': 'string', 'description': 'Hub delivery id of the event preparation; idempotency key with the event.'},
                'slug': {'type': 'string'}, 'title': {'type': 'string'},
                'description': {'type': 'string', 'description': 'Markdown landing summary.'},
                'code_repo_url': {'type': 'string', 'description': 'Review branch folder in AI-Shipping-Labs/workshops.'},
                'code_handoff': {
                    'type': 'object',
                    'description': 'Result of scripts/workshop_code_handoff.py; status blocked alerts staff.',
                    'properties': {
                        'status': {'type': 'string', 'enum': sorted(_HANDOFF_STATUSES)},
                        'detail': {'type': 'string'},
                        'commit': {'type': 'string', 'pattern': '^[0-9a-f]{40}$',
                                   'description': 'Full Git SHA of the pushed review-branch code.'},
                    },
                },
            },
        },
        'responses': {
            201: {'description': 'Unpublished Main-level draft created and linked to the event.'},
            200: {'description': 'Replay: the existing linked workshop, unchanged unless it is this delivery draft.'},
            409: {'description': 'No dispatched preparation, delivery mismatch, not a workshop or slug taken.'},
            422: {'description': 'Invalid field.'},
        },
    }},
)
def workshop_review_draft(request, slug):
    from events.services.workshop_review_draft import (
        ReviewDraftError,
        alert_code_handoff_blocked,
        describe,
        record_review_draft_handoff,
    )

    data, error = parse_json_body(request)
    if error is not None:
        return error
    if not isinstance(data, dict):
        return error_response('JSON object required', 'invalid_body', status=422)
    event = get_object_or_404(Event, slug=slug)
    handoff = data.get('code_handoff')
    if handoff is not None and (not isinstance(handoff, dict) or handoff.get('status') not in _HANDOFF_STATUSES):
        return error_response('code_handoff.status must be pushed, blocked or no_code', 'invalid_code_handoff', status=422)
    fields = {key: data[key] for key in ('slug', 'title', 'description', 'code_repo_url') if key in data}
    try:
        workshop, created, content_id = record_review_draft_handoff(
            event, data.get('delivery_id'), fields, handoff,
        )
    except ReviewDraftError as exc:
        return error_response(str(exc), exc.code, status=exc.status)
    body = describe(workshop, created=created, content_id=content_id)
    body['event_id'] = event.pk
    body['alerted'] = False
    if handoff and handoff['status'] == 'blocked':
        body['alerted'] = alert_code_handoff_blocked(event, data['delivery_id'], handoff.get('detail'))
    return JsonResponse(body, status=201 if created else 200)
