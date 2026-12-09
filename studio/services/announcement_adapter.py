"""AISL consumer adapter for community_base shared service announcements."""

from __future__ import annotations

from community_base.mail.announcements import (
    AnnouncementError,
    AnnouncementRecipient,
    AudienceOption,
    ResolvedAudience,
)
from django.urls import reverse

from content.models.cohort import Cohort
from content.models.enrollment import Enrollment
from email_app.package_mail import relay_sender
from events.models import Event, EventRegistration, EventSeries, SeriesRegistration

MAIL_PURPOSE = "service_announcement"


class AislAnnouncementAdapter:
    """Resolve event, event_series, and course_cohort audiences for AISL."""

    def resolve_audience(
        self,
        scope_type: str,
        scope_id: str,
        audience_mode: str | None = None,
    ) -> ResolvedAudience:
        if scope_type == "event":
            return self._resolve_event(scope_id, audience_mode)
        if scope_type == "event_series":
            return self._resolve_series(scope_id, audience_mode)
        if scope_type == "course_cohort":
            return self._resolve_cohort(scope_id, audience_mode)
        raise AnnouncementError(f"Unsupported announcement scope: {scope_type}")

    def _resolve_event(self, scope_id: str, audience_mode: str | None) -> ResolvedAudience:
        try:
            event = Event.objects.get(pk=int(scope_id))
        except (ValueError, TypeError, Event.DoesNotExist) as exc:
            raise AnnouncementError("Event not found.") from exc

        mode = audience_mode or "confirmed"
        if mode not in {"confirmed", "attended"}:
            raise AnnouncementError(f"Unsupported event audience mode: {mode}")

        confirmed_qs = (
            EventRegistration.objects.filter(event=event, user__is_active=True)
            .select_related("user")
            .order_by("user__email")
        )
        attended_qs = confirmed_qs.filter(joined_at__isnull=False)
        active_qs = attended_qs if mode == "attended" else confirmed_qs
        recipients = tuple(
            AnnouncementRecipient(
                email=reg.user.email,
                user=reg.user,
                context={"event_title": event.title},
            )
            for reg in active_qs
            if reg.user and reg.user.email
        )
        return ResolvedAudience(
            scope_type="event",
            scope_id=str(event.pk),
            scope_label=event.title,
            audience_mode=mode,
            audience_label=(
                "Attended participants" if mode == "attended" else "Registered participants"
            ),
            options=(
                AudienceOption("confirmed", "Registered participants", confirmed_qs.count()),
                AudienceOption("attended", "Attended participants", attended_qs.count()),
            ),
            recipients=recipients,
            back_url=reverse("studio_event_edit", kwargs={"event_id": event.pk}),
            back_label=event.title,
            mail_purpose=MAIL_PURPOSE,
            sender_id=relay_sender(MAIL_PURPOSE),
            mail_category="events",
        )

    def _resolve_series(self, scope_id: str, audience_mode: str | None) -> ResolvedAudience:
        try:
            series = EventSeries.objects.get(pk=int(scope_id))
        except (ValueError, TypeError, EventSeries.DoesNotExist) as exc:
            raise AnnouncementError("Event series not found.") from exc

        mode = audience_mode or "confirmed"
        if mode != "confirmed":
            raise AnnouncementError(f"Unsupported series audience mode: {mode}")

        regs = (
            SeriesRegistration.objects.filter(event_series=series, user__is_active=True)
            .select_related("user")
            .order_by("user__email")
        )
        recipients = tuple(
            AnnouncementRecipient(
                email=reg.user.email,
                user=reg.user,
                context={"series_name": series.name},
            )
            for reg in regs
            if reg.user and reg.user.email
        )
        return ResolvedAudience(
            scope_type="event_series",
            scope_id=str(series.pk),
            scope_label=series.name,
            audience_mode=mode,
            audience_label="Series registrants",
            options=(AudienceOption("confirmed", "Series registrants", len(recipients)),),
            recipients=recipients,
            back_url=reverse("studio_event_series_detail", kwargs={"series_id": series.pk}),
            back_label=series.name,
            mail_purpose=MAIL_PURPOSE,
            sender_id=relay_sender(MAIL_PURPOSE),
            mail_category="events",
        )

    def _resolve_cohort(self, scope_id: str, audience_mode: str | None) -> ResolvedAudience:
        try:
            cohort = Cohort.objects.select_related("course").get(pk=int(scope_id))
        except (ValueError, TypeError, Cohort.DoesNotExist) as exc:
            raise AnnouncementError("Course cohort not found.") from exc

        mode = audience_mode or "enrolled_cohort"
        if mode != "enrolled_cohort":
            raise AnnouncementError(f"Unsupported cohort audience mode: {mode}")

        enrollments = (
            Enrollment.objects.filter(
                course_id=cohort.course_id,
                unenrolled_at__isnull=True,
                user__is_active=True,
                user__cohort_enrollments__cohort=cohort,
            )
            .select_related("user")
            .distinct()
            .order_by("user__email")
        )
        recipients = tuple(
            AnnouncementRecipient(
                email=item.user.email,
                user=item.user,
                context={
                    "course_title": cohort.course.title,
                    "cohort_name": cohort.name,
                },
            )
            for item in enrollments
            if item.user and item.user.email
        )
        return ResolvedAudience(
            scope_type="course_cohort",
            scope_id=str(cohort.pk),
            scope_label=f"{cohort.course.title} - {cohort.name}",
            audience_mode=mode,
            audience_label=f"Enrolled in {cohort.name}",
            options=(
                AudienceOption("enrolled_cohort", f"Enrolled in {cohort.name}", len(recipients)),
            ),
            recipients=recipients,
            back_url=reverse(
                "studio_course_announcement_list", kwargs={"course_id": cohort.course_id}
            ),
            back_label=cohort.course.title,
            mail_purpose=MAIL_PURPOSE,
            sender_id=relay_sender(MAIL_PURPOSE),
            mail_category="courses",
        )
