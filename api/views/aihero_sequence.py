"""Staff API for inspecting AI Hero schedules and managing enrollment links."""

from community_base.mail.sequences import Eligibility
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt

from accounts.auth import token_required
from accounts.models import User
from api.openapi import openapi_spec
from api.safety import error_response
from api.utils import parse_json_body, require_methods
from email_app.services.aihero_reactivation import reactivation_url
from email_app.services.aihero_sequence import (
    SEQUENCE_KEY,
    authorized_email,
    eligibility,
    get_sequence,
    rollout_enabled,
    single_email,
    start_pilot,
)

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
        "summary": "Read a learner's AI Hero email schedule",
        "query": {"recipient": {**_EMAIL_SCHEMA, "required": True}},
        "responses": {**_COMMON_RESPONSES, 404: {"description": "No AI Hero sequence was found."}},
    }},
)
def aihero_schedule(request):
    targets = request.GET.getlist("recipient")
    if len(targets) != 1 or not targets[0].strip():
        return _recipient_error()
    recipient = single_email(targets[0])
    if not recipient:
        return _recipient_error()
    if not rollout_enabled() and not authorized_email(recipient):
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


@never_cache
@token_required(structured_errors=True)
@csrf_exempt
@require_methods("POST", structured_errors=True)
@openapi_spec(
    tag="AI Hero",
    methods={"POST": {
        "summary": "Generate one signed AI Hero reactivation link for a learner",
        "request_body": {"properties": {"recipient": _EMAIL_SCHEMA}, "required": ["recipient"]},
        "responses": {
            200: {"description": "Private recipient link. Issuing it does not start the sequence."},
            401: {"description": "Missing, invalid, or non-staff token."},
            404: {"description": "No eligible learner at the primary address."},
            422: {"description": "One valid recipient address is required."},
        },
    }},
)
def aihero_reactivation_link(request):
    body, error = parse_json_body(request)
    if error is not None:
        return error
    if not isinstance(body, dict) or set(body) != {"recipient"}:
        return _recipient_error()
    recipient = single_email(body["recipient"])
    if not recipient:
        return _recipient_error()
    user = User.objects.filter(email__iexact=recipient).first()
    if not rollout_enabled() or eligibility(key=SEQUENCE_KEY, user=user) is not Eligibility.READY:
        return error_response("No eligible AI Hero learner was found.", "learner_not_found", status=404)
    return JsonResponse({"url": reactivation_url(user)})
