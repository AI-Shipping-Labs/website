"""Detect a stalled email send pipeline (alert audit GAP-12, intake 04298cb8).

Two independent signals, read-only:

* ``stuck_announcements``: published course announcements for a cohort whose
  first-publish fan-out never claimed ``email_queued_at`` within the grace
  window (the 2 Dec 2026 silent ``send_course_announcement_email`` failure).
  Ops-only route.
* ``failed_user_facing_jobs``: failed django-q tasks in the window whose
  function is a payment or signup/welcome email. A buyer or new member did not
  get their mail: ``[USER-FACING]`` route.
"""
import datetime

from django.utils import timezone

STUCK_ANNOUNCEMENT_AFTER = datetime.timedelta(minutes=15)
FAILED_JOB_WINDOW = datetime.timedelta(minutes=15)
# Function path fragments of payment/signup email jobs.
USER_FACING_EMAIL_FUNC_MARKERS = (
    'payments.services.webhook_handlers._send_payment_notification_email',
    'accounts.services.free_welcome',
    'email_app.tasks.welcome_imported',
    'send_verification_email',
    'send_signup',
    'send_payment',
)


def stuck_announcements(now=None):
    from content.models.course_announcement import CourseAnnouncement  # noqa: PLC0415

    now = now or timezone.now()
    return list(
        CourseAnnouncement.objects.filter(
            status=CourseAnnouncement.STATUS_PUBLISHED,
            cohort__isnull=False,
            email_queued_at__isnull=True,
            published_at__lte=now - STUCK_ANNOUNCEMENT_AFTER,
        ).values('pk', 'title', 'published_at')
    )


def failed_user_facing_jobs(now=None):
    from django_q.models import Failure  # noqa: PLC0415

    now = now or timezone.now()
    rows = Failure.objects.filter(stopped__gte=now - FAILED_JOB_WINDOW).values('id', 'func', 'name', 'stopped')
    return [r for r in rows if any(m in (r['func'] or '') for m in USER_FACING_EMAIL_FUNC_MARKERS)]


def pipeline_status(now=None):
    stuck = stuck_announcements(now)
    failed = failed_user_facing_jobs(now)
    return {
        'status': 'FAIL' if (stuck or failed) else 'OK',
        'stuck_announcements': [{'id': s['pk'], 'title': s['title'][:80], 'published_at': s['published_at'].isoformat()} for s in stuck],
        'failed_user_facing_jobs': [{'id': f['id'], 'func': f['func'], 'stopped': f['stopped'].isoformat()} for f in failed],
        'route': {'announcement_stall': 'ops-only', 'payment_signup_email_failed': 'USER-FACING'},
    }
