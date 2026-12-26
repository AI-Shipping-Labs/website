from django.urls import include, path

from accounts.views.account import (
    account_profile_post_view,
    account_view,
    change_email_confirm_view,
    data_export_view,
    dismiss_dashboard_card,
    email_preferences_view,
    member_api_key_create_view,
    member_api_key_delete_view,
    member_api_key_revoke_view,
    request_deletion_view,
    resend_verification_view,
    theme_preference_view,
    timezone_preference_view,
)
from accounts.views.auth import (
    change_password_api,
    login_api,
    login_view,
    logout_view,
    password_reset_api,
    password_reset_request_api,
    password_reset_request_view,
    register_api,
    register_view,
    registration_complete_view,
    signup_redirect_view,
    verify_email_api,
)
from accounts.views.onboarding import (
    onboarding_fill,
    onboarding_fill_current,
    onboarding_identify,
    onboarding_start,
    onboarding_submit,
)
from accounts.views.onboarding_ai import (
    onboarding_chat,
    onboarding_chat_message,
    onboarding_chat_stream,
)
from integrations.meta.browser import measurement_frame

urlpatterns = [
    path('login/', login_view, name='account_login'),
    path('logout/', logout_view, name='account_logout'),
    path('register/', register_view, name='account_register'),
    path('registration-complete', registration_complete_view, name='account_registration_complete'),
    path('meta-measurement/<slug:surface>', measurement_frame, name='meta_measurement_frame'),
    path(
        'password-reset-request',
        password_reset_request_view,
        name='account_password_reset_request',
    ),
    path('signup/', signup_redirect_view, name='account_signup'),
    path('', include('allauth.urls')),
]

# API endpoints (mounted at /api/ in project urls.py)
auth_api_urlpatterns = [
    path('register', register_api, name='api_register'),
    path('login', login_api, name='api_login'),
    path('verify-email', verify_email_api, name='api_verify_email'),
    path('password-reset-request', password_reset_request_api, name='api_password_reset_request'),
    path('password-reset', password_reset_api, name='api_password_reset'),
    path('account/theme-preference', theme_preference_view, name='api_theme_preference'),
]

# Member onboarding flow (issue #802), mounted at /onboarding/ in
# project urls.py. ``/onboarding/`` is added to
# ``RemoveTrailingSlashMiddleware.SKIP_PREFIXES`` so the landing page
# keeps its trailing slash like ``/account/``; the action verbs
# (``identify`` / ``submit``) use no trailing slash, matching the
# accounts convention.
onboarding_urlpatterns = [
    path('', onboarding_start, name='onboarding_start'),
    path('identify', onboarding_identify, name='onboarding_identify'),
    # AI chat flow (#804). Keyed to the logged-in member's own onboarding
    # response -- no conversation/response id in the URL, so there is no
    # way to address another member's conversation.
    path('chat', onboarding_chat, name='onboarding_chat'),
    path(
        'chat/message',
        onboarding_chat_message,
        name='onboarding_chat_message',
    ),
    # SSE streaming turn (#806). Same access control as chat/message; the
    # client falls back to chat/message when streaming is unavailable.
    path(
        'chat/stream',
        onboarding_chat_stream,
        name='onboarding_chat_stream',
    ),
    # Member-facing fill-in page. Id-free and keyed to the logged-in
    # member's own onboarding ``Response`` (resolved server-side via
    # ``get_onboarding_response``), mirroring the AI chat routes above --
    # there is no DB id in the URL the member sees, so this matches the
    # one-response-per-member model and reads cleanly.
    path('questions', onboarding_fill_current, name='onboarding_questions'),
    # Numeric back-compat fill-in route. ``<id>`` is the ``Response``
    # primary key (a DB id, not a step index). It is no longer linked
    # anywhere member-facing, kept only so old bookmarks resolve. NOT a
    # security boundary: the view is ``respondent``-scoped and 404s any
    # response that is not the requester's own.
    path('<int:response_id>', onboarding_fill, name='onboarding_fill'),
    path('<int:response_id>/submit', onboarding_submit, name='onboarding_submit'),
]

# Account page and API endpoints (mounted at /account/ in project urls.py)
account_urlpatterns = [
    path('', account_view, name='account'),
    path('profile', account_profile_post_view, name='account_profile'),
    path('api/data-export', data_export_view, name='account_data_export'),
    path(
        'api/request-deletion',
        request_deletion_view,
        name='account_request_deletion',
    ),
    path(
        'change-email/confirm',
        change_email_confirm_view,
        name='account_change_email_confirm',
    ),
    path(
        'api/member-api-keys',
        member_api_key_create_view,
        name='member_api_key_create',
    ),
    path(
        'api/member-api-keys/<int:key_id>/revoke',
        member_api_key_revoke_view,
        name='member_api_key_revoke',
    ),
    path(
        'api/member-api-keys/<int:key_id>/delete',
        member_api_key_delete_view,
        name='member_api_key_delete',
    ),
    path('api/email-preferences', email_preferences_view, name='email_preferences'),
    path('api/timezone-preference', timezone_preference_view, name='timezone_preference'),
    # Per-user dashboard card dismissals (issue #1129).
    path('api/dismiss-card', dismiss_dashboard_card, name='dismiss_dashboard_card'),
    path('api/change-password', change_password_api, name='account_change_password'),
    path(
        'api/resend-verification',
        resend_verification_view,
        name='account_resend_verification',
    ),
]
