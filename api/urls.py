"""URL routes for the JSON API.

Routes mounted under ``/api/`` from ``website/urls.py``. This module
hosts the contacts endpoints (issue #431) and the plans-API surface
(issue #433). Every route is JSON-in / JSON-out and gated by
``token_required``.

Path style: no trailing slash. The site-wide
``RemoveTrailingSlashMiddleware`` strips trailing slashes from any
request that doesn't go to admin/accounts/studio, so ``/api/sprints/``
gets 301-redirected to ``/api/sprints``. We register the slashless form
to match the contacts endpoints and skip that redirect on every API
call.
"""

from django.urls import path, register_converter

from api.views.aihero_sequence import aihero_pilot_start, aihero_reactivation_link, aihero_schedule
from api.views.aliases import user_aliases_add, user_aliases_remove
from api.views.articles import (
    article_preview_link,
    article_preview_token_regenerate,
)
from api.views.booking import (
    booking_booking_cancel,
    booking_bookings_collection,
    booking_call_request_approve,
    booking_call_request_decline,
    booking_call_request_detail,
    booking_call_requests_collection,
)
from api.views.books import (
    book_chapter_detail,
    book_chapter_pull_notes,
    book_chapters_collection,
    books_collection,
)
from api.views.books import (
    book_detail as book_api_detail,
)
from api.views.boot_timing import boot_timing_diagnostics
from api.views.call_profiles import (
    call_profile_detail,
    call_profiles_collection,
)
from api.views.campaign_relay_proof import (
    campaign_relay_proof_confirm,
    campaign_relay_proof_dry_run,
    campaign_relay_proof_stats,
)
from api.views.campaign_resume import campaign_resume
from api.views.campaign_scheduling import (
    campaign_schedule,
    campaign_send,
    campaign_test_send,
    campaign_unschedule,
)
from api.views.campaign_stop import campaign_cancel, campaign_stop
from api.views.campaign_verify import (
    campaign_deleted_users,
    campaign_unverified_deletion,
    unverified_audit_view,
)
from api.views.campaigns import (
    campaign_detail,
    campaign_recipient_assume_sent,
    campaign_recipient_count,
    campaign_recipient_retry,
    campaign_recipients,
    campaign_waves,
    campaigns_collection,
)
from api.views.checkpoints import (
    checkpoint_detail,
    checkpoint_move,
    week_checkpoints_create,
)
from api.views.cleanup_gates import cleanup_gates_diagnostics
from api.views.comments import (
    comment_edit,
    comment_hide,
    comment_reply,
    comment_restore,
    comments_collection,
)
from api.views.contact_tags import contact_tag_rename, contact_tags_collection
from api.views.contacts import (
    contacts_export,
    contacts_import,
    contacts_set_tags,
)
from api.views.content_lookup import content_lookup_detail
from api.views.course_access import (
    course_access_collection,
    course_access_detail,
)
from api.views.course_announcements import (
    course_announcement_detail,
    course_announcement_recipients,
    course_announcements_collection,
)
from api.views.course_certificates import (
    course_certificate_detail,
    course_certificates_collection,
)
from api.views.course_cohorts import (
    course_cohort_detail,
    course_cohorts_collection,
)
from api.views.course_coursework_inventory import course_coursework_inventory
from api.views.course_coursework_state import course_homework_detail, course_project_detail
from api.views.course_enrollments import (
    course_enrollment_detail,
    course_enrollments_collection,
)
from api.views.course_instructors import course_instructors
from api.views.course_peer_reviews import (
    course_peer_review_assignments,
    course_peer_reviews,
)
from api.views.crm_call_drafts import crm_call_drafts
from api.views.crm_calls import crm_calls
from api.views.crm_export import crm_export, crm_record_markdown_export
from api.views.docs import docs_page, openapi_json
from api.views.email_log import email_log_list
from api.views.email_templates import (
    RelayTemplateKeyConverter,
    email_template_detail,
    email_template_preview,
    email_template_publish,
)
from api.views.enrollments import (
    sprint_enrollment_detail,
    sprint_enrollments_collection,
)
from api.views.event_calendar_sync import event_sync_calendar
from api.views.event_guest_invitations import (
    event_by_id,
    event_guest_invitation_detail,
    event_guest_invitations,
)
from api.views.event_recording_edits import (
    event_recording_edit_complete,
    event_recording_edits,
)
from api.views.event_series import (
    event_series_collection,
    event_series_detail,
    event_series_occurrence_detail,
    event_series_occurrences_bulk,
    event_series_occurrences_reconcile,
    event_series_publish_drafts,
    event_series_zoom_meetings,
)
from api.views.events import (
    event_attach_transcript,
    event_detail,
    event_notify_recap,
    event_notify_recap_ready,
    event_notify_workshop_ready,
    event_promote_registrations_to_series,
    event_regenerate_banner,
    event_retry_recording_upload,
    event_sync_transcript,
    event_sync_zoom,
    events_collection,
)
from api.views.hosts import host_detail, hosts_collection
from api.views.instructors import (
    instructor_user,
    instructors_collection,
    instructors_reconcile,
)
from api.views.interview_notes import (
    interview_note_detail,
    interview_notes_create,
    plan_interview_notes,
    user_interview_notes,
)
from api.views.learning_history import course_learning_history
from api.views.mail_deliveries import mail_delivery_diagnostics
from api.views.marketing_pages import (
    marketing_page_detail,
    marketing_page_preview_link,
    marketing_page_preview_token_regenerate,
    marketing_pages_collection,
)
from api.views.maven_occurrences import (
    maven_occurrence_detail,
    maven_occurrence_key_correction,
    maven_occurrence_removal_reapply,
    maven_occurrence_step_retry,
    maven_occurrences_collection,
)
from api.views.maven_split_pairs import maven_occurrence_split_pairs
from api.views.onboarding import (
    onboarding_personas,
    onboarding_questionnaires,
    onboarding_response_detail,
    onboarding_responses_collection,
)
from api.views.payment_graces import (
    payment_grace_detail,
    payment_graces_collection,
)
from api.views.payment_mismatches import (
    payment_mismatch_detail,
    payment_mismatches_collection,
)
from api.views.plan_items import (
    deliverable_detail,
    next_step_detail,
    plan_deliverables,
    plan_next_steps,
    plan_resources,
    resource_detail,
)
from api.views.plan_sprints_ingest import plan_sprints_ingest
from api.views.plans import (
    plan_detail,
    plan_draft_first_sprint,
    plan_draft_first_sprint_apply,
    plan_draft_next_sprint,
    plan_move_unfinished,
    plan_send_ready_email,
    sprint_partner_intro_emails,
    sprint_plans_bulk_import,
    sprint_plans_collection,
    sprint_plans_send_ready_emails,
)
from api.views.pods import (
    cohort_roster,
    pod_artifact_detail,
    pod_artifacts,
    pod_detail,
    pod_meeting_detail,
    pod_meetings,
    pod_member_detail,
    pod_members,
    pod_message_hide,
    pod_message_restore,
    pod_messages,
    pod_request_retired,
    pod_requests,
    pods_collection,
    sprint_roster,
)
from api.views.questionnaire_responses import (
    questionnaire_response_detail as questionnaire_response_by_id,
)
from api.views.questionnaire_responses import questionnaire_responses_collection
from api.views.redirects import (
    redirect_detail,
    redirects_bulk_upsert,
    redirects_collection,
)
from api.views.schedule_diagnostics import schedule_diagnostics
from api.views.ses_events_list import ses_events_dispatch
from api.views.signup_analytics import signup_analytics_report
from api.views.sprints import (
    sprint_accountability_partners,
    sprint_accountability_randomize,
    sprint_detail,
    sprint_progress_evidence,
    sprint_roster_activity,
    sprints_collection,
)
from api.views.stripe_webhooks import (
    stripe_webhooks_deliveries,
    stripe_webhooks_replay,
    stripe_webhooks_status,
    stripe_webhooks_verify,
)
from api.views.submission_reads import submission_on_behalf
from api.views.submissions_on_behalf import course_homework_list
from api.views.subscription_reconciliation import (
    reconciliation_run_detail,
    reconciliation_runs_dispatch,
)
from api.views.sync_sources import (
    sync_history_collection,
    sync_history_detail,
    sync_source_trigger,
    sync_source_webhook_secret,
    sync_sources_collection,
)
from api.views.tier_overrides import tier_overrides_collection, tier_overrides_revoke
from api.views.tier_reconcile import (
    tier_reconcile_apply,
    tier_reconcile_diagnostics,
)
from api.views.triggers import (
    deliveries_collection,
    emissions_collection,
    subscription_detail,
    subscriptions_collection,
    widget_detail,
    widgets_collection,
)
from api.views.user_merge import merge_users
from api.views.users import (
    user_activity,
    user_clear_bounce,
    user_course_progress,
    user_crm_record,
    user_detail,
    user_email_log,
    user_mark_bounced,
    user_ses_events,
    user_slack_membership_check,
    user_tags_add,
    user_tags_remove,
    users_collection,
)
from api.views.utm_campaigns import (
    utm_campaign_detail,
    utm_campaign_link_detail,
    utm_campaign_links_collection,
    utm_campaigns_collection,
)
from api.views.weeks import plan_weeks_collection, week_detail, week_note_detail
from api.views.whoami import whoami
from api.views.worker import (
    worker_task_detail,
    worker_tasks_collection,
    worker_tasks_failed,
)
from api.views.worker_intents import worker_intents_dead_summary
from api.views.workshop_previews import (
    workshop_preview_link,
    workshop_preview_token_regenerate,
)

# Framework URLconf: retain this existing central route table to preserve ordered
# dispatch and OpenAPI discovery; splitting all API routes is outside this repair.
register_converter(RelayTemplateKeyConverter, "relay_template_key")

from api.views.recording_intake import recording_intake
from api.views.recording_source import (
    recording_preparation_source,
    recording_preparation_status,
    workshop_review_draft,
)

urlpatterns = [
    path("aihero-sequence/pilot-start", aihero_pilot_start, name="api_aihero_sequence_pilot_start"),
    path("aihero-sequence/schedule", aihero_schedule, name="api_aihero_sequence_schedule"),
    path("aihero-sequence/reactivation-link", aihero_reactivation_link, name="api_aihero_reactivation_link"),
    path("events/<slug:slug>/preparation", recording_preparation_status, name="api_recording_preparation_status"),
    path("events/<slug:slug>/preparation-source", recording_preparation_source, name="api_recording_preparation_source"),
    path("events/<slug:slug>/workshop-draft", workshop_review_draft, name="api_workshop_review_draft"),
    path("recording-intake", recording_intake, name="api_recording_intake"),
    path("courses/<slug:slug>/learning-activity", course_learning_history, name="api_course_learning_activity"),
    # ---- API documentation (issue #722) -------------------------------
    # Staff-only Swagger UI page + raw OpenAPI JSON. These two routes
    # are deliberately EXCLUDED from the generated spec itself (see
    # ``api.openapi.builder._DOCS_ROUTE_NAMES``) -- the docs do not
    # document themselves. They also sit outside the ``token_required``
    # surface that the rest of the API uses, because an operator
    # pulling up ``/api/docs`` in a browser doesn't yet have a token
    # to authorize with; the Swagger UI page prompts for one.
    path(
        "openapi.json",
        openapi_json,
        name="api_openapi_json",
    ),
    path(
        "workshops/<slug:slug>/preview-link",
        workshop_preview_link,
        name="api_workshop_preview_link",
    ),
    path(
        "workshops/<slug:slug>/preview-token/regenerate",
        workshop_preview_token_regenerate,
        name="api_workshop_preview_token_regenerate",
    ),
    path(
        "email-log",
        email_log_list,
        name="api_email_log_list",
    ),
    # Relay template catalog (intake 1f596393): same operations as the
    # Studio editor. Keys mirror Relay's pattern, including dotted keys.
    path(
        "email-templates/<relay_template_key:template_key>/publish",
        email_template_publish,
        name="api_email_template_publish",
    ),
    path(
        "email-templates/<relay_template_key:template_key>/preview",
        email_template_preview,
        name="api_email_template_preview",
    ),
    path(
        "email-templates/<relay_template_key:template_key>",
        email_template_detail,
        name="api_email_template_detail",
    ),
    path(
        "diagnostics/mail-deliveries",
        mail_delivery_diagnostics,
        name="api_mail_delivery_diagnostics",
    ),
    path(
        "docs",
        docs_page,
        name="api_docs",
    ),
    # Device login: prove the caller's staff token for `asl whoami`.
    path(
        "whoami",
        whoami,
        name="api_whoami",
    ),
    # ---- Shared comments (issue #1592) -------------------------------
    path(
        "comments",
        comments_collection,
        name="api_comments_collection",
    ),
    path(
        "comments/<int:comment_id>/replies",
        comment_reply,
        name="api_comment_reply",
    ),
    # ---- Staff comment moderation (issue #1894) ----------------------
    # edit/hide serve both a staff browser session (CSRF-checked) and a
    # staff operator token; restore is operator-token only because the
    # public thread has no restore control.
    path(
        "comments/<int:comment_id>/edit",
        comment_edit,
        name="api_comment_edit",
    ),
    path(
        "comments/<int:comment_id>/hide",
        comment_hide,
        name="api_comment_hide",
    ),
    path(
        "comments/<int:comment_id>/restore",
        comment_restore,
        name="api_comment_restore",
    ),
    # ---- Contact-tag namespace (issue #1524) -------------------------
    # Global deletion remains a Studio-only destructive operation.
    path(
        "contact-tags",
        contact_tags_collection,
        name="api_contact_tags_collection",
    ),
    path(
        "contact-tags/<str:name>/rename",
        contact_tag_rename,
        name="api_contact_tag_rename",
    ),
    # ---- Call profiles (internal CallHost model; issue #1404) ---------
    path(
        "call-profiles",
        call_profiles_collection,
        name="api_call_profiles_collection",
    ),
    path(
        "call-profiles/<slug:slug>",
        call_profile_detail,
        name="api_call_profile_detail",
    ),
    # ---- Booking call requests (issue #1953) -------------------------
    path(
        "booking/bookings",
        booking_bookings_collection,
        name="api_booking_bookings_collection",
    ),
    path(
        "booking/bookings/<int:booking_id>/cancel",
        booking_booking_cancel,
        name="api_booking_booking_cancel",
    ),
    path(
        "booking/call-requests",
        booking_call_requests_collection,
        name="api_booking_call_requests_collection",
    ),
    path(
        "booking/call-requests/<int:request_id>/approve",
        booking_call_request_approve,
        name="api_booking_call_request_approve",
    ),
    path(
        "booking/call-requests/<int:request_id>/decline",
        booking_call_request_decline,
        name="api_booking_call_request_decline",
    ),
    path(
        "booking/call-requests/<int:request_id>",
        booking_call_request_detail,
        name="api_booking_call_request_detail",
    ),
    # ---- Worker (issue #714) ------------------------------------------
    path(
        "worker/intents/dead-summary",
        worker_intents_dead_summary,
        name="api_worker_intents_dead_summary",
    ),
    # Read-only worker task observability. Register the ``failed`` literal
    # and the bare collection BEFORE the ``<task_id>`` capture so neither
    # is swallowed by the 32-char hex id matcher. No write endpoints --
    # retry/delete/drain stay on Studio HTML (``/studio/worker/``).
    path(
        "worker/tasks/failed",
        worker_tasks_failed,
        name="api_worker_tasks_failed",
    ),
    path(
        "worker/tasks",
        worker_tasks_collection,
        name="api_worker_tasks_collection",
    ),
    path(
        "worker/tasks/<str:task_id>",
        worker_task_detail,
        name="api_worker_task_detail",
    ),
    # ---- Email campaigns (issue #676) ---------------------------------
    # Draft authoring plus staff-token recipient reconciliation. No
    # DELETE route is registered (archive via PATCH is_archived=true).
    # Dispatch actions (schedule/unschedule/send/test-send) are registered
    # below from api/views/campaign_scheduling.py, the one sanctioned send
    # surface; this block stays draft-only by design.
    path(
        "campaigns",
        campaigns_collection,
        name="api_campaigns_collection",
    ),
    path(
        "campaigns/recipient-count",
        campaign_recipient_count,
        name="api_campaign_recipient_count",
    ),
    path(
        "courses/<slug:slug>/instructors",
        course_instructors,
        name="api_course_instructors",
    ),
    # ---- Instructor account linking (issue #1345) ---------------------
    path(
        "instructors",
        instructors_collection,
        name="api_instructors",
    ),
    path(
        "instructors/reconcile",
        instructors_reconcile,
        name="api_instructors_reconcile",
    ),
    path(
        "instructors/<slug:instructor_id>/user",
        instructor_user,
        name="api_instructor_user",
    ),
    path(
        "campaigns/<int:campaign_id>",
        campaign_detail,
        name="api_campaign_detail",
    ),
    path(
        "campaigns/<int:campaign_id>/recipients",
        campaign_recipients,
        name="api_campaign_recipients",
    ),
    path(
        "campaigns/unverified-audit",
        unverified_audit_view,
        name="api_campaign_unverified_audit",
    ),
    path(
        "campaigns/<int:campaign_id>/unverified-deletion",
        campaign_unverified_deletion,
        name="api_campaign_unverified_deletion",
    ),
    path(
        "campaigns/<int:campaign_id>/deleted-users",
        campaign_deleted_users,
        name="api_campaign_deleted_users",
    ),
    path(
        "campaigns/<int:campaign_id>/waves",
        campaign_waves,
        name="api_campaign_waves",
    ),
    # ---- Campaign dispatch actions (schedule/unschedule/send/test-send) --
    path(
        "campaigns/<int:campaign_id>/relay-proof/dry-run",
        campaign_relay_proof_dry_run,
        name="api_campaign_relay_proof_dry_run",
    ),
    path(
        "campaigns/<int:campaign_id>/relay-proof/confirm",
        campaign_relay_proof_confirm,
        name="api_campaign_relay_proof_confirm",
    ),
    path(
        "campaigns/<int:campaign_id>/relay-proof/<str:campaign_key>",
        campaign_relay_proof_stats,
        name="api_campaign_relay_proof_stats",
    ),
    path(
        "campaigns/<int:campaign_id>/schedule",
        campaign_schedule,
        name="api_campaign_schedule",
    ),
    path(
        "campaigns/<int:campaign_id>/unschedule",
        campaign_unschedule,
        name="api_campaign_unschedule",
    ),
    path(
        "campaigns/<int:campaign_id>/send",
        campaign_send,
        name="api_campaign_send",
    ),
    path(
        "campaigns/<int:campaign_id>/resume",
        campaign_resume,
        name="api_campaign_resume",
    ),
    path(
        "campaigns/<int:campaign_id>/stop",
        campaign_stop,
        name="api_campaign_stop",
    ),
    path(
        "campaigns/<int:campaign_id>/cancel",
        campaign_cancel,
        name="api_campaign_cancel",
    ),
    path(
        "campaigns/<int:campaign_id>/test-send",
        campaign_test_send,
        name="api_campaign_test_send",
    ),
    path(
        "campaigns/<int:campaign_id>/recipients/<int:delivery_id>/retry",
        campaign_recipient_retry,
        name="api_campaign_recipient_retry",
    ),
    path(
        "campaigns/<int:campaign_id>/recipients/<int:delivery_id>/assume-sent",
        campaign_recipient_assume_sent,
        name="api_campaign_recipient_assume_sent",
    ),
    # ---- Articles ------------------------------------------------------
    path(
        "articles/<uuid:content_id>/preview-link",
        article_preview_link,
        name="api_article_preview_link",
    ),
    path(
        "articles/<uuid:content_id>/preview-token/regenerate",
        article_preview_token_regenerate,
        name="api_article_preview_token_regenerate",
    ),
    # ---- Marketing pages ----------------------------------------------
    path(
        "marketing-pages",
        marketing_pages_collection,
        name="api_marketing_pages_collection",
    ),
    path(
        "marketing-pages/<uuid:content_id>/preview-link",
        marketing_page_preview_link,
        name="api_marketing_page_preview_link",
    ),
    path(
        "marketing-pages/<uuid:content_id>/preview-token/regenerate",
        marketing_page_preview_token_regenerate,
        name="api_marketing_page_preview_token_regenerate",
    ),
    path(
        "marketing-pages/<uuid:content_id>",
        marketing_page_detail,
        name="api_marketing_page_detail",
    ),
    # ---- Events (issue #627) ------------------------------------------
    path(
        "events",
        events_collection,
        name="api_events_collection",
    ),
    path(
        "events/id/<int:event_id>",
        event_by_id,
        name="api_event_by_id",
    ),
    path(
        "events/id/<int:event_id>/guest-invitations",
        event_guest_invitations,
        name="api_event_guest_invitations",
    ),
    path(
        "events/id/<int:event_id>/guest-invitations/<int:registration_id>",
        event_guest_invitation_detail,
        name="api_event_guest_invitation_detail",
    ),
    # Register the ``regenerate-banner`` action BEFORE the bare ``<slug>``
    # detail so the slug converter never swallows the literal suffix (issue
    # #995). Force-enqueues a banner render; allowed for synced events.
    path(
        "events/<slug:slug>/regenerate-banner",
        event_regenerate_banner,
        name="api_event_regenerate_banner",
    ),
    path(
        "events/<slug:slug>/notify-workshop-ready",
        event_notify_workshop_ready,
        name="api_event_notify_workshop_ready",
    ),
    path(
        "events/<int:event_id>/notify-recap",
        event_notify_recap,
        name="api_event_notify_recap",
    ),
    path(
        "events/<slug:slug>/notify-recap-ready",
        event_notify_recap_ready,
        name="api_event_notify_recap_ready",
    ),
    path(
        "events/<slug:slug>/sync-zoom",
        event_sync_zoom,
        name="api_event_sync_zoom",
    ),
    path(
        "events/<slug:slug>/sync-calendar",
        event_sync_calendar,
        name="api_event_sync_calendar",
    ),
    path(
        "events/<slug:slug>/retry-recording-upload",
        event_retry_recording_upload,
        name="api_event_retry_recording_upload",
    ),
    path(
        "events/<slug:slug>/attach-transcript",
        event_attach_transcript,
        name="api_event_attach_transcript",
    ),
    path(
        "events/<slug:slug>/recording-edits",
        event_recording_edits,
        name="api_event_recording_edits",
    ),
    path(
        "events/<slug:slug>/recording-edits/<int:revision_id>/complete",
        event_recording_edit_complete,
        name="api_event_recording_edit_complete",
    ),
    path(
        "events/<slug:slug>/sync-transcript",
        event_sync_transcript,
        name="api_event_sync_transcript",
    ),
    path(
        "events/<slug:slug>/promote-registrations-to-series",
        event_promote_registrations_to_series,
        name="api_event_promote_registrations_to_series",
    ),
    path(
        "events/<slug:slug>",
        event_detail,
        name="api_event_detail",
    ),
    # ---- Host profiles (issue #1031) ----------------------------------
    path(
        "hosts",
        hosts_collection,
        name="api_hosts_collection",
    ),
    path(
        "hosts/<slug:slug>",
        host_detail,
        name="api_host_detail",
    ),
    # ---- Event series + bulk occurrences (issue #678) -----------------
    # Register the bulk literal BEFORE the per-occurrence id capture so
    # the ``occurrences/bulk`` literal is not swallowed by ``<int>``.
    # Matches the ``sprints/<slug>/plans/bulk-import`` precedent.
    path(
        "event-series",
        event_series_collection,
        name="api_event_series_collection",
    ),
    path(
        "event-series/<int:series_id>",
        event_series_detail,
        name="api_event_series_detail",
    ),
    path(
        "event-series/<int:series_id>/publish-drafts",
        event_series_publish_drafts,
        name="api_event_series_publish_drafts",
    ),
    path(
        "event-series/<int:series_id>/occurrences/bulk",
        event_series_occurrences_bulk,
        name="api_event_series_occurrences_bulk",
    ),
    # ---- Idempotent schedule-replace (issue #878) ---------------------
    # PUT-only. The bare ``occurrences`` literal must stay BEFORE the
    # ``occurrences/<int:occurrence_id>`` capture so the ``<int>`` converter
    # never swallows it (same ordering discipline as ``occurrences/bulk``).
    path(
        "event-series/<int:series_id>/occurrences",
        event_series_occurrences_reconcile,
        name="api_event_series_occurrences_reconcile",
    ),
    # ---- Bulk Zoom-meeting creation for a series (issue #932) ----------
    # POST-only. The ``zoom-meetings`` literal must stay BEFORE the
    # ``occurrences/<int:occurrence_id>`` capture so an ``<int>`` converter
    # never swallows it (same ordering discipline as ``occurrences/bulk``).
    path(
        "event-series/<int:series_id>/zoom-meetings",
        event_series_zoom_meetings,
        name="api_event_series_zoom_meetings",
    ),
    path(
        "event-series/<int:series_id>/occurrences/<int:occurrence_id>",
        event_series_occurrence_detail,
        name="api_event_series_occurrence_detail",
    ),
    # ---- Maven enrollment occurrence ledger (issue #1568) ------------
    path(
        "integrations/maven/occurrences",
        maven_occurrences_collection,
        name="api_maven_occurrences_collection",
    ),
    path(
        "integrations/maven/occurrences/split-pairs",
        maven_occurrence_split_pairs,
        name="api_maven_occurrence_split_pairs",
    ),
    path(
        "integrations/maven/occurrences/<int:occurrence_id>/keys",
        maven_occurrence_key_correction,
        name="api_maven_occurrence_key_correction",
    ),
    path(
        "integrations/maven/occurrences/<int:occurrence_id>",
        maven_occurrence_detail,
        name="api_maven_occurrence_detail",
    ),
    path(
        "integrations/maven/occurrences/<int:occurrence_id>/steps/<str:step>/retry",
        maven_occurrence_step_retry,
        name="api_maven_occurrence_step_retry",
    ),
    path(
        "integrations/maven/occurrences/<int:occurrence_id>/removal/reapply",
        maven_occurrence_removal_reapply,
        name="api_maven_occurrence_removal_reapply",
    ),
    # ---- Plan-sprints ingest / backfill trigger (issue #904) ----------
    # Staff-token POST that enqueues the same capture + parse + auto-apply
    # path the daily schedule runs, with an optional ``since`` for a
    # retroactive backfill and ``dry_run`` for a no-write preview.
    path(
        "integrations/slack/plan-sprints/ingest",
        plan_sprints_ingest,
        name="api_plan_sprints_ingest",
    ),
    # ---- Content sync sources (issue #634) ----------------------------
    path(
        "sync/sources",
        sync_sources_collection,
        name="api_sync_sources_collection",
    ),
    path(
        "sync/sources/<uuid:source_id>/trigger",
        sync_source_trigger,
        name="api_sync_source_trigger",
    ),
    path(
        "sync/sources/<uuid:source_id>/webhook-secret",
        sync_source_webhook_secret,
        name="api_sync_source_webhook_secret",
    ),
    path(
        "sync/history",
        sync_history_collection,
        name="api_sync_history_collection",
    ),
    path(
        "sync/history/<str:history_id>",
        sync_history_detail,
        name="api_sync_history_detail",
    ),
    # ---- Content lookup by content_id UUID (issue #1834) ---------------
    path(
        "content/<uuid:content_id>",
        content_lookup_detail,
        name="api_content_lookup_detail",
    ),
    # ---- URL redirects (issue #674) -----------------------------------
    # Register the ``bulk`` literal BEFORE the ``<int:id>`` capture so the
    # literal does not collide with the integer converter.
    path(
        "redirects/bulk",
        redirects_bulk_upsert,
        name="api_redirects_bulk_upsert",
    ),
    path(
        "redirects",
        redirects_collection,
        name="api_redirects_collection",
    ),
    path(
        "redirects/<int:redirect_id>",
        redirect_detail,
        name="api_redirect_detail",
    ),
    # ---- UTM campaigns + tracked links (issue #875) -------------------
    # Token-authenticated CRUD over UtmCampaign / UtmCampaignLink. No DELETE
    # route is registered (archive via PATCH is_archived=true), so a DELETE
    # request falls through to the require_methods 405. Register the
    # ``<id>/links`` sub-routes (more segments) BEFORE the bare ``<id>``
    # detail so the precedence is explicit.
    path(
        "utm-campaigns",
        utm_campaigns_collection,
        name="api_utm_campaigns_collection",
    ),
    path(
        "utm-campaigns/<int:campaign_id>/links",
        utm_campaign_links_collection,
        name="api_utm_campaign_links_collection",
    ),
    path(
        "utm-campaigns/<int:campaign_id>/links/<int:link_id>",
        utm_campaign_link_detail,
        name="api_utm_campaign_link_detail",
    ),
    path(
        "utm-campaigns/<int:campaign_id>",
        utm_campaign_detail,
        name="api_utm_campaign_detail",
    ),
    # ---- Signup analytics (issue #1175) --------------------------------
    path(
        "signup-analytics",
        signup_analytics_report,
        name="api_signup_analytics",
    ),
    # ---- Contacts (issue #431) ----------------------------------------
    path(
        "contacts/import",
        contacts_import,
        name="api_contacts_import",
    ),
    path(
        "contacts/export",
        contacts_export,
        name="api_contacts_export",
    ),
    # Email contains '@' and '.' which the slug converter doesn't match;
    # use the path converter so the address is captured intact.
    path(
        "contacts/<path:email>/tags",
        contacts_set_tags,
        name="api_contacts_set_tags",
    ),
    # ---- Tier overrides (issue #833) ----------------------------------
    # Staff-token grant of a 10-year ``main`` (or higher) TierOverride for
    # non-paying members. Mirrors the Studio contact-import override but is
    # an explicitly-named endpoint so the privileged action is discoverable
    # and impossible to trigger by accident from the contacts surface.
    # Issue #1936: GET on the same path lists active overrides with a
    # raises-access status so scripts can find leftover grants.
    path(
        "tier-overrides",
        tier_overrides_collection,
        name="api_tier_overrides_grant",
    ),
    # Revoke every active override for each email through the same service
    # as the Studio revoke button (``payments.services.tier_override_revoke``).
    path(
        "tier-overrides/revoke",
        tier_overrides_revoke,
        name="api_tier_overrides_revoke",
    ),
    # ---- Book Club (issue #1362) --------------------------------------
    # Register the chapters sub-routes (more segments) BEFORE the bare
    # ``books/<slug>`` detail so precedence is explicit. Slug is a single
    # path segment, so the ``chapters`` literal is never swallowed.
    path(
        "books",
        books_collection,
        name="api_books_collection",
    ),
    path(
        "books/<slug:slug>/chapters",
        book_chapters_collection,
        name="api_book_chapters_collection",
    ),
    path(
        "books/<slug:slug>/chapters/<int:number>/summary/pull-notes",
        book_chapter_pull_notes,
        name="api_book_chapter_pull_notes",
    ),
    path(
        "books/<slug:slug>/chapters/<int:number>",
        book_chapter_detail,
        name="api_book_chapter_detail",
    ),
    path(
        "books/<slug:slug>",
        book_api_detail,
        name="api_book_detail",
    ),
    # ---- Sprints (issue #433) -----------------------------------------
    path(
        "sprints",
        sprints_collection,
        name="api_sprints_collection",
    ),
    path(
        "sprints/<slug:slug>/progress-evidence",
        sprint_progress_evidence,
        name="api_sprint_progress_evidence",
    ),
    path(
        "sprints/<slug:slug>/roster-activity",
        sprint_roster_activity,
        name="api_sprint_roster_activity",
    ),
    path(
        "sprints/<slug:slug>/accountability-partners/randomize",
        sprint_accountability_randomize,
        name="api_sprint_accountability_randomize",
    ),
    path(
        "sprints/<slug:slug>/accountability-partners",
        sprint_accountability_partners,
        name="api_sprint_accountability_partners",
    ),
    path(
        "sprints/<slug:slug>",
        sprint_detail,
        name="api_sprint_detail",
    ),
    # ---- Sprint enrollments (issue #443) ------------------------------
    # Register the collection BEFORE the per-email detail so the
    # ``enrollments`` literal isn't swallowed by the path converter
    # capturing an email like ``foo@bar.com/extra``.
    path(
        "sprints/<slug:slug>/enrollments",
        sprint_enrollments_collection,
        name="api_sprint_enrollments_collection",
    ),
    path(
        "sprints/<slug:slug>/enrollments/<path:email>",
        sprint_enrollment_detail,
        name="api_sprint_enrollment_detail",
    ),
    # ---- Sprint pods roster (issue #1921) -----------------------------
    path(
        "sprints/<slug:slug>/members",
        sprint_roster,
        name="api_sprint_roster",
    ),
    # ---- Course peer reviews ------------------------------------------
    path(
        "courses/<slug:slug>/peer-reviews",
        course_peer_reviews,
        name="api_course_peer_reviews",
    ),
    path(
        "courses/<slug:slug>/peer-reviews/assignments",
        course_peer_review_assignments,
        name="api_course_peer_review_assignments",
    ),
    # ---- Course enrollments (issue #445) ------------------------------
    # Register the collection BEFORE the per-email detail so the
    # ``enrollments`` literal isn't swallowed by the path converter
    # capturing an email like ``alice@example.com/extra``.
    path(
        "courses/<slug:slug>/enrollments",
        course_enrollments_collection,
        name="api_course_enrollments_collection",
    ),
    path(
        "courses/<slug:slug>/enrollments/<path:email>",
        course_enrollment_detail,
        name="api_course_enrollment_detail",
    ),
    # ---- Course access grants (granted-type CourseAccess) --------------
    path(
        "courses/<slug:slug>/access",
        course_access_collection,
        name="api_course_access_collection",
    ),
    path(
        "courses/<slug:slug>/access/<path:email>",
        course_access_detail,
        name="api_course_access_detail",
    ),
    # ---- Coursework recorded on a member's behalf ----------------------
    path(
        "courses/<slug:slug>/homework",
        course_homework_list,
        name="api_course_homework_list",
    ),
    path(
        "courses/<slug:slug>/homework/<int:homework_id>",
        course_homework_detail,
        name="api_course_homework_detail",
    ),
    path(
        "courses/<slug:slug>/projects/<int:project_id>",
        course_project_detail,
        name="api_course_project_detail",
    ),
    path(
        "submissions/on-behalf",
        submission_on_behalf,
        name="api_submission_on_behalf",
    ),
    # ---- Course cohorts (event-series link diagnostics) ----------------
    path(
        "courses/<slug:slug>/announcements",
        course_announcements_collection,
        name="api_course_announcements_collection",
    ),
    path(
        "courses/<slug:slug>/announcements/<int:announcement_id>",
        course_announcement_detail,
        name="api_course_announcement_detail",
    ),
    path(
        "courses/<slug:slug>/announcements/<int:announcement_id>/recipients",
        course_announcement_recipients,
        name="api_course_announcement_recipients",
    ),
    path(
        "courses/<slug:slug>/cohorts",
        course_cohorts_collection,
        name="api_course_cohorts_collection",
    ),
    path(
        "courses/<slug:slug>/cohorts/<str:key>",
        course_cohort_detail,
        name="api_course_cohort_detail",
    ),
    # ---- Pods (issue #1918): staff pairing API -------------------------
    path(
        "courses/<slug:slug>/cohorts/<str:key>/members",
        cohort_roster,
        name="api_course_cohort_roster",
    ),
    path("pods", pods_collection, name="api_pods_collection"),
    path("pods/<int:pod_id>", pod_detail, name="api_pod_detail"),
    path("pods/<int:pod_id>/members", pod_members, name="api_pod_members"),
    path("pods/<int:pod_id>/members/<str:email>", pod_member_detail, name="api_pod_member_detail"),
    path("pods/<int:pod_id>/requests", pod_requests, name="api_pod_requests"),
    path(
        "pods/<int:pod_id>/requests/<int:request_id>/approve",
        pod_request_retired,
        name="api_pod_request_approve",
    ),
    path(
        "pods/<int:pod_id>/requests/<int:request_id>/decline",
        pod_request_retired,
        name="api_pod_request_decline",
    ),
    # Issue #1919: agreed pod meetings (no DELETE: cancel keeps history).
    path("pods/<int:pod_id>/meetings", pod_meetings, name="api_pod_meetings"),
    path("pods/<int:pod_id>/meetings/<int:meeting_id>", pod_meeting_detail, name="api_pod_meeting_detail"),
    # Issue #1920: pod chat (read and moderate; no create, no delete).
    path("pods/<int:pod_id>/messages", pod_messages, name="api_pod_messages"),
    path(
        "pods/<int:pod_id>/messages/<int:message_id>/hide",
        pod_message_hide,
        name="api_pod_message_hide",
    ),
    path(
        "pods/<int:pod_id>/messages/<int:message_id>/restore",
        pod_message_restore,
        name="api_pod_message_restore",
    ),
    # Issue #1922: pod notes and transcripts (read only; no create, no delete).
    path("pods/<int:pod_id>/artifacts", pod_artifacts, name="api_pod_artifacts"),
    path(
        "pods/<int:pod_id>/artifacts/<int:artifact_id>",
        pod_artifact_detail,
        name="api_pod_artifact_detail",
    ),
    # ---- Course coursework inventory (issue #1696) --------------------
    path(
        "courses/<slug:slug>/coursework-inventory",
        course_coursework_inventory,
        name="api_course_coursework_inventory",
    ),
    # ---- Course certificates (issue #445) -----------------------------
    path(
        "courses/<slug:slug>/certificates",
        course_certificates_collection,
        name="api_course_certificates_collection",
    ),
    path(
        "courses/<slug:slug>/certificates/<path:email>",
        course_certificate_detail,
        name="api_course_certificate_detail",
    ),
    # ---- Plans (issue #433) -------------------------------------------
    # Plan action literals come BEFORE the generic plans collection so
    # they do not collide with the slug captures.
    path(
        "sprints/<slug:slug>/plans/bulk-import",
        sprint_plans_bulk_import,
        name="api_sprint_plans_bulk_import",
    ),
    path(
        "sprints/<slug:slug>/plans/send-ready-emails",
        sprint_plans_send_ready_emails,
        name="api_sprint_plans_send_ready_emails",
    ),
    path(
        "sprints/<slug:slug>/partner-intro-emails",
        sprint_partner_intro_emails,
        name="api_sprint_partner_intro_emails",
    ),
    path(
        "sprints/<slug:slug>/plans",
        sprint_plans_collection,
        name="api_sprint_plans_collection",
    ),
    path(
        "plans/<int:plan_id>",
        plan_detail,
        name="api_plan_detail",
    ),
    path(
        "plans/<int:plan_id>/move-unfinished",
        plan_move_unfinished,
        name="api_plan_move_unfinished",
    ),
    # Idempotent single-plan ready delivery (issue #1455). Staff-only;
    # same service as the Studio "Share with member" detail action.
    path(
        "plans/<int:plan_id>/send-ready-email",
        plan_send_ready_email,
        name="api_plan_send_ready_email",
    ),
    # Carry-over + AI next-sprint draft (issue #891, Phase 3). Staff-only;
    # same shared service as the Studio "Draft next sprint plan" button.
    path(
        "plans/<int:plan_id>/draft-next-sprint",
        plan_draft_next_sprint,
        name="api_plan_draft_next_sprint",
    ),
    path(
        "plans/<int:plan_id>/draft-first-sprint",
        plan_draft_first_sprint,
        name="api_plan_draft_first_sprint",
    ),
    path(
        "plans/<int:plan_id>/draft-first-sprint/apply",
        plan_draft_first_sprint_apply,
        name="api_plan_draft_first_sprint_apply",
    ),
    # ---- Weeks (issue #433) -------------------------------------------
    path(
        "plans/<int:plan_id>/weeks",
        plan_weeks_collection,
        name="api_plan_weeks_collection",
    ),
    path(
        "weeks/<int:week_id>",
        week_detail,
        name="api_week_detail",
    ),
    path(
        "weeks/<int:week_id>/note",
        week_note_detail,
        name="api_week_note_detail",
    ),
    # ---- Checkpoints (issue #433) -------------------------------------
    path(
        "weeks/<int:week_id>/checkpoints",
        week_checkpoints_create,
        name="api_week_checkpoints_create",
    ),
    path(
        "checkpoints/<int:checkpoint_id>/move",
        checkpoint_move,
        name="api_checkpoint_move",
    ),
    path(
        "checkpoints/<int:checkpoint_id>",
        checkpoint_detail,
        name="api_checkpoint_detail",
    ),
    # ---- Resources / Deliverables / NextSteps (issue #433) ------------
    path(
        "plans/<int:plan_id>/resources",
        plan_resources,
        name="api_plan_resources",
    ),
    path(
        "resources/<int:item_id>",
        resource_detail,
        name="api_resource_detail",
    ),
    path(
        "plans/<int:plan_id>/deliverables",
        plan_deliverables,
        name="api_plan_deliverables",
    ),
    path(
        "deliverables/<int:item_id>",
        deliverable_detail,
        name="api_deliverable_detail",
    ),
    path(
        "plans/<int:plan_id>/next-steps",
        plan_next_steps,
        name="api_plan_next_steps",
    ),
    path(
        "next-steps/<int:item_id>",
        next_step_detail,
        name="api_next_step_detail",
    ),
    # ---- Interview notes (issue #433) ---------------------------------
    path(
        "plans/<int:plan_id>/interview-notes",
        plan_interview_notes,
        name="api_plan_interview_notes",
    ),
    path(
        "users/<path:email>/interview-notes",
        user_interview_notes,
        name="api_user_interview_notes",
    ),
    path(
        "users/<path:email>/notes",
        user_interview_notes,
        name="api_user_member_notes",
    ),
    path(
        "users/<path:email>/notes/",
        user_interview_notes,
    ),
    # ---- User Management API (issue #764) -----------------------------
    # Read state + read SES history + safe writes (unsubscribe, tags,
    # verify). The tag-DELETE route is registered BEFORE the tag-POST
    # collection so the ``<str:tag>`` capture lands. The single-user
    # detail route is registered AFTER the more-specific sub-resources
    # (``ses-events``, ``email-log``, ``tags``) so the ``<path:email>``
    # converter does not swallow the literal suffix.
    path(
        "users/<path:email>/ses-events",
        user_ses_events,
        name="api_user_ses_events",
    ),
    path(
        "users/<path:email>/email-log",
        user_email_log,
        name="api_user_email_log",
    ),
    path(
        "users/<path:email>/activity",
        user_activity,
        name="api_user_activity",
    ),
    path(
        "users/<path:email>/course-progress",
        user_course_progress,
        name="api_user_course_progress",
    ),
    path(
        "users/<path:email>/tags/<str:tag>",
        user_tags_remove,
        name="api_user_tag_remove",
    ),
    path(
        "users/<path:email>/tags",
        user_tags_add,
        name="api_user_tags_add",
    ),
    # Mark-bounced (issue #784). Registered BEFORE the ``users/<path:email>``
    # catch-all so the literal ``mark-bounced`` suffix is not swallowed by
    # the path converter.
    path(
        "users/<path:email>/mark-bounced",
        user_mark_bounced,
        name="api_user_mark_bounced",
    ),
    path(
        "users/<path:email>/clear-bounce",
        user_clear_bounce,
        name="api_user_clear_bounce",
    ),
    # Email aliases (issue #840a). Staff-token add/remove of an alias that
    # routes a billing/relay email to a canonical account so future Stripe
    # webhooks resolve correctly. Register the DELETE (with the trailing
    # ``<path:alias_email>`` segment, which carries ``@``/``.``) BEFORE the
    # POST collection, and both BEFORE the ``users/<path:email>`` catch-all,
    # mirroring the tag-remove-before-tag-add ordering above.
    path(
        "users/<path:email>/aliases/<path:alias_email>",
        user_aliases_remove,
        name="api_user_aliases_remove",
    ),
    path(
        "users/<path:email>/aliases",
        user_aliases_add,
        name="api_user_aliases_add",
    ),
    # Account merge (issue #841). Register the literal ``users/merge`` BEFORE
    # the ``users/<path:email>`` catch-all -- otherwise the path converter
    # swallows ``merge`` as an email. Same ordering discipline as the
    # mark-bounced / aliases routes above.
    path(
        "users/merge",
        merge_users,
        name="api_user_merge",
    ),
    path(
        "users/payment-mismatches",
        payment_mismatches_collection,
        name="api_payment_mismatches_collection",
    ),
    path(
        "users/payment-mismatches/<int:mismatch_id>",
        payment_mismatch_detail,
        name="api_payment_mismatch_detail",
    ),
    path(
        "users",
        users_collection,
        name="api_users_collection",
    ),
    path(
        "users/<path:email>/crm-record",
        user_crm_record,
        name="api_user_crm_record",
    ),
    path(
        "users/<path:email>/slack-membership/check",
        user_slack_membership_check,
        name="api_user_slack_membership_check",
    ),
    path(
        "users/<path:email>",
        user_detail,
        name="api_user_detail",
    ),
    path(
        "interview-notes",
        interview_notes_create,
        name="api_interview_notes_create",
    ),
    path(
        "member-notes",
        interview_notes_create,
        name="api_member_notes_create",
    ),
    path(
        "member-notes/",
        interview_notes_create,
    ),
    path(
        "interview-notes/<int:note_id>",
        interview_note_detail,
        name="api_interview_note_detail",
    ),
    path(
        "member-notes/<int:note_id>",
        interview_note_detail,
        name="api_member_note_detail",
    ),
    path(
        "member-notes/<int:note_id>/",
        interview_note_detail,
    ),
    # ---- Tier reconciliation (issue #621) -----------------------------
    path(
        "payments/payment-graces",
        payment_graces_collection,
        name="api_payment_graces_collection",
    ),
    path(
        "payments/payment-graces/<uuid:grace_id>",
        payment_grace_detail,
        name="api_payment_grace_detail",
    ),
    # Diagnostics is registered BEFORE the apply route so the
    # ``diagnostics`` literal does not collide with the apply path.
    path(
        "payments/tier-reconcile/diagnostics",
        tier_reconcile_diagnostics,
        name="api_tier_reconcile_diagnostics",
    ),
    # Run history / detail / enqueue (issue #1308). Registered before the
    # bare apply route so the ``runs`` literal does not collide with it.
    path(
        "payments/tier-reconcile/runs/<uuid:run_id>",
        reconciliation_run_detail,
        name="api_reconciliation_run_detail",
    ),
    path(
        "payments/tier-reconcile/runs",
        reconciliation_runs_dispatch,
        name="api_reconciliation_runs",
    ),
    path(
        "payments/tier-reconcile",
        tier_reconcile_apply,
        name="api_tier_reconcile_apply",
    ),
    # ---- Stripe webhook observability (issue #1314) -------------------
    # Staff-token verify/status/deliveries/replay. The literal
    # ``stripe-webhooks/<verb>`` paths do not collide with each other.
    path(
        "payments/stripe-webhooks/verify",
        stripe_webhooks_verify,
        name="api_stripe_webhooks_verify",
    ),
    path(
        "payments/stripe-webhooks/status",
        stripe_webhooks_status,
        name="api_stripe_webhooks_status",
    ),
    path(
        "payments/stripe-webhooks/deliveries",
        stripe_webhooks_deliveries,
        name="api_stripe_webhooks_deliveries",
    ),
    path(
        "payments/stripe-webhooks/replay",
        stripe_webhooks_replay,
        name="api_stripe_webhooks_replay",
    ),
    # ---- Cleanup-gate diagnostics (issue #1087) -----------------------
    # Staff-token read-only counts the blocked cleanups (#1016 / #1018 /
    # #1017) gate on. Integer counts only -- no PII. No captures, so no
    # converter/literal collision concerns. Slashless like every /api route.
    path(
        "diagnostics/cleanup-gates",
        cleanup_gates_diagnostics,
        name="api_cleanup_gates_diagnostics",
    ),
    # ---- Boot-timing diagnostics (issue #1142) ------------------------
    # Staff-token read-only per-phase container cold-start timings for the
    # web and worker tiers, persisted to the shared ``django_q`` cache by
    # ``scripts/entrypoint_init.py`` on every boot. No captures, so no
    # converter/literal collision concerns. Slashless like every /api route.
    path(
        "diagnostics/boot-timing",
        boot_timing_diagnostics,
        name="api_boot_timing_diagnostics",
    ),
    path(
        "diagnostics/schedules",
        schedule_diagnostics,
        name="api_schedule_diagnostics",
    ),
    # ---- Onboarding read API (issue #837) -----------------------------
    # Staff-token read-only feed over the questionnaires app: survey shape
    # (questionnaires/personas) + member responses for plan generation.
    # Register the bulk ``responses`` collection literal BEFORE the
    # per-email ``responses/<path:email>`` detail so the path converter
    # (which matches an email's ``@``/``.``) does not swallow the literal,
    # mirroring the enrollments collection-before-detail precedent above.
    path(
        "onboarding/questionnaires",
        onboarding_questionnaires,
        name="api_onboarding_questionnaires",
    ),
    path(
        "onboarding/personas",
        onboarding_personas,
        name="api_onboarding_personas",
    ),
    path(
        "onboarding/responses",
        onboarding_responses_collection,
        name="api_onboarding_responses_collection",
    ),
    path(
        "onboarding/responses/<path:email>",
        onboarding_response_detail,
        name="api_onboarding_response_detail",
    ),
    path(
        "questionnaire-responses",
        questionnaire_responses_collection,
        name="api_questionnaire_responses_collection",
    ),
    path(
        "questionnaire-responses/<int:response_id>",
        questionnaire_response_by_id,
        name="api_questionnaire_response_detail",
    ),
    # ---- SES events: webhook (POST) + aggregate list (GET) -------------
    # SNS POSTs bounce/complaint notifications here (auth = SNS signature,
    # not a token). Issue #829 adds a token-gated GET aggregate list on the
    # same canonical path via ``ses_events_dispatch``: GET -> list view,
    # any other method -> the unchanged webhook. The slashless form is
    # canonical so the trailing-slash middleware doesn't 301 the SNS POST.
    path(
        "ses-events",
        ses_events_dispatch,
        name="api_ses_events",
    ),
    # ---- CRM export (issue #1079) -------------------------------------
    # Staff-token read-only aggregate: the full per-user CRM record (state +
    # crm_record + notes + nested plans + enrollments + onboarding
    # responses) in one call. Slashless form like every other /api route.
    # ---- CRM attendee email drafts (issue #1951) ------------------------
    # Staff-token read-only listing of the drafts the booking-call
    # capture pipeline stores; sending stays a Studio-only action.
    path(
        "crm/call-email-drafts",
        crm_call_drafts,
        name="api_crm_call_drafts",
    ),
    path(
        "crm/export",
        crm_export,
        name="api_crm_export",
    ),
    path(
        "crm/<path:email>/export.md",
        crm_record_markdown_export,
        name="api_crm_record_markdown_export",
    ),
    # Record a call in the CRM (issue #1949). Staff-token POST that
    # writes through the shared crm.services.calls.record_call service
    # (the same path the Studio form and the booking app use).
    path(
        "crm/calls",
        crm_calls,
        name="api_crm_calls",
    ),
    # ---- Event triggers (issue #1070) ---------------------------------
    # Staff-token-gated management + observability. No DELETE: deactivate
    # via ``is_active``. Subscription/widget secrets are never returned.
    path(
        "triggers/subscriptions",
        subscriptions_collection,
        name="api_trigger_subscriptions",
    ),
    path(
        "triggers/subscriptions/<int:subscription_id>",
        subscription_detail,
        name="api_trigger_subscription_detail",
    ),
    path(
        "triggers/widgets",
        widgets_collection,
        name="api_trigger_widgets",
    ),
    path(
        "triggers/widgets/<int:widget_id>",
        widget_detail,
        name="api_trigger_widget_detail",
    ),
    path(
        "triggers/emissions",
        emissions_collection,
        name="api_trigger_emissions",
    ),
    path(
        "triggers/deliveries",
        deliveries_collection,
        name="api_trigger_deliveries",
    ),
]
