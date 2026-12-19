"""Staff API for starting and inspecting the authorized AI Hero pilot."""

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from accounts.auth import token_required
from api.openapi import openapi_spec
from api.safety import error_response
from api.utils import parse_json_body, require_methods
from email_app.services.aihero_sequence import authorized_email, get_sequence, start_pilot

_EMAIL_SCHEMA = {"type": "string", "format": "email"}
_COMMON_RESPONSES = {
    200: {"description": "Sequence start, next eligible dispatch time, and ordered step delivery states."},
    401: {"description": "Missing, invalid, or non-staff token."},
    403: {"description": "The requested address is outside the configured pilot."},
    422: {"description": "Exactly one recipient address is required."},
}


def _step_payload(step, *, stopped):
    state = "scheduled"
    if stopped:
        state = "stopped"
    payload = {
        "day": step.day,
        "scheduled_at": step.scheduled_at.isoformat(),
        "state": state,
        "delivery_id": None,
        "external_message_id": None,
        "idempotency_key": None,
    }
    if step.delivery is not None:
        payload.update(
            state=step.delivery.state,
            delivery_id=str(step.delivery_id),
            external_message_id=step.delivery.external_message_id or None,
            idempotency_key=step.delivery.idempotency_key,
        )
    return payload


def _time_payload(value):
    if value is not None:
        return value.isoformat()
    return None


def _schedule_response(enrollment):
    stopped = enrollment.stopped_at is not None
    steps = enrollment.steps.select_related("delivery")
    return JsonResponse({
        "started_at": enrollment.started_at.isoformat(),
        "next_at": _time_payload(enrollment.next_at),
        "stopped_at": _time_payload(enrollment.stopped_at),
        "steps": [_step_payload(step, stopped=stopped) for step in steps],
    })


def _recipient_error():
    return error_response("Supply exactly one recipient email.", "validation_error", status=422)


def _outside_pilot_error():
    return error_response("The recipient is outside the AI Hero pilot.", "outside_pilot", status=403)


@token_required(structured_errors=True, read_only=True)
@require_methods("GET", structured_errors=True)
@openapi_spec(
    tag="AI Hero",
    methods={"GET": {
        "summary": "Read the authorized AI Hero pilot schedule",
        "query": {"recipient": {**_EMAIL_SCHEMA, "required": True}},
        "responses": {**_COMMON_RESPONSES, 404: {"description": "No pilot sequence was found."}},
    }},
)
def aihero_schedule(request):
    targets = request.GET.getlist("recipient")
    if len(targets) != 1 or not targets[0].strip():
        return _recipient_error()
    recipient = authorized_email(targets[0])
    if not recipient:
        return _outside_pilot_error()
    enrollment = get_sequence(recipient)
    if enrollment is None:
        return error_response("No AI Hero sequence was found.", "sequence_not_found", status=404)
    return _schedule_response(enrollment)


@token_required(structured_errors=True)
@csrf_exempt
@require_methods("POST", structured_errors=True)
@openapi_spec(
    tag="AI Hero",
    methods={"POST": {
        "summary": "Start the authorized AI Hero pilot",
        "description": "Requires an active, confirmed, subscribed AI Hero learner. Repeats preserve the original schedule.",
        "request_body": {"properties": {"recipient": _EMAIL_SCHEMA}, "required": ["recipient"]},
        "responses": {**_COMMON_RESPONSES, 409: {"description": "The learner is ineligible for the pilot."}},
    }},
)
def aihero_pilot_start(request):
    body, error = parse_json_body(request)
    if error is not None:
        return error
    if not isinstance(body, dict) or set(body) != {"recipient"} or not isinstance(body["recipient"], str):
        return _recipient_error()
    recipient = authorized_email(body["recipient"])
    if not recipient:
        return _outside_pilot_error()
    enrollment = start_pilot(recipient)
    if enrollment is None:
        return error_response(
            "The pilot requires an active AI Hero enrollment, a confirmed address, and a newsletter subscription.",
            "pilot_ineligible",
            status=409,
        )
    return _schedule_response(enrollment)
