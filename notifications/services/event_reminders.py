"""
Event reminder job: checks for events starting in ~24h and ~20 min,
creates reminder notifications for the event audience (deduplicated)
and queues the templated email through the package mail app.

Wired to ``community_base.events.reminder_engine`` so AISL and DTC share
the same timing windows, content formatting, and idempotent reminder logic.
"""

import logging

from community_base.events.reminder_engine import (
    AudienceMember,
    AudienceReason,
    preview_event_reminders,
    run_reminder_cycle,
)

from accounts.services.timezones import format_user_datetime

logger = logging.getLogger(__name__)


class AislReminderAdapter:
    """AISL adapter for ``community_base.events.reminder_engine``."""

    def __init__(self, *, include_cohort: bool):
        self.include_cohort = include_cohort

    def reconcile_pending_reminders(self, now):
        del now
        return 0, 0

    def get_candidate_events(self, interval, window_start, window_end):
        from events.models import Event

        qs = Event.objects.filter(
            start_datetime__gte=window_start,
            start_datetime__lte=window_end,
        ).exclude(status__in=['draft', 'cancelled'])
        if interval == '24h':
            qs = qs.select_related('event_series')
        return qs

    def event_intervals(self, event):
        del event
        return ('24h', '20m')

    def resolve_audience(self, event):
        from events.services.event_audience import resolve_event_audience

        members = resolve_event_audience(
            event,
            include_cohort=self.include_cohort,
            include_book_club=False,
        )
        return [
            AudienceMember(
                user=m.user,
                email=getattr(m.user, 'email', '') or '',
                reasons=[
                    AudienceReason(source=r.source, label=r.label)
                    for r in m.reasons
                ],
            )
            for m in members
        ]

    def recipient_key(self, member):
        return member.user.pk

    def already_reminded_keys(self, event, interval):
        from notifications.models import EventReminderLog

        return set(
            EventReminderLog.objects.filter(
                event=event, interval=interval, user__isnull=False,
            ).values_list('user_id', flat=True),
        )

    def email_skip_status(self, member):
        from events.services.event_audience import email_skip_status

        return email_skip_status(member.user, member.signed_up)

    def format_event_datetime(self, event, member):
        return format_user_datetime(event.start_datetime, member.user)

    def reminder_url(self, event, member):
        from events.services.event_audience import cohort_session_path

        return cohort_session_path(event, member.user.pk) or None

    def deliver_reminder(
        self,
        *,
        event,
        member,
        interval,
        title,
        body,
        url,
        send_email,
    ):
        from notifications.services.notification_service import NotificationService

        if not send_email:
            skip = self.email_skip_status(member)
            if skip:
                logger.info(
                    'Event reminder email suppressed event_id=%s user_id=%s '
                    'interval=%s reason=%s',
                    event.pk, member.user.pk, interval, skip,
                )
        result = NotificationService.create_event_reminder(
            event=event,
            user=member.user,
            interval=interval,
            title=title,
            body=body,
            url=url,
            send_email=send_email,
        )
        return bool(result)

    def after_24h_event(self, event):
        from notifications.models import EventReminderLog
        from notifications.services.slack_announcements import post_slack_announcement

        if event.event_series_id and event.event_series.is_hidden:
            return
        _, slack_guard_created = EventReminderLog.objects.get_or_create(
            event=event,
            user=None,
            interval='24h_slack',
        )
        if slack_guard_created:
            try:
                post_slack_announcement('event', event)
            except Exception:
                logger.exception(
                    'Failed to post Slack reminder for event %s', event.slug,
                )


def _remind_audience(event, interval, title, body_for):
    """Compatibility helper preserved for callers/tests."""
    from integrations.config import event_reminders_include_cohort_enabled

    adapter = AislReminderAdapter(
        include_cohort=event_reminders_include_cohort_enabled(),
    )
    already = adapter.already_reminded_keys(event, interval)
    count = 0
    for member in adapter.resolve_audience(event):
        if member.user.pk in already:
            continue
        skip = adapter.email_skip_status(member)
        event_datetime = adapter.format_event_datetime(event, member)
        if adapter.deliver_reminder(
            event=event,
            member=member,
            interval=interval,
            title=title,
            body=body_for(event_datetime),
            url=adapter.reminder_url(event, member),
            send_email=not skip,
        ):
            count += 1
    return count


def preview_reminder_audience(event):
    """Dry run of the 24h/20m reminder audience for one event."""
    from integrations.config import (
        event_reminders_include_cohort_enabled,
        site_base_url,
    )

    include_cohort = event_reminders_include_cohort_enabled()
    adapter = AislReminderAdapter(include_cohort=include_cohort)
    join_url = f"{site_base_url().rstrip('/')}{event.get_join_url()}"
    preview = preview_event_reminders(
        adapter,
        event,
        site_base_url=site_base_url(),
        join_url=join_url,
        include_cohort=include_cohort,
    )
    for row in preview['results']:
        row['user_id'] = int(row.pop('recipient_key'))
    return preview


def check_event_reminders():
    """Check for upcoming events and create reminder notifications."""
    from integrations.config import event_reminders_include_cohort_enabled

    adapter = AislReminderAdapter(
        include_cohort=event_reminders_include_cohort_enabled(),
    )
    result = run_reminder_cycle(adapter)
    if result.sent_24h > 0:
        logger.info('Created %d 24h event reminders', result.sent_24h)
    if result.sent_20m > 0:
        logger.info('Created %d 20-min event reminders', result.sent_20m)
    return result
