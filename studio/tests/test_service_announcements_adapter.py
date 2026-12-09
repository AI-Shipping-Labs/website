from __future__ import annotations

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from community_base.mail.models import EmailDelivery, ServiceAnnouncement
from content.models import Cohort, CohortEnrollment, Course, Enrollment
from events.models import Event, EventRegistration, EventSeries

User = get_user_model()


class AislServiceAnnouncementAdapterTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user(
            email="staff@aisl.test", password="pw", is_staff=True
        )
        self.user_a = User.objects.create_user(
            email="a@aisl.test", password="pw", unsubscribed=True
        )
        self.user_b = User.objects.create_user(email="b@aisl.test", password="pw")
        self.user_other = User.objects.create_user(email="other@aisl.test", password="pw")

        now = timezone.now()
        self.series = EventSeries.objects.create(name="AISL Series", slug="aisl-series")
        self.event = Event.objects.create(
            title="AISL Q&A",
            slug="aisl-qa",
            start_datetime=now + timedelta(days=1),
            status="upcoming",
            event_series=self.series,
        )
        self.other_event = Event.objects.create(
            title="Other Event",
            slug="other-event",
            start_datetime=now + timedelta(days=2),
            status="upcoming",
        )
        EventRegistration.objects.create(
            event=self.event, user=self.user_a, joined_at=now
        )
        EventRegistration.objects.create(event=self.event, user=self.user_b)
        EventRegistration.objects.create(event=self.other_event, user=self.user_other)

        self.course = Course.objects.create(title="AISL Course", slug="aisl-course")
        self.cohort_1 = Cohort.objects.create(
            course=self.course,
            external_key="c1",
            name="Cohort 1",
            mode="cohort",
            event_series=self.series,
        )
        self.cohort_2 = Cohort.objects.create(
            course=self.course,
            external_key="c2",
            name="Cohort 2",
            mode="cohort",
        )
        Enrollment.objects.create(course=self.course, user=self.user_a)
        Enrollment.objects.create(course=self.course, user=self.user_other)
        CohortEnrollment.objects.create(cohort=self.cohort_1, user=self.user_a)
        CohortEnrollment.objects.create(cohort=self.cohort_2, user=self.user_other)

    @override_settings(
        COMMUNITY_BASE={
            "MAIL_BACKEND": "memory",
            "JOBS_BACKEND": "sync",
            "SERVICE_ANNOUNCEMENT_ADAPTER": (
                "studio.services.announcement_adapter.AislAnnouncementAdapter"
            ),
            "MAIL_PREFERENCE_RESOLVER": (
                "community_base.accounts.preferences.resolve_mail_preference"
            ),
        }
    )
    def test_event_and_cohort_recipient_isolation_and_no_opt_in_mutation(self):
        self.client.force_login(self.staff)
        url = reverse(
            "community_base_mail_announcement_compose",
            kwargs={"scope_type": "course_cohort", "scope_id": str(self.cohort_1.pk)},
        )
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "AISL Course - Cohort 1")

        with self.captureOnCommitCallbacks(execute=True):
            send_resp = self.client.post(
                url,
                {
                    "audience_mode": "enrolled_cohort",
                    "subject": "Cohort 1 update",
                    "body": "Hello Cohort 1",
                    "action": "send",
                },
            )
        self.assertEqual(send_resp.status_code, 302)
        ann = ServiceAnnouncement.objects.get()
        self.assertEqual(ann.recipient_count, 1)
        self.assertTrue(
            EmailDelivery.objects.filter(recipient_email="a@aisl.test").exists()
        )
        self.assertFalse(
            EmailDelivery.objects.filter(recipient_email="other@aisl.test").exists()
        )
        self.user_a.refresh_from_db()
        self.assertTrue(self.user_a.unsubscribed)

        # Event attended mode only targets joined_at users.
        event_url = reverse(
            "community_base_mail_announcement_compose",
            kwargs={"scope_type": "event", "scope_id": str(self.event.pk)},
        )
        preview = self.client.post(
            event_url,
            {
                "audience_mode": "attended",
                "subject": "Followup",
                "body": "Thanks for attending!",
                "action": "preview",
            },
        )
        self.assertEqual(preview.status_code, 200)
        self.assertContains(preview, "Send to 1 recipient")
