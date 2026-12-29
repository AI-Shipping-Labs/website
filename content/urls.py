from community_base.coursework.certificate_reissue_views import (
    name_correction_view,
    retry_certificate_reissue_view,
)
from community_base.knowledge_base.views import docs_page
from django.urls import path, re_path
from django.views.generic import RedirectView

from content.api_urls import api_urlpatterns
from content.buildcamp_help import BUILDCAMP_HELP_ROUTES
from content.caching import cache_anonymous_page
from content.student_projects import LEGACY_COHORT_1_PROJECT_SLUGS
from content.views.aihero import aihero_project_submit
from content.views.buildcamp_help import buildcamp_help
from content.views.challenges import (
    challenge_detail,
    challenge_preview,
    challenge_preview_register,
    challenge_register,
)
from content.views.course_enrollment import enroll_course, unenroll_course
from content.views.course_project_attempts import (
    attempt_review_form,
    attempt_reviews,
    attempt_submit,
)
from content.views.course_video_variant import buildcamp_video_maven, course_video_variant
from content.views.courses import (
    course_detail,
    course_home,
    course_homework_step_or_submodule_unit,
    course_submodule_homework_step_detail,
    course_submodule_unit_detail,
    course_unit_detail,
    courses_list,
    module_overview,
)
from content.views.faq import faq
from content.views.home import home
from content.views.interview import (
    company_interview_detail,
    company_interviews_list,
    interview_detail,
    interview_hub,
)
from content.views.legal import impressum, privacy, terms
from content.views.marketing_pages import marketing_page_preview
from content.views.membership import membership
from content.views.pages import (
    about,
    activities,
    blog_detail,
    blog_list,
    blog_preview,
    collection_list,
    curated_link_go,
    download_detail,
    downloads_list,
    project_detail,
    projects_list,
    sprints_index,
    tutorial_detail,
    tutorials_list,
)
from content.views.peer_review import (
    certificate_page,
    project_submit,
    review_dashboard,
    review_form,
)
from content.views.product_shipping import product_shipping_hub
from content.views.project_criteria_page import course_project_criteria
from content.views.request_call import request_a_call
from content.views.share_links import content_share_link, invalid_content_share_link
from content.views.student_projects import (
    student_project_detail,
    student_projects_list,
)
from content.views.tags import tags_detail, tags_index
from content.views.workshops import (
    legacy_workshop_detail_redirect,
    legacy_workshop_page_redirect,
    legacy_workshop_video_redirect,
    workshop_detail,
    workshop_page_detail,
    workshop_preview,
    workshop_video,
    workshops_catalog,
    workshops_list,
)

# Cache these server-rendered public pages at the URL boundary so their
# view modules remain focused on content and authorization decisions.
project_detail = cache_anonymous_page()(project_detail)
collection_list = cache_anonymous_page()(collection_list)
tutorials_list = cache_anonymous_page()(tutorials_list)
downloads_list = cache_anonymous_page()(downloads_list)
interview_hub = cache_anonymous_page()(interview_hub)

urlpatterns = [
    path('c/<uuid:content_id>', content_share_link, name='content_share_link'),
    re_path(r'^c(?:/.*)?$', invalid_content_share_link, name='invalid_content_share_link'),
    path('', home, name='home'),
    path('membership', membership, name='pricing'),
    path('about', about, name='about'),
    # Legal pages (issue #368) — public, no auth required.
    path('terms', terms, name='terms'),
    path('privacy', privacy, name='privacy'),
    path('impressum', impressum, name='impressum'),
    path('activities', activities, name='activities'),
    path('request-a-call', request_a_call, name='request_a_call'),
    path('sprints', sprints_index, name='sprints_index'),
    path('faq', faq, name='faq'),
    *[
        path(f'buildcamp/{slug}', buildcamp_help, {'slug': slug}, name=name)
        for name, slug in BUILDCAMP_HELP_ROUTES.items()
    ],
    # The self-paced peer review guide is a docs page synced from the content
    # repo (docs/how-self-paced-peer-review-works.md). This alias gives the
    # templates one named URL for it; the package docs view serves the page.
    path(
        'docs/how-self-paced-peer-review-works',
        docs_page,
        {'page_path': 'how-self-paced-peer-review-works'},
        name='self_paced_peer_review_guide',
    ),
    path('blog', blog_list, name='blog_list'),
    path('blog/preview/<uuid:preview_token>', blog_preview, name='blog_preview'),
    path(
        'marketing-pages/preview/<uuid:preview_token>',
        marketing_page_preview,
        name='marketing_page_preview',
    ),
    path('blog/<slug:slug>', blog_detail, name='blog_detail'),
    path('projects', projects_list, name='projects_list'),
    *[
        path(
            f'projects/{slug}',
            RedirectView.as_view(
                url=f'/student-projects/{slug}',
                permanent=True,
            ),
        )
        for slug in LEGACY_COHORT_1_PROJECT_SLUGS
    ],
    path('projects/<slug:slug>', project_detail, name='project_detail'),
    path('student-projects', student_projects_list, name='student_projects_list'),
    path('student-projects/<slug:slug>', student_project_detail, name='student_project_detail'),
    path('resources', collection_list, name='collection_list'),
    path('resources/<int:link_id>/go', curated_link_go, name='curated_link_go'),
    path('tutorials', tutorials_list, name='tutorials_list'),
    path('tutorials/<slug:slug>', tutorial_detail, name='tutorial_detail'),
    path('downloads', downloads_list, name='downloads_list'),
    path('downloads/<slug:slug>', download_detail, name='download_detail'),
    # Interview questions
    path('interview', interview_hub, name='interview_hub'),
    # Issue #1712: company interview pages — must precede the
    # interview/<slug> catch-all so "companies" resolves to the list.
    path('interview/companies', company_interviews_list, name='company_interviews_list'),
    path('interview/companies/<slug:slug>', company_interview_detail, name='company_interview_detail'),
    path('interview/<slug:slug>', interview_detail, name='interview_detail'),
    # Learning path (redirect old URL to article)
    path('learning-path/ai-engineer', RedirectView.as_view(url='/blog/ai-engineer-learning-path', permanent=True), name='learning_path_ai_engineer_redirect'),
    # Tags
    path('tags', tags_index, name='tags_index'),
    path('tags/<slug:tag>', tags_detail, name='tags_detail'),
    # Workshops (issue #296). Three-section layout: landing, video, per-page
    # tutorial. Each section gates against its own field on Workshop.
    #
    # Slug-only workshop URLs are canonical. Dated legacy routes redirect
    # only after the view strictly validates the (date, slug) pair against
    # a published workshop; malformed, draft, unknown, or date-mismatched
    # dated links return 404.
    path('workshops', workshops_list, name='workshops_list'),
    path('workshops/catalog', workshops_catalog, name='workshops_catalog'),
    path(
        'workshops/preview/<uuid:preview_token>',
        workshop_preview,
        name='workshop_preview',
    ),
    re_path(
        r'^workshops/(?P<date_slug>\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]*)$',
        legacy_workshop_detail_redirect,
        name='legacy_workshop_detail_redirect',
    ),
    re_path(
        r'^workshops/(?P<date_slug>\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]*)/video$',
        legacy_workshop_video_redirect,
        name='legacy_workshop_video_redirect',
    ),
    re_path(
        r'^workshops/(?P<date_slug>\d{4}-\d{2}-\d{2}-[a-z0-9][a-z0-9-]*)/tutorial/(?P<page_slug>[a-z0-9][a-z0-9-]*)$',
        legacy_workshop_page_redirect,
        name='legacy_workshop_page_redirect',
    ),
    path('workshops/<slug:slug>', workshop_detail, name='workshop_detail'),
    # workshop_video must stay declared ahead of the workshop_page_detail
    # catch-all below — Django resolves the first matching pattern, so
    # this ordering is a defense-in-depth backstop against a page ever
    # being synced with slug "video" (issue #1720; the primary defense is
    # the reserved-slug check in the content sync pipeline, which fails
    # loudly per-file rather than relying on route order alone).
    path('workshops/<slug:slug>/video', workshop_video, name='workshop_video'),
    # Issue #1720: the `/tutorial/` segment was dropped from the canonical
    # shape. No redirect is issued for the old `/tutorial/<page_slug>`
    # shape per owner instruction — it now 404s. The dated legacy redirect
    # above is unaffected: it matches its own `/tutorial/` pattern and
    # resolves its target via WorkshopPage.get_absolute_url(), which now
    # returns the tutorial-less shape.
    path(
        'workshops/<slug:slug>/<slug:page_slug>',
        workshop_page_detail,
        name='workshop_page_detail',
    ),
    # Courses
    path('courses', courses_list, name='courses_list'),
    # The literal hub path must stay above courses/<slug:slug>, or the
    # synced-course detail view would claim it and return 404.
    path('courses/product-shipping-with-ai', product_shipping_hub, name='product_shipping_hub'),
    path('courses/<slug:slug>', course_detail, name='course_detail'),
    path('courses/ai-buildcamp/video-b', course_video_variant, {'slug': 'ai-buildcamp'}),
    path('courses/aihero/video-b', course_video_variant, {'slug': 'aihero'}),
    path('courses/ai-buildcamp/video-b/maven', buildcamp_video_maven, name='buildcamp_video_maven'),
    path(
        'courses/ai-buildcamp/video-b/maven/editorial', buildcamp_video_maven,
        {'editorial': True}, name='buildcamp_video_maven_editorial',
    ),
    path('courses/<slug:slug>/home', course_home, name='course_home'),
    path(
        'courses/<slug:slug>/home/announcements',
        course_home,
        {'section': 'announcements'},
        name='course_announcements',
    ),
    path('courses/<slug:slug>/home/syllabus', course_home, {'section': 'syllabus'}, name='course_syllabus'),
    path('courses/<slug:slug>/home/sessions', course_home, {'section': 'sessions'}, name='course_office_hours'),
    path('courses/<slug:slug>/home/homework', course_home, {'section': 'homework'}, name='course_homework'),
    path('courses/<slug:slug>/home/projects', course_home, {'section': 'projects'}, name='course_projects'),
    # Enrollment (issue #236) — must be before the catch-all unit URL
    path('courses/<slug:slug>/enroll', enroll_course, name='enroll_course'),
    path('courses/<slug:slug>/unenroll', unenroll_course, name='unenroll_course'),
    # Peer review (must be before the catch-all slug-based unit URL)
    path('courses/aihero/submit', aihero_project_submit, name='aihero_project_submit'),
    path('courses/aihero/certificate.html', RedirectView.as_view(pattern_name='aihero_project_submit')),
    path('courses/<slug:slug>/project-criteria', course_project_criteria, name='course_project_criteria'),
    path('courses/<slug:slug>/projects/<slug:attempt_slug>/criteria', course_project_criteria, name='course_project_attempt_criteria'),
    path('courses/<slug:slug>/projects/<slug:attempt_slug>/submit', attempt_submit, name='course_project_submit'),
    path('courses/<slug:slug>/projects/<slug:attempt_slug>/reviews', attempt_reviews, name='course_project_reviews'),
    path('courses/<slug:slug>/projects/<slug:attempt_slug>/reviews/<int:submission_id>', attempt_review_form, name='course_project_review_form'),
    path('courses/<slug:slug>/submit', project_submit, name='project_submit'),
    path('courses/<slug:slug>/reviews', review_dashboard, name='peer_review_dashboard'),
    path('courses/<slug:slug>/reviews/<int:submission_id>', review_form, name='peer_review_form'),
    # Module overview page (issue #222) — must come before the catch-all unit URL.
    # No trailing slash: RemoveTrailingSlashMiddleware would redirect away from it.
    path('courses/<slug:course_slug>/<slug:module_slug>', module_overview, name='module_overview'),
    # Canonical homework step paths append the step key to the unit URL.
    # The four-segment route overlaps submodule-unit URLs, so its view first
    # checks for a valid homework step and otherwise preserves that route.
    path(
        'courses/<slug:course_slug>/<slug:parent_slug>/<slug:module_slug>/<slug:unit_slug>/<slug:homework_step>',
        course_submodule_homework_step_detail,
        name='course_submodule_homework_step',
    ),
    path(
        'courses/<slug:course_slug>/<slug:module_slug>/<slug:unit_slug>/<slug:homework_step>',
        course_homework_step_or_submodule_unit,
        name='course_homework_step',
    ),
    # Course unit detail (three slug segments - must be after more specific
    # patterns). Issue #1674: also resolves a submodule's own overview page
    # (/courses/<course>/<parent>/<submodule>) — see course_unit_detail's
    # docstring for the deterministic dispatch, unchanged for every
    # existing two-level course.
    path('courses/<slug:course_slug>/<slug:module_slug>/<slug:unit_slug>', course_unit_detail, name='course_unit_detail'),
    # Issue #1674: a unit inside a submodule — new four-segment territory,
    # never produced by a two-level course, so it cannot collide with the
    # pattern above.
    path(
        'courses/<slug:course_slug>/<slug:parent_slug>/<slug:module_slug>/<slug:unit_slug>',
        course_submodule_unit_detail, name='course_submodule_unit_detail',
    ),
    # Certificates
    path('certificates/name-correction', name_correction_view, name='coursework_name_correction'),
    path(
        'certificates/name-correction/retry',
        retry_certificate_reissue_view,
        name='coursework_name_correction_retry',
    ),
    path('certificates/<uuid:certificate_id>', certificate_page, name='certificate_page'),
    # Reusable 3-day challenges (preview routes precede slug catch-all)
    path(
        'challenges/preview/<uuid:preview_token>',
        challenge_preview,
        name='challenge_preview',
    ),
    path(
        'challenges/preview/<uuid:preview_token>/register',
        challenge_preview_register,
        name='challenge_preview_register',
    ),
    path('challenges/<slug:slug>', challenge_detail, name='challenge_detail'),
    path('challenges/<slug:slug>/register', challenge_register, name='challenge_register'),
    *api_urlpatterns,
]
