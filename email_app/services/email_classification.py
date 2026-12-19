"""Central email kind classification and sender resolution."""

from integrations.config import get_config

EMAIL_KIND_TRANSACTIONAL = "transactional"
EMAIL_KIND_PROMOTIONAL = "promotional"

TRANSACTIONAL_FROM_KEY = "RELAY_TRANSACTIONAL_FROM_EMAIL"
PROMOTIONAL_FROM_KEY = "RELAY_PROMOTIONAL_FROM_EMAIL"
WELCOME_FROM_KEY = "RELAY_WELCOME_FROM_EMAIL"
CALENDAR_FROM_KEY = "RELAY_CALENDAR_FROM_EMAIL"

DEFAULT_TRANSACTIONAL_FROM_EMAIL = "noreply@aishippinglabs.com"
DEFAULT_PROMOTIONAL_FROM_EMAIL = "content@aishippinglabs.com"
DEFAULT_WELCOME_FROM_EMAIL = "welcome@aishippinglabs.com"
DEFAULT_CALENDAR_FROM_EMAIL = "AI Shipping Labs <content@aishippinglabs.com>"

# community_invite is transactional: it grants access to the paid/member
# community. lead_magnet_delivery is transactional: it delivers a resource the
# recipient explicitly requested, not an unsolicited marketing campaign.
TRANSACTIONAL_EMAIL_TYPES = {
    "welcome",
    "free_welcome",
    "payment_failed",
    "checkout_payment_failed",
    "payment_grace_failure_member",
    "payment_grace_failure_team",
    "payment_grace_reminder_member",
    "payment_grace_expired_member",
    "cancellation",
    "community_invite",
    "lead_magnet_delivery",
    "download_delivery",
    "event_reminder",
    # Issue #767: separate templates per signup vs newsletter-subscribe
    # flow. Both verify slugs and both reminders are transactional.
    "email_verification_signup",
    "email_verification_subscribe",
    "email_verification_signup_reminder",
    "email_verification_subscribe_reminder",
    "password_reset",
    "account_email_change_confirm",
    "account_email_changed_notice",
    "account_deletion_request",
    "account_deletion_completed",
    "event_registration",
    "event_rescheduled",
    "event_cancelled",
    "onboarding_submitted",
    "welcome_imported",
    # Issue #703: paid-signup automation.
    "cofounder_welcome",
    "staff_signup_notification",
    # Issue #959: staff heads-up when a known user joins Slack. Internal
    # transactional notification to the staff mailbox.
    "slack_join_notification",
    # Issue #847: tier-specific paid-signup welcomes. Transactional for
    # the same reason as cofounder_welcome — the recipient just paid, so
    # an unsubscribed paid user still receives their welcome.
    "basic_welcome",
    "premium_welcome",
    # Issue #976: "welcome back" email for a churned member re-subscribing.
    # Transactional like the other welcomes — a re-subscribing unsubscribed
    # paid member still receives it, with no unsubscribe footer.
    "welcome_back",
    # Issue #680: post-event follow-up (recap + recording + notes).
    # Transactional because the recipient registered for this event;
    # an unsubscribed user still receives it, same policy as
    # event_reminder / event_rescheduled.
    "post_event_followup",
    # Issue #1075: internal host/operator heads-up that a Zoom recording
    # has been uploaded and is ready for Studio review.
    "event_recording_ready",
    "workshop_processing_started",
    # Issue #1118: event-specific workshop-ready broadcast. Transactional
    # because the recipient explicitly registered for this event.
    "event_workshop_ready",
    # Issue #1557: explicit event-recap-ready notice to exact registrants.
    "event_recap_ready",
    # Issue #732: staff explicitly shared a sprint plan with the
    # member. Transactional because the recipient is a named paid
    # sprint participant and the email is about an artefact created
    # for them; unsubscribed users still receive it (same policy as
    # event_registration / event_reminder).
    "plan_shared",
    # Issue #1124: staff explicitly launches a sprint and introduces
    # enrolled members to their accountability partners. Transactional
    # because it is operational information for named sprint participants.
    "sprint_partner_intro",
    # Sprint-end progress recap for named sprint participants with a
    # member-owned shared plan. Transactional operational membership email.
    "sprint_end_recap",
    # Issue #960: Maven cohort auto-onboarding. The course welcome is
    # transactional — a Maven enrollee receives it as part of enrolling,
    # so an unsubscribed user still gets it. The removal heads-up is an
    # internal staff notification, transactional like
    # staff_signup_notification.
    "maven_welcome",
    "maven_enrollment_notification",
    "maven_cohort_removal_notification",
    # Staff note that a learner left a course; internal, like the other
    # staff heads-ups.
    "course_unenroll_notification",
    # The removed-student notice: account-continuity information about
    # access that just ended, so it stays deliverable to an unsubscribed
    # member (complaint / bounce suppression is applied by the caller).
    "maven_removal",
    # Issue #1133: one-week reminder nudging a paid member who received
    # their onboarding-link welcome but has not completed onboarding.
    # Transactional for the same reason as the welcomes and event_reminder
    # — the recipient is a paying member and this is an operational nudge,
    # so an unsubscribed paid member still receives it. It is NOT a welcome
    # type, so it sends from the transactional sender, not welcome@.
    "onboarding_reminder",
    # Issue #1696: community_base.coursework peer-review mail. Operational
    # course mail for an enrolled learner about their own project and the
    # reviews they owe, so an unsubscribed learner still receives it.
    "coursework.pool_ready",
    "coursework.project_results",
    "coursework.review_assigned",
    "coursework.review_received",
    "coursework.review_window_expired",
    "raw_transactional",
    # Issue #1895: linked course instructors and workshop authors get an
    # operational author mail when a member comments or replies on their
    # content. Transactional like the other author-facing operational
    # mail -- the newsletter unsubscribe flag does not suppress it and it
    # carries no unsubscribe footer; bounce/complaint suppression still
    # applies.
    "content_comment",
    # Issue #1942: first-publish notice to actively enrolled learners.
    # Transactional because enrollment is an explicit sign-up; newsletter
    # unsubscribed does not suppress; bounce/complaint still do.
    "course_announcement",
    # Shared registrant announcement (community-base v0.5.46): staff email
    # to an event's registrants, a series' registrants or a course cohort's
    # enrolled learners. Same standing as course_announcement and the event
    # mails: registration/enrollment is an explicit sign-up, so a newsletter
    # unsubscribe does not suppress it; bounce/complaint still do.
    "service_announcement",
    # Staff recorded a homework or project submission for the member
    # (``POST /api/submissions/on-behalf`` with ``notify``). Transactional:
    # it is about the member's own coursework record.
    "submission_recorded",
}

PROMOTIONAL_EMAIL_TYPES = {
    "aihero_sequence",
    "campaign",
    "campaign_repermission",
    "campaign_verify_deadline",
    "workshop_announcement",
    "sprint_week_start",
    "sprint_week_note_prompt",
    # Issue #1374: Book Club summary-publish announcements. Community-content
    # announcements, so the global unsubscribe + unsubscribe footer apply.
    "bookclub_chapter_summary",
    "bookclub_book_summary",
}

# Issue #937: welcome emails go out from a dedicated `welcome@` sender, but
# they MUST keep their transactional delivery semantics — an unsubscribed
# paid user still receives their welcome, and welcome mail gets no
# unsubscribe footer. So these stay a SUBSET of TRANSACTIONAL_EMAIL_TYPES;
# only the From address is overridden, never the classification.
WELCOME_EMAIL_TYPES = {
    "welcome",
    "free_welcome",
    "cofounder_welcome",
    "basic_welcome",
    "premium_welcome",
    "welcome_imported",
    # Issue #976: the returning-member "welcome back" email sends from
    # welcome@ like the other welcomes, keeping transactional semantics.
    "welcome_back",
    # Issue #960: the Maven course welcome sends from welcome@ like the
    # other welcomes, keeping its transactional delivery semantics.
    "maven_welcome",
}

# Guard against anyone editing one set without the other. If a welcome type
# is ever dropped from TRANSACTIONAL_EMAIL_TYPES it would silently lose its
# unsubscribe-bypass delivery semantics for paid users.
assert WELCOME_EMAIL_TYPES <= TRANSACTIONAL_EMAIL_TYPES, (
    "WELCOME_EMAIL_TYPES must be a subset of TRANSACTIONAL_EMAIL_TYPES so "
    "welcome emails keep transactional delivery semantics."
)


class EmailClassificationError(ValueError):
    """Raised when an email type has no explicit kind."""


def classify_email_type(email_type):
    """Return ``transactional`` or ``promotional`` for a known email type."""
    if email_type in TRANSACTIONAL_EMAIL_TYPES:
        return EMAIL_KIND_TRANSACTIONAL
    if email_type in PROMOTIONAL_EMAIL_TYPES:
        return EMAIL_KIND_PROMOTIONAL
    raise EmailClassificationError(
        f"Email type {email_type!r} is not classified as transactional or promotional."
    )


def get_sender_for_kind(email_kind):
    """Resolve the configured sender for an email kind.

    Sender addresses are Relay configuration and have no transport fallback.
    """
    if email_kind == EMAIL_KIND_TRANSACTIONAL:
        key = TRANSACTIONAL_FROM_KEY
        default = DEFAULT_TRANSACTIONAL_FROM_EMAIL
    elif email_kind == EMAIL_KIND_PROMOTIONAL:
        key = PROMOTIONAL_FROM_KEY
        default = DEFAULT_PROMOTIONAL_FROM_EMAIL
    else:
        raise EmailClassificationError(f"Unknown email kind: {email_kind!r}")

    return get_config(key, default)


def get_calendar_sender():
    """Sender and iCalendar ORGANIZER for event calendar invites.

    Invites come from content@ (decision 2026-11-02: invites must come from
    content, not from Alexey), not noreply@: Gmail only auto-adds an invite
    when the organizer is a sender the invitee has interacted with.
    """
    return get_config(CALENDAR_FROM_KEY, DEFAULT_CALENDAR_FROM_EMAIL)


def get_calendar_fallback_sender():
    """Configured Relay sender used when the calendar sender is not set up in Relay."""
    return get_sender_for_email_type("campaign")


def get_sender_for_email_type(email_type):
    """Resolve the configured From address for a specific email type.

    Welcome types (issue #937) resolve to the dedicated welcome sender via a
    per-type override on top of the transactional kind — their classification
    and delivery semantics are unchanged. Every other classified type
    delegates to ``get_sender_for_kind(classify_email_type(...))`` so
    behaviour is identical to before.

    ``None`` (or any unclassified type) falls back to the transactional
    sender, matching the historical ``email_kind='transactional'`` default
    of ``_send_relay`` — this covers low-level callers that render their own
    HTML and pass no template name (e.g. campaign preview sends pass
    ``'campaign'`` explicitly; transport tests pass nothing).
    """
    if email_type in WELCOME_EMAIL_TYPES:
        return get_config(WELCOME_FROM_KEY, DEFAULT_WELCOME_FROM_EMAIL)

    if email_type in PROMOTIONAL_EMAIL_TYPES:
        return get_sender_for_kind(EMAIL_KIND_PROMOTIONAL)

    return get_sender_for_kind(EMAIL_KIND_TRANSACTIONAL)


def relay_sender_id(sender):
    """Relay sender id (the mailbox local part) for a configured sender address."""
    mailbox = str(sender or "").rsplit("<", 1)[-1].rstrip("> ").strip()
    return mailbox.split("@", 1)[0].lower()
