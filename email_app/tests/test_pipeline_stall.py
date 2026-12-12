"""GAP-12: stuck announcement (>15m) and failed payment/signup email jobs."""
import datetime
import json
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from django_q.models import Failure

from content.models import Cohort, Course
from content.models.course_announcement import CourseAnnouncement
from email_app.services.pipeline_stall import pipeline_status


class PipelineStallTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.course = Course.objects.create(title='C', slug='c-gap12', status='published')
        today = timezone.localdate()
        cls.cohort = Cohort.objects.create(course=cls.course, name='K', external_key='k-gap12',
                                           start_date=today, end_date=today + datetime.timedelta(days=30))

    def announcement(self, minutes_ago, **kwargs):
        defaults = dict(course=self.course, cohort=self.cohort, title='A', status=CourseAnnouncement.STATUS_PUBLISHED,
                        published_at=timezone.now() - datetime.timedelta(minutes=minutes_ago))
        defaults.update(kwargs)
        return CourseAnnouncement.objects.create(**defaults)

    def test_clean_when_nothing_pending(self):
        self.assertEqual(pipeline_status()['status'], 'OK')

    def test_published_older_than_15m_without_queue_is_stuck(self):
        a = self.announcement(16)
        status = pipeline_status()
        self.assertEqual(status['status'], 'FAIL')
        self.assertEqual([s['id'] for s in status['stuck_announcements']], [a.pk])

    def test_recent_queued_draft_and_cohortless_are_clean(self):
        self.announcement(5)
        self.announcement(60, email_queued_at=timezone.now())
        self.announcement(60, status=CourseAnnouncement.STATUS_DRAFT, published_at=None)
        self.announcement(60, cohort=None)
        self.assertEqual(pipeline_status()['status'], 'OK')

    def failure(self, func, minutes_ago):
        stopped = timezone.now() - datetime.timedelta(minutes=minutes_ago)
        return Failure.objects.create(id=f'f{func}{minutes_ago}'[:32], name='n', func=func, started=stopped, stopped=stopped,
                                      success=False, result='boom')

    def test_failed_payment_email_job_is_user_facing(self):
        self.failure('payments.services.webhook_handlers._send_payment_notification_email', 3)
        status = pipeline_status()
        self.assertEqual(status['status'], 'FAIL')
        self.assertEqual(len(status['failed_user_facing_jobs']), 1)
        self.assertEqual(status['route']['payment_signup_email_failed'], 'USER-FACING')

    def test_old_or_unrelated_failures_ignored(self):
        self.failure('payments.services.webhook_handlers._send_payment_notification_email', 30)
        self.failure('content.services.something_else', 1)
        self.assertEqual(pipeline_status()['status'], 'OK')

    def test_command_json_and_exit_code(self):
        out = StringIO()
        call_command('check_email_pipeline', stdout=out)
        self.assertEqual(json.loads(out.getvalue())['status'], 'OK')
        self.announcement(20)
        with self.assertRaises(SystemExit) as ctx:
            call_command('check_email_pipeline', stdout=StringIO())
        self.assertEqual(ctx.exception.code, 1)
