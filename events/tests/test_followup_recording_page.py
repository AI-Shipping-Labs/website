"""The emailed event link opens the protected player for eligible viewers."""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from content.access import LEVEL_OPEN, LEVEL_REGISTERED
from content.models import Workshop
from events.models import Event

S3_URL = "https://recording.example.test/archive/fixture.mp4"
SIGN = "events.views.recording.build_recording_presigned_url"


class FollowupRecordingPageTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        now = timezone.now()
        cls.event = Event.objects.create(
            title="Protected recording", slug="protected-recording",
            status="completed", start_datetime=now - timedelta(days=1),
            published=True, kind="workshop", required_level=LEVEL_OPEN,
            recording_s3_url=S3_URL,
        )
        cls.workshop = Workshop.objects.create(
            title="Published write-up", slug="published-writeup", date=now.date(),
            event=cls.event, description="A walkthrough of the deployment.",
            status="published", landing_required_level=LEVEL_OPEN,
            pages_required_level=LEVEL_OPEN, recording_required_level=LEVEL_REGISTERED,
        )
        cls.viewer = get_user_model().objects.create_user(
            email="viewer@example.test", email_verified=True,
        )
        cls.stream = reverse(
            "event_recording_stream",
            kwargs={"event_id": cls.event.pk, "slug": cls.event.slug},
        )

    def test_entitled_workshop_viewer_gets_player_and_canonical_notes_link(self):
        self.client.force_login(self.viewer)
        response = self.client.get(self.event.get_absolute_url())
        self.assertContains(response, 'data-testid="event-protected-recording"')
        self.assertContains(response, 'data-source="self_hosted"')
        self.assertContains(response, self.stream)
        self.assertContains(response, self.workshop.get_absolute_url())
        self.assertNotContains(response, S3_URL)
        self.assertNotContains(response, "X-Amz-Signature")

    @patch(SIGN)
    def test_workshop_tier_applies_to_event_page_and_direct_stream(self, sign):
        response = self.client.get(self.event.get_absolute_url())
        self.assertNotContains(response, 'data-testid="event-protected-recording"')
        self.assertNotContains(response, self.stream)
        self.assertContains(response, 'data-testid="event-recording-signin"')
        self.assertContains(response, f'/accounts/login/?next={self.event.get_absolute_url()}')
        stream = self.client.get(self.stream)
        self.assertEqual(stream.status_code, 302)
        self.assertIn("/accounts/login/", stream["Location"])
        sign.assert_not_called()

    def test_ordinary_event_plays_without_a_workshop(self):
        event = Event.objects.create(
            title="Another occurrence", slug="another-occurrence", kind="standard",
            status="completed", start_datetime=self.event.start_datetime,
            published=True, recording_s3_url=S3_URL, required_level=LEVEL_OPEN,
            recap_notes="Published event notes.",
        )
        response = self.client.get(event.get_absolute_url())
        self.assertContains(response, 'data-source="self_hosted"')
        self.assertContains(response, f"{event.get_absolute_url()}/recording.mp4")
        self.assertNotContains(response, S3_URL)
