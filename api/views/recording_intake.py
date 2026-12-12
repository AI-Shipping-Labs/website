"""Staff-authenticated recording lifecycle intake, called by Dapier."""

from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt

from accounts.auth import record_token_use, token_required
from api.openapi import openapi_spec
from api.safety import error_response
from api.utils import parse_json_body, require_methods
from events.services.recording_intake import (
    MATCH_PHASE,
    PROCESSING_PHASES,
    RecordingIdentityConflict,
    RecordingIntakeError,
    match_recording_event,
    receive_recording,
    verify_recording_identity,
)

PHASES = PROCESSING_PHASES | {MATCH_PHASE}
OPTIONAL_FIELDS = {'task_id': 255, 'edit_instructions_path': 1024}


def _timestamp(value):
    if not isinstance(value, str):
        return None
    result = parse_datetime(value)
    if result is None or timezone.is_naive(result):
        return None
    return result


def _validated(data):
    if not isinstance(data, dict) or not isinstance(data.get('event'), str) or data['event'] not in PHASES:
        raise ValueError('event must identify a recording lifecycle stage')
    start = _timestamp(data.get('start_time'))
    available = _timestamp(data.get('available_at'))
    if available is None:
        raise ValueError('available_at must be a provider-supplied timezone-aware timestamp')
    if start is None or available > timezone.now():
        raise ValueError('start_time and available_at must be valid timezone-aware timestamps')
    meeting_id = data.get('meeting_id')
    if type(meeting_id) not in (int, str) or not meeting_id or not isinstance(data.get('recording_uuid'), str):
        raise ValueError('meeting_id and recording_uuid are required')
    if not data['recording_uuid'] or len(data['recording_uuid']) > 255 or '\0' in data['recording_uuid']:
        raise ValueError('recording_uuid must contain 1 to 255 characters')
    if '\0' in str(meeting_id):
        raise ValueError('meeting_id contains an invalid character')
    _validate_instructions(data)
    return start, available


def _validate_instructions(data):
    event_id = data.get('event_id')
    if 'event_id' in data and (type(event_id) is not int or event_id < 1):
        raise ValueError('event_id must be a positive integer')
    if 'no_transcript' in data and type(data['no_transcript']) is not bool:
        raise ValueError('no_transcript must be boolean')
    for field, limit in OPTIONAL_FIELDS.items():
        value = data.get(field, '')
        if not isinstance(value, str) or len(value) > limit or '\0' in value:
            raise ValueError(f'{field} must be a string of up to {limit} characters')


@csrf_exempt
@token_required(read_only=True)
@require_methods('POST')
@openapi_spec(
    tag='Events', summary='Receive a Zoom recording lifecycle notification',
    methods={'POST': {
        'summary': 'Receive a Zoom recording lifecycle notification',
        'request_body': {
            'required': ['event', 'meeting_id', 'recording_uuid', 'start_time', 'available_at'],
            'properties': {
                'event': {'type': 'string', 'enum': sorted(PHASES)},
                'meeting_id': {'oneOf': [{'type': 'string'}, {'type': 'integer'}]},
                'recording_uuid': {'type': 'string'},
                'start_time': {'type': 'string', 'format': 'date-time'},
                'available_at': {
                    'type': 'string', 'format': 'date-time',
                    'description': 'Original provider readiness timestamp, never local queue receipt time.',
                },
                'event_id': {'type': 'integer', 'minimum': 1, 'description': 'Previously matched occurrence.'},
                'task_id': {'type': 'string', 'maxLength': OPTIONAL_FIELDS['task_id']},
                'edit_instructions_path': {'type': 'string', 'maxLength': OPTIONAL_FIELDS['edit_instructions_path']},
                'no_transcript': {'type': 'boolean', 'description': 'Persistent transcript opt-out for this recording occurrence.'},
            },
        },
        'responses': {
            202: {'description': 'Matched occurrence receipt accepted. Any new phase work is durably queued.'},
            200: {'description': 'Read-only match result or unmatched meeting.'},
            409: {'description': 'Ambiguous occurrence or conflicting recording UUID.'},
            422: {'description': 'Invalid payload or missing, malformed, or future provider timestamp.'},
        },
    }},
)
def recording_intake(request):
    data, error = parse_json_body(request)
    if error is not None:
        return error
    try:
        start, available = _validated(data)
        phase = data['event']
        if phase != MATCH_PHASE:
            record_token_use(request.auth_token)
        event = match_recording_event(data['meeting_id'], start)
    except RecordingIntakeError:
        return error_response('More than one event matches this occurrence', 'ambiguous_occurrence', status=409)
    except ValueError as exc:
        return error_response(str(exc), 'invalid_recording_event', status=422)
    if event is None:
        return JsonResponse({'matched': False, 'stage': phase})
    try:
        if data.get('event_id', event.pk) != event.pk:
            raise RecordingIdentityConflict('conflicting_event_id')
        if phase == MATCH_PHASE:
            verify_recording_identity(event, data['recording_uuid'])
            return JsonResponse({'matched': True, 'event_id': event.pk, 'stage': phase})
        result = receive_recording(
            event, phase=phase, recording_uuid=data['recording_uuid'], available_at=available,
            no_transcript=data.get('no_transcript', False), task_id=data.get('task_id', ''),
            edit_instructions_path=data.get('edit_instructions_path', ''),
        )
    except RecordingIdentityConflict:
        return error_response('A different recording occurrence is already bound to this event', 'conflicting_recording_identity', status=409)
    return JsonResponse(result, status=202)
