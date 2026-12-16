from community_base.config import views as package_settings_views
from django.urls import include, path, register_converter

from studio.views.announcement import announcement_banner_edit
from studio.views.api_keys import (
    studio_api_key_create,
    studio_api_key_created,
    studio_api_key_list,
    studio_api_key_revoke,
)
from studio.views.api_tokens import (
    studio_api_token_create,
    studio_api_token_created,
    studio_api_token_list,
    studio_api_token_revoke,
    studio_api_token_rotate,
)
from studio.views.articles import (
    article_edit,
    article_list,
    article_regenerate_preview_token,
)
from studio.views.assistant import assistant
from studio.views.attempt_certificates import (
    peer_review_generate_certificates,
    peer_review_preview_certificate,
)
from studio.views.auth_settings import settings_save_auth_provider
from studio.views.banner_regenerate import (
    studio_article_regenerate_banner,
    studio_course_regenerate_banner,
    studio_download_regenerate_banner,
    studio_event_regenerate_banner,
    studio_project_regenerate_banner,
    studio_workshop_regenerate_banner,
)
from studio.views.banner_status import studio_event_banner_status
from studio.views.banner_upload import (
    studio_article_remove_banner,
    studio_article_upload_banner,
    studio_course_remove_banner,
    studio_course_upload_banner,
    studio_download_remove_banner,
    studio_download_upload_banner,
    studio_event_remove_banner,
    studio_event_series_remove_banner,
    studio_event_series_upload_banner,
    studio_event_upload_banner,
    studio_project_remove_banner,
    studio_project_upload_banner,
    studio_workshop_remove_banner,
    studio_workshop_upload_banner,
)
from studio.views.bookings import (
    studio_booking_cancel,
    studio_booking_detail,
    studio_booking_list,
)
from studio.views.books import (
    book_chapter_create,
    book_chapter_delete,
    book_chapter_edit,
    book_chapter_pull_notes,
    book_chapter_reorder,
    book_create,
    book_delete,
    book_detail,
    book_edit,
    book_list,
)
from studio.views.calendly_oauth import calendly_callback, calendly_connect, calendly_sync
from studio.views.call_hosts import (
    call_host_create,
    call_host_delete,
    call_host_edit,
    call_host_list,
)
from studio.views.call_requests import (
    studio_call_request_approve,
    studio_call_request_decline,
    studio_call_request_detail,
    studio_call_requests_list,
)
from studio.views.campaigns import (
    campaign_create,
    campaign_delete,
    campaign_delivery_resolve,
    campaign_detail,
    campaign_duplicate,
    campaign_edit,
    campaign_list,
    campaign_recipient_count,
    campaign_recipients,
    campaign_recount,
    campaign_send,
    campaign_test_send,
    campaign_unschedule,
    campaign_wave_release,
)
from studio.views.certificate_emails import certificate_emails, certificate_emails_send
from studio.views.certificates import certificate_revoke, certificate_unrevoke
from studio.views.cohorts import (
    cohort_create,
    cohort_edit,
    cohort_list,
)
from studio.views.contacts_import import (
    user_import,
    user_import_confirm,
    user_import_preview,
)
from studio.views.content_sources import (
    content_source_create,
    content_source_refresh,
)
from studio.views.course_announcements import (
    announcement_create,
    announcement_edit,
    announcement_list,
    announcement_publish,
)
from studio.views.courses import (
    course_access_grant,
    course_access_list,
    course_access_revoke,
    course_edit,
    course_instructor_add,
    course_instructor_remove,
    course_instructor_reorder,
    course_list,
    course_user_search,
    module_create,
    module_edit,
    module_reorder,
    module_reparent,
    unit_create,
    unit_edit,
    unit_reorder,
)
from studio.views.crm import (
    crm_archive,
    crm_call_detail,
    crm_call_dismiss_draft,
    crm_call_edit,
    crm_call_mark_sent,
    crm_call_new,
    crm_call_send_email,
    crm_calls,
    crm_detail,
    crm_edit,
    crm_list,
    crm_markdown_download,
    crm_reactivate,
    crm_slack_ingest_review,
    crm_slack_progress_change_undo,
    crm_slack_progress_undo,
    crm_track,
)
from studio.views.dashboard import dashboard
from studio.views.downloads import download_edit, download_list
from studio.views.email_log import email_log_list
from studio.views.email_templates import (
    email_template_edit,
    email_template_list,
    email_template_preview,
    email_template_publish,
)
from studio.views.enrollments import (
    enrollment_create,
    enrollment_list,
    enrollment_set_cohort,
    enrollment_unenroll,
)
from studio.views.event_duplicates import (
    event_duplicates_confirm,
    event_duplicates_list,
    event_duplicates_preview,
)
from studio.views.event_series import (
    event_series_add_occurrence,
    event_series_announce_slack,
    event_series_create,
    event_series_create_zoom,
    event_series_delete,
    event_series_detail,
    event_series_event_publish,
    event_series_event_unpublish,
    event_series_list,
    event_series_notify,
    event_series_publish_all,
    event_series_regenerate_banner,
)
from studio.views.events import (
    event_create,
    event_create_zoom,
    event_delete,
    event_duplicate,
    event_edit,
    event_list,
    event_list_past,
    event_notify_recap_ready,
    event_notify_workshop_ready,
    event_registrations_csv,
    event_retry_recording_upload,
    event_send_followup,
    event_sync_transcript,
)
from studio.views.global_search import global_search
from studio.views.homeworks import homework_list, homework_submissions
from studio.views.hosts import host_create, host_edit, host_list
from studio.views.impersonate import impersonate_user, stop_impersonation
from studio.views.instructors import (
    instructor_link,
    instructor_list,
    instructor_unlink,
)
from studio.views.marketing_pages import (
    marketing_page_edit,
    marketing_page_list,
    marketing_page_new,
    marketing_page_regenerate_preview_token,
)
from studio.views.maven_events import maven_event_detail, maven_event_list, maven_event_retry
from studio.views.member_notes import (
    member_note_create,
    member_note_delete,
    member_note_edit,
)
from studio.views.merge import (
    studio_user_merge,
    studio_user_merge_confirm,
    studio_user_merge_preview,
)
from studio.views.notifications import (
    article_announce_slack,
    article_notify,
    course_announce_slack,
    course_notify,
    download_announce_slack,
    download_notify,
    event_announce_slack,
    event_notify,
    notification_log,
    recording_announce_slack,
    recording_notify,
    workshop_announce_slack,
    workshop_notify,
)
from studio.views.package_settings import settings_import, settings_save_group
from studio.views.peer_reviews import (
    peer_review_extend_deadline,
    peer_review_form_batch,
    peer_review_issue_certificates,
    peer_review_management,
    peer_review_results_notifications,
    peer_review_results_notifications_retry,
    peer_review_results_notifications_send,
    peer_review_set_state,
)
from studio.views.personas import (
    persona_create,
    persona_detail,
    persona_edit,
    persona_list,
    persona_reorder,
)
from studio.views.plans import (
    interview_note_create,
    interview_note_delete,
    interview_note_edit,
    plan_carry_over,
    plan_create,
    plan_detail,
    plan_draft_first_sprint,
    plan_draft_first_sprint_apply,
    plan_draft_first_sprint_dismiss,
    plan_draft_next_sprint,
    plan_draft_next_sprint_dismiss,
    plan_edit,
    plan_list,
    plan_markdown_download,
    plan_move_unfinished,
    plan_share,
    plan_view_as_member,
    plan_visibility_update,
)
from studio.views.pods import (
    studio_pod_artifact_delete,
    studio_pod_create,
    studio_pod_detail,
    studio_pod_list,
    studio_pod_meeting_schedule,
    studio_pod_meeting_status,
    studio_pod_member_add,
    studio_pod_member_remove,
    studio_pod_message_hide,
    studio_pod_message_restore,
    studio_pod_request_retired,
)
from studio.views.privacy_deletion import (
    privacy_deletion_confirm,
    privacy_deletion_retry_confirmation,
    privacy_deletion_review,
)
from studio.views.project_criteria import create_criteria_set, select_criteria_set
from studio.views.projects import project_list, project_review
from studio.views.questionnaires import (
    question_create,
    question_delete,
    question_edit,
    question_option_reorder,
    question_reorder,
    questionnaire_create,
    questionnaire_detail,
    questionnaire_edit,
    questionnaire_list,
    questionnaire_response_detail,
    questionnaire_response_queue,
    questionnaire_response_review,
    questionnaire_responses,
    response_question_create,
    response_question_delete,
    response_question_edit,
)
from studio.views.recordings import recording_edit, recording_list
from studio.views.redirects import redirect_create, redirect_delete, redirect_edit, redirect_list, redirect_toggle
from studio.views.ses_events import ses_event_detail, ses_event_list
from studio.views.signup_analytics import signup_analytics_dashboard
from studio.views.sprints import (
    sprint_accountability_add,
    sprint_accountability_randomize,
    sprint_accountability_remove,
    sprint_add_member,
    sprint_cancel,
    sprint_complete,
    sprint_create,
    sprint_delete,
    sprint_detail,
    sprint_edit,
    sprint_feedback_attach,
    sprint_feedback_distribute,
    sprint_feedback_synthesize,
    sprint_list,
    sprint_plan_request_create_plan,
    sprint_plan_request_prepare,
    sprint_send_partner_intro_emails,
    sprint_send_plan_ready_emails,
    sprint_unenroll,
)
from studio.views.sprints_enroll import sprint_bulk_enroll
from studio.views.stripe_webhooks import (
    stripe_webhooks_dashboard,
    stripe_webhooks_verify,
)
from studio.views.subscription_reconciliation import (
    subscription_reconciliation_check,
    subscription_reconciliation_report,
)
from studio.views.sync import (
    content_sources_export,
    content_sources_import,
    sync_all,
    sync_dashboard,
    sync_history,
    sync_object_trigger,
    sync_repo_trigger,
    sync_status,
    sync_trigger,
)
from studio.views.tags import tag_delete, tag_list, tag_rename
from studio.views.tier_overrides import (
    studio_user_search,
    tier_override_page,
    user_tier_override_page,
)
from studio.views.user_imports import (
    import_batch_detail,
    import_batch_fragment,
    import_batch_list,
    import_batch_new,
    import_batch_rerun,
    import_schedule_toggle,
)
from studio.views.users import (
    payment_mismatch_list,
    payment_mismatch_mark,
    user_alias_add,
    user_alias_remove,
    user_create,
    user_create_done,
    user_deliverability_action,
    user_detail,
    user_export_csv,
    user_list,
    user_maven_email_preference,
    user_slack_id_set,
    user_slack_membership_check,
    user_sync_from_stripe,
    user_tag_add,
    user_tag_remove,
    user_tier_override_create,
    user_tier_override_revoke,
)
from studio.views.utm_analytics import (
    utm_campaign_detail as utm_analytics_campaign_detail,
)
from studio.views.utm_analytics import (
    utm_dashboard,
)
from studio.views.utm_analytics import (
    utm_link_detail as utm_analytics_link_detail,
)
from studio.views.utm_campaigns import (
    utm_campaign_archive,
    utm_campaign_create,
    utm_campaign_detail,
    utm_campaign_edit,
    utm_campaign_import,
    utm_campaign_list,
    utm_campaign_unarchive,
    utm_link_archive,
    utm_link_create,
    utm_link_edit,
)
from studio.views.worker import (
    worker_bulk_delete_failed,
    worker_bulk_retry_failed,
    worker_delete_failed,
    worker_delete_queued,
    worker_drain_queue,
    worker_inspect_task,
    worker_retry_failed,
    worker_status,
    worker_task_detail,
    worker_test_smoke,
)
from studio.views.workshops import (
    workshop_detail,
    workshop_edit,
    workshop_list,
    workshop_regenerate_preview_token,
    workshop_resync,
)


class EmailTemplateKeyConverter:
    """Email template keys: slugs plus dots (``coursework.pool_ready``).

    Mirrors Relay's template-key pattern, including dotted coursework keys.
    """

    regex = r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}'

    def to_python(self, value):
        return value

    def to_url(self, value):
        return value


register_converter(EmailTemplateKeyConverter, 'email_template_key')


urlpatterns = [
    # Dashboard
    path('', dashboard, name='studio_dashboard'),
    path('api/global-search/', global_search, name='studio_global_search'),

    # Courses
    path('courses/', course_list, name='studio_course_list'),
    path('courses/<int:course_id>/edit', course_edit, name='studio_course_edit'),
    path('courses/<int:course_id>/instructors/add', course_instructor_add, name='studio_course_instructor_add'),
    path('courses/<int:course_id>/instructors/reorder', course_instructor_reorder, name='studio_course_instructor_reorder'),
    path('courses/<int:course_id>/instructors/<int:association_id>/remove', course_instructor_remove, name='studio_course_instructor_remove'),
    path('courses/<int:course_id>/modules/add', module_create, name='studio_module_create'),
    path('courses/<int:course_id>/modules/reorder', module_reorder, name='studio_module_reorder'),
    path('modules/<int:module_id>/edit', module_edit, name='studio_module_edit'),
    path('modules/<int:module_id>/reparent', module_reparent, name='studio_module_reparent'),
    path('modules/<int:module_id>/units/add', unit_create, name='studio_unit_create'),
    path('modules/<int:module_id>/units/reorder', unit_reorder, name='studio_unit_reorder'),
    path('units/<int:unit_id>/edit', unit_edit, name='studio_unit_edit'),
    path('courses/<int:course_id>/notify', course_notify, name='studio_course_notify'),
    path('courses/<int:course_id>/announce-slack', course_announce_slack, name='studio_course_announce_slack'),
    path(
        'courses/<int:course_id>/regenerate-banner',
        studio_course_regenerate_banner,
        name='studio_course_regenerate_banner',
    ),
    path(
        'courses/<int:course_id>/upload-banner',
        studio_course_upload_banner,
        name='studio_course_upload_banner',
    ),
    path(
        'courses/<int:course_id>/remove-banner',
        studio_course_remove_banner,
        name='studio_course_remove_banner',
    ),
    # Homework: read-only visibility only (issue #1683 tranche 1).
    # Scoring/re-scoring operator surfaces are explicitly deferred.
    path('courses/<int:course_id>/homeworks', homework_list, name='studio_homework_list'),
    path('homeworks/<int:homework_id>/submissions', homework_submissions, name='studio_homework_submissions'),
    path('courses/<int:course_id>/peer-reviews', peer_review_management, name='studio_peer_review_management'),
    path('courses/<int:course_id>/peer-reviews/criteria-sets/create', create_criteria_set, name='studio_create_criteria_set'),
    path('courses/<int:course_id>/peer-reviews/projects/<int:project_id>/criteria-set', select_criteria_set, name='studio_select_criteria_set'),
    path('courses/<int:course_id>/peer-reviews/form-batch', peer_review_form_batch, name='studio_peer_review_form_batch'),
    path('courses/<int:course_id>/peer-reviews/projects/<int:project_id>/state', peer_review_set_state, name='studio_peer_review_set_state'),
    path(
        'courses/<int:course_id>/peer-reviews/projects/<int:project_id>/results-email',
        peer_review_results_notifications,
        name='studio_peer_review_results_notifications',
    ),
    path(
        'courses/<int:course_id>/peer-reviews/projects/<int:project_id>/results-email/send',
        peer_review_results_notifications_send,
        name='studio_peer_review_results_notifications_send',
    ),
    path(
        'courses/<int:course_id>/peer-reviews/projects/<int:project_id>/results-email/retry',
        peer_review_results_notifications_retry,
        name='studio_peer_review_results_notifications_retry',
    ),
    path('courses/<int:course_id>/peer-reviews/projects/<int:project_id>/certificates/generate', peer_review_generate_certificates, name='studio_peer_review_generate_certificates'),
    path('courses/<int:course_id>/peer-reviews/projects/<int:project_id>/certificates/preview', peer_review_preview_certificate, name='studio_peer_review_preview_certificate'),
    path('courses/<int:course_id>/peer-reviews/projects/<int:project_id>/certificates/emails', certificate_emails, name='studio_certificate_emails'),
    path('courses/<int:course_id>/peer-reviews/projects/<int:project_id>/certificates/emails/send', certificate_emails_send, name='studio_certificate_emails_send'),
    path('courses/<int:course_id>/peer-reviews/issue-certificates', peer_review_issue_certificates, name='studio_peer_review_issue_certificates'),
    path('courses/<int:course_id>/peer-reviews/extend-deadline', peer_review_extend_deadline, name='studio_peer_review_extend_deadline'),
    # Course certificate soft-revoke controls (issue #949). UUID pk; reached
    # from the course peer-reviews page. POST-only, staff-only.
    path(
        'certificates/<uuid:certificate_id>/revoke',
        certificate_revoke,
        name='studio_certificate_revoke',
    ),
    path(
        'certificates/<uuid:certificate_id>/unrevoke',
        certificate_unrevoke,
        name='studio_certificate_unrevoke',
    ),
    path('courses/<int:course_id>/access/', course_access_list, name='studio_course_access_list'),
    path('courses/<int:course_id>/access/grant/', course_access_grant, name='studio_course_access_grant'),
    path('courses/<int:course_id>/access/<int:access_id>/revoke/', course_access_revoke, name='studio_course_access_revoke'),
    path('courses/<int:course_id>/access/users/search/', course_user_search, name='studio_course_user_search'),

    # Enrollments scoped to a course (issue #293; superseding #236)
    path(
        'courses/<int:course_id>/enrollments/',
        enrollment_list,
        name='studio_course_enrollment_list',
    ),
    path(
        'courses/<int:course_id>/enrollments/create',
        enrollment_create,
        name='studio_course_enrollment_create',
    ),
    path(
        'courses/<int:course_id>/enrollments/<int:enrollment_id>/unenroll',
        enrollment_unenroll,
        name='studio_course_enrollment_unenroll',
    ),
    path(
        'courses/<int:course_id>/enrollments/<int:enrollment_id>/cohort',
        enrollment_set_cohort,
        name='studio_course_enrollment_set_cohort',
    ),

    # Cohorts scoped to a course (issue #1660)
    path(
        'courses/<int:course_id>/cohorts/',
        cohort_list,
        name='studio_course_cohort_list',
    ),
    path(
        'courses/<int:course_id>/cohorts/create',
        cohort_create,
        name='studio_course_cohort_create',
    ),
    path(
        'courses/<int:course_id>/cohorts/<int:cohort_id>/edit',
        cohort_edit,
        name='studio_course_cohort_edit',
    ),

    # Course announcements (issue #1942)
    path(
        'courses/<int:course_id>/announcements/',
        announcement_list,
        name='studio_course_announcement_list',
    ),
    path(
        'courses/<int:course_id>/announcements/new',
        announcement_create,
        name='studio_course_announcement_create',
    ),
    path(
        'courses/<int:course_id>/announcements/<int:announcement_id>/edit',
        announcement_edit,
        name='studio_course_announcement_edit',
    ),
    path(
        'courses/<int:course_id>/announcements/<int:announcement_id>/publish',
        announcement_publish,
        name='studio_course_announcement_publish',
    ),

    # Articles
    path('articles/', article_list, name='studio_article_list'),
    path('articles/<int:article_id>/edit', article_edit, name='studio_article_edit'),
    path(
        'articles/<int:article_id>/preview-token/regenerate',
        article_regenerate_preview_token,
        name='studio_article_regenerate_preview_token',
    ),
    path('articles/<int:article_id>/notify', article_notify, name='studio_article_notify'),
    path('articles/<int:article_id>/announce-slack', article_announce_slack, name='studio_article_announce_slack'),
    path(
        'articles/<int:article_id>/regenerate-banner',
        studio_article_regenerate_banner,
        name='studio_article_regenerate_banner',
    ),
    path(
        'articles/<int:article_id>/upload-banner',
        studio_article_upload_banner,
        name='studio_article_upload_banner',
    ),
    path(
        'articles/<int:article_id>/remove-banner',
        studio_article_remove_banner,
        name='studio_article_remove_banner',
    ),

    # Standalone marketing pages
    path('marketing-pages/', marketing_page_list, name='studio_marketing_page_list'),
    path('marketing-pages/new', marketing_page_new, name='studio_marketing_page_new'),
    path(
        'marketing-pages/<int:page_id>/edit',
        marketing_page_edit,
        name='studio_marketing_page_edit',
    ),
    path(
        'marketing-pages/<int:page_id>/preview-token/regenerate',
        marketing_page_regenerate_preview_token,
        name='studio_marketing_page_regenerate_preview_token',
    ),

    # Events. The literal ``new`` route is registered before the
    # ``<int:event_id>`` routes so the slug is not swallowed (issue #574).
    path('events/', event_list, name='studio_event_list'),
    path('events/past/', event_list_past, name='studio_event_list_past'),
    path('events/new', event_create, name='studio_event_new'),
    path('hosts/', host_list, name='studio_host_list'),
    path('hosts/new', host_create, name='studio_host_new'),
    path('hosts/<int:host_id>/edit', host_edit, name='studio_host_edit'),
    # Duplicate-event merge tool (issue #881). Literal segments, registered
    # before the ``<int:event_id>`` routes (non-int so never swallowed).
    path(
        'events/duplicates/',
        event_duplicates_list,
        name='studio_event_duplicates',
    ),
    path(
        'events/duplicates/preview',
        event_duplicates_preview,
        name='studio_event_duplicates_preview',
    ),
    path(
        'events/duplicates/confirm',
        event_duplicates_confirm,
        name='studio_event_duplicates_confirm',
    ),
    path('events/<int:event_id>/edit', event_edit, name='studio_event_edit'),
    path(
        'events/<int:event_id>/duplicate',
        event_duplicate,
        name='studio_event_duplicate',
    ),
    path(
        'events/<int:event_id>/delete',
        event_delete,
        name='studio_event_delete',
    ),
    path('events/<int:event_id>/create-zoom', event_create_zoom, name='studio_event_create_zoom'),
    path(
        'events/<int:event_id>/registrations.csv',
        event_registrations_csv,
        name='studio_event_registrations_csv',
    ),
    path('events/<int:event_id>/notify', event_notify, name='studio_event_notify'),
    path('events/<int:event_id>/announce-slack', event_announce_slack, name='studio_event_announce_slack'),
    path(
        'events/<int:event_id>/send-followup',
        event_send_followup,
        name='studio_event_send_followup',
    ),
    path(
        'events/<int:event_id>/retry-recording-upload',
        event_retry_recording_upload,
        name='studio_event_retry_recording_upload',
    ),
    path(
        'events/<int:event_id>/sync-transcript',
        event_sync_transcript,
        name='studio_event_sync_transcript',
    ),
    path(
        'events/<int:event_id>/notify-workshop-ready',
        event_notify_workshop_ready,
        name='studio_event_notify_workshop_ready',
    ),
    path(
        'events/<int:event_id>/notify-recap-ready',
        event_notify_recap_ready,
        name='studio_event_notify_recap_ready',
    ),
    path(
        'events/<int:event_id>/regenerate-banner',
        studio_event_regenerate_banner,
        name='studio_event_regenerate_banner',
    ),
    # JSON status endpoint backing the in-place banner loader (issue #995).
    path(
        'events/<int:event_id>/banner-status',
        studio_event_banner_status,
        name='studio_event_banner_status',
    ),
    path(
        'events/<int:event_id>/upload-banner',
        studio_event_upload_banner,
        name='studio_event_upload_banner',
    ),
    path(
        'events/<int:event_id>/remove-banner',
        studio_event_remove_banner,
        name='studio_event_remove_banner',
    ),

    # Event series (issue #564, renamed from event-groups in #575). The
    # literal ``new`` route is registered before the ``<int:series_id>``
    # routes so the slug is not swallowed.
    path('event-series/', event_series_list, name='studio_event_series_list'),
    path('event-series/new', event_series_create, name='studio_event_series_new'),
    path(
        'event-series/<int:series_id>/',
        event_series_detail,
        name='studio_event_series_detail',
    ),
    path(
        'event-series/<int:series_id>/add-occurrence',
        event_series_add_occurrence,
        name='studio_event_series_add_occurrence',
    ),
    path(
        'event-series/<int:series_id>/notify',
        event_series_notify,
        name='studio_event_series_notify',
    ),
    path(
        'event-series/<int:series_id>/announce-slack',
        event_series_announce_slack,
        name='studio_event_series_announce_slack',
    ),
    path(
        'event-series/<int:series_id>/create-zoom',
        event_series_create_zoom,
        name='studio_event_series_create_zoom',
    ),
    path(
        'event-series/<int:series_id>/publish-all',
        event_series_publish_all,
        name='studio_event_series_publish_all',
    ),
    path(
        'event-series/<int:series_id>/regenerate-banner',
        event_series_regenerate_banner,
        name='studio_event_series_regenerate_banner',
    ),
    path(
        'event-series/<int:series_id>/events/<int:event_id>/publish',
        event_series_event_publish,
        name='studio_event_series_event_publish',
    ),
    path(
        'event-series/<int:series_id>/events/<int:event_id>/unpublish',
        event_series_event_unpublish,
        name='studio_event_series_event_unpublish',
    ),
    path(
        'event-series/<int:series_id>/upload-banner',
        studio_event_series_upload_banner,
        name='studio_event_series_upload_banner',
    ),
    path(
        'event-series/<int:series_id>/remove-banner',
        studio_event_series_remove_banner,
        name='studio_event_series_remove_banner',
    ),
    path(
        'event-series/<int:series_id>/delete',
        event_series_delete,
        name='studio_event_series_delete',
    ),

    # Workshops (issue #297)
    # ``resync/`` is registered before ``<int:workshop_id>/`` so the
    # literal string isn't swallowed by the int converter.
    path('workshops/', workshop_list, name='studio_workshop_list'),
    path('workshops/resync/', workshop_resync, name='studio_workshop_resync'),
    path('workshops/<int:workshop_id>/', workshop_detail, name='studio_workshop_detail'),
    path(
        'workshops/<int:workshop_id>/preview-token/regenerate',
        workshop_regenerate_preview_token,
        name='studio_workshop_regenerate_preview_token',
    ),
    path('workshops/<int:workshop_id>/edit', workshop_edit, name='studio_workshop_edit'),
    path('workshops/<int:workshop_id>/notify', workshop_notify, name='studio_workshop_notify'),
    path('workshops/<int:workshop_id>/announce-slack', workshop_announce_slack, name='studio_workshop_announce_slack'),
    path(
        'workshops/<int:workshop_id>/regenerate-banner',
        studio_workshop_regenerate_banner,
        name='studio_workshop_regenerate_banner',
    ),
    path(
        'workshops/<int:workshop_id>/upload-banner',
        studio_workshop_upload_banner,
        name='studio_workshop_upload_banner',
    ),
    path(
        'workshops/<int:workshop_id>/remove-banner',
        studio_workshop_remove_banner,
        name='studio_workshop_remove_banner',
    ),

    # Recordings
    path('recordings/', recording_list, name='studio_recording_list'),
    path('recordings/<int:recording_id>/edit', recording_edit, name='studio_recording_edit'),
    path('recordings/<int:recording_id>/notify', recording_notify, name='studio_recording_notify'),
    path('recordings/<int:recording_id>/announce-slack', recording_announce_slack, name='studio_recording_announce_slack'),

    # Campaigns
    path('campaigns/', campaign_list, name='studio_campaign_list'),
    path('campaigns/new', campaign_create, name='studio_campaign_create'),
    path(
        'campaigns/recipient-count',
        campaign_recipient_count,
        name='studio_campaign_recipient_count',
    ),
    path('campaigns/recount/', campaign_recount, name='studio_campaign_recount'),
    path('campaigns/<int:campaign_id>/', campaign_detail, name='studio_campaign_detail'),
    path(
        'campaigns/<int:campaign_id>/recipients/',
        campaign_recipients,
        name='studio_campaign_recipients',
    ),
    path(
        'campaigns/<int:campaign_id>/deliveries/<int:delivery_id>/resolve',
        campaign_delivery_resolve,
        name='studio_campaign_delivery_resolve',
    ),
    path(
        'campaigns/<int:campaign_id>/edit',
        campaign_edit,
        name='studio_campaign_edit',
    ),
    path(
        'campaigns/<int:campaign_id>/delete',
        campaign_delete,
        name='studio_campaign_delete',
    ),
    path(
        'campaigns/<int:campaign_id>/duplicate',
        campaign_duplicate,
        name='studio_campaign_duplicate',
    ),
    path(
        'campaigns/<int:campaign_id>/send',
        campaign_send,
        name='studio_campaign_send',
    ),
    path(
        'campaigns/<int:campaign_id>/test-send',
        campaign_test_send,
        name='studio_campaign_test_send',
    ),
    path(
        'campaigns/<int:campaign_id>/waves/release',
        campaign_wave_release,
        name='studio_campaign_wave_release',
    ),
    path(
        'campaigns/<int:campaign_id>/unschedule',
        campaign_unschedule,
        name='studio_campaign_unschedule',
    ),

    # UTM Campaigns
    path('utm-campaigns/', utm_campaign_list, name='studio_utm_campaign_list'),
    path('utm-campaigns/new', utm_campaign_create, name='studio_utm_campaign_create'),
    path('utm-campaigns/import', utm_campaign_import, name='studio_utm_campaign_import'),
    path('utm-campaigns/<int:campaign_id>/', utm_campaign_detail, name='studio_utm_campaign_detail'),
    path('utm-campaigns/<int:campaign_id>/edit', utm_campaign_edit, name='studio_utm_campaign_edit'),
    path('utm-campaigns/<int:campaign_id>/archive', utm_campaign_archive, name='studio_utm_campaign_archive'),
    path('utm-campaigns/<int:campaign_id>/unarchive', utm_campaign_unarchive, name='studio_utm_campaign_unarchive'),
    path('utm-campaigns/<int:campaign_id>/links/add', utm_link_create, name='studio_utm_link_create'),
    path('utm-campaigns/<int:campaign_id>/links/<int:link_id>/edit', utm_link_edit, name='studio_utm_link_edit'),
    path('utm-campaigns/<int:campaign_id>/links/<int:link_id>/archive', utm_link_archive, name='studio_utm_link_archive'),

    # UTM Analytics
    path('utm-analytics/', utm_dashboard, name='studio_utm_dashboard'),
    path(
        'utm-analytics/campaign/<slug:campaign_slug>/',
        utm_analytics_campaign_detail,
        name='studio_utm_campaign_analytics',
    ),
    path(
        'utm-analytics/campaign/<slug:campaign_slug>/link/<int:link_id>/',
        utm_analytics_link_detail,
        name='studio_utm_link_analytics',
    ),

    # Signup Analytics (issue #770). Sibling of UTM Analytics — aggregates
    # ``UserAttribution`` rows rather than ``CampaignVisit``.
    path(
        'signup-analytics/',
        signup_analytics_dashboard,
        name='studio_signup_analytics',
    ),

    # Impersonate
    path('impersonate/<int:user_id>/', impersonate_user, name='studio_impersonate'),
    path('impersonate/stop/', stop_impersonation, name='studio_stop_impersonate'),

    # Notifications
    path('notifications/', notification_log, name='studio_notification_log'),

    # Downloads
    path('downloads/', download_list, name='studio_download_list'),
    path('downloads/<int:download_id>/edit', download_edit, name='studio_download_edit'),
    path('downloads/<int:download_id>/notify', download_notify, name='studio_download_notify'),
    path('downloads/<int:download_id>/announce-slack', download_announce_slack, name='studio_download_announce_slack'),
    path(
        'downloads/<int:download_id>/regenerate-banner',
        studio_download_regenerate_banner,
        name='studio_download_regenerate_banner',
    ),
    path(
        'downloads/<int:download_id>/upload-banner',
        studio_download_upload_banner,
        name='studio_download_upload_banner',
    ),
    path(
        'downloads/<int:download_id>/remove-banner',
        studio_download_remove_banner,
        name='studio_download_remove_banner',
    ),

    # Call profiles (internal CallHost model; issue #1404)
    path('call-hosts/', call_host_list, name='studio_call_host_list'),
    path('call-hosts/new', call_host_create, name='studio_call_host_create'),
    path('call-hosts/<int:host_id>/edit', call_host_edit, name='studio_call_host_edit'),
    path('call-hosts/<int:host_id>/delete', call_host_delete, name='studio_call_host_delete'),

    # Call requests (issue #1953)
    path('call-requests/', studio_call_requests_list, name='studio_call_requests_list'),
    path('call-requests/<int:request_id>/', studio_call_request_detail, name='studio_call_request_detail'),
    path('call-requests/<int:request_id>/approve/', studio_call_request_approve, name='studio_call_request_approve'),
    path('call-requests/<int:request_id>/decline/', studio_call_request_decline, name='studio_call_request_decline'),

    # Bookings (issue #2018). Cancel is a POST-only destructive action
    # verb, no trailing slash, matching the sprint-action convention from
    # issue #949.
    path('bookings/', studio_booking_list, name='studio_booking_list'),
    path('bookings/<int:booking_id>/', studio_booking_detail, name='studio_booking_detail'),
    path('bookings/<int:booking_id>/cancel', studio_booking_cancel, name='studio_booking_cancel'),
    # Instructor account linking (issue #1345)
    path('instructors/', instructor_list, name='studio_instructor_list'),
    path(
        'instructors/<slug:instructor_id>/link',
        instructor_link,
        name='studio_instructor_link',
    ),
    path(
        'instructors/<slug:instructor_id>/unlink',
        instructor_unlink,
        name='studio_instructor_unlink',
    ),
    # Calendly OAuth connect (issue #884)
    path(
        'integrations/calendly/connect',
        calendly_connect,
        name='studio_calendly_connect',
    ),
    path(
        'integrations/calendly/callback',
        calendly_callback,
        name='studio_calendly_callback',
    ),
    path(
        'integrations/calendly/sync',
        calendly_sync,
        name='studio_calendly_sync',
    ),

    # Projects
    path('projects/', project_list, name='studio_project_list'),
    path('projects/<int:project_id>/review', project_review, name='studio_project_review'),
    path(
        'projects/<int:project_id>/regenerate-banner',
        studio_project_regenerate_banner,
        name='studio_project_regenerate_banner',
    ),
    path(
        'projects/<int:project_id>/upload-banner',
        studio_project_upload_banner,
        name='studio_project_upload_banner',
    ),
    path(
        'projects/<int:project_id>/remove-banner',
        studio_project_remove_banner,
        name='studio_project_remove_banner',
    ),

    # Tier Overrides
    path('tier_overrides/', tier_override_page, name='studio_tier_overrides_list'),
    path('api/users/search/', studio_user_search, name='studio_user_search'),

    # Users list + CSV export (issue #271)
    path('users/', user_list, name='studio_user_list'),
    path('users/export', user_export_csv, name='studio_user_export'),
    path(
        'users/payment-mismatches/',
        payment_mismatch_list,
        name='studio_payment_mismatch_list',
    ),
    path(
        'users/payment-mismatches/<int:mismatch_id>/<str:action>',
        payment_mismatch_mark,
        name='studio_payment_mismatch_mark',
    ),

    # Live Stripe subscription reconciliation report + read-only check (#1308)
    path(
        'payments/subscription-reconciliation/',
        subscription_reconciliation_report,
        name='studio_subscription_reconciliation',
    ),
    path(
        'payments/subscription-reconciliation/check',
        subscription_reconciliation_check,
        name='studio_subscription_reconciliation_check',
    ),

    # Stripe webhook cancellation diagnostics (issue #1314)
    path(
        'payments/stripe-webhooks/',
        stripe_webhooks_dashboard,
        name='studio_stripe_webhooks',
    ),
    path(
        'payments/stripe-webhooks/verify',
        stripe_webhooks_verify,
        name='studio_stripe_webhooks_verify',
    ),

    # External user-import pipeline (issue #317)
    path('imports/', import_batch_list, name='studio_import_batch_list'),
    path('imports/new/', import_batch_new, name='studio_import_batch_new'),
    path('imports/<int:batch_id>/', import_batch_detail, name='studio_import_batch_detail'),
    path('imports/<int:batch_id>/fragment/', import_batch_fragment, name='studio_import_batch_fragment'),
    path('imports/<int:batch_id>/rerun/', import_batch_rerun, name='studio_import_batch_rerun'),
    path('imports/schedules/<slug:source>/toggle/', import_schedule_toggle, name='studio_import_schedule_toggle'),

    # Manually create user (issue #234)
    path('users/new/', user_create, name='studio_user_create'),
    path('users/created/', user_create_done, name='studio_user_create_done'),

    # Bulk import contacts from CSV (issue #356). Registered before the
    # ``<int:user_id>/`` route so the literal ``import/`` prefix is not
    # swallowed by the int converter.
    path('users/import/', user_import, name='studio_user_import'),
    path(
        'users/import/preview',
        user_import_preview,
        name='studio_user_import_preview',
    ),
    path('users/import/confirm', user_import_confirm, name='studio_user_import_confirm'),

    # Account merge UI (issue #842). Registered before the ``<int:user_id>/``
    # route so the literal ``merge/`` prefix is not swallowed by the int
    # converter (same precedent as ``users/import/`` above).
    path('users/merge/', studio_user_merge, name='studio_user_merge'),
    path(
        'users/merge/preview',
        studio_user_merge_preview,
        name='studio_user_merge_preview',
    ),
    path(
        'users/merge/confirm',
        studio_user_merge_confirm,
        name='studio_user_merge_confirm',
    ),

    # User detail page + contact tags (issue #354). The literal ``new/``,
    # ``created/``, and ``export`` prefixes are registered above so the
    # ``<int:user_id>`` route does not swallow them.
    path('users/<int:user_id>/', user_detail, name='studio_user_detail'),
    path(
        'privacy/deletion-requests/<int:request_id>/',
        privacy_deletion_review,
        name='studio_privacy_deletion_review',
    ),
    path(
        'privacy/deletion-requests/<int:request_id>/confirm',
        privacy_deletion_confirm,
        name='studio_privacy_deletion_confirm',
    ),
    path(
        'privacy/deletion-requests/<int:request_id>/retry-confirmation',
        privacy_deletion_retry_confirmation,
        name='studio_privacy_deletion_retry_confirmation',
    ),
    path(
        'users/<int:user_id>/sync-from-stripe/',
        user_sync_from_stripe,
        name='studio_user_sync_from_stripe',
    ),
    path(
        'users/<int:user_id>/notes/new',
        member_note_create,
        name='studio_member_note_create',
    ),
    path(
        'users/<int:user_id>/notes/<int:note_id>/edit',
        member_note_edit,
        name='studio_member_note_edit',
    ),
    path(
        'users/<int:user_id>/notes/<int:note_id>/delete',
        member_note_delete,
        name='studio_member_note_delete',
    ),
    path('users/<int:user_id>/tags/add', user_tag_add, name='studio_user_tag_add'),
    path('users/<int:user_id>/tags/remove', user_tag_remove, name='studio_user_tag_remove'),
    path(
        'users/<int:user_id>/deliverability/<str:action>',
        user_deliverability_action,
        name='studio_user_deliverability_action',
    ),
    path(
        'users/<int:user_id>/maven-email-preference',
        user_maven_email_preference,
        name='studio_user_maven_email_preference',
    ),
    path(
        'users/<int:user_id>/aliases/add',
        user_alias_add,
        name='studio_user_alias_add',
    ),
    path(
        'users/<int:user_id>/aliases/remove',
        user_alias_remove,
        name='studio_user_alias_remove',
    ),
    # Global contact-tag namespace operations (issue #694). Rename / delete
    # a tag across every user that carries it. Staff-only, POST-only. The
    # ``<str:name>`` segment is the already-normalized slug.
    path('tags/', tag_list, name='studio_tag_list'),
    path('tags/<str:name>/rename', tag_rename, name='studio_tag_rename'),
    path('tags/<str:name>/delete', tag_delete, name='studio_tag_delete'),
    # Manual Slack ID edit (issue #561). POST-only; the GET surface lives
    # on /studio/users/<id>/ where the inline form is rendered.
    path(
        'users/<int:user_id>/slack-id/',
        user_slack_id_set,
        name='studio_user_slack_id_set',
    ),
    path(
        'users/<int:user_id>/slack-membership/check',
        user_slack_membership_check,
        name='studio_user_slack_membership_check',
    ),
    # Inline and per-user tier-override controls.
    path(
        'users/<int:user_id>/tier_override/',
        user_tier_override_page,
        name='studio_user_tier_override_page',
    ),
    path(
        'users/<int:user_id>/tier_override/create',
        user_tier_override_create,
        name='studio_user_tier_override_create',
    ),
    path(
        'users/<int:user_id>/tier_override/revoke',
        user_tier_override_revoke,
        name='studio_user_tier_override_revoke',
    ),

    # CRM (issue #560). The ``Track in CRM`` CTA on the user profile is
    # the only POST entry; everything else lives under ``/studio/crm/``.
    path(
        'users/<int:user_id>/crm/track',
        crm_track,
        name='studio_crm_track',
    ),
    path('crm/', crm_list, name='studio_crm_list'),
    # Calls in the CRM (issue #1949): every logged call, plus the
    # per-contact "Log call" flow and per-call detail/edit. `crm/calls/`
    # cannot collide with `crm/<int:crm_id>/` (the int converter does
    # not match the literal "calls").
    path('crm/calls/', crm_calls, name='studio_crm_calls'),
    path(
        'crm/calls/<int:call_id>/',
        crm_call_detail,
        name='studio_crm_call_detail',
    ),
    path(
        'crm/calls/<int:call_id>/edit/',
        crm_call_edit,
        name='studio_crm_call_edit',
    ),
    path(
        'crm/calls/<int:call_id>/send-email/',
        crm_call_send_email,
        name='studio_crm_call_send_email',
    ),
    path(
        'crm/calls/<int:call_id>/mark-sent/',
        crm_call_mark_sent,
        name='studio_crm_call_mark_sent',
    ),
    path(
        'crm/calls/<int:call_id>/dismiss-draft/',
        crm_call_dismiss_draft,
        name='studio_crm_call_dismiss_draft',
    ),
    path(
        'crm/<int:crm_id>/calls/new/',
        crm_call_new,
        name='studio_crm_call_new',
    ),
    path(
        'crm/slack-ingest',
        crm_slack_ingest_review,
        name='studio_crm_slack_ingest',
    ),
    path(
        'crm/slack-progress/<int:event_id>/undo',
        crm_slack_progress_undo,
        name='studio_crm_slack_progress_undo',
    ),
    path(
        'crm/slack-progress/change/<int:change_id>/undo',
        crm_slack_progress_change_undo,
        name='studio_crm_slack_progress_change_undo',
    ),
    # AI assistant (issue #872). Staff-only propose -> confirm -> execute
    # over two hand-mapped CRM tools. Registered in the People/CRM group.
    path('assistant/', assistant, name='studio_assistant'),

    path('crm/<int:crm_id>/', crm_detail, name='studio_crm_detail'),
    path(
        'crm/<int:crm_id>/download.md',
        crm_markdown_download,
        name='studio_crm_markdown_download',
    ),
    path('crm/<int:crm_id>/edit', crm_edit, name='studio_crm_edit'),
    path(
        'crm/<int:crm_id>/archive',
        crm_archive,
        name='studio_crm_archive',
    ),
    path(
        'crm/<int:crm_id>/reactivate',
        crm_reactivate,
        name='studio_crm_reactivate',
    ),

    # Personas (issue #801). Internal-only member archetypes. Mirror the
    # sprints block: trailing slash on list/detail, none on edit.
    path('personas/', persona_list, name='studio_persona_list'),
    path('personas/new', persona_create, name='studio_persona_create'),
    # Drag-to-reorder (issue #836). JSON POST of [{id, order}, ...]. Registered
    # before the ``<int:persona_id>`` routes so ``reorder`` is not swallowed by
    # the int converter.
    path('personas/reorder', persona_reorder, name='studio_persona_reorder'),
    path(
        'personas/<int:persona_id>/',
        persona_detail,
        name='studio_persona_detail',
    ),
    path(
        'personas/<int:persona_id>/edit',
        persona_edit,
        name='studio_persona_edit',
    ),

    # Pods (issue #1918). Planning section.
    path('pods/', studio_pod_list, name='studio_pod_list'),
    path('pods/new', studio_pod_create, name='studio_pod_create'),
    path('pods/<int:pod_id>/', studio_pod_detail, name='studio_pod_detail'),
    path('pods/<int:pod_id>/members/add', studio_pod_member_add, name='studio_pod_member_add'),
    path(
        'pods/<int:pod_id>/members/<int:user_id>/remove',
        studio_pod_member_remove,
        name='studio_pod_member_remove',
    ),
    path(
        'pods/<int:pod_id>/requests/<int:request_id>/approve',
        studio_pod_request_retired,
        name='studio_pod_request_approve',
    ),
    path(
        'pods/<int:pod_id>/requests/<int:request_id>/decline',
        studio_pod_request_retired,
        name='studio_pod_request_decline',
    ),
    path('pods/<int:pod_id>/meetings/schedule', studio_pod_meeting_schedule, name='studio_pod_meeting_schedule'),
    path(
        'pods/<int:pod_id>/meetings/<int:meeting_id>/status',
        studio_pod_meeting_status,
        name='studio_pod_meeting_status',
    ),
    # Issue #1922: pod notes and transcripts.
    path(
        'pods/<int:pod_id>/notes/<int:artifact_id>/delete',
        studio_pod_artifact_delete,
        name='studio_pod_artifact_delete',
    ),
    # Issue #1920: pod chat moderation.
    path(
        'pods/<int:pod_id>/messages/<int:message_id>/hide',
        studio_pod_message_hide,
        name='studio_pod_message_hide',
    ),
    path(
        'pods/<int:pod_id>/messages/<int:message_id>/restore',
        studio_pod_message_restore,
        name='studio_pod_message_restore',
    ),

    # Sprints (issue #432). Members section.
    path('sprints/', sprint_list, name='studio_sprint_list'),
    path('sprints/new', sprint_create, name='studio_sprint_create'),
    path('sprints/<int:sprint_id>/', sprint_detail, name='studio_sprint_detail'),
    path('sprints/<int:sprint_id>/edit', sprint_edit, name='studio_sprint_edit'),
    path(
        'sprints/<int:sprint_id>/complete',
        sprint_complete,
        name='studio_sprint_complete',
    ),
    # Destructive sprint controls (issue #949). Action verbs, no trailing
    # slash, matching the ``sprints/<id>/edit`` convention. Cancel is a soft
    # state change; delete is hard but guarded to empty sprints in the view.
    path(
        'sprints/<int:sprint_id>/cancel',
        sprint_cancel,
        name='studio_sprint_cancel',
    ),
    path(
        'sprints/<int:sprint_id>/delete',
        sprint_delete,
        name='studio_sprint_delete',
    ),
    # Unenroll a single member from a sprint (issue #949). Cross-sprint id
    # safety: ``enrollment_id`` must belong to ``sprint_id`` or 404.
    path(
        'sprints/<int:sprint_id>/enrollments/<int:enrollment_id>/unenroll',
        sprint_unenroll,
        name='studio_sprint_unenroll',
    ),
    path(
        'sprints/<int:sprint_id>/accountability/add',
        sprint_accountability_add,
        name='studio_sprint_accountability_add',
    ),
    path(
        'sprints/<int:sprint_id>/accountability/remove',
        sprint_accountability_remove,
        name='studio_sprint_accountability_remove',
    ),
    path(
        'sprints/<int:sprint_id>/accountability/randomize',
        sprint_accountability_randomize,
        name='studio_sprint_accountability_randomize',
    ),
    # Bulk enroll (issue #443). Staff-only; enrolls members from a
    # textarea of emails. Allows under-tier with a warning per the spec.
    path(
        'sprints/<int:sprint_id>/enroll',
        sprint_bulk_enroll,
        name='studio_sprint_bulk_enroll',
    ),
    # Add a single member + create their plan (issue #444). Staff-only.
    # Reuses ``templates/studio/plans/form.html`` with the sprint locked.
    path(
        'sprints/<int:sprint_id>/add-member',
        sprint_add_member,
        name='studio_sprint_add_member',
    ),
    # Inbox: locked request-preparation flow before plan creation. The URL
    # takes ``member_id`` rather than the PlanRequest pk because the audit
    # table may have multiple rows per ``(sprint, member)``.
    path(
        'sprints/<int:sprint_id>/plan-requests/<int:member_id>/prepare/',
        sprint_plan_request_prepare,
        name='studio_sprint_plan_request_prepare',
    ),
    path(
        'sprints/<int:sprint_id>/plan-requests/<int:member_id>/create-plan/',
        sprint_plan_request_create_plan,
        name='studio_sprint_plan_request_create_plan',
    ),
    path(
        'sprints/<int:sprint_id>/send-plan-ready-emails/',
        sprint_send_plan_ready_emails,
        name='studio_sprint_send_plan_ready_emails',
    ),
    path(
        'sprints/<int:sprint_id>/send-partner-intro-emails/',
        sprint_send_partner_intro_emails,
        name='studio_sprint_send_partner_intro_emails',
    ),
    # Sprint feedback (issue #803). POST-only action verbs, no trailing
    # slash, matching the other sprint action convention.
    path(
        'sprints/<int:sprint_id>/feedback/attach',
        sprint_feedback_attach,
        name='studio_sprint_feedback_attach',
    ),
    path(
        'sprints/<int:sprint_id>/feedback/<int:feedback_request_id>/distribute',
        sprint_feedback_distribute,
        name='studio_sprint_feedback_distribute',
    ),
    # AI summary of collected feedback (issue #805). POST-only action verb,
    # no trailing slash, matching the other sprint action convention.
    path(
        'sprints/<int:sprint_id>/feedback/<int:feedback_request_id>/synthesize',
        sprint_feedback_synthesize,
        name='studio_sprint_feedback_synthesize',
    ),

    # Book Club (issue #1362). Community section. Mirrors the sprints block:
    # literal ``new`` before the ``<int:book_id>`` routes so the slug/int
    # converter does not swallow it. Chapter management hangs off the book
    # detail page.
    path('books/', book_list, name='studio_book_list'),
    path('books/new', book_create, name='studio_book_create'),
    path('books/<int:book_id>/', book_detail, name='studio_book_detail'),
    path('books/<int:book_id>/edit', book_edit, name='studio_book_edit'),
    path('books/<int:book_id>/delete', book_delete, name='studio_book_delete'),
    path(
        'books/<int:book_id>/chapters/reorder',
        book_chapter_reorder,
        name='studio_book_chapter_reorder',
    ),
    path(
        'books/<int:book_id>/chapters/add',
        book_chapter_create,
        name='studio_book_chapter_create',
    ),
    path(
        'books/<int:book_id>/chapters/<int:chapter_id>/edit',
        book_chapter_edit,
        name='studio_book_chapter_edit',
    ),
    path(
        'books/<int:book_id>/chapters/<int:chapter_id>/delete',
        book_chapter_delete,
        name='studio_book_chapter_delete',
    ),
    path(
        'books/<int:book_id>/chapters/<int:chapter_id>/pull-notes',
        book_chapter_pull_notes,
        name='studio_book_chapter_pull_notes',
    ),

    # Questionnaires (issue #800). Planning section. The literal ``new``
    # route is registered before the ``<int:questionnaire_id>`` routes so
    # the slug is not swallowed by the int converter.
    path(
        'questionnaire-responses/',
        questionnaire_response_queue,
        name='studio_questionnaire_response_queue',
    ),
    path('questionnaires/', questionnaire_list, name='studio_questionnaire_list'),
    path('questionnaires/new', questionnaire_create, name='studio_questionnaire_create'),
    path(
        'questionnaires/<int:questionnaire_id>/',
        questionnaire_detail,
        name='studio_questionnaire_detail',
    ),
    path(
        'questionnaires/<int:questionnaire_id>/edit',
        questionnaire_edit,
        name='studio_questionnaire_edit',
    ),
    path(
        'questionnaires/<int:questionnaire_id>/questions/new',
        question_create,
        name='studio_questionnaire_question_create',
    ),
    # Drag-to-reorder base questions (issue #836). JSON POST of
    # [{id, order}, ...]. The literal ``reorder`` segment differs from the
    # ``<int:question_id>`` routes below so no converter clash.
    path(
        'questionnaires/<int:questionnaire_id>/questions/reorder',
        question_reorder,
        name='studio_questionnaire_question_reorder',
    ),
    path(
        'questionnaires/<int:questionnaire_id>/questions/<int:question_id>/options/reorder',
        question_option_reorder,
        name='studio_questionnaire_option_reorder',
    ),
    path(
        'questionnaires/<int:questionnaire_id>/questions/<int:question_id>/edit',
        question_edit,
        name='studio_questionnaire_question_edit',
    ),
    path(
        'questionnaires/<int:questionnaire_id>/questions/<int:question_id>/delete',
        question_delete,
        name='studio_questionnaire_question_delete',
    ),
    path(
        'questionnaires/<int:questionnaire_id>/responses/',
        questionnaire_responses,
        name='studio_questionnaire_responses',
    ),
    path(
        'questionnaires/<int:questionnaire_id>/responses/<int:response_id>/',
        questionnaire_response_detail,
        name='studio_questionnaire_response_detail',
    ),
    path(
        'questionnaires/<int:questionnaire_id>/responses/<int:response_id>/review',
        questionnaire_response_review,
        name='studio_questionnaire_response_review',
    ),
    # Per-member response-question customization (issue #802).
    path(
        'questionnaires/<int:questionnaire_id>/responses/<int:response_id>/questions/new',
        response_question_create,
        name='studio_response_question_create',
    ),
    path(
        'questionnaires/<int:questionnaire_id>/responses/<int:response_id>/questions/<int:rq_id>/edit',
        response_question_edit,
        name='studio_response_question_edit',
    ),
    path(
        'questionnaires/<int:questionnaire_id>/responses/<int:response_id>/questions/<int:rq_id>/delete',
        response_question_delete,
        name='studio_response_question_delete',
    ),

    # Plans (issue #432, drag-drop editor #434). Members section.
    # The ``/edit/`` route is the drag-drop authoring shell (#434); the
    # trailing slash is part of the contract documented in that issue.
    # Studio's other plan/sprint edit URLs do NOT have a trailing slash
    # (they are still server-rendered POST forms); only this one is the
    # thin client-side editor.
    path('plans/', plan_list, name='studio_plan_list'),
    path('plans/new', plan_create, name='studio_plan_create'),
    path('plans/<int:plan_id>/', plan_detail, name='studio_plan_detail'),
    path(
        'plans/<int:plan_id>/download.md',
        plan_markdown_download,
        name='studio_plan_markdown_download',
    ),
    path(
        'plans/<int:plan_id>/view-as-member/',
        plan_view_as_member,
        name='studio_plan_view_as_member',
    ),
    path('plans/<int:plan_id>/edit/', plan_edit, name='studio_plan_edit'),
    path(
        'plans/<int:plan_id>/visibility/',
        plan_visibility_update,
        name='studio_plan_visibility_update',
    ),
    # Issue #732: explicit share / re-share trigger from the plan
    # editor header. POST-only; staff-only. Fires bell + transactional
    # email and stamps ``Plan.shared_at = now()``.
    path(
        'plans/<int:plan_id>/share/',
        plan_share,
        name='studio_plan_share',
    ),
    # Carry the member's unfinished tasks forward from their previous
    # sprint plan (issue #808). POST-only; staff-only. Same service +
    # idempotency as the member-facing action.
    path(
        'plans/<int:plan_id>/carry-over/',
        plan_carry_over,
        name='studio_plan_carry_over',
    ),
    path(
        'plans/<int:plan_id>/move-unfinished/',
        plan_move_unfinished,
        name='studio_plan_move_unfinished',
    ),
    # Carry-over + AI next-sprint draft (issue #891, Phase 3). POST-only;
    # staff-only. Runs the shared draft_next_sprint_plan service and
    # redirects to the editor where the advisory draft panel renders.
    path(
        'plans/<int:plan_id>/draft-next-sprint/',
        plan_draft_next_sprint,
        name='studio_plan_draft_next_sprint',
    ),
    path(
        'plans/<int:plan_id>/draft-first-sprint/',
        plan_draft_first_sprint,
        name='studio_plan_draft_first_sprint',
    ),
    path(
        'plans/<int:plan_id>/draft-first-sprint/apply/',
        plan_draft_first_sprint_apply,
        name='studio_plan_draft_first_sprint_apply',
    ),
    path(
        'plans/<int:plan_id>/draft-first-sprint/dismiss/',
        plan_draft_first_sprint_dismiss,
        name='studio_plan_draft_first_sprint_dismiss',
    ),
    path(
        'plans/<int:plan_id>/draft-next-sprint/dismiss/',
        plan_draft_next_sprint_dismiss,
        name='studio_plan_draft_next_sprint_dismiss',
    ),
    path(
        'plans/<int:plan_id>/notes/new',
        interview_note_create,
        name='studio_interview_note_create',
    ),
    path(
        'plans/<int:plan_id>/notes/<int:note_id>/edit',
        interview_note_edit,
        name='studio_interview_note_edit',
    ),
    path(
        'plans/<int:plan_id>/notes/<int:note_id>/delete',
        interview_note_delete,
        name='studio_interview_note_delete',
    ),
    # Announcement banner
    path('announcement/', announcement_banner_edit, name='studio_announcement_banner'),

    # Transactional email templates (issue #455)
    path(
        'email-templates/',
        email_template_list,
        name='studio_email_template_list',
    ),
    path(
        'email-templates/<email_template_key:template_name>/edit/',
        email_template_edit,
        name='studio_email_template_edit',
    ),
    path(
        'email-templates/<email_template_key:template_name>/publish/',
        email_template_publish,
        name='studio_email_template_publish',
    ),
    path(
        'email-templates/<email_template_key:template_name>/preview/',
        email_template_preview,
        name='studio_email_template_preview',
    ),

    # API tokens. Superuser-only; plaintext is shown exactly once on create
    # or rotate via a session stash.
    path('api-tokens/', studio_api_token_list, name='studio_api_token_list'),
    path('api-tokens/new/', studio_api_token_create, name='studio_api_token_create'),
    path('api-tokens/created/', studio_api_token_created, name='studio_api_token_created'),
    path(
        'api-tokens/<str:token_id>/rotate/',
        studio_api_token_rotate,
        name='studio_api_token_rotate',
    ),
    path(
        'api-tokens/<str:token_id>/revoke/',
        studio_api_token_revoke,
        name='studio_api_token_revoke',
    ),

    # Redirects
    path('redirects/', redirect_list, name='studio_redirect_list'),
    path('redirects/new', redirect_create, name='studio_redirect_create'),
    path('redirects/<int:redirect_id>/edit', redirect_edit, name='studio_redirect_edit'),
    path('redirects/<int:redirect_id>/delete', redirect_delete, name='studio_redirect_delete'),
    path('redirects/<int:redirect_id>/toggle', redirect_toggle, name='studio_redirect_toggle'),

    # API keys for the versioned /api/v1/ surface (issue #1737). The site
    # owns these views: the package list view is unscoped, and scoping a
    # queryset that lives in package code is not something a site template
    # override can do. The package keeps the model, auth, and /api/v1/.
    # The community_base_* names stay registered as aliases so anything
    # reversing them keeps working -- same dual-name shape as settings below.
    path('api-keys/', studio_api_key_list, name='studio_api_key_list'),
    path('api-keys/', studio_api_key_list, name='community_base_api_keys'),
    path('api-keys/new/', studio_api_key_create, name='studio_api_key_create'),
    path(
        'api-keys/created/',
        studio_api_key_created,
        name='studio_api_key_created',
    ),
    path(
        'api-keys/<str:key_id>/revoke/',
        studio_api_key_revoke,
        name='studio_api_key_revoke',
    ),
    path(
        'api-keys/<str:key_id>/revoke/',
        studio_api_key_revoke,
        name='community_base_api_key_revoke',
    ),

    # Package runtime settings are mounted directly in Studio. The package
    # owns the view, forms, encryption, audit trail, and import/export
    # behavior; the site only preserves established URL names.
    path('settings/', package_settings_views.settings_list, name='studio_settings'),
    path(
        'settings/',
        package_settings_views.settings_list,
        name='community_base_settings',
    ),
    path(
        'settings/auth/<str:provider>/save/',
        settings_save_auth_provider,
        name='studio_settings_save_auth',
    ),
    path(
        'settings/export/',
        package_settings_views.settings_export,
        name='studio_settings_export',
    ),
    path(
        'settings/export/',
        package_settings_views.settings_export,
        name='community_base_settings_export',
    ),
    path(
        'settings/import/',
        settings_import,
        name='studio_settings_import',
    ),
    path(
        'settings/import/',
        settings_import,
        name='community_base_settings_import',
    ),
    path(
        'settings/<str:group>/save/',
        settings_save_group,
        name='studio_settings_save',
    ),
    path(
        'settings/<str:group>/save/',
        settings_save_group,
        name='community_base_settings_save_group',
    ),

    # Worker Status
    path('worker/', worker_status, name='studio_worker'),
    path(
        'worker/test/',
        worker_test_smoke,
        name='studio_worker_test_smoke',
    ),
    path(
        'worker/queue/drain/',
        worker_drain_queue,
        name='studio_worker_drain_queue',
    ),
    path(
        'worker/queue/<int:ormq_id>/inspect/',
        worker_inspect_task,
        name='studio_worker_inspect_task',
    ),
    path(
        'worker/queue/<int:ormq_id>/delete/',
        worker_delete_queued,
        name='studio_worker_delete_queued',
    ),
    path(
        'worker/task/<str:task_id>/',
        worker_task_detail,
        name='studio_worker_task_detail',
    ),
    path(
        'worker/failed/<str:task_id>/retry/',
        worker_retry_failed,
        name='studio_worker_retry_failed',
    ),
    path(
        'worker/failed/<str:task_id>/delete/',
        worker_delete_failed,
        name='studio_worker_delete_failed',
    ),
    path(
        'worker/failed/bulk-retry/',
        worker_bulk_retry_failed,
        name='studio_worker_bulk_retry_failed',
    ),
    path(
        'worker/failed/bulk-delete/',
        worker_bulk_delete_failed,
        name='studio_worker_bulk_delete_failed',
    ),

    # SES events browser (issue #763). Read-only audit-log surface; the
    # writer is the SNS webhook at ``/api/ses-events``. The follow-up
    # JSON API (issue #764) reuses the queryset filter in
    # ``studio.views.ses_events``.
    path(
        'ses-events/',
        ses_event_list,
        name='studio_ses_event_list',
    ),
    path(
        'email-log/',
        email_log_list,
        name='studio_email_log_list',
    ),
    path(
        'ses-events/<int:pk>/',
        ses_event_detail,
        name='studio_ses_event_detail',
    ),
    path('maven-events/', maven_event_list, name='studio_maven_event_list'),
    path('maven-events/<int:pk>/', maven_event_detail, name='studio_maven_event_detail'),
    path('maven-events/<int:pk>/retry/<str:step>', maven_event_retry, name='studio_maven_event_retry'),

    # Content Sync
    path('sync/', sync_dashboard, name='studio_sync_dashboard'),
    path('sync/all/', sync_all, name='studio_sync_all'),
    path('sync/history/', sync_history, name='studio_sync_history'),
    # Export / import (issue #436) registered BEFORE the generic
    # ``<uuid:source_id>/...`` and ``<path:repo_name>/...`` routes so the
    # literal ``export/`` and ``import/`` prefixes aren't swallowed.
    path(
        'sync/export/',
        content_sources_export,
        name='studio_content_sources_export',
    ),
    path(
        'sync/import/',
        content_sources_import,
        name='studio_content_sources_import',
    ),
    path('sync/<uuid:source_id>/trigger/', sync_trigger, name='studio_sync_trigger'),
    path('sync/<uuid:source_id>/status/', sync_status, name='studio_sync_status'),
    # Per-object Re-sync source button (issue #281). Registered before the
    # ``<path:repo_name>`` route so the literal ``object/`` prefix isn't
    # swallowed by the path converter (which would treat ``object`` as the
    # first segment of a repo name).
    path(
        'sync/object/<str:model_name>/<int:object_id>/trigger/',
        sync_object_trigger,
        name='studio_sync_object_trigger',
    ),
    # Per-repo sync uses ``<path:repo_name>`` because repo names contain a
    # slash (e.g. ``AI-Shipping-Labs/content``). See issue #232.
    path(
        'sync/<path:repo_name>/trigger-repo/',
        sync_repo_trigger,
        name='studio_sync_repo_trigger',
    ),

    # Content Sources (register a new repo)
    path(
        'content-sources/new/',
        content_source_create,
        name='studio_content_source_create',
    ),
    path(
        'content-sources/refresh/',
        content_source_refresh,
        name='studio_content_source_refresh',
    ),
    # Durable job intents from the community-base package (plan issue A1.1).
    # The local django-q worker page stays the operator's first stop; this page
    # lists durable intents with retry/discard and registered schedules.
    path('', include('community_base.jobs.studio_urls')),
]
