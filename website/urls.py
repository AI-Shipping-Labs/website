from community_base.api.registry import urlpatterns as community_api_urlpatterns
from community_base.mail.studio_urls import announcement_urlpatterns
from django.conf import settings
from django.contrib import admin
from django.contrib.staticfiles.urls import staticfiles_urlpatterns
from django.urls import include, path, re_path

from accounts.urls import (
    account_urlpatterns,
    auth_api_urlpatterns,
    onboarding_urlpatterns,
)
from accounts.views.auth import signup_redirect_view
from api.views.legacy_zoom_recovery import recover_legacy_zoom
from api.views.runtime_settings import setting_detail_adapter, settings_list_adapter
from content import public_catalog
from content.sitemaps import sitemaps
from content.views.marketing_pages import marketing_page_fallback
from content.views.sitemap import sitemap
from email_app.urls import api_urlpatterns as email_api_urlpatterns
from notifications.urls import api_urlpatterns as notification_api_urlpatterns
from notifications.urls import page_urlpatterns as notification_page_urlpatterns
from website.bing_site_auth import bing_site_auth_xml
from website.indexnow import indexnow_key_txt
from website.robots import robots_txt

# Resolve the lazy default site before changing this flag. Otherwise the
# assignment lands on the lazy proxy and Django's initialized AdminSite keeps
# its default catch-all route.
_ = admin.site.name
admin.site.final_catch_all_view = False

community_api_patterns = community_api_urlpatterns()


def _community_api_dispatch(route):
    for pattern in community_api_patterns:
        if str(pattern.pattern) == route:
            return pattern.callback
    raise RuntimeError(f"Missing community-base API route: {route}")

# Friendly, fully-chromed 404 page with a workshop-aware secondary CTA
# (#1724). Dotted-path string so Django resolves it lazily (avoiding an
# "unused import" lint false positive on a name only referenced by Django's
# URLconf loader). `500.html` needs no handler override: Django's default
# `server_error` already renders it, and it must stay context-free (see
# `website/error_views.py` and `templates/500.html`).
handler404 = 'website.error_views.handler404'

urlpatterns = [
    *public_catalog.urlpatterns,
    # /ping is served by website.middleware.HealthCheckMiddleware so the
    # Internal proxy/container health checks don't trip ALLOWED_HOSTS.
    path('', include('integrations.urls')),
    path('', include('analytics.urls')),
    path('admin/', admin.site.urls),
    path('accounts/', include('accounts.urls')),
    path('account/', include(account_urlpatterns)),
    path('onboarding/', include(onboarding_urlpatterns)),
    path('api/', include(auth_api_urlpatterns)),
    path('api/', include(email_api_urlpatterns)),
    path('api/', include(notification_api_urlpatterns)),
    path(
        'api/v1/settings',
        settings_list_adapter(_community_api_dispatch('settings')),
        name='runtime_settings_list',
    ),
    path(
        'api/v1/settings/recover-legacy-zoom',
        recover_legacy_zoom,
        name='recover_legacy_zoom',
    ),
    re_path(
        r'^api/v1/settings/(?P<key>(?!export$|import$)[^/]+)$',
        setting_detail_adapter(_community_api_dispatch('settings/<str:key>')),
        name='runtime_setting_detail',
    ),
    # Package-owned operator API. The registry is populated by the package
    # apps during django.setup(); mount it under its documented versioned
    # prefix after app initialization and before the legacy /api surface.
    path('api/v1/', include((community_api_patterns, 'community_base_api'))),
    path('api/', include('api.urls')),
    path('member-api/', include('member_api.urls')),
    path('', include(notification_page_urlpatterns)),
    path('register', signup_redirect_view, name='register_shortcut'),
    path('robots.txt', robots_txt, name='robots_txt'),
    path('BingSiteAuth.xml', bing_site_auth_xml, name='bing_site_auth_xml'),
    path('sitemap.xml', sitemap, {'sitemaps': sitemaps}, name='sitemap'),
    re_path(
        r'^(?P<key>[A-Za-z0-9-]{8,128})\.txt$',
        indexnow_key_txt,
        name='indexnow_key_txt',
    ),
    path('', include('payments.urls')),
    # Issue #1918: pod pages live under course Home; included before
    # content.urls so they win over the course unit catch-alls.
    path('', include('pods.urls')),
    path('', include('content.urls')),
    path('', include('events.urls')),
    path('', include('voting.urls')),
    path('', include('comments.urls')),
    path('', include('email_app.urls')),
    # A6.2: the package's signed Relay callback ingress plus the Relay-owned
    # recipient link routes (tracking pixels, clicks, bridge unsubscribe).
    # email_app stays mounted first so it keeps serving its own links.
    path('', include('community_base.mail.urls')),
    # Admin CLI device login: verification page (/device/) plus the
    # /api/auth/device/* start/poll/approve endpoints. The credential it
    # mints is a staff accounts.Token (see accounts/device_login.py).
    path('', include('community_base.device_login.urls')),
    path('', include('plans.urls')),
    path('', include('bookclub.urls')),
    path('', include('community.urls')),
    # #1716: skill-gap page (/skill-gap, any signed-in member).
    path('', include('skill_gap.urls')),
    path('', include('booking.urls')),
    path('studio/', include('studio.urls')),
    # A2.3: package content-sync Studio routes (list/edit/history/worker/manual sync).
    path('studio/', include('community_base.content_sync.studio_urls')),
    # Shared registrant announcements only (community-base v0.5.46). The
    # package's other mail Studio pages would duplicate AISL's own Email
    # templates editor, so they stay unmounted.
    path('studio/mail/', include(announcement_urlpatterns())),
    path('', include('triggers.urls')),
    path('studio/triggers/', include('triggers.studio_urls')),
    # A7.1: wiki and documentation served from the shared package app.
    # Storage, hierarchy and views come from the package; the Tailwind
    # templates under templates/knowledge_base/ are this site's own (D18).
    # The routes are the site's own slashless copies of the package's.
    path('', include('content.knowledge_base_urls')),
    # Issue #1688: member topic pages synced from the private wiki repo,
    # registered before the marketing-page fallback so CMS slugs cannot
    # shadow /topics/.
    path('', include('topics.urls')),
]

if settings.DEBUG:
    urlpatterns += staticfiles_urlpatterns()

urlpatterns += [
    # Withdrawn API paths must resolve as genuine 404s rather than being
    # treated as CMS slugs by the marketing-page fallback. This also keeps an
    # anonymous POST from being intercepted by CSRF before the 404 response.
    re_path(
        r'^(?!admin(?:/|$))(?!api/admin(?:/|$))'
        r'(?!account/api/change-email/request/?$)(?P<path>.*)$',
        marketing_page_fallback,
        name='marketing_page_fallback',
    ),
]
