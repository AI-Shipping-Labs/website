from datetime import datetime, timedelta, timezone

from community_base.mail.models import SequenceEnrollment
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from freezegun import freeze_time

from accounts.models import Token
from content.models.course import Course, Module, Unit, UserCourseProgress
from content.models.enrollment import Enrollment
from email_app.services.aihero_sequence import PILOT_SETTING, dispatch_due
from integrations.config import set_package_override

START = datetime(2026, 12, 19, 12, tzinfo=timezone.utc)
PILOT = "pilot@example.com"
SCHEDULE = "/api/aihero-sequence/schedule"
PILOT_START = "/api/aihero-sequence/pilot-start"
REACTIVATION_LINK = "/api/aihero-sequence/reactivation-link"


class AiheroOperatorApiTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model().objects
        pilot = users.create_user(email=PILOT, email_verified=True)
        operator = users.create_user(email="operator@example.com", is_staff=True)
        course = Course.objects.create(slug="aihero", title="AI Hero", status="published")
        module = Module.objects.create(course=course, slug="day-1", title="Day 1")
        unit = Unit.objects.create(module=module, slug="introduction", title="Introduction")
        enrolled_at = START - timedelta(days=2)
        with freeze_time(enrolled_at):
            cls.enrollment = Enrollment.objects.create(user=pilot, course=course)
            cls.progress = UserCourseProgress.objects.create(user=pilot, unit=unit, completed_at=enrolled_at)
        cls.token = Token.objects.create(user=operator, name="operator")
        # A previously minted token must lose staff access when its owner does.
        demoted = users.create_user(email="demoted@example.com", is_staff=True)
        cls.member_token = Token.objects.create(user=demoted, name="demoted")
        demoted.is_staff = False
        demoted.save(update_fields=["is_staff"])

    def setUp(self):
        set_package_override(PILOT_SETTING, PILOT, "test:2175")
        self.auth = {"HTTP_AUTHORIZATION": f"Token {self.token.key}"}

    def _start(self, target=PILOT, **auth):
        return self.client.post(PILOT_START, {"recipient": target}, content_type="application/json", **auth)

    def test_staff_can_start_existing_enrollment_once_and_read_the_original_due_dates(self):
        with freeze_time(START):
            start = self._start(PILOT.upper(), **self.auth).json()
        self.assertEqual(start["started_at"], START.isoformat())
        self.assertEqual(start["next_at"], START.isoformat())
        self.assertEqual([step["day"] for step in start["steps"]], list(range(1, 9)))
        self.assertEqual(
            [step["scheduled_at"] for step in start["steps"]],
            [(START + timedelta(days=offset)).isoformat() for offset in range(8)],
        )
        with freeze_time(START + timedelta(hours=4)):
            self.assertEqual(self._start(**self.auth).json(), start)
        self.assertEqual(self.client.get(SCHEDULE, {"recipient": PILOT}, **self.auth).json(), start)
        self._assert_historical_course_state()

    def _assert_historical_course_state(self):
        self.assertEqual(Enrollment.objects.count(), 1)
        self.enrollment.refresh_from_db()
        self.assertEqual(self.enrollment.enrolled_at, START - timedelta(days=2))
        self.assertIsNone(self.enrollment.unenrolled_at)
        self.progress.refresh_from_db()
        self.assertEqual(self.progress.completed_at, self.enrollment.enrolled_at)

    def test_schedule_reports_linked_delivery_reference_and_next_paced_dispatch(self):
        with freeze_time(START):
            self._start(**self.auth)
            self.assertEqual(dispatch_due(), 1)
        response = self.client.get(SCHEDULE, {"recipient": PILOT}, **self.auth).json()
        first, second = response["steps"][:2]
        run = SequenceEnrollment.objects.get()
        day_one = run.steps.get(day=1).delivery
        self.assertEqual(first["delivery_id"], str(day_one.pk))
        self.assertEqual(first["idempotency_key"], day_one.idempotency_key)
        self.assertEqual(first["state"], "pending")
        self.assertEqual(second["state"], "scheduled")
        self.assertEqual(response["next_at"], (START + timedelta(days=1)).isoformat())
        self.assertNotIn(PILOT, str(response))

    def test_schedule_reports_absence_without_starting_historical_enrollment(self):
        response = self.client.get(SCHEDULE, {"recipient": PILOT}, **self.auth)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "sequence_not_found")
        self.assertFalse(SequenceEnrollment.objects.exists())

    def test_schedule_stays_visible_after_the_learner_leaves_the_course(self):
        with freeze_time(START):
            self._start(**self.auth)
            self.enrollment.unenrolled_at = START
            self.enrollment.save(update_fields=["unenrolled_at"])
            self.assertEqual(dispatch_due(), 0)
        response = self.client.get(SCHEDULE, {"recipient": PILOT}, **self.auth)
        self.assertEqual(response.json()["stopped_at"], START.isoformat())
        self.assertEqual(response.json()["steps"][0]["state"], "stopped")

    def test_staff_token_and_exact_single_target_are_required(self):
        for auth in ({}, {"HTTP_AUTHORIZATION": f"Token {self.member_token.key}"}):
            with self.subTest(authenticated=bool(auth)):
                self.assertEqual(self.client.get(SCHEDULE, {"recipient": PILOT}, **auth).status_code, 401)
                self.assertEqual(self._start(**auth).status_code, 401)
        outside = "outside@example.com"
        self.assertEqual(self.client.get(SCHEDULE, {"recipient": outside}, **self.auth).status_code, 403)
        self.assertEqual(self._start(outside, **self.auth).status_code, 403)
        self.assertEqual(self._start([PILOT, outside], **self.auth).status_code, 422)
        targets = {"recipient": [PILOT, outside]}
        self.assertEqual(self.client.get(SCHEDULE, targets, **self.auth).status_code, 422)
        self.assertFalse(SequenceEnrollment.objects.exists())

    def test_pilot_checks_confirmation_subscription_and_active_course_enrollment(self):
        user = self.enrollment.user
        user.email_verified = False
        user.save(update_fields=["email_verified"])
        self.assertEqual(self._start(**self.auth).status_code, 409)
        user.email_verified = True
        user.unsubscribed = True
        user.save(update_fields=["email_verified", "unsubscribed"])
        self.assertEqual(self._start(**self.auth).status_code, 409)
        user.unsubscribed = False
        user.save(update_fields=["unsubscribed"])
        self.enrollment.unenrolled_at = START
        self.enrollment.save(update_fields=["unenrolled_at"])
        self.assertEqual(self._start(**self.auth).status_code, 409)
        self.assertFalse(SequenceEnrollment.objects.exists())

    @override_settings(AIHERO_SEQUENCE_ROLLOUT_ENABLED=True)
    def test_rollout_schedule_and_link_endpoints_keep_staff_boundary(self):
        learner = get_user_model().objects.create_user(email="past@example.com", email_verified=True)
        Enrollment.objects.create(user=learner, course=self.enrollment.course)
        target = {"recipient": learner.email}
        self.assertEqual(self.client.get(SCHEDULE, target, **self.auth).json()["code"], "sequence_not_found")
        denied = self.client.post(REACTIVATION_LINK, target, content_type="application/json")
        self.assertEqual(denied.status_code, 401)
        issued = self.client.post(REACTIVATION_LINK, target, content_type="application/json", **self.auth)
        self.assertIn("/courses/aihero/reactivate?token=", issued.json()["url"])
        self.assertFalse(SequenceEnrollment.objects.filter(user=learner).exists())
