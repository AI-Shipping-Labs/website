"""Deterministic Dapier intake; MP4 processing never waits for a transcript."""

from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import quote

from django.db import transaction

from events.models import Event, RecordingIntakeReceipt, RecordingPreparation
from events.services.recording_transcript import refresh_transcript_from_zoom

MATCH_PHASE = 'recording.match'
VIDEO_PHASE = 'recording.completed'
TRANSCRIPT_PHASE = 'recording.transcript_completed'
PROCESSING_PHASES = {VIDEO_PHASE, TRANSCRIPT_PHASE}


class RecordingIntakeError(ValueError):
    pass


def match_recording_event(meeting_id, start):
    candidates = list(Event.objects.filter(
        zoom_meeting_id=str(meeting_id),
        start_datetime__gte=start - timedelta(hours=3),
        start_datetime__lte=start + timedelta(hours=3),
    ).exclude(status='cancelled')[:2])
    if len(candidates) > 1:
        raise RecordingIntakeError('ambiguous_occurrence')
    if candidates:
        return candidates[0]
    return None


class RecordingIdentityConflict(RecordingIntakeError):
    pass


def verify_recording_identity(event, recording_uuid):
    if event.recording_zoom_uuid and event.recording_zoom_uuid != recording_uuid:
        raise RecordingIdentityConflict('conflicting_recording_identity')


def receive_recording(event, *, phase, recording_uuid, available_at,
                      no_transcript=False, task_id='', edit_instructions_path=''):
    """Persist occurrence policy and the launch claim before workers can see it."""
    try:
        event = _record_receipt(
            event.pk, phase, recording_uuid, available_at,
            no_transcript=no_transcript, task_id=task_id, edit_instructions_path=edit_instructions_path,
        )
    except RecordingIdentityConflict:
        from events.services.recording_pipeline_alerts import deliver_pipeline_alert

        deliver_pipeline_alert(
            event, f'Conflicting recording identity (event {event.pk})',
            'A recording lifecycle notification names a different Zoom occurrence '
            'from this event canonical recording. Intake was rejected without '
            'overwriting recording or transcript state. Review the event mapping.',
        )
        raise
    return {
        'matched': True, 'event_id': event.pk, 'stage': phase,
        'no_transcript': event.recording_no_transcript,
    }


def _enqueue_receipt(event, phase, recording_uuid, *, prepare):
    from jobs.tasks import async_task, build_task_name

    # Django-Q's ORM broker writes on the same connection as the receipt.
    if prepare:
        async_task(
            'events.services.recording_preparation.dispatch_preparation', event.pk,
            task_name=build_task_name('Dispatch recording preparation', f'event #{event.pk}', phase),
        )

    if phase == VIDEO_PHASE or not event.recording_no_transcript:
        async_task(
            'events.services.recording_intake.process_recording',
            event.pk, phase, recording_uuid,
            task_name=build_task_name('Process Zoom recording intake', f'event #{event.pk}', phase),
        )


def _mark_video_available(event, available_at):
    if event.recording_zoom_available_at is None or available_at < event.recording_zoom_available_at:
        event.recording_zoom_available_at = available_at
        event.save(update_fields=['recording_zoom_available_at', 'updated_at'])


def process_recording(event_id, phase, recording_uuid):
    event = Event.objects.get(pk=event_id)
    if phase == TRANSCRIPT_PHASE and event.recording_no_transcript:
        return
    instance = SimpleNamespace(zoom_meeting_id=quote(quote(recording_uuid, safe=''), safe=''))
    from integrations.services.zoom import get_meeting_recordings

    data = get_meeting_recordings(instance)
    refresh_transcript_from_zoom(event, source='Zoom recording intake', data=data)
    if phase != TRANSCRIPT_PHASE:
        return
    from events.services.recording_transcript import enqueue_recording_transcript_task

    enqueue_recording_transcript_task(event, source='Zoom transcript intake')


def mark_preparation_ready(event, available_at, recording_uuid):
    preparation, created = RecordingPreparation.objects.get_or_create(
        event=event,
        defaults={'ready_at': available_at, 'recording_uuid': recording_uuid},
    )
    if created:
        return
    ready_at = min(preparation.ready_at, available_at)
    if preparation.ready_at != ready_at or (recording_uuid and not preparation.recording_uuid):
        preparation.ready_at = ready_at
        preparation.recording_uuid = preparation.recording_uuid or recording_uuid
        preparation.save(update_fields=['ready_at', 'recording_uuid', 'updated_at'])


def _store_occurrence_policy(event, recording_uuid, no_transcript, task_id, edit_instructions_path):
    fields = {
        'recording_zoom_uuid': recording_uuid,
        'recording_no_transcript': event.recording_no_transcript or no_transcript,
        'recording_task_id': task_id or event.recording_task_id,
        'recording_edit_instructions_path': edit_instructions_path or event.recording_edit_instructions_path,
    }
    changed = []
    for field, value in fields.items():
        if getattr(event, field) != value:
            setattr(event, field, value)
            changed.append(field)
    if changed:
        event.save(update_fields=[*changed, 'updated_at'])


def _preparation_available_at(event, phase, available_at):
    if event.recording_no_transcript:
        return event.recording_zoom_available_at
    if phase == TRANSCRIPT_PHASE:
        return available_at
    return None


@transaction.atomic
def _record_receipt(event_id, phase, recording_uuid, available_at, *, no_transcript, task_id, edit_instructions_path):
    event = Event.objects.select_for_update().get(pk=event_id)
    verify_recording_identity(event, recording_uuid)
    receipt, created = RecordingIntakeReceipt.objects.get_or_create(
        recording_uuid=recording_uuid, phase=phase, defaults={'event': event},
    )
    if receipt.event_id != event_id:
        raise RecordingIdentityConflict('conflicting_recording_identity')
    _store_occurrence_policy(event, recording_uuid, no_transcript, task_id, edit_instructions_path)
    if phase == VIDEO_PHASE:
        _mark_video_available(event, available_at)
    ready_at = _preparation_available_at(event, phase, available_at)
    if ready_at is not None:
        mark_preparation_ready(event, ready_at, recording_uuid)
    if created:
        _enqueue_receipt(event, phase, recording_uuid, prepare=ready_at is not None)
    return event
