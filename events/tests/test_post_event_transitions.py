"""Both publication orders reach the same occurrence-scoped delivery."""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from content.models import Workshop
from events.models import Event, EventRegistration
from events.services.workshop_announcement import AUTO_ANNOUNCE_START
from events.tasks.send_post_event_followup import send_post_event_followup_fanout
from events.tests.test_send_post_event_followup import accepted_batch

RECORDING = "https://recording.example.test/archive/test.mp4"
NOTES = "## Takeaways\n\nWe reviewed batch sizing and deployment timing."
ENQUEUE = "events.services.post_event_transitions.enqueue_post_event_followup"
SUBMIT = "events.tasks.send_post_event_followup.submit_transient_list"


class AttendeePublicationTransitionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        # Occurrences from AUTO_ANNOUNCE_START on use the checklist-gated
        # announcement (events/tests/test_workshop_announcement.py); this
        # file covers the attendee follow-up path for earlier ones.
        start = AUTO_ANNOUNCE_START - timedelta(days=2)
        cls.event = Event.objects.create(
            title="Test event", slug="test-occurrence", published=True,
            status="completed", start_datetime=start,
            end_datetime=start + timedelta(hours=1), required_level=0,
        )
        cls.registrant = get_user_model().objects.create_user(email="member@example.test")
        EventRegistration.objects.create(event=cls.event, user=cls.registrant)

    def save_event(self, **fields):
        for name, value in fields.items():
            setattr(self.event, name, value)
        with self.captureOnCommitCallbacks(execute=True):
            update_fields = set(fields)
            if "recap_notes" in update_fields:
                update_fields.add("recap_notes_html")
            self.event.save(update_fields=update_fields)

    @patch(ENQUEUE)
    def test_recording_first_then_published_notes(self, enqueue):
        self.save_event(recording_s3_url=RECORDING)
        enqueue.assert_not_called()
        self.save_event(recap_notes=NOTES)
        self.save_event(recap_notes=f"{NOTES}\n\nEdited.")
        enqueue.assert_called_once_with(self.event.pk)

    @patch(ENQUEUE)
    def test_notes_first_then_recording(self, enqueue):
        self.save_event(recap_notes=NOTES)
        enqueue.assert_not_called()
        self.save_event(recording_s3_url=RECORDING)
        enqueue.assert_called_once_with(self.event.pk)

    @patch(ENQUEUE)
    def test_unpublished_event_waits_even_with_both_assets(self, enqueue):
        self.save_event(published=False, recap_notes=NOTES, recording_s3_url=RECORDING)
        enqueue.assert_not_called()
        self.save_event(published=True)
        enqueue.assert_called_once_with(self.event.pk)

    @patch(ENQUEUE)
    @patch(SUBMIT, side_effect=accepted_batch)
    @patch("events.tasks.send_post_event_followup._verify_recording_asset")
    def test_workshop_requires_linked_published_writeup_and_retries_dedupe(self, verify, submit, enqueue):
        self.save_event(kind="workshop", recap_notes=NOTES, recording_s3_url=RECORDING)
        self.assertEqual(send_post_event_followup_fanout(self.event.pk)["reason"], "notes_unpublished")
        workshop = Workshop.objects.create(
            slug="approved-notes", title="Approved notes", date=timezone.localdate(),
            event=self.event, status="draft", description=NOTES,
            landing_required_level=0, pages_required_level=0, recording_required_level=0,
        )
        enqueue.assert_not_called()
        with self.captureOnCommitCallbacks(execute=True):
            workshop.status = "published"
            workshop.save(update_fields=["status"])
        enqueue.assert_called_once_with(self.event.pk)
        self.assertEqual(send_post_event_followup_fanout(self.event.pk)["count"], 1)
        self.assertEqual(send_post_event_followup_fanout(self.event.pk)["reason"], "no_recipients")
        verify.assert_called_once_with(self.event)
        self.assertEqual(submit.call_count, 1)
        context = submit.call_args.kwargs["context"]
        self.assertEqual(context["recap_url"], f"https://aishippinglabs.com{workshop.get_absolute_url()}")

    @patch("events.services.event_recap_notification.get_event_notice_statuses", return_value=[])
    @patch("events.services.event_recap_notification.submit_event_notice_campaign")
    def test_explicit_recap_does_not_preempt_the_managed_occurrence_email(self, submit, statuses):
        from events.services.event_recap_notification import notify_recap_ready

        self.save_event(zoom_meeting_id="test-meeting", recap_notes=NOTES)
        recap = notify_recap_ready(self.event)
        self.assertEqual(recap["emailed"], 0)
        self.assertEqual(recap["notified"], 1)
        submit.assert_not_called()

    @patch(ENQUEUE)
    def test_workshop_published_first_then_recording(self, enqueue):
        self.save_event(kind="workshop")
        with self.captureOnCommitCallbacks(execute=True):
            Workshop.objects.create(
                slug="workshop-first", title="Workshop first", date=timezone.localdate(),
                event=self.event, status="published", description=NOTES,
            )
        enqueue.assert_not_called()
        self.save_event(recording_s3_url=RECORDING)
        enqueue.assert_called_once_with(self.event.pk)
