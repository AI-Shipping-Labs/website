from dataclasses import replace
from functools import partial
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from community_base.homework_steps.state import homework_state_for
from community_base.homework_steps.views import handle_stepper
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db.models import Prefetch
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.oauth_context import get_oauth_provider_context
from content.access import (
    LEVEL_MAIN,
    build_gating_context,
    can_access,
    get_required_tier_name,
    get_user_level,
)
from content.caching import cache_anonymous_page
from content.models import (
    Cohort,
    CohortEnrollment,
    Course,
    CourseInstructor,
    Module,
    Unit,
    UserCourseProgress,
)
from content.models.homework import Submission
from content.models.peer_review import CourseProject, ProjectSubmission
from content.services import completion as completion_service
from content.services import course_units as course_unit_service
from content.services.aihero_certificates import legacy_project_submit_enabled
from content.services.course_announcements import (
    attach_rendered_bodies,
    can_view_announcements,
    paginate_member_announcements,
    published_queryset,
    show_announcements_tab,
)
from content.services.course_cohorts import apply_cohort_enrollment_tags
from content.services.course_commitments import build_course_commitments, is_self_paced_view
from content.services.course_home import build_course_home
from content.services.course_inline import (
    inline_homework_capstone_for_parent,
    inline_homework_unit_for,
    inline_unit_for,
    inline_units_and_topics,
    is_inline_homework_unit,
)
from content.services.course_landing import build_course_landing_context
from content.services.course_navigation import (
    course_home_url,
    course_overview_url,
    opens_course_home,
)
from content.services.course_next_step import next_step_for_module
from content.services.course_schedule import (
    already_takes_course,
    build_deadline_context,
    cohort_projects,
    next_open_cohort,
    pickable_cohorts,
    schedule_timezone_name,
    select_display_cohort,
)
from content.services.course_view_progress import (
    build_course_view_navigation_context,
    default_course_progress,
    select_course_view,
)
from content.services.course_view_units import (
    completed_units_by_module,
    course_progress_counts,
    get_next_incomplete_unit_for_view,
)
from content.services.current_module import (
    HomeworkStateLoader,
    build_current_module,
    build_due_next,
    session_item,
)
from content.services.enrollment import (
    UNENROLL_CAUSE_SELF,
    active_enrollment_count,
    active_enrollment_counts,
    ensure_enrollment,
    ensure_self_paced_cohort_enrollment,
    is_enrolled,
    record_unenrollment,
)
from content.services.enrollment import (
    unenroll as unenroll_user,
)
from content.services.homework_reveal import locked_after_submit
from content.services.homework_rows import annotate_homework_rows
from content.services.homework_step_reader import (
    LEARNING_IN_PUBLIC_KEY,
    AISLHomeworkAdapter,
    build_assignment,
    homework_entry_step,
    homework_resume_step,
    homework_step_keys,
    question_key,
)
from content.services.homework_step_threads import (
    archived_unit_comment_count,
    ensure_homework_step_threads,
)
from content.services.homework_submissions import (
    parse_submission_post,
    save_submission,
)
from content.services.module_home import (
    build_module_home,
    cohort_query_for,
    commitment_cohort_for,
    completed_course_unit_ids,
    module_reader_navigation,
    module_tree_units,
)
from content.services.peer_review_prompt import peer_review_prompt
from content.services.project_reader import module_project_rows
from content.utils.tags import resolve_bounded_selected_tags
from content.views.pages import _filter_by_tags
from events.services.display_time import (
    resolve_event_display_timezone,
    should_use_browser_timezone,
)
from events.services.timeline import group_timeline_days
from pods.services.tab import pods_tab_context


def _course_projects_for_cohort(projects, cohort):
    """Return projects owned by the selected cohort, or none without one."""
    if cohort is None:
        return []
    return [project for project in projects if project.cohort_id == cohort.pk]


def _course_home_projects_by_module(
    course, cohort, user, self_paced_view, *, include_reviews=True,
):
    projects = list(
        cohort_projects(course, cohort).select_related('cohort', 'module')
    )
    for project in projects:
        project.hide_dates = self_paced_view
    return module_project_rows(
        user, course, projects, with_phases=include_reviews,
    )


def _course_grid_classes(count):
    """Return the canonical listing-grid class string.

    Issue #1719: previously special-cased 1- and 2-item counts with
    ``lg:mx-auto lg:max-w-*``, which centred the grid under a heading that
    starts at the left edge. A CSS grid item that doesn't span columns
    already starts at that same edge and doesn't stretch below the column
    count, so the unconditional
    class string is correct for any ``count`` — matching the documented
    listing-grid pattern (``_docs/design-system.md``) and the Projects
    grid (``templates/content/projects_list.html``).
    """
    del count
    return "grid gap-6 sm:grid-cols-2 lg:grid-cols-3"


@cache_anonymous_page()
def courses_list(request):
    """Course catalog page: grid of all published courses.

    Issue #1658: published courses split into two groups. Standard
    (``access_mode='tier'``) courses keep today's grid, tag-filter facet
    pool, and empty-state behaviour unchanged. Entitlement-mode courses
    (sold outside the membership plans, e.g. Maven) render in their own
    "External courses" section below — excluded from the tag-filter pool
    and never filtered out by the selected tag.
    """
    selected_tags, invalid_response = resolve_bounded_selected_tags(request)
    if invalid_response is not None:
        return invalid_response
    instructor_prefetch = Prefetch(
        'aisl_instructor_links',
        queryset=CourseInstructor.objects.select_related('instructor').order_by('position'),
    )
    published = (
        Course.objects.filter(status='published')
        .select_related('aisl_extension')
        .prefetch_related(instructor_prefetch)
    )
    standard_courses = published.filter(aisl_extension__access_mode='tier')
    entitlement_courses = list(
        published.filter(aisl_extension__access_mode='entitlement').order_by('-created_at')
    )

    # Filter standard courses by tag if provided (AND logic). Entitlement
    # courses are never filtered — they always show in their own section.
    courses = list(_filter_by_tags(standard_courses, selected_tags))

    # Collect tags from standard (tier-gated) published courses only —
    # entitlement courses don't feed the filter facet pool.
    all_tags = set()
    if selected_tags:
        for tags in standard_courses.values_list('tags', flat=True):
            if tags:
                all_tags.update(tags)
    else:
        for course in courses:
            if course.tags:
                all_tags.update(course.tags)
    all_tags = sorted(all_tags)

    course_grid_classes = _course_grid_classes(len(courses))
    entitlement_course_grid_classes = _course_grid_classes(len(entitlement_courses))

    # Set of course IDs the user is currently enrolled in — drives the
    # "Enrolled" badge in the template (issue #236). Single query.
    enrolled_course_ids: set[int] = set()
    if request.user.is_authenticated:
        from content.models import Enrollment
        enrolled_course_ids = set(
            Enrollment.objects
            .filter(user=request.user, unenrolled_at__isnull=True)
            .values_list('course_id', flat=True)
        )

    # Enrollment-count badge on every card: one grouped query.
    enrollment_counts = active_enrollment_counts(
        [course.pk for course in [*courses, *entitlement_courses]],
    )
    for course in [*courses, *entitlement_courses]:
        course.active_enrollment_count = enrollment_counts.get(course.pk, 0)

    context = {
        'courses': courses,
        'all_tags': all_tags,
        'selected_tags': selected_tags,
        'current_tag': selected_tags[0] if len(selected_tags) == 1 else '',
        'base_path': '/courses',
        'enrolled_course_ids': enrolled_course_ids,
        'course_grid_classes': course_grid_classes,
        'entitlement_courses': entitlement_courses,
        'entitlement_course_grid_classes': entitlement_course_grid_classes,
    }
    return render(request, 'content/courses_list.html', context)


@cache_anonymous_page(timeout=3600)
def course_detail(request, slug):
    """Public course overview; enrolled learners enter their course home.

    Shows title, description, instructor bio, full syllabus, tags,
    discussion link. Access-dependent elements:
    - Authorized user: clickable unit links
    - Unauthorized user: unit titles (not clickable), CTA
    - Free course + unauthenticated: CTA to sign up

    Cached for anonymous sessionless GETs with a 1h TTL: the syllabus
    render is CPU-heavy and scales with unit count (the largest course
    takes hundreds of ms), while per-slug anonymous traffic is sparse —
    a 300s TTL usually expired before the next visitor. Content only
    changes via the content sync pipeline, so an hour of staleness on
    the public overview is acceptable.

    No ``@ensure_csrf_cookie``: anonymous visitors render no POST form
    here (enroll/unenroll forms are authenticated-only), and forcing the
    csrftoken Set-Cookie would make every response uncacheable for
    ``cache_anonymous_page``. Authenticated viewers still get the cookie
    because the rendered forms call ``get_token()``.
    """
    course = get_object_or_404(
        Course.objects.select_related(
            'aisl_extension',
        ).prefetch_related(
            Prefetch(
                'aisl_instructor_links',
                queryset=CourseInstructor.objects.select_related(
                    'instructor',
                ).order_by('position'),
            ),
        ),
        slug=slug, status='published',
    )
    user = request.user

    has_access = can_access(user, course)
    if request.GET.get('view') != 'overview' and opens_course_home(user, course):
        return redirect(course_home_url(course, cohort=request.GET.get('cohort', '')))
    if has_access:
        # Issue #1674: "first gains course access" — the other of the two
        # points the spec names for implicit self-paced cohort membership.
        ensure_self_paced_cohort_enrollment(user, course)
    modules = course.get_syllabus()

    # Derived week dates and deliverable deadlines use the same selected
    # schedule cohort. An enrolled learner sees only an owned cohort; a
    # validated query key can select a public preview without granting access.
    viewer_cohort, schedule_is_preview, self_paced_view = select_course_view(
        course, user, request.GET.get('cohort', ''),
    )
    unit_deadlines, module_deadline_summaries = build_deadline_context(
        course, viewer_cohort,
    )
    # Issue #1916: homework rows show the question count for the display
    # cohort; only an owned selected cohort (never a public/staff preview)
    # adds the learner's homework status.
    annotate_homework_rows(
        modules, user, viewer_cohort,
        include_status=not schedule_is_preview,
    )
    module_week_ranges = {
        module_id: course_unit_service.format_week_range(*week_range)
        for module_id, week_range in course_unit_service.build_module_week_dates(
            modules, viewer_cohort,
            extend_final_to_cohort_end=course.slug == 'ai-buildcamp',
        ).items()
    }

    # Build set of completed unit IDs and per-module completion counts for
    # the template. Anonymous users get empty containers so the template
    # branches always fall through to the plain "X lessons" rendering.
    #
    # Single query: pull (unit_id, module_id) pairs for completed progress
    # rows in this course and derive both lookups in Python — keeps the
    # query count constant regardless of module count (issue #282 N+1
    # guard).
    completed_unit_ids: set[int] = set()
    completed_count_by_module: dict[int, int] = {}
    if user.is_authenticated:
        completed_unit_ids, completed_count_by_module = completed_units_by_module(
            user, course, modules, self_paced_view,
        )

    gating = build_gating_context(user, course, 'course')

    # Determine CTA
    cta_message = ''
    cta_url = ''
    buy_individual = False
    buy_individual_price = None
    course_url = course.get_absolute_url()
    if not has_access:
        if gating.get('gated_reason') == 'unverified_email':
            cta_message = ''
        elif gating.get('gated_reason') == 'entitlement_required':
            # Issue #1658: sold-separately course — CTA is "Enroll via
            # {program_label}" linking to the external enroll_url, not
            # the tier-pricing "Unlock with {tier}" / /membership CTA.
            cta_message = gating['gated_heading']
            cta_url = gating['gated_cta_url']
        else:
            tier_name = get_required_tier_name(course.required_level)
            # Find yearly price for the tier if available
            from payments.models import Tier
            try:
                tier = Tier.objects.get(level=course.required_level)
                price_str = f'{tier.price_eur_year}/year' if tier.price_eur_year else ''
                if price_str:
                    cta_message = f'Unlock with {tier_name} \u2014 \u20ac{price_str}'
                else:
                    cta_message = f'Unlock with {tier_name}'
            except Tier.DoesNotExist:
                cta_message = f'Unlock with {tier_name}'
            cta_url = '/membership'
    elif course.is_free and not user.is_authenticated:
        cta_message = 'Sign up free to start this course'
        cta_url = f'/accounts/signup/?{urlencode({"next": course_url})}'

    user_is_enrolled = is_enrolled(user, course)
    takes_course = already_takes_course(
        user, course, course_enrolled=user_is_enrolled,
    )
    next_cohort = None
    if not takes_course:
        next_cohort = next_open_cohort(course)
    user_enrolled_cohort_ids = set()
    if user.is_authenticated:
        user_enrolled_cohort_ids = set(
            CohortEnrollment.objects.filter(
                user=user,
                cohort__course=course,
                cohort__is_active=True,
            ).values_list('cohort_id', flat=True)
        )
    enrolled_cohort, enrolled_cohort_is_preview = select_display_cohort(course, user)
    if enrolled_cohort_is_preview:
        enrolled_cohort = None
    if enrolled_cohort is None and user.is_authenticated:
        self_paced_enrollment = CohortEnrollment.objects.filter(
            user=user, cohort__course=course, cohort__mode='self_paced',
        ).select_related('cohort').first()
        enrolled_cohort = self_paced_enrollment.cohort if self_paced_enrollment else None

    course_projects = list(CourseProject.objects.filter(course=course).select_related('cohort', 'module'))
    all_course_projects = course_projects
    has_configured_projects = bool(course_projects)
    project_cohort = viewer_cohort
    if not request.GET.get('cohort') and enrolled_cohort is not None:
        project_cohort = enrolled_cohort
    course_projects = _course_projects_for_cohort(course_projects, project_cohort)
    preview_project_ids = set()
    if not user.is_staff:
        course_projects = [
            project for project in course_projects
            if (
                project.cohort_id in user_enrolled_cohort_ids
                or project.cohort_id == getattr(viewer_cohort, 'pk', None)
            )
        ]
        preview_project_ids = {
            project.pk for project in course_projects
            if (
                not user.is_authenticated
                or not has_access
                or (project.cohort_id and project.cohort_id not in user_enrolled_cohort_ids)
            )
        }
    projects_by_module = module_project_rows(
        user, course, course_projects,
        preview_ids=preview_project_ids,
        course_projects=all_course_projects,
        can_open_criteria=user.is_authenticated and has_access,
    )

    # Discussion button: visible only on paid courses for Main+ tier users with community access.
    show_discussion = (
        bool(course.discussion_url)
        and course.required_level >= LEVEL_MAIN
        and get_user_level(user) >= LEVEL_MAIN
    )

    # Enrollment state (issue #236). Drives the Enroll / Continue buttons.
    next_unit_for_user = None
    if takes_course:
        next_unit_for_user = get_next_incomplete_unit_for_view(
            course, user, self_paced_view,
        )

    has_self_paced_cohort = course.aisl_cohorts.filter(
        mode='self_paced',
        is_active=True,
    ).exists()

    context = {
        'course': course,
        'modules': modules,
        'has_access': has_access,
        'completed_unit_ids': completed_unit_ids,
        'completed_count_by_module': completed_count_by_module,
        'cta_message': cta_message,
        'cta_url': cta_url,
        'required_tier_name': (
            get_required_tier_name(course.required_level)
            if course.required_level > 0 else ''
        ),
        'is_free_course': course.is_free,
        'user_authenticated': user.is_authenticated,
        'next_cohort': next_cohort,
        'cohort_today': timezone.localdate(),
        'module_week_ranges': module_week_ranges,
        'schedule_cohort': viewer_cohort,
        'schedule_is_preview': schedule_is_preview,
        'self_paced_view': self_paced_view,
        'schedule_timezone': schedule_timezone_name(course, user),
        'schedule_can_localize': should_use_browser_timezone(user),
        'unit_deadlines': unit_deadlines,
        'module_deadline_summaries': module_deadline_summaries,
        'enrolled_cohort': enrolled_cohort,
        'course_projects': course_projects,
        'projects_by_module': projects_by_module,
        'preview_project_ids': preview_project_ids,
        'has_configured_projects': has_configured_projects,
        'has_self_paced_cohort': has_self_paced_cohort,
        'buy_individual': buy_individual,
        'buy_individual_price': buy_individual_price,
        'testimonials': course.testimonials,
        'show_discussion': show_discussion,
        'user_is_enrolled': user_is_enrolled,
        'takes_course': takes_course,
        'next_unit_for_user': next_unit_for_user,
        'course_enrollment_count': active_enrollment_count(course),
        'legacy_project_submit': legacy_project_submit_enabled(course),
    }
    context.update(build_course_landing_context(course, modules, {
        'user_authenticated': user.is_authenticated,
        'has_access': has_access,
        'takes_course': takes_course,
        'cta_url': cta_url,
        'gated_reason': gating.get('gated_reason', ''),
        'has_self_paced_cohort': has_self_paced_cohort,
        'next_cohort': next_open_cohort(course),
        'testimonials': course.testimonials,
    }))
    # Issue #652: free-anon course detail surfaces render the inline
    # register card instead of the legacy "Sign Up Free" button. Pass
    # the OAuth provider flags and the round-trip URL so the inline
    # card's _register_form / _oauth_providers / _legal_footer
    # partials render with the right context. The flags are cheap
    # (single SocialApp query) so we add them unconditionally.
    if course.is_free and not user.is_authenticated:
        context.update(get_oauth_provider_context())
        context['next_url'] = course_url
        # Issue #653: suppress the footer newsletter CTA on the free-anon
        # branch so the inline register card is the only signup form on
        # the page. Free registration already implies newsletter opt-in
        # (a disclosure line in the inline card makes this explicit), so
        # the footer block would create a competing form.
        context['hide_footer_newsletter'] = True
    if gating.get('gated_reason') == 'unverified_email':
        context.update(gating)
    elif gating.get('gated_reason'):
        context['gated_reason'] = gating['gated_reason']
    # Issue #1658: tells the gated-access card to render the "Sold
    # separately" pill and open the enroll CTA in a new tab.
    context['gated_entitlement'] = gating.get('gated_entitlement', False)
    return render(request, 'content/course_detail.html', context)


@login_required(login_url='/accounts/login/')
def course_home(request, slug, section='home'):
    """Private learner orientation; the public overview remains at the course URL."""
    course = get_object_or_404(
        Course.objects.select_related('aisl_extension'),
        slug=slug, status='published',
    )
    if not can_access(request.user, course):
        return redirect(course.get_absolute_url())
    if section == 'announcements' and not can_view_announcements(request.user, course):
        raise Http404('Announcements not found')

    ensure_self_paced_cohort_enrollment(request.user, course)
    requested = request.GET.get('cohort', '')
    cohort, is_preview = select_display_cohort(course, request.user, requested)
    if requested and (cohort is None or (is_preview and not request.user.is_staff)):
        raise Http404('Cohort not found')
    if is_preview and not requested:
        cohort = None
    if cohort is None:
        cohort = (
            CohortEnrollment.objects.filter(
                user=request.user, cohort__course=course,
                cohort__mode='self_paced', cohort__is_active=True,
            ).select_related('cohort').first()
        )
        cohort = cohort.cohort if cohort else None
    # Self-paced learners have no calendar: no live sessions, due dates, or
    # timezone notice anywhere on course Home and its tabs.
    self_paced_view = is_self_paced_view(course, request.user, cohort)
    if section == 'sessions' and self_paced_view:
        return redirect('course_home', slug=course.slug)

    # Each tab builds only the context its panel renders; Home is the one
    # tab that assembles the whole learner view. The template picks its
    # panel by ``section`` after the fact, so building every tab's context
    # only burned queries (82 -> 177 as homework goes from 1 to 10).
    context = {
        'section': section,
        'course': course,
        'cohort': cohort,
        'self_paced_view': self_paced_view,
        'is_cohort_preview': bool(requested and is_preview),
        'commitment_timezone': resolve_event_display_timezone(request.user),
        'schedule_timezone': schedule_timezone_name(course, request.user),
        'schedule_can_localize': should_use_browser_timezone(request.user),
    }
    # Issue #1918: the Pods tab shows for dated-cohort viewers of a course
    # listed in PODS_COURSE_SLUGS, with the owner's pending-request count.
    context.update(pods_tab_context(course, request.user, cohort))
    context['show_announcements_tab'] = show_announcements_tab(
        request.user, course,
    )
    # Header badge beside the cohort label: a dated cohort shows its own
    # member count; a self-paced (or missing) cohort shows the course's.
    if cohort is not None and cohort.mode == 'cohort':
        context['home_enrollment_count'] = cohort.enrollment_count
    else:
        context['home_enrollment_count'] = active_enrollment_count(course)
    if request.user.is_staff:
        context['preview_cohorts'] = course.aisl_cohorts.filter(
            mode='cohort', is_active=True,
        ).order_by('start_date')
    raw_completed_ids = set(
        UserCourseProgress.objects.filter(
            user=request.user, unit__module__course=course,
            completed_at__isnull=False,
        ).values_list('unit_id', flat=True)
    )
    progress = course_progress_counts(
        request.user, course, self_paced_view, completed_ids=raw_completed_ids,
    )
    context['total_units'] = progress.total
    context['completed_units'] = progress.completed
    context['progress_pct'] = (
        int(context['completed_units'] / context['total_units'] * 100)
        if context['total_units'] else 0
    )
    cohort_query = (
        f'?{urlencode({"cohort": cohort.external_key})}'
        if cohort and cohort.external_key and cohort.mode == 'cohort' else ''
    )
    context['cohort_query'] = cohort_query
    context['overview_url'] = course_overview_url(
        course, cohort=cohort if cohort_query else '',
    )

    if section == 'home':
        context.update(build_course_home(
            course, request.user, cohort, self_paced_view=self_paced_view,
            completed_ids=raw_completed_ids,
        ))
        commitments = build_course_commitments(
            course, request.user, cohort, focus_module=context['current_module'],
        )
        context.update(commitments)
        context['peer_review_prompt'] = peer_review_prompt(
            request.user, course, cohort, timezone.now(), context['commitment_timezone'],
        )
        # Session cards are pure Python over the schedule rows above (no
        # queries); Home's tests and template helpers read them directly.
        session_cards = [
            session_item(row, cohort_query) if row.get('event') else row
            for row in context['live_session_schedule']
        ]
        dated_sessions = [
            {'kind': 'course_session', 'event': row['event'], 'session': row}
            for row in session_cards if row.get('event')
        ]
        dated_sessions.sort(key=lambda row: row['event'].start_datetime)
        context['course_session_days'] = group_timeline_days(
            dated_sessions, ZoneInfo(context['commitment_timezone']),
        )
        context['unscheduled_session_rows'] = [
            row for row in session_cards if not row.get('event')
        ]
        # One batched homework-state read serves every builder below, so the
        # page stops paying one resolve + questions + submission + draft per
        # homework per builder.
        loader = HomeworkStateLoader(request.user, cohort, course)
        context.update(build_due_next(
            course, request.user, cohort, commitments,
            cohort_query=cohort_query, now=timezone.now(), loader=loader,
        ))
        context.update(build_current_module(
            course, request.user, cohort, context, commitments,
            completed_ids=raw_completed_ids,
            cohort_query=cohort_query,
            today=timezone.localdate(),
            due_next_keys=context['due_next']['keys'] if context['due_next'] else frozenset(),
            loader=loader,
        ))
        context['pickable_cohorts'] = (
            [] if cohort is not None else pickable_cohorts(course)
        )
        ordered_units = course_unit_service.get_all_units_ordered(course)
        checklist_items = []

        def checklist_item(*, key, title, description, url, cta_label, completed):
            dismissal_key = f'course_checklist_skip:{course.slug}:{key}'
            skipped = (
                not completed
                and dismissal_key in (request.user.dashboard_dismissals or [])
            )
            return {
                'key': key,
                'title': title,
                'description': description,
                'url': url,
                'cta_label': cta_label,
                'completed': completed,
                'skipped': skipped,
                'dismissal_key': dismissal_key,
            }

        first_orientation = next((
            row for row in context['orientation_rows'] if row['total']
        ), None)
        if first_orientation:
            orientation_module_id = first_orientation['module'].pk
            first_orientation_unit = next((
                unit for unit in ordered_units
                if not unit.effective_is_bonus
                and (unit.module.parent_id or unit.module_id) == orientation_module_id
            ), None)
        else:
            first_orientation_unit = None
        if first_orientation_unit:
            checklist_items.append(checklist_item(
                key='orientation', title='Get oriented',
                description='Read the orientation, then use Mark as completed at the end.',
                url=first_orientation_unit.get_absolute_url() + context['cohort_query'],
                cta_label='Open orientation',
                completed=first_orientation_unit.pk in raw_completed_ids,
            ))
        orientation_module_id = (
            first_orientation['module'].pk if first_orientation else None
        )
        first_lesson_unit = next((
            unit for unit in ordered_units
            if unit.kind == 'lesson'
            and not unit.effective_is_bonus
            and (unit.module.parent_id or unit.module_id) != orientation_module_id
        ), None)
        if first_lesson_unit:
            checklist_items.append(checklist_item(
                key='lesson', title='Start learning',
                description='Read your first lesson, then mark it complete.',
                url=first_lesson_unit.get_absolute_url() + context['cohort_query'],
                cta_label='Open lesson',
                completed=first_lesson_unit.pk in raw_completed_ids,
            ))
        first_homework_unit = next((
            unit for unit in ordered_units
            if unit.kind == 'homework' and not unit.effective_is_bonus
        ), None)
        if first_homework_unit:
            first_homework_completed = False
            if first_homework_unit.content_id:
                first_homework_submissions = Submission.objects.filter(
                    student=request.user,
                    homework__content_id=first_homework_unit.content_id,
                )
                if cohort:
                    first_homework_submissions = first_homework_submissions.filter(
                        homework__cohort=cohort,
                    )
                else:
                    first_homework_submissions = first_homework_submissions.filter(
                        homework__cohort__course=course,
                    )
                first_homework_completed = first_homework_submissions.exists()
            checklist_items.append(checklist_item(
                key='homework', title='Submit your first homework',
                description='Practice the first lessons and share your work.',
                url=first_homework_unit.get_absolute_url() + context['cohort_query'],
                cta_label='Open homework',
                completed=first_homework_completed,
            ))
        context['course_checklist_items'] = checklist_items
        context['course_checklist_completed_count'] = sum(
            item['completed'] or item['skipped'] for item in checklist_items
        )
        context['course_checklist_percentage'] = round(
            context['course_checklist_completed_count'] / len(checklist_items) * 100
        ) if checklist_items else 0
        context['course_checklist_all_complete'] = bool(checklist_items) and all(
            item['completed'] for item in checklist_items
        )
        context['course_checklist_all_resolved'] = bool(checklist_items) and all(
            item['completed'] or item['skipped'] for item in checklist_items
        )
        context['course_checklist_dismissal_key'] = (
            f'course_checklist_dismiss:{course.slug}'
        )
        context['course_checklist_visible'] = not (
            context['course_checklist_all_resolved']
            and context['course_checklist_dismissal_key']
            in (request.user.dashboard_dismissals or [])
        )
    elif section in ('sessions', 'homework', 'projects'):
        commitments = build_course_commitments(course, request.user, cohort)
        context.update(commitments)
        if section == 'projects':
            context['peer_review_prompt'] = peer_review_prompt(
                request.user, course, cohort, timezone.now(), context['commitment_timezone'],
            )
        if section == 'sessions':
            # Every scheduled course session card offers one action, to its
            # syllabus unit (``session_item``), which holds the recording,
            # recap, and join button. An unscheduled authored session already
            # links to its unit.
            session_cards = [
                session_item(row, cohort_query) if row.get('event') else row
                for row in context['live_session_schedule']
            ]
            dated_sessions = [
                {'kind': 'course_session', 'event': row['event'], 'session': row}
                for row in session_cards if row.get('event')
            ]
            dated_sessions.sort(key=lambda row: row['event'].start_datetime)
            context['course_session_days'] = group_timeline_days(
                dated_sessions, ZoneInfo(context['commitment_timezone']),
            )
            context['unscheduled_session_rows'] = [
                row for row in session_cards if not row.get('event')
            ]
        else:
            context['deadline_rows'] = sorted(
                context['open_assignments'],
                key=lambda row: (row['when'] is None, row['when'] or timezone.now()),
            )
            context['homework_rows'] = sorted(
                (
                    row for row in context['open_assignments'] + context['completed_assignments']
                    if row['kind'] == 'Homework'
                ),
                key=lambda row: (row['when'] is None, row['when'] or timezone.now()),
            )
            context['project_rows'] = sorted(
                (
                    row for row in context['open_assignments'] + context['completed_assignments']
                    if row['kind'] == 'Project'
                ),
                key=lambda row: row['project_order'],
            )
            context['review_rows'] = [
                row for row in context['deadline_rows']
                if row['kind'] == 'Peer reviews' and row['action']
            ]
            prompt = context.get('peer_review_prompt')
            if prompt is not None:
                context['review_rows'] = [
                    row for row in context['review_rows']
                    if row.get('project_id') != prompt.project.pk
                ]
            # Only a dated cohort gives these assignments a learner-specific
            # calendar. Generic project rows remain useful as a course-work
            # preview, but their stored dates must not read as this learner's
            # deadlines.
            context['show_deadline_dates'] = bool(
                cohort and cohort.mode == 'cohort'
            )

    if section in ('home', 'syllabus'):
        # Home keeps only course-authored titles and links for its hidden
        # client-side search index; the syllabus tab needs learner annotations.
        modules = course.get_syllabus()
        context['modules'] = modules
        if section == 'home':
            context['projects_by_module'] = _course_home_projects_by_module(
                course, cohort, request.user, self_paced_view,
                include_reviews=False,
            )
        else:
            # Issue #1916: the visible syllabus needs question counts and
            # learner status; the hidden Home index does not.
            annotate_homework_rows(
                modules, request.user, cohort,
                include_status=not context['is_cohort_preview'],
            )
            completed_unit_ids, completed_counts = completed_units_by_module(
                request.user, course, modules, self_paced_view,
                raw_completed_ids=raw_completed_ids,
            )
            projects_by_module = _course_home_projects_by_module(
                course, cohort, request.user, self_paced_view,
            )
            schedule_cohort = None if self_paced_view else cohort
            unit_deadlines, module_deadline_summaries = build_deadline_context(
                course, schedule_cohort,
            )
            context.update({
                'has_access': True,
                'completed_unit_ids': completed_unit_ids,
                'completed_count_by_module': completed_counts,
                'projects_by_module': projects_by_module,
                'preview_project_ids': set(),
                'module_week_ranges': {
                    module_id: course_unit_service.format_week_range(*week_range)
                    for module_id, week_range in course_unit_service.build_module_week_dates(
                        modules, cohort,
                        extend_final_to_cohort_end=course.slug == 'ai-buildcamp',
                    ).items()
                },
                'unit_deadlines': unit_deadlines,
                'module_deadline_summaries': module_deadline_summaries,
                'schedule_cohort': schedule_cohort,
                'schedule_is_preview': context['is_cohort_preview'],
                'schedule_timezone': schedule_timezone_name(course, request.user),
                'schedule_can_localize': should_use_browser_timezone(request.user),
            })
    if section == 'announcements':
        # Learners see their own cohorts' announcements; staff see every
        # cohort's unless they preview one with ``?cohort=``.
        page, paginator = paginate_member_announcements(
            published_queryset(
                course, user=request.user,
                cohort=cohort if requested else None,
            ),
            request.GET.get('page'),
        )
        announcements = attach_rendered_bodies(list(page.object_list))
        context['announcements'] = announcements
        context['announcements_page'] = page
        context['announcements_paginator'] = paginator
        context['announcements_total_pages'] = paginator.num_pages
        joiner = '&' if context['cohort_query'] else '?'
        base = reverse(
            'course_announcements', kwargs={'slug': course.slug},
        ) + context['cohort_query']
        context['announcements_prev_url'] = (
            f'{base}{joiner}page={page.number - 1}' if page.has_previous() else ''
        )
        context['announcements_next_url'] = (
            f'{base}{joiner}page={page.number + 1}' if page.has_next() else ''
        )
        context['announcements_studio_url'] = reverse(
            'studio_course_announcement_list', kwargs={'course_id': course.pk},
        )
    return render(request, 'content/course_home.html', context)


# --- Enrollment endpoints (issue #236) ---


@require_POST
@login_required(login_url='/accounts/login/')
def enroll_course(request, slug):
    """POST /courses/{slug}/enroll — create an active Enrollment.

    Idempotent: if already enrolled, just redirect.

    Behaviour:
    - Requires login (decorator handles the redirect).
    - Tier-gated courses without access: redirect back to the detail page
      with the existing CTA — we don't create an enrollment we couldn't
      honour. Free courses are always enrollable.
    - On success, redirect to the next unfinished unit (or first unit if
      none completed yet); fall back to the course page if the course has
      no units.
    """
    course = get_object_or_404(Course, slug=slug, status='published')
    user = request.user

    # Don't enroll users who can't actually access the course content.
    # The course detail page surfaces the upgrade CTA in that case.
    if not can_access(user, course):
        return redirect(course.get_absolute_url())

    was_already_enrolled = is_enrolled(user, course)
    ensure_enrollment(user, course)

    # GA4 conversion (issue #774): fire course_enroll on the *next*
    # page render via a one-shot session flag. site_context pops the
    # key so the event fires exactly once. Only set on a real new
    # enrollment — re-clicking Enroll on an already-active row is not
    # a fresh conversion.
    if not was_already_enrolled:
        request.session['gtag_event_pending'] = {
            'event': 'course_enroll',
            'params': {
                'course_slug': course.slug,
                'login_state': 'authenticated',
            },
        }

    next_unit = course.get_next_unit_for(user)
    if next_unit is not None:
        return redirect(next_unit.get_absolute_url())
    # No units yet — the enrolled learner's course page is course Home.
    return redirect(course_home_url(course))


@require_POST
@login_required(login_url='/accounts/login/')
def unenroll_course(request, slug):
    """POST /courses/{slug}/unenroll — soft-delete the active enrollment."""
    course = get_object_or_404(Course, slug=slug, status='published')
    unenroll_user(request.user, course)
    return redirect(course.get_absolute_url())


# --- API endpoints ---


def api_courses_list(request):
    """GET /api/courses - list all published courses with is_locked flag."""
    courses = list(
        Course.objects.filter(
            status='published',
        ).select_related('aisl_extension').prefetch_related(
            Prefetch(
                'aisl_instructor_links',
                queryset=CourseInstructor.objects.select_related(
                    'instructor',
                ).order_by('position'),
            ),
        ),
    )
    user = request.user

    data = []
    for course in courses:
        is_locked = not can_access(user, course)
        primary = course.primary_instructor
        data.append({
            'id': course.pk,
            'slug': course.slug,
            'title': course.title,
            'description': course.description[:200] if course.description else '',
            'cover_image_url': course.cover_image_url,
            'instructor_name': primary.name if primary else '',
            'instructors': [
                {'id': i.instructor_id, 'name': i.name}
                for i in course.ordered_instructors
            ],
            'tags': course.tags,
            'is_free': course.is_free,
            'required_level': course.required_level,
            'is_locked': is_locked,
        })

    return JsonResponse({'courses': data})


def api_course_detail(request, slug):
    """GET /api/courses/{slug} - detail + syllabus + progress."""
    course = get_object_or_404(
        Course.objects.select_related('aisl_extension'),
        slug=slug,
        status='published',
    )
    user = request.user

    has_access = can_access(user, course)
    modules = course.get_syllabus()
    progress = default_course_progress(user, course)

    # Build syllabus. ``modules`` comes from ``Course.get_syllabus()`` which
    # prefetches the full tree (top-level modules, their children, and
    # every leaf module's units) already ordered; iterating
    # ``module.children.all()``/``module.units.all()`` reads from the
    # prefetch cache. Adding an extra ``.order_by()`` here would force a
    # fresh SELECT per module (N+1) — see issue #287.
    #
    # AI Buildcamp presents selected one-page child modules as inline units
    # while preserving their source IDs and canonical unit URLs.
    syllabus = [_module_json(module, course.slug) for module in modules]

    # Single query: ordered_instructors fetches the full M2M; primary is
    # the first row. Avoids the additional .first() query primary_instructor
    # would issue on top of ordered_instructors. Issue #287 / #423.
    ordered_instructors = course.ordered_instructors
    primary = ordered_instructors[0] if ordered_instructors else None
    data = {
        'id': course.pk,
        'slug': course.slug,
        'title': course.title,
        'description': course.description,
        'cover_image_url': course.cover_image_url,
        'instructor_name': primary.name if primary else '',
        'instructor_bio': primary.bio if primary else '',
        'instructors': [
            {
                'id': i.instructor_id,
                'name': i.name,
                'bio': i.bio,
                'photo_url': i.photo_url,
            }
            for i in ordered_instructors
        ],
        'tags': course.tags,
        'is_free': course.is_free,
        'required_level': course.required_level,
        'discussion_url': course.discussion_url,
        'is_locked': not has_access,
        'syllabus': syllabus,
    }

    # Include progress for authenticated users
    if user.is_authenticated:
        data['progress'] = {
            'completed': progress.completed,
            'total': progress.total,
        }

    return JsonResponse(data)


# --- Unit page view ---


def _unit_json(unit):
    """Issue #1674: shared unit JSON shape for the public syllabus API.

    ``session_position`` is included only when ``kind == 'event'`` — the
    stored integer, NOT a resolved Event (resolution is viewer/cohort
    -specific and this is an unauthenticated-safe read endpoint).
    """
    data = {
        'id': unit.pk,
        'title': unit.title,
        'sort_order': unit.sort_order,
        'is_preview': unit.is_preview,
        'kind': unit.kind,
        'is_bonus': unit.is_bonus,
    }
    if unit.kind == 'event':
        data['session_position'] = unit.session_position
    return data


def _module_json(module, course_slug):
    """Issue #1674: shared module JSON shape for the public syllabus API.

    A leaf module carries ``units``. A parent normally carries ``modules``;
    AI Buildcamp also exposes selected one-page children as inline ``units``.
    """
    data = {
        'id': module.pk,
        'title': module.title,
        'sort_order': module.sort_order,
        'parent_id': module.parent_id,
        'is_bonus': module.is_bonus,
        'syllabus_section': module.syllabus_section,
    }
    children = list(module.children.all())
    if children:
        inline_units, topics = inline_units_and_topics(children, course_slug)
        data['modules'] = [_module_json(child, course_slug) for child in topics]
        data['units'] = [_unit_json(unit) for unit in inline_units]
    else:
        data['units'] = [_unit_json(unit) for unit in module.units.all()]
    return data


def _resolve_top_level_module(course, module_slug):
    """Resolve a TOP-LEVEL module (``parent_id`` is ``None``) by slug.

    Issue #1674: scoping to ``parent__isnull=True`` is what keeps this
    lookup unambiguous — ``module_top_level_slug_unique_per_course``
    guarantees a top-level slug is unique within the course, unlike a
    submodule slug (unique only among its own siblings). A 404 here (not
    a raw ``MultipleObjectsReturned``) is the only possible failure mode.
    """
    module = get_object_or_404(
        Module.objects.select_related('parent'), course=course,
        parent__isnull=True, slug=module_slug,
    )
    module.course = course
    return module


def _render_module_overview(request, course, module):
    """Render a top-level or leaf-module overview with course access policy."""
    user = request.user
    module.course = course

    has_access = can_access(user, course)
    # ``Unit.Meta.ordering = ['sort_order']`` already guarantees ordering;
    # an explicit ``.order_by()`` would be redundant. Issue #287.
    units = list(module.units.all())
    for unit in units:
        unit.module = module
    # Issue #1674: a parent module holds submodules, not units directly —
    # ``submodules`` is empty for a leaf module (today's two-level shape).
    children = list(module.children.order_by('sort_order', 'id').prefetch_related('units'))
    for child in children:
        child.course = course
        child.parent = module
        for unit in child.units.all():
            unit.module = child
    inline_units, submodules = inline_units_and_topics(children, course.slug)
    units.extend(inline_units)
    course_projects = list(CourseProject.objects.filter(module=module).select_related('cohort'))
    viewer_cohort, viewer_is_preview, self_paced_view = select_course_view(
        course, user, request.GET.get('cohort', ''),
    )
    project_cohort = viewer_cohort
    if user.is_authenticated and not request.GET.get('cohort'):
        enrolled_cohort, enrolled_is_preview = select_display_cohort(course, user)
        if enrolled_is_preview:
            enrolled_cohort = None
        if enrolled_cohort is None:
            self_paced_enrollment = CohortEnrollment.objects.filter(
                user=user, cohort__course=course, cohort__mode='self_paced',
            ).select_related('cohort').first()
            enrolled_cohort = self_paced_enrollment.cohort if self_paced_enrollment else None
        if enrolled_cohort is not None:
            project_cohort = enrolled_cohort
    course_projects = _course_projects_for_cohort(course_projects, project_cohort)
    preview_project_ids = set()
    if not user.is_staff:
        cohort_ids = set(CohortEnrollment.objects.filter(
            user=user, cohort__course=course,
        ).values_list('cohort_id', flat=True)) if user.is_authenticated else set()
        course_projects = [
            project for project in course_projects
            if (project.cohort_id in cohort_ids
                or project.cohort_id == getattr(viewer_cohort, 'pk', None))
        ]
        preview_project_ids = {
            project.pk for project in course_projects
            if (not user.is_authenticated or not has_access
                or (project.cohort_id and project.cohort_id not in cohort_ids))
        }
    submitted_project_ids = set()
    if user.is_authenticated and course_projects:
        submitted_project_ids = set(ProjectSubmission.objects.filter(
            user=user, course_project__in=course_projects,
        ).values_list('course_project_id', flat=True))
    for project in course_projects:
        project.show_reviews = (
            project.pk in submitted_project_ids
            and project.pk not in preview_project_ids
        )

    tree_units = module_tree_units(module, children)
    completed_unit_ids = completed_course_unit_ids(user, course)
    cohort_param = request.GET.get('cohort', '')
    cohort_query = cohort_query_for(cohort_param)
    commitment_cohort = commitment_cohort_for(
        course, user, viewer_cohort, viewer_is_preview, cohort_param,
    )
    module_home = build_module_home(
        course, module, user,
        tree_units=tree_units, completed_ids=completed_unit_ids,
        has_access=has_access, cohort=commitment_cohort, cohort_query=cohort_query,
        visible_project_ids={project.pk for project in course_projects},
    )

    cta_message = ''
    cta_url = ''
    gated_entitlement = False
    if not has_access:
        if course.access_mode == 'entitlement':
            # Issue #1673: mirror the course-detail pattern — no tier
            # unlocks an entitlement-mode course, so the module CTA must
            # not point at /membership either. See course_detail() above.
            gated_entitlement = True
            cta_message = (
                f'Enroll via {course.program_label} to access this module'
                if course.program_label
                else 'Enroll to access this module'
            )
            cta_url = course.enroll_url or ''
        else:
            tier_name = get_required_tier_name(course.required_level)
            cta_message = f'Upgrade to {tier_name} to access this module'
            cta_url = '/membership'

    context = {
        'course': course,
        'module': module,
        **module_reader_navigation(course, module, children, user=user),
        **module_home,
        'reader_cohort_param': cohort_param,
        'cohort_query': cohort_query,
        'units': units,
        'module_tree_units': tree_units,
        'submodules': submodules,
        'display_children': children,
        'course_projects': course_projects,
        'preview_project_ids': preview_project_ids,
        'schedule_timezone': schedule_timezone_name(course, user),
        'schedule_can_localize': should_use_browser_timezone(user),
        'has_access': has_access,
        'user_authenticated': user.is_authenticated,
        'completed_unit_ids': completed_unit_ids,
        'cta_message': cta_message,
        'cta_url': cta_url,
        'required_tier_name': (
            get_required_tier_name(course.required_level)
            if not has_access and not gated_entitlement else ''
        ),
        'gated_entitlement': gated_entitlement,
        'self_paced_view': self_paced_view,
    }
    return render(request, 'content/module_overview.html', context)


def module_overview(request, course_slug, module_slug):
    """``/courses/<course_slug>/<module_slug>`` — TOP-LEVEL modules only
    (issue #1674). Unchanged two-segment shape and behaviour for every
    existing two-level course; a submodule's own overview page now lives
    at the three-segment ``course_unit_detail`` route below instead
    (``/courses/<course>/<parent>/<submodule>``)."""
    course = get_object_or_404(
        Course.objects.select_related('aisl_extension'),
        slug=course_slug, status='published',
    )
    module = _resolve_top_level_module(course, module_slug)
    return _render_module_overview(request, course, module)


def _render_course_unit_detail(request, course, module, unit, *, route_step=None):
    """Unit page: gated by tier level, except for preview units.

    Shows video player, lesson text, homework, sidebar navigation,
    mark-complete toggle, and next-unit button.
    """
    user = request.user
    module.course = course
    unit.module = module

    access_decision = course_unit_service.decide_course_unit_access(user, unit)
    if not access_decision.has_access:
        context = course_unit_service.build_gated_course_unit_context(
            user, course, module, unit, access_decision,
        )
        return render(
            request,
            'content/course_unit_detail.html',
            context,
            status=access_decision.status_code,
        )

    # Issue #1674: "first interacts with a unit" is one of the two points
    # the spec names for implicit self-paced cohort membership (the other
    # is course_detail below, "first gains course access"). Idempotent —
    # a no-op once a self-paced CohortEnrollment already exists, and a
    # no-op for courses with no mode='self_paced' Cohort at all.
    ensure_self_paced_cohort_enrollment(user, course)

    selected_cohort, selected_is_preview = select_display_cohort(
        course, user, request.GET.get('cohort', ''),
    )
    if request.GET.get('cohort') and (
        selected_cohort is None or (selected_is_preview and not user.is_staff)
    ):
        raise Http404('Cohort not found')
    if selected_cohort is not None and not selected_is_preview:
        drip_decision = course_unit_service.decide_course_unit_drip_lock(
            user, unit, cohort=selected_cohort,
        )
    else:
        drip_decision = course_unit_service.decide_course_unit_drip_lock(user, unit)
    if drip_decision.is_locked:
        context = course_unit_service.build_drip_locked_course_unit_context(
            course, module, unit, drip_decision,
            user=user, cohort=request.GET.get('cohort', ''),
        )
        return render(request, 'content/course_unit_detail.html', context, status=403)

    owned_cohort = selected_cohort if not selected_is_preview else None
    homework = course_unit_service.resolve_homework_for_unit(
        unit, user, cohort=owned_cohort,
    )
    use_homework_steps = bool(
        homework and homework.stepper_enabled and homework.questions.exists()
    )
    # A learner may still submit a previously opened all-in-one form after
    # source content enables the stepper. Keep that POST on the legacy path.
    if request.method == 'POST' and (
        not use_homework_steps or not request.POST.get('draft_token')
    ):
        return _handle_homework_submission_post(request, unit, cohort=owned_cohort)

    # Record a `lesson_open` activity row for the CRM timeline (issue #853),
    # only for authenticated users who have access (this branch). Deduped:
    # re-opening the same unit within 30 minutes does not create a new row.
    # Defensive — never raises into the page render.
    from analytics.activity import record_lesson_open
    record_lesson_open(user, unit=unit)

    context = build_course_view_navigation_context(
        user, course, module, unit, request=request,
        selected_cohort=selected_cohort,
    )
    # Issue #1916: annotated in place so the reader sidebar's homework rows
    # show the learner's homework status (scoped and full navigation share
    # these module instances). Only an owned selected cohort earns status;
    # a staff cohort preview and the gated/drip-locked contexts keep plain
    # rows. A self-paced-only learner has no dated cohort to select, so
    # their own self-paced cohort stands in (as on course Home).
    row_cohort = owned_cohort
    if row_cohort is None and not selected_is_preview and user.is_authenticated:
        self_paced_enrollment = CohortEnrollment.objects.filter(
            user=user, cohort__course=course,
            cohort__mode='self_paced', cohort__is_active=True,
        ).select_related('cohort').first()
        row_cohort = self_paced_enrollment.cohort if self_paced_enrollment else None
    annotate_homework_rows(
        context['modules'], user, row_cohort, include_status=True,
    )
    context['reader_cohort_param'] = request.GET.get('cohort', '')
    if context['reader_cohort_param'] and context['scoped_module']:
        from urllib.parse import urlencode
        query = '?' + urlencode({'cohort': context['reader_cohort_param']})
        for key in ('prev_item_url', 'next_item_url'):
            if context[key]:
                context[key] += query
    context.update(course_unit_service.build_homework_submission_context(
        user, unit, cohort=owned_cohort,
    ))
    context['landing_next_step'] = next_step_for_module(course, module)
    if use_homework_steps and user.is_authenticated:
        context['homework_stepper'] = True
        context['homework_save_urls'] = {
            question_key(question): (
                f'/api/homework-reader/drafts/{homework.pk}/questions/'
                f'{question_key(question)}'
            )
            for question in homework.questions.all()
        }
        # Issue #1897: the Q&A thread binds to the current stepper page, not
        # to the unit as a whole. Persist one thread identity per live-Q&A
        # step (intro + questions, issue #1925) and hand every step's mounted
        # UUID to the template, which mounts the one for the resolved step.
        context['homework_step_qa_content_ids'] = ensure_homework_step_threads(
            unit, homework,
        )
        # Issue #1925: Review & submit shows the unit thread as a read-only
        # archive only when it has visible top-level comments. The step is
        # resolved later by the stepper, so the count is a callable the
        # template evaluates (one COUNT query) on the review step only.
        context['homework_review_archive_count'] = partial(
            archived_unit_comment_count, unit.content_id,
        )
        assignment = build_assignment(homework, unit, user, context=context)
        assignment = replace(
            assignment,
            context={
                **assignment.context,
                'homework_state': homework_state_for(user, assignment),
            },
        )
        # Issue #1827: the browser always shows a step path. The bare Unit
        # URL and old ``?homework_step=`` bookmarks redirect to one.
        if request.method == 'GET':
            canonical_url = _canonical_homework_step_redirect_url(
                request, unit, assignment, route_step,
            )
            if canonical_url:
                return redirect(canonical_url)
        return handle_stepper(
            request, assignment, AISLHomeworkAdapter(homework, unit, cohort=owned_cohort),
            action=unit.get_absolute_url(),
            template_name='content/course_unit_detail.html',
            step_param='homework_step',
            query_params={'cohort': request.GET['cohort']}
            if request.GET.get('cohort') else None,
            route_step=route_step,
            step_url_builder=partial(homework_step_path, unit),
        )
    return render(request, 'content/course_unit_detail.html', context)


HOMEWORK_STEP_QUERY_PARAM = 'homework_step'


def homework_step_path(unit, step):
    """Canonical no-trailing-slash path of one homework step (issue #1827)."""
    return f'{unit.get_absolute_url().rstrip("/")}/{step}'


def _canonical_homework_step_redirect_url(request, unit, assignment, route_step):
    """Where a stepped-homework GET must go to show a step path, or None.

    A step path without the legacy query is already canonical, so the
    shared handler serves it (and owns the unknown-key fallback). The bare
    Unit URL opens the learner's entry step; a legacy ``?homework_step=``
    bookmark moves its key into the path. Every other query value
    (``cohort``, ``receipt``, ``notice``) is kept; only the step moves.
    """
    legacy_step = request.GET.get(HOMEWORK_STEP_QUERY_PARAM)
    if route_step is not None and legacy_step is None:
        return None
    query = request.GET.copy()
    query.pop(HOMEWORK_STEP_QUERY_PARAM, None)
    step = route_step or legacy_step
    if not step:
        step = homework_entry_step(request.user, assignment)
    elif step not in homework_step_keys(assignment):
        step = homework_resume_step(request.user, assignment)
        query['notice'] = 'changed'
    url = homework_step_path(unit, step)
    return f'{url}?{query.urlencode()}' if query else url


def course_unit_detail(request, course_slug, module_slug, unit_slug):
    """``/courses/<course_slug>/<module_slug>/<unit_slug>`` — dispatches
    between a leaf module's unit page (unchanged, every existing
    two-level course) and a parent module's SUBMODULE overview page
    (issue #1674's new shape,
    ``/courses/<course>/<parent>/<submodule>``).

    Deterministic, not a fallback guess: ``Module.clean()`` forbids mixed
    content, so a top-level module holds EITHER child submodules OR
    direct units, never both. If ``module_slug`` names a top-level module
    WITH children, ``unit_slug`` can only be one of its submodule slugs
    (that module has no direct units to be a unit's parent). If it has
    NO children, ``unit_slug`` can only be a unit slug under it — exactly
    today's two-level behaviour, byte-for-byte unchanged.
    """
    course = get_object_or_404(
        Course.objects.select_related('aisl_extension'),
        slug=course_slug, status='published',
    )
    top_module = _resolve_top_level_module(course, module_slug)

    if top_module.children.exists():
        submodule = Module.objects.select_related('parent').filter(
            course=course, parent=top_module, slug=unit_slug,
        ).first()
        if submodule is None:
            capstone_unit = inline_homework_capstone_for_parent(
                top_module, unit_slug, course.slug,
            )
            if capstone_unit is not None:
                return _render_course_unit_detail(
                    request, course, capstone_unit.module, capstone_unit,
                )
            raise Http404
        submodule.course = course
        submodule.parent = top_module

        inline_unit = inline_unit_for(submodule, course.slug)
        if inline_unit is not None:
            return _render_course_unit_detail(
                request, course, submodule, inline_unit,
            )
        homework_unit = inline_homework_unit_for(submodule, course.slug)
        if homework_unit is not None:
            return _render_course_unit_detail(
                request, course, submodule, homework_unit,
            )
        return _render_module_overview(request, course, submodule)

    unit = get_object_or_404(Unit, module=top_module, slug=unit_slug)
    return _render_course_unit_detail(request, course, top_module, unit)


def _unit_for_course_unit_path(course, module_slug, unit_slug):
    """Resolve the unit displayed by a three-slug course path, if any."""
    top_module = _resolve_top_level_module(course, module_slug)
    if not top_module.children.exists():
        unit = Unit.objects.filter(module=top_module, slug=unit_slug).first()
        return (top_module, unit) if unit else None

    submodule = Module.objects.select_related('parent').filter(
        course=course, parent=top_module, slug=unit_slug,
    ).first()
    if submodule is None:
        unit = inline_homework_capstone_for_parent(top_module, unit_slug, course.slug)
        return (unit.module, unit) if unit else None

    unit = inline_unit_for(submodule, course.slug) or inline_homework_unit_for(
        submodule, course.slug,
    )
    return (submodule, unit) if unit else None


def _homework_route_step_keys(request, course, unit):
    """Step keys of the viewer's stepped homework on ``unit``, else None.

    Resolved against the viewer's selected cohort, so a path step is only
    ever checked against the assignment the stepper will actually serve.
    ``None`` means the unit has no active stepped homework for this viewer
    (ordinary lesson, prose-only or inactive homework).
    """
    selected_cohort, selected_is_preview = select_display_cohort(
        course, request.user, request.GET.get('cohort', ''),
    )
    homework = course_unit_service.resolve_homework_for_unit(
        unit, request.user,
        cohort=selected_cohort if not selected_is_preview else None,
    )
    if not homework or not homework.stepper_enabled or not homework.questions.exists():
        return None
    keys = {'intro', 'review'}
    keys.update(question_key(question) for question in homework.questions.all())
    if homework.learning_in_public_cap:
        keys.add(LEARNING_IN_PUBLIC_KEY)
    return keys


def _serves_homework_step(request, step_keys, route_step):
    """Whether a stepped homework's path serves ``route_step``.

    Valid keys always do. An unknown key (a removed question, a typo) is
    served to a signed-in viewer so the shared stepper can apply its safe
    fallback: the resume step plus the "question changed" notice, after
    every access, cohort and drip check (issue #1827). Anonymous visitors
    keep the plain 404 for unknown keys.
    """
    if step_keys is None:
        return False
    return route_step in step_keys or request.user.is_authenticated


def _real_submodule_unit(course, parent_slug, module_slug, unit_slug):
    """The real unit at ``/courses/<course>/<parent>/<submodule>/<unit>``."""
    return Unit.objects.filter(
        module__course=course,
        module__parent__slug=parent_slug,
        module__parent__parent__isnull=True,
        module__slug=module_slug,
        slug=unit_slug,
    ).first()


def course_homework_step_or_submodule_unit(
    request, course_slug, module_slug, unit_slug, homework_step,
):
    """Serve a canonical three-slug unit step, preserving four-slug units.

    ``/courses/<course>/<module>/<unit>/<step>`` overlaps the existing
    submodule-unit route. A real nested Unit at that path always keeps its
    page (issue #1827). Otherwise resolve it as a homework step when the
    three-slug prefix names an active stepped homework; anything else
    dispatches to the existing four-slug route.
    """
    course = get_object_or_404(Course, slug=course_slug, status='published')
    try:
        target = _unit_for_course_unit_path(course, module_slug, unit_slug)
    except Http404:
        target = None
    if target:
        module, unit = target
        nested_unit = _real_submodule_unit(
            course, module_slug, unit_slug, homework_step,
        )
        step_keys = _homework_route_step_keys(request, course, unit)
        if (
            (nested_unit is None or nested_unit.pk == unit.pk)
            and _serves_homework_step(request, step_keys, homework_step)
        ):
            return _render_course_unit_detail(
                request, course, module, unit, route_step=homework_step,
            )
    return course_submodule_unit_detail(
        request, course_slug, module_slug, unit_slug, homework_step,
    )


def course_submodule_unit_detail(
    request, course_slug, parent_slug, module_slug, unit_slug,
):
    """``/courses/<course>/<parent>/<submodule>/<unit>`` (issue #1674):
    a unit's page when its module is a submodule. Entirely new URL
    territory — a two-level course never produces a four-segment path,
    so this never collides with any existing URL."""
    course = get_object_or_404(
        Course.objects.select_related('aisl_extension'),
        slug=course_slug, status='published',
    )
    parent_module = _resolve_top_level_module(course, parent_slug)
    submodule = get_object_or_404(
        Module.objects.select_related('parent'), course=course,
        parent=parent_module, slug=module_slug,
    )
    submodule.course = course
    submodule.parent = parent_module
    unit = get_object_or_404(Unit, module=submodule, slug=unit_slug)
    unit.module = submodule
    if is_inline_homework_unit(submodule, unit, course.slug):
        raise Http404
    inline_unit = inline_unit_for(submodule, course.slug)
    if inline_unit is not None and inline_unit.pk == unit.pk:
        if request.method in ('GET', 'HEAD'):
            canonical_url = unit.get_absolute_url()
            query_string = request.META.get('QUERY_STRING')
            if query_string:
                canonical_url = f'{canonical_url}?{query_string}'
            return redirect(canonical_url, permanent=True)
    return _render_course_unit_detail(request, course, submodule, unit)


def course_submodule_homework_step_detail(
    request, course_slug, parent_slug, module_slug, unit_slug, homework_step,
):
    """Serve a canonical step URL for a unit inside a submodule."""
    course = get_object_or_404(
        Course.objects.select_related('aisl_extension'),
        slug=course_slug, status='published',
    )
    parent_module = _resolve_top_level_module(course, parent_slug)
    submodule = get_object_or_404(
        Module.objects.select_related('parent'), course=course,
        parent=parent_module, slug=module_slug,
    )
    submodule.course = course
    submodule.parent = parent_module
    unit = get_object_or_404(Unit, module=submodule, slug=unit_slug)
    unit.module = submodule
    if is_inline_homework_unit(submodule, unit, course.slug):
        raise Http404
    step_keys = _homework_route_step_keys(request, course, unit)
    if not _serves_homework_step(request, step_keys, homework_step):
        raise Http404
    return _render_course_unit_detail(
        request, course, submodule, unit, route_step=homework_step,
    )


def _handle_homework_submission_post(request, unit, *, cohort=None):
    """Handle a homework submission POST on the unit detail page.

    Issue #1683 tranche 1. Reuses the same URL/view as the GET unit page —
    called from ``_render_course_unit_detail``, so it applies uniformly
    whether the unit's module is top-level or a submodule (issue #1674).
    The absolute requirement: a submitted answer is never lost and never
    silently rejected, so every branch below either saves the submission
    or shows a specific reason it wasn't saved and redirects back to the
    same unit page (never a generic error, never a silent no-op).
    """
    unit_url = unit.get_absolute_url()
    if cohort and cohort.external_key and request.GET.get('cohort'):
        unit_url += '?' + urlencode({'cohort': cohort.external_key})

    if not request.user.is_authenticated:
        return redirect(f'/accounts/login/?next={unit_url}')

    homework = course_unit_service.resolve_homework_for_unit(
        unit, request.user, cohort=cohort,
    )
    if homework is None:
        return redirect(unit_url)

    if locked_after_submit(
        homework,
        Submission.objects.filter(homework=homework, student=request.user).first(),
    ):
        messages.error(
            request,
            'You have already submitted this homework; this answer was not saved.',
        )
        return redirect(unit_url)

    if not homework.is_accepting_submissions:
        # State-gated only since issue #1917: a rejection never claims a
        # deadline passed, even when due_date is in the past.
        messages.error(
            request,
            'This homework is closed; this answer was not saved.',
        )
        return redirect(unit_url)

    answers_by_question_id = parse_submission_post(request.POST, homework)
    homework_link = request.POST.get('homework_link', '').strip()
    try:
        save_submission(
            homework, request.user, homework_link=homework_link,
            answers_by_question_id=answers_by_question_id, enforce_window=True,
        )
    except ValidationError as error:
        messages.error(request, error.messages[0])
        return redirect(unit_url)
    if homework.stepper_enabled:
        completion_service.mark_completed(request.user, unit)
        from community_base.homework_steps.services import clear_draft
        clear_draft(request.user, f'aisl:homework:{homework.pk}')
    messages.success(
        request,
        'Your homework was submitted.'
        if homework.is_self_paced else
        'Your homework was submitted. You can update it while submissions are open.',
    )
    return redirect(unit_url)


# --- Unit API endpoints ---


def api_course_unit_detail(request, slug, unit_id):
    """GET /api/courses/{slug}/units/{unit_id} - full unit content if authorized."""
    course = get_object_or_404(Course, slug=slug, status='published')
    unit = get_object_or_404(Unit, pk=unit_id, module__course=course)
    user = request.user

    # Access check (issue #465): preview units open to all; otherwise
    # delegate to ``can_access(user, unit)`` which resolves the unit's
    # effective_required_level (unit override > course default > course
    # required_level) and honours CourseAccess on the parent course.
    if unit.is_preview:
        has_access = True
    else:
        has_access = can_access(user, unit)

    if not has_access:
        if not user.is_authenticated:
            return JsonResponse({'error': 'Authentication required'}, status=401)
        tier_name = get_required_tier_name(unit.effective_required_level)
        return JsonResponse(
            {'error': 'Access denied', 'required_tier_name': tier_name},
            status=403,
        )

    data = {
        'id': unit.pk,
        'title': unit.title,
        'sort_order': unit.sort_order,
        'video_url': unit.video_url,
        'body': unit.body,
        'body_html': unit.body_html,
        'homework': unit.homework,
        'homework_html': unit.homework_html,
        'timestamps': unit.timestamps,
        'is_preview': unit.is_preview,
        'kind': unit.kind,
        'is_bonus': unit.is_bonus,
        'module': {
            'id': unit.module.pk,
            'title': unit.module.title,
            'sort_order': unit.module.sort_order,
        },
    }
    if unit.kind == 'event':
        data['session_position'] = unit.session_position

    # Include completion status for authenticated users
    if user.is_authenticated:
        is_completed = UserCourseProgress.objects.filter(
            user=user, unit=unit, completed_at__isnull=False,
        ).exists()
        data['is_completed'] = is_completed

    return JsonResponse(data)


@require_POST
def api_course_unit_complete(request, slug, unit_id):
    """POST /api/courses/{slug}/units/{unit_id}/complete - toggle completion.

    Issue #365 — toggle is now routed through
    :mod:`content.services.completion` so course units and workshop
    pages share the same primitives. Behaviour is unchanged: 401 for
    anonymous, 403 without access, ``{"completed": true|false}``
    response, and auto-enrollment on first completion (handled inside
    the service).
    """
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    course = get_object_or_404(Course, slug=slug, status='published')
    unit = get_object_or_404(Unit, pk=unit_id, module__course=course)
    user = request.user

    # Must have access to mark complete (issue #465: delegate to the
    # unit so the effective level / per-unit access wins; mirrors the
    # detail-view check).
    has_access = unit.is_preview or can_access(user, unit)
    if not has_access:
        return JsonResponse({'error': 'Access denied'}, status=403)

    # Toggle: if completed, uncomplete; otherwise mark complete.
    if completion_service.is_completed(user, unit):
        completion_service.unmark_completed(user, unit)
        return JsonResponse({'completed': False})

    completion_service.mark_completed(user, unit)

    # Issue #768: marking a course unit complete is a real platform
    # action. Flip ``account_activated`` if not already set.
    # Idempotent — only the first completion writes the row.
    from accounts.utils.activation import mark_activated
    mark_activated(user)

    return JsonResponse({'completed': True})


# --- Cohort enrollment endpoints ---


@require_POST
def api_cohort_enroll(request, slug, cohort_id):
    """POST /api/courses/{slug}/cohorts/{cohort_id}/enroll - enroll in a cohort."""
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    course = get_object_or_404(Course, slug=slug, status='published')
    cohort = get_object_or_404(Cohort, pk=cohort_id, course=course, is_active=True)
    user = request.user

    # Issue #1674: self-paced cohort membership is implicit, never a
    # student action via this endpoint.
    if cohort.mode == 'self_paced':
        return JsonResponse(
            {'error': 'This cohort is self-paced; membership is automatic.'},
            status=400,
        )

    # Issue #1658: course access for entitlement-mode (external) courses
    # comes only from staff or the enrollment integration (#1659). A learner
    # who already has that access may still pick their dated cohort from
    # course Home, once: this never grants the course itself.
    if course.access_mode == 'entitlement':
        if not can_access(user, course):
            return JsonResponse(
                {
                    'error': (
                        'This is an external course; enrollment is '
                        'managed by staff or the enrollment integration.'
                    ),
                },
                status=403,
            )
        if CohortEnrollment.objects.filter(
            user=user, cohort__course=course, cohort__mode='cohort',
        ).exists():
            return JsonResponse(
                {'error': 'You already belong to a cohort of this course.'},
                status=409,
            )

    # Must have required tier to enroll
    if not can_access(user, course):
        tier_name = get_required_tier_name(course.required_level)
        return JsonResponse(
            {'error': f'{tier_name} membership required to enroll'},
            status=403,
        )

    # Check capacity
    if cohort.is_full:
        return JsonResponse(
            {'error': 'Cohort is full'},
            status=409,
        )

    # Check if already enrolled
    if CohortEnrollment.objects.filter(cohort=cohort, user=user).exists():
        return JsonResponse(
            {'error': 'Already enrolled in this cohort'},
            status=409,
        )

    CohortEnrollment.objects.create(cohort=cohort, user=user)
    apply_cohort_enrollment_tags(user, cohort)

    # Record a `course_enroll` activity row for the CRM timeline
    # (issue #853). Defensive — never raises into the enroll path.
    from analytics.activity import record_course_enroll
    record_course_enroll(user, course)

    return JsonResponse({'enrolled': True, 'cohort_id': cohort.pk})


@require_POST
def api_cohort_unenroll(request, slug, cohort_id):
    """POST /api/courses/{slug}/cohorts/{cohort_id}/unenroll - leave a cohort."""
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    course = get_object_or_404(Course, slug=slug, status='published')
    cohort = get_object_or_404(Cohort, pk=cohort_id, course=course)
    user = request.user

    # Issue #1674: symmetric with api_cohort_enroll.
    if cohort.mode == 'self_paced':
        return JsonResponse(
            {'error': 'This cohort is self-paced; membership is automatic.'},
            status=400,
        )

    # Issue #1658: symmetry with api_cohort_enroll — a user who cannot
    # self-enroll must not be able to self-unenroll either.
    if course.access_mode == 'entitlement':
        return JsonResponse(
            {
                'error': (
                    'This is an external course; enrollment is '
                    'managed by staff or the enrollment integration.'
                ),
            },
            status=403,
        )

    enrollment = CohortEnrollment.objects.filter(cohort=cohort, user=user).first()
    if not enrollment:
        return JsonResponse(
            {'error': 'Not enrolled in this cohort'},
            status=404,
        )

    enrollment.delete()
    record_unenrollment(user, course, cohort=cohort, cause=UNENROLL_CAUSE_SELF)
    return JsonResponse({'enrolled': False, 'cohort_id': cohort.pk})
