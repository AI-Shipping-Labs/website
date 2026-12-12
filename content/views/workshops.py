"""Public Workshop views (issue #296).

Renders the user-facing surface for the ``Workshop`` content type:

- ``/workshops`` — visitor-facing workshops landing page with a short
  latest-workshops preview.
- ``/workshops/catalog`` — filterable catalog of all published workshops.
- ``/workshops/<slug>`` — landing page (description + metadata)
  gated by ``landing_required_level``.
- ``/workshops/<slug>/video`` — recording panel + materials,
  gated by ``recording_required_level``.
- ``/workshops/<slug>/<page_slug>`` — single tutorial page
  gated by ``pages_required_level`` with prev/next navigation. The
  ``/tutorial/`` segment was dropped from this shape (issue #1720); there
  is no redirect from the old shape.

Every section gates against its own field, so a Workshop with
``landing=0, pages=10, recording=20`` lets free visitors see the landing,
Basic+ members read the tutorial, and Main+ members watch the recording.

The catalog defaults to every published workshop (with a tier badge) so
users see what they would unlock by upgrading. A small curated topic row
organizes discovery without exposing the long tail of raw workshop tags.

Slug-only workshop routes are canonical. Legacy dated routes validate the
``(date, slug)`` pair against a published workshop, then 301 to the canonical
slug-only URL while preserving the query string.
"""

import re
from datetime import date as date_cls
from urllib.parse import quote

from django.db.models import Exists, OuterRef, Prefetch
from django.http import (
    Http404,
    HttpResponse,
    HttpResponsePermanentRedirect,
    JsonResponse,
)
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.cache import patch_cache_control
from django.utils.html import strip_tags
from django.utils.text import Truncator
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from accounts.oauth_context import get_oauth_provider_context
from content.access import (
    LEVEL_BASIC,
    LEVEL_REGISTERED,
    build_gated_access_copy,
    build_verify_email_context,
    get_required_tier_name,
    get_user_level,
)
from content.caching import cache_anonymous_page
from content.models import (
    Instructor,
    Workshop,
    WorkshopPage,
)
from content.services import completion as completion_service
from content.services.related_content import build_related_content_rail
from content.templatetags.video_utils import (
    append_query_param,
    detect_video_source,
    format_timestamp,
    get_video_thumbnail_url,
    parse_video_timestamp,
)
from content.topics import (
    WORKSHOP_TOPICS,
    filter_by_topic,
    primary_topic,
    topics_with_matches,
)
from content.utils.teaser import truncate_to_words
from content.views.pages import _filter_by_tags
from content.workshop_cache import (
    WORKSHOP_LISTING_CACHE_GROUP,
    workshop_detail_request_cache_group,
)
from events.services.freestyle_evidence import build_freestyle_evidence

# Approximate word budget for the locked-page teaser body. Mirrors the
# constant used by ``content.views.courses.TEASER_WORD_LIMIT`` so the
# same fade-out pattern shows on workshop tutorial / video pages.
TEASER_WORD_LIMIT = 150

WORKSHOPS_LANDING_PATH = '/workshops'
WORKSHOPS_CATALOG_PATH = '/workshops/catalog'
LANDING_PREVIEW_LIMIT = 4
WORKSHOP_CATALOG_MAX_TAGS = 2
WORKSHOP_CATALOG_MAX_TAG_LENGTH = 100
WORKSHOP_CATALOG_BAD_TAG_RESPONSE = 'Invalid workshop tag filters.\n'


class InvalidWorkshopCatalogTags(ValueError):
    """Raised before catalog work when Workshop tag input is pathological."""


def _normalize_workshop_catalog_tags(raw_tags):
    """Return normalized Workshop tags and whether the request changed."""
    selected = []
    seen = set()
    changed = False
    for raw_tag in raw_tags:
        raw_tag = str(raw_tag or '')
        tag = raw_tag.strip()
        if tag != raw_tag:
            changed = True
        if not tag:
            changed = True
            continue
        if len(tag) > WORKSHOP_CATALOG_MAX_TAG_LENGTH:
            raise InvalidWorkshopCatalogTags
        if any(ord(character) < 32 or ord(character) == 127 for character in tag):
            raise InvalidWorkshopCatalogTags
        if tag in seen:
            changed = True
            continue
        if len(selected) >= WORKSHOP_CATALOG_MAX_TAGS:
            raise InvalidWorkshopCatalogTags
        seen.add(tag)
        selected.append(tag)
    return selected, changed


def _bounded_catalog_tags(selected_tags):
    """Defensively bound generated Workshop URLs to accepted tag values."""
    bounded = []
    seen = set()
    for raw_tag in selected_tags or ():
        tag = str(raw_tag or '').strip()
        if (
            not tag
            or tag in seen
            or len(tag) > WORKSHOP_CATALOG_MAX_TAG_LENGTH
            or any(ord(character) < 32 or ord(character) == 127 for character in tag)
        ):
            continue
        seen.add(tag)
        bounded.append(tag)
        if len(bounded) == WORKSHOP_CATALOG_MAX_TAGS:
            break
    return bounded


def _freestyle_evidence_for_workshop(workshop, *reasons):
    if "insufficient_tier" not in reasons:
        return []
    return build_freestyle_evidence(workshop)


def _gated_reason_for_level(user, required_level):
    """Return the gated reason for a workshop gate at ``required_level``.

    Mirrors :func:`content.access.get_gated_reason` but uses the bare
    level field instead of an instance attribute. Empty string means
    "user has access". The reasons match the values course units emit so
    template branches stay aligned.
    """
    # Anonymous on a registration wall: registered-required CTA.
    if (
        required_level == LEVEL_REGISTERED
        and (user is None or not user.is_authenticated)
    ):
        return 'authentication_required'
    # Free authenticated user blocked by email verification. Issue #1318:
    # only LEVEL_REGISTERED gates on verification now — LEVEL_OPEN workshop
    # surfaces are readable by everyone, so signup never reduces access.
    if (
        required_level == LEVEL_REGISTERED
        and user is not None
        and user.is_authenticated
        and not getattr(user, 'email_verified', False)
        and get_user_level(user) < LEVEL_BASIC
    ):
        return 'unverified_email'
    return 'insufficient_tier'


def _build_catalog_filter_url(
    *,
    selected_tags,
    base_path=WORKSHOPS_CATALOG_PATH,
):
    """Return a bounded legacy raw-tag URL for inbound-link compatibility."""
    selected_tags = _bounded_catalog_tags(selected_tags)
    if not selected_tags:
        return base_path
    return f'{base_path}?' + '&'.join(
        f'tag={quote(tag, safe="")}' for tag in selected_tags
    )


def _prepare_catalog_card_workshops(queryset, *, limit=None):
    """Attach presentation-only card signals without template-side queries."""
    workshops = (
        queryset
        .select_related('event')
        .prefetch_related(
            Prefetch(
                'instructors',
                queryset=Instructor.objects.order_by(
                    'workshopinstructor__position',
                    'pk',
                ),
                to_attr='card_instructors',
            ),
        )
        .annotate(
            card_has_tutorial_pages=Exists(
                WorkshopPage.objects.filter(workshop=OuterRef('pk')),
            ),
        )
    )
    if limit is not None:
        workshops = workshops[:limit]

    prepared = list(workshops)
    for workshop in prepared:
        instructors = getattr(workshop, 'card_instructors', [])
        workshop.card_primary_instructor = instructors[0] if instructors else None
        workshop.card_has_recording = bool(
            workshop.event_id
            and workshop.event
            and workshop.event.has_recording
        )
        workshop.card_has_code = bool(workshop.code_repo_url)
        workshop.card_has_materials = bool(workshop.resolved_materials)
        workshop.card_has_deliverables = any((
            workshop.card_has_tutorial_pages,
            workshop.card_has_recording,
            workshop.card_has_code,
            workshop.card_has_materials,
        ))
        topic = primary_topic(workshop.tags, WORKSHOP_TOPICS)
        workshop.primary_topic_label = topic[1] if topic else ''
    return prepared


WORKSHOP_SEARCH_EXCERPT_CHARS = 180


def _build_workshop_search_index(queryset):
    """Return the workshops in ``queryset`` plus their tutorial pages.

    Feeds the hidden client-side index behind the workshop search box
    (``templates/content/_workshops_search.html``). Callers pass the
    catalog's filtered queryset *before* any preview limit, so the index
    covers every workshop the current catalog view lists (the full archive
    on the landing page, the active topic/tag subset on the catalog). Pages
    are fetched with one prefetch query (titles and slugs only, never the
    gated bodies) and instructors with another, so the cost is three
    queries regardless of archive size.
    """
    workshops = (
        queryset
        .order_by('-date')
        .prefetch_related(
            Prefetch(
                'instructors',
                queryset=Instructor.objects.order_by(
                    'workshopinstructor__position', 'pk',
                ).only('pk', 'name'),
                to_attr='search_instructors',
            ),
            Prefetch(
                'pages',
                queryset=WorkshopPage.objects.order_by(
                    'sort_order', 'pk',
                ).only('pk', 'workshop_id', 'slug', 'title', 'sort_order'),
                to_attr='search_pages',
            ),
        )
    )
    index = []
    for workshop in workshops:
        description = ' '.join(strip_tags(workshop.description_html).split())
        topic = primary_topic(workshop.tags, WORKSHOP_TOPICS)
        instructor_names = [i.name for i in workshop.search_instructors]
        search_text = ' '.join(filter(None, [
            workshop.title,
            description,
            ' '.join(str(tag) for tag in workshop.tags or ()),
            ' '.join(str(tool) for tool in workshop.core_tools or ()),
            topic[1] if topic else '',
            workshop.skill_level_label,
            ' '.join(instructor_names),
        ]))
        workshop_url = workshop.get_absolute_url()
        index.append({
            'title': workshop.title,
            'url': workshop_url,
            'excerpt': Truncator(description).chars(
                WORKSHOP_SEARCH_EXCERPT_CHARS,
            ),
            'search_text': search_text,
            'pages': [
                {
                    'title': page.title,
                    'url': page.get_absolute_url(),
                    'search_text': f'{workshop.title} {page.title}',
                }
                for page in workshop.search_pages
            ],
        })
    return index


def _build_workshops_catalog_context(
    request,
    *,
    base_path,
    show_filters,
    catalog_eyebrow,
    catalog_heading,
    catalog_intro,
    catalog_section_id,
    catalog_testid,
    limit=None,
    validated_selected_tags=None,
):
    """Build shared curated-topic context for workshop cards and catalog."""
    published = Workshop.objects.filter(status='published').order_by('-date')
    has_published_workshops = published.exists()
    selected_tags = (
        list(validated_selected_tags or ()) if show_filters else []
    )
    requested_topic = (
        (request.GET.get('topic') or '').strip() if show_filters else ''
    )
    selected_topic = (
        requested_topic if requested_topic in WORKSHOP_TOPICS else ''
    )

    topic_filters = (
        topics_with_matches(list(published), WORKSHOP_TOPICS)
        if show_filters else []
    )
    if selected_topic:
        matching = filter_by_topic(list(published), selected_topic, WORKSHOP_TOPICS)
        published = published.filter(pk__in=[workshop.pk for workshop in matching])
    elif selected_tags:
        published = _filter_by_tags(published, selected_tags)

    workshops = _prepare_catalog_card_workshops(published, limit=limit)
    return {
        'workshops': workshops,
        'topic_filters': topic_filters,
        'selected_topic': selected_topic,
        'selected_tags': selected_tags,
        'current_tag': selected_tags[0] if len(selected_tags) == 1 else '',
        'has_published_workshops': has_published_workshops,
        'has_active_filters': bool(selected_tags),
        'base_path': base_path,
        'clear_filters_url': base_path,
        'catalog_all_url': WORKSHOPS_CATALOG_PATH,
        'show_catalog_filters': show_filters,
        'catalog_eyebrow': catalog_eyebrow,
        'catalog_heading': catalog_heading,
        'catalog_intro': catalog_intro,
        'catalog_section_id': catalog_section_id,
        'catalog_testid': catalog_testid,
        'workshop_search_index': _build_workshop_search_index(published),
    }


@cache_anonymous_page(cache_group=WORKSHOP_LISTING_CACHE_GROUP)
def workshops_list(request):
    """Landing page: marketing copy with a short latest-workshops preview."""
    context = _build_workshops_catalog_context(
        request,
        base_path=WORKSHOPS_CATALOG_PATH,
        show_filters=False,
        catalog_eyebrow='',
        catalog_heading='More workshops',
        catalog_intro='',
        catalog_section_id='workshop-preview',
        catalog_testid='workshops-preview',
        limit=LANDING_PREVIEW_LIMIT,
    )
    preview_workshops = context['workshops']
    context['featured_workshop'] = (
        preview_workshops[0] if preview_workshops else None
    )
    context['workshops'] = list(preview_workshops[1:])
    return render(request, 'content/workshops_list.html', context)


@cache_anonymous_page(cache_group=WORKSHOP_LISTING_CACHE_GROUP)
def workshops_catalog(request):
    """Catalog page: grid of all published workshops."""
    try:
        selected_tags, tags_changed = _normalize_workshop_catalog_tags(
            request.GET.getlist('tag'),
        )
    except InvalidWorkshopCatalogTags:
        return HttpResponse(
            WORKSHOP_CATALOG_BAD_TAG_RESPONSE,
            status=400,
            content_type='text/plain; charset=utf-8',
            headers={
                'Cache-Control': 'no-store',
                'X-Robots-Tag': 'noindex, nofollow',
            },
        )

    if tags_changed:
        location = _build_catalog_filter_url(
            selected_tags=selected_tags,
        )
        return HttpResponsePermanentRedirect(location)

    context = _build_workshops_catalog_context(
        request,
        base_path=WORKSHOPS_CATALOG_PATH,
        show_filters=True,
        catalog_eyebrow='Workshops',
        catalog_heading='All workshops',
        catalog_intro=(
            'Every workshop, newest first, with recordings, tutorials, and '
            'materials.'
        ),
        catalog_section_id='workshop-catalog',
        catalog_testid='workshop-catalog',
        validated_selected_tags=selected_tags,
    )
    context.update({
        # Standalone page: the catalog heading is the page h1. The
        # /workshops embed leaves this unset and keeps h2 under its hero.
        'catalog_heading_tag': 'h1',
        'page_title': 'All Workshops | AI Shipping Labs',
        'page_meta_description': (
            'Browse the full AI Shipping Labs workshop catalog and archive, '
            'including recordings, writeups, tutorial pages, materials, and '
            'access labels.'
        ),
    })
    return render(request, 'content/workshops_catalog.html', context)


# Legacy dated workshop links are ``YYYY-MM-DD-<slug>``. The date is
# exactly 10 chars (4-2-2 with two dashes), followed by a dash, followed
# by the workshop slug. Slug-only URLs are canonical; dated URLs only
# redirect after the strict (date, slug, published) lookup succeeds.
_DATE_SLUG_RE = re.compile(
    r'^(?P<date>\d{4}-\d{2}-\d{2})-(?P<slug>[a-z0-9][a-z0-9-]*)$',
)


def _parse_date_slug(date_slug):
    """Split ``YYYY-MM-DD-<slug>`` into ``(date, slug)`` or raise Http404.

    Malformed prefixes (missing date, wrong length, invalid month/day)
    raise Http404. Note this is a pure parser — it does not touch the
    database; the caller is responsible for the lookup.
    """
    match = _DATE_SLUG_RE.match(date_slug)
    if match is None:
        raise Http404('Workshop not found')
    try:
        parsed_date = date_cls.fromisoformat(match.group('date'))
    except ValueError:
        # date_cls.fromisoformat rejects out-of-range months/days
        # (e.g. ``9999-99-99``). 404 — there is no legacy fallback (#915).
        raise Http404('Workshop not found')  # noqa: B904
    return parsed_date, match.group('slug')


def _resolve_workshop_by_key(date_slug):
    """Parse a legacy dated key and fetch the matching published workshop."""
    parsed_date, slug = _parse_date_slug(date_slug)
    return get_object_or_404(
        Workshop, date=parsed_date, slug=slug, status='published',
    )


def _resolve_workshop_by_slug(slug):
    """Fetch a published workshop by its canonical public slug."""
    return get_object_or_404(
        Workshop.objects.select_related('event'),
        slug=slug, status='published',
    )


def _append_query_string(request, url):
    query_string = request.META.get('QUERY_STRING', '')
    if not query_string:
        return url
    return f'{url}?{query_string}'


def _legacy_redirect_response(request, target_url):
    return HttpResponsePermanentRedirect(_append_query_string(request, target_url))


def legacy_workshop_detail_redirect(request, date_slug):
    workshop = _resolve_workshop_by_key(date_slug)
    return _legacy_redirect_response(request, workshop.get_absolute_url())


def legacy_workshop_video_redirect(request, date_slug):
    workshop = _resolve_workshop_by_key(date_slug)
    return _legacy_redirect_response(request, f'{workshop.get_absolute_url()}/video')


def legacy_workshop_page_redirect(request, date_slug, page_slug):
    workshop = _resolve_workshop_by_key(date_slug)
    page = get_object_or_404(WorkshopPage, workshop=workshop, slug=page_slug)
    return _legacy_redirect_response(request, page.get_absolute_url())


def _build_landing_context(workshop, user):
    """Common context shared by the landing and other workshop pages.

    Returns the access flags, tier names, and CTA messages so each view
    can wire in the right paywall card without re-deriving the same state.

    Issue #571 fix: the pages paywall must branch on
    ``_gated_reason_for_level`` so an anonymous visitor on a workshop
    using the new ``pages_required_level=LEVEL_REGISTERED`` (5) default
    sees Sign-In-shaped copy (matching the tutorial-page paywall) rather
    than the nonsensical "Upgrade to Free" / "/membership" combo.
    """
    can_access_landing = workshop.user_can_access_landing(user)
    can_access_pages = workshop.user_can_access_pages(user)
    can_access_recording = workshop.user_can_access_recording(user)

    landing_tier_name = get_required_tier_name(
        workshop.landing_required_level,
    )
    pages_tier_name = get_required_tier_name(workshop.pages_required_level)
    recording_tier_name = get_required_tier_name(
        workshop.recording_required_level,
    )
    current_user_state = ''
    if user.is_authenticated:
        current_user_state = (
            f'Current access: {get_required_tier_name(get_user_level(user))} member'
        )

    # Default the pages-paywall context to the empty / "no paywall" shape.
    # Each not-can_access branch fills these in; the insufficient-tier
    # path keeps the legacy "Upgrade to {tier}" copy and the
    # authentication-required path (anonymous + LEVEL_REGISTERED) emits
    # Sign-In-shaped copy to match _build_page_gated_context.
    pages_cta_message = ''
    pages_cta_url = ''
    pages_cta_label = 'Upgrade'
    pages_gated_description = (
        'The workshop overview and page list are visible now; '
        'membership unlocks the step-by-step tutorial.'
    )
    pages_required_tier_name = pages_tier_name
    pages_signup_cta_url = ''
    pages_signup_cta_label = ''
    pages_gated_reason = ''
    if not can_access_pages:
        pages_gated_reason = _gated_reason_for_level(
            user, workshop.pages_required_level,
        )
        if pages_gated_reason != 'unverified_email':
            # Issue #1335: share the one gated-banner copy builder. The
            # authentication_required branch keeps the Sign-In-shaped copy;
            # the insufficient_tier branch keeps the "Upgrade to {tier}"
            # copy plus the page-list-visible description.
            pages_copy = build_gated_access_copy(
                gated_reason=pages_gated_reason,
                verb='access this workshop',
                noun='workshop',
                required_level=workshop.pages_required_level,
                user=user,
                resource_url=workshop.get_absolute_url(),
                upgrade_description=pages_gated_description,
                show_signin_on_paid_guest=False,
            )
            pages_cta_message = pages_copy['gated_heading']
            pages_gated_description = pages_copy['gated_description']
            pages_cta_url = pages_copy['gated_cta_url']
            pages_cta_label = pages_copy['gated_cta_label']
            pages_required_tier_name = pages_copy['required_tier_name']
            # Only the registration wall surfaces the inline signup companion
            # (issue #652). Anonymous visitors on a paid-tier pages gate keep
            # the upgrade-only card so the inline register form does not leak
            # onto paid workshops.
            if pages_gated_reason == 'authentication_required':
                pages_signup_cta_url = pages_copy['signup_cta_url']
                pages_signup_cta_label = pages_copy['signup_cta_label']

    landing_cta_message = ''
    landing_cta_url = ''
    landing_gated_reason = ''
    if not can_access_landing:
        landing_gated_reason = _gated_reason_for_level(
            user, workshop.landing_required_level,
        )
        if landing_gated_reason != 'unverified_email':
            landing_copy = build_gated_access_copy(
                gated_reason=landing_gated_reason,
                verb='view this workshop',
                noun='workshop',
                required_level=workshop.landing_required_level,
                user=user,
                resource_url=workshop.get_absolute_url(),
                show_signin_on_paid_guest=False,
            )
            landing_cta_message = landing_copy['gated_heading']
            landing_cta_url = landing_copy['gated_cta_url']

    verify_email_context = {}
    if 'unverified_email' in {landing_gated_reason, pages_gated_reason}:
        verify_email_context = build_verify_email_context(user)

    return {
        'workshop': workshop,
        'can_access_landing': can_access_landing,
        'can_access_pages': can_access_pages,
        'can_access_recording': can_access_recording,
        'landing_gated_reason': landing_gated_reason,
        'landing_tier_name': landing_tier_name,
        'pages_tier_name': pages_tier_name,
        'recording_tier_name': recording_tier_name,
        'landing_cta_message': landing_cta_message,
        'landing_cta_url': landing_cta_url,
        'pages_gated_reason': pages_gated_reason,
        'pages_cta_message': pages_cta_message,
        'pages_cta_url': pages_cta_url,
        'pages_cta_label': pages_cta_label,
        'pages_gated_description': pages_gated_description,
        'pages_required_tier_name': pages_required_tier_name,
        'pages_signup_cta_url': pages_signup_cta_url,
        'pages_signup_cta_label': pages_signup_cta_label,
        'pages_value_items': [
            {'icon': 'book-open', 'label': 'Full workshop overview'},
            {'icon': 'list', 'label': 'Complete page list'},
            {'icon': 'square-check', 'label': 'Step-by-step tutorial'},
            {'icon': 'shield-check', 'label': 'Cancel anytime'},
        ],
        'current_user_state': current_user_state,
        'landing_cta_label': 'Upgrade',
        'freestyle_evidence': _freestyle_evidence_for_workshop(
            workshop, landing_gated_reason, pages_gated_reason,
        ),
        **verify_email_context,
    }


def _resolve_materials_for_render(workshop, can_access_pages,
                                   can_access_recording):
    """Compute the materials list + ``can_show_materials`` flag for a render.

    Issue #646: materials are gated against the level that authored
    them. Workshop-level materials (``Workshop.materials`` non-empty)
    gate against ``pages_required_level``. Event-level materials
    (the fallback) gate against ``recording_required_level``. This
    prevents an event-only materials list from leaking through a
    looser workshop pages gate.

    Returns ``(materials, can_show)`` where ``materials`` is the
    resolved list (already filtered by the right gate) and ``can_show``
    is a boolean templates can branch on. When ``materials`` is empty
    or the user fails the gate, ``can_show`` is False and the partial
    short-circuits the heading entirely.
    """
    source = workshop.materials_source
    if source == 'workshop':
        materials = workshop.materials
        can_show = bool(materials) and can_access_pages
    elif source == 'event':
        materials = workshop.event.materials
        can_show = bool(materials) and can_access_recording
    else:
        materials = []
        can_show = False
    return materials, can_show


@cache_anonymous_page(
    timeout=3600, cache_group=workshop_detail_request_cache_group,
)
def workshop_detail(request, slug):
    """Landing page: description, metadata, links to video and tutorial.

    The landing is always rendered for SEO — anonymous visitors see title
    and description even when ``landing_required_level > 0``, with the
    body replaced by an upgrade card.

    Cached for anonymous sessionless GETs with a 1h TTL (per-slug
    anonymous traffic is sparse, so the default 300s usually expired
    before the next visitor; workshop content only changes via the
    content sync pipeline). The per-slug cache group is bumped when the
    workshop's access gates, status or slug change (``content.signals``),
    so a tier change never serves a stale badge for the TTL. Nothing on this page renders
    ``{% csrf_token %}`` for anonymous visitors — the signup companion
    on the pages-paywall is the OAuth-first links card, and the email
    register form lives on /accounts/register, which sets its own CSRF
    cookie. (Issue #652 originally forced the cookie here so the
    then-inline register form could POST /api/register; that form is
    gone from this surface.)

    ``slug`` is the canonical public key. Dated legacy routes are handled
    by explicit redirect views before this route.
    """
    workshop = _resolve_workshop_by_slug(slug)
    return _render_workshop_landing(request, workshop)


def _render_workshop_landing(request, workshop, *, draft_preview=False):
    """Render one workshop landing while preserving every existing gate."""
    user = request.user

    pages = list(workshop.pages.all().order_by('sort_order'))
    first_page = pages[0] if pages else None

    context = _build_landing_context(workshop, user)
    materials, can_show_materials = _resolve_materials_for_render(
        workshop,
        context['can_access_pages'],
        context['can_access_recording'],
    )
    context.update({
        'pages': pages,
        'first_page': first_page,
        'event': workshop.event,
        'related_content': build_related_content_rail(workshop),
        'resolved_materials': materials,
        'can_show_materials': can_show_materials,
        'draft_preview': draft_preview,
    })
    # Issue #652: when the pages paywall renders the anonymous-on-registered
    # branch (signup CTA visible), surface the inline register card. The
    # OAuth flags and round-trip URL feed the shared partial chain.
    if context.get('pages_signup_cta_url') and not user.is_authenticated:
        context.update(get_oauth_provider_context())
        context['next_url'] = workshop.get_absolute_url()
        # Issue #653: suppress the footer newsletter form on the same
        # branch — the inline register card from #652 is the only signup
        # path the visitor should see on this surface. Anonymous visitors
        # on landing-paywalled (paid) workshops still see the footer
        # newsletter; the flag is set only when the inline form actually
        # renders.
        context['hide_footer_newsletter'] = True
    return render(request, 'content/workshop_detail.html', context)


@ensure_csrf_cookie
def workshop_preview(request, preview_token):
    """Render a draft landing by bearer token, bypassing publication only."""
    workshop = get_object_or_404(Workshop, preview_token=preview_token)
    if workshop.status == 'published':
        response = redirect(workshop.get_absolute_url())
    else:
        response = _render_workshop_landing(
            request,
            workshop,
            draft_preview=True,
        )
    response['X-Robots-Tag'] = 'noindex, nofollow, noarchive'
    response['Referrer-Policy'] = 'no-referrer'
    patch_cache_control(response, private=True, no_store=True, max_age=0)
    return response


def _build_timestamps_with_pages(event, workshop):
    """Annotate ``event.timestamps`` with the matching tutorial page (if any).

    Returns a list of dicts ``{time_seconds, formatted_time, label,
    tutorial_page}`` so the template can render the timestamp button
    plus an optional ``-> Tutorial: <title>`` sub-link without doing
    any time-parsing in Django template logic.

    Timestamps are expected in the canonical ``{time_seconds, label}``
    storage shape. Workshop YAML timestamps are normalized at sync time.

    Pages are matched by exact-second equality. Duplicate ``video_start``
    values resolve to the page with the lowest ``sort_order`` (i.e. the
    first page reached in iteration order).
    """
    if not event:
        return []
    raw = event.timestamps or []

    # Build a {seconds: page} map from the workshop's pages. Iterate in
    # sort_order so setdefault keeps the lowest-ordered page on collision.
    page_by_seconds = {}
    for page in workshop.pages.all().order_by('sort_order'):
        if not page.video_start:
            continue
        try:
            seconds = parse_video_timestamp(page.video_start)
        except ValueError:
            continue
        page_by_seconds.setdefault(seconds, page)

    annotated = []
    for ts in raw:
        if not isinstance(ts, dict):
            continue
        try:
            seconds = int(ts.get('time_seconds') or 0)
        except (TypeError, ValueError):
            continue

        if seconds < 0:
            continue

        label = ts.get('label') or ''
        annotated.append({
            'time_seconds': seconds,
            'formatted_time': format_timestamp(seconds),
            'label': label,
            'tutorial_page': page_by_seconds.get(seconds),
        })
    return annotated


def workshop_video(request, slug):
    """Video page: embedded recording + materials, gated by recording level.

    Lifted from the recording panel in ``templates/events/event_detail.html``
    so the video, timestamps, and materials render with the same player
    component used everywhere else on the site.

    When loaded with a ``?t=MM:SS`` query string and the user has access
    to the recording, the embed is initialised at that offset. Each
    timestamp on the page that exact-matches a tutorial page's
    ``video_start`` shows a "-> Tutorial: <title>" sub-link.

    ``slug`` is the canonical public key.
    """
    workshop = _resolve_workshop_by_slug(slug)
    user = request.user

    context = _build_landing_context(workshop, user)
    event = workshop.event
    context['event'] = event

    # Only parse ?t= and build the inverse-link map when the user can
    # actually watch the recording. Below the gate the player isn't
    # rendered, so any work here is wasted (and the spec calls this out
    # explicitly: "no ?t= parsing happens" when the paywall renders).
    embed_start_seconds = None
    timestamps_with_pages = []
    video_id = None
    video_source_type = None
    recording_embed_url_with_start = ''
    # Issue #1134: when the event has an S3 recording and this viewer has
    # access, point the player at the access-controlled serving endpoint
    # (a stable ``.mp4`` URL) instead of the raw/presigned S3 URL. The
    # partial prefers this over the legacy YouTube/Drive branches.
    recording_playback_url = ''

    if context['can_access_recording'] and event:
        if event.recording_s3_url:
            # Build an ABSOLUTE serving-endpoint URL: ``detect_video_source``
            # only classifies a URL as ``self_hosted`` when it carries an
            # http(s):// scheme (SELF_HOSTED_PATTERN). The host is our own
            # site, never S3 — the presigned URL stays out of the HTML.
            recording_playback_url = request.build_absolute_uri(
                reverse(
                    'event_recording_stream',
                    kwargs={'event_id': event.id, 'slug': event.slug},
                )
            )

        raw_t = request.GET.get('t', '')
        if raw_t:
            try:
                embed_start_seconds = parse_video_timestamp(raw_t)
            except ValueError:
                # Malformed ?t= silently ignored — the page still
                # renders 200 and the embed plays from 0.
                embed_start_seconds = None

        timestamps_with_pages = _build_timestamps_with_pages(event, workshop)

        if event.recording_url:
            video_source_type, video_id = detect_video_source(
                event.recording_url,
            )

        # Build the start-augmented embed URL for the legacy iframe path.
        if event.recording_embed_url:
            recording_embed_url_with_start = append_query_param(
                event.recording_embed_url,
                'start',
                embed_start_seconds,
            )

    materials, can_show_materials = _resolve_materials_for_render(
        workshop,
        context['can_access_pages'],
        context['can_access_recording'],
    )

    context.update({
        'embed_start_seconds': embed_start_seconds,
        'recording_playback_url': recording_playback_url,
        'recording_timestamps': timestamps_with_pages,
        'timestamps_with_pages': timestamps_with_pages,
        'video_id': video_id,
        'video_source_type': video_source_type,
        'recording_embed_url_with_start': recording_embed_url_with_start,
        'resolved_materials': materials,
        'can_show_materials': can_show_materials,
    })

    # Record a `resource_view` for an authenticated member who can watch
    # the recording (issue #773). Gated on can_access_recording so a
    # paywalled teaser is not counted. Deduped + defensive in the helper.
    if user.is_authenticated and context['can_access_recording']:
        from analytics.activity import _safe_public_url, record_resource_view
        record_resource_view(
            user,
            object_type='recording',
            object_id=workshop.slug,
            title=workshop.title,
            target_url=_safe_public_url('workshop_video', workshop.url_key),
        )

    status = 200
    # Build teaser context only when the recording gate trips and the
    # landing gate didn't (a landing-failed visitor sees a wholesale
    # paywall, not a teaser). Mirrors the workshop_page_detail logic.
    is_recording_gated = (
        context['can_access_landing'] and not context['can_access_recording']
    )
    if is_recording_gated:
        gated_extras, gated_status = _build_video_gated_context(
            request, workshop, event,
        )
        context.update(gated_extras)
        status = gated_status

    return render(
        request, 'content/workshop_video.html', context, status=status,
    )


def _build_video_gated_context(request, workshop, event):
    """Build the teaser / sign-in context for a recording-gated workshop.

    Returns ``(context_extras, http_status)``. Status is 200 for the
    unverified-email path and 403 otherwise.
    """
    user = request.user
    video_url = f'{workshop.get_absolute_url()}/video'
    gated_reason = _gated_reason_for_level(
        user, workshop.recording_required_level,
    )

    if gated_reason == 'unverified_email':
        return (
            {
                'gated_reason': 'unverified_email',
                **build_verify_email_context(user),
            },
            200,
        )

    # Locked-video thumbnail. Skip when there's no recording yet — the
    # template falls back to the existing "Recording not available yet"
    # card so we don't tease something that doesn't exist.
    has_video = False
    video_thumbnail_url = None
    if event and event.recording_url:
        thumb = get_video_thumbnail_url(event.recording_url)
        if thumb:
            has_video = True
            video_thumbnail_url = thumb

    # Description-driven teaser body (workshop has no separate longer
    # body; the description is the source). Empty descriptions fall
    # through to the bare paywall card.
    teaser_body_html = None
    if workshop.description_html:
        teaser_body_html = truncate_to_words(
            workshop.description_html, TEASER_WORD_LIMIT,
        )

    # First three canonical timestamp labels as a teaser list (no clickable
    # links — teaser only).
    teaser_timestamps = []
    if event and event.timestamps:
        for ts in event.timestamps[:3]:
            if not isinstance(ts, dict):
                continue
            label = ts.get('label') or ''
            if label:
                teaser_timestamps.append(label)

    # Issue #1335: one gated-banner copy builder for both branches. The
    # registration wall keeps "watch this recording"; the paid wall keeps
    # the legacy "watch the recording" heading and its recording-specific
    # upgrade description.
    is_auth_gate = gated_reason == 'authentication_required'
    copy = build_gated_access_copy(
        gated_reason=gated_reason,
        verb='watch this recording' if is_auth_gate else 'watch the recording',
        noun='recording',
        required_level=workshop.recording_required_level,
        user=user,
        resource_url=video_url,
        upgrade_description=(
            'Unlock the full recording, timestamps, and downloadable '
            'materials with a membership.'
        ),
        show_signin_on_paid_guest=False,
    )

    return (
        {
            'gated_reason': gated_reason,
            'teaser_body_html': teaser_body_html,
            'video_thumbnail_url': video_thumbnail_url,
            'has_video': has_video,
            'teaser_timestamps': teaser_timestamps,
            'signup_cta_url': copy['signup_cta_url'],
            'signup_cta_label': copy['signup_cta_label'],
            'gated_card_testid': 'video-paywall',
            'gated_icon': 'play',
            'gated_heading': copy['gated_heading'],
            'gated_description': copy['gated_description'],
            'required_tier_name': copy['required_tier_name'],
            'current_user_state': copy['current_user_state'],
            'gated_cta_url': copy['gated_cta_url'],
            'gated_cta_label': copy['gated_cta_label'],
            'gated_cta_testid': 'video-upgrade-cta',
            'freestyle_evidence': _freestyle_evidence_for_workshop(
                workshop, gated_reason,
            ),
        },
        403,
    )


def workshop_page_detail(request, slug, page_slug):
    """Single tutorial page within a workshop, gated by pages level.

    Returns the page even when the user is below the gate so the page is
    SEO-indexable; the body is replaced by a teaser-with-fade preview
    plus an upgrade or sign-in card. Mirrors the course-unit teaser
    layout from issue #248 so the gating UX stays consistent across
    content types.

    ``slug`` is the canonical public key.
    """
    workshop = _resolve_workshop_by_slug(slug)
    pages = list(workshop.pages.all().order_by('sort_order'))
    page = next((p for p in pages if p.slug == page_slug), None)
    if page is None:
        raise Http404('Workshop page not found')

    # Build prev/next using the in-memory list so we don't fire two extra
    # queries per request — the list is small (<=20 pages typically).
    idx = pages.index(page)
    prev_page = pages[idx - 1] if idx > 0 else None
    next_page = pages[idx + 1] if idx + 1 < len(pages) else None

    context = _build_landing_context(workshop, request.user)
    # Issue #571: per-page override beats the workshop-wide pages gate.
    # Compute page-level access and drive ``is_gated`` and the watch-bar
    # branch off it so an ``access: open`` page lets anonymous visitors
    # read the body even when ``pages_required_level`` is registered or
    # basic+. ``can_access_pages`` in the shared context still reflects
    # the workshop-wide gate (consumed by templates that care about the
    # workshop as a whole, not this specific page).
    page_can_access = workshop.user_can_access_pages(request.user, page=page)
    context['can_access_pages'] = page_can_access
    is_gated = not page_can_access

    # Show the "Watch this section" bar above the H1 only when:
    # - the page has a video_start timestamp, AND
    # - the user can access the recording, AND
    # - the page itself isn't gated (a user blocked from the body
    #   shouldn't see a watch link to the recording either, even if
    #   their tier somehow grants recording access).
    show_watch_bar = (
        bool(page.video_start)
        and context['can_access_recording']
        and not is_gated
    )
    if show_watch_bar:
        # Same-tab link (no target=_blank) so the user lands on the
        # video page in the normal navigation flow.
        watch_bar_url = (
            f'{workshop.get_absolute_url()}/video?t={page.video_start}'
        )
    else:
        watch_bar_url = ''

    # Issue #365 — server-rendered completion state powers both the
    # initial button styling and the "still completed after reload"
    # acceptance criterion. Anonymous users get False without a DB hit
    # (the service short-circuits) and the template hides the button
    # for them anyway.
    is_completed = (
        request.user.is_authenticated
        and not is_gated
        and completion_service.is_completed(request.user, page)
    )
    completed_page_ids = (
        completion_service.completed_ids_for(request.user, pages)
        if request.user.is_authenticated and not is_gated
        else set()
    )

    context.update({
        'page': page,
        'pages': pages,
        'prev_page': prev_page,
        'next_page': next_page,
        'is_gated': is_gated,
        'show_watch_bar': show_watch_bar,
        'watch_bar_url': watch_bar_url,
        'watch_bar_label': page.video_start,
        'is_completed': is_completed,
        'completed_page_ids': completed_page_ids,
        'user_authenticated': request.user.is_authenticated,
        'prev_item_url': prev_page.get_absolute_url() if prev_page else '',
        'prev_item_title': prev_page.title if prev_page else '',
        'next_item_url': next_page.get_absolute_url() if next_page else '',
        'next_item_title': next_page.title if next_page else '',
        'completion_kind': 'workshop',
        'completion_button_id': 'mark-page-complete-btn',
        'completion_button_testid': 'mark-page-complete-btn',
        'completion_url': (
            f'/api/workshops/{workshop.slug}/pages/{page.slug}/complete'
        ),
        'bottom_prev_testid': 'page-prev-btn',
        'bottom_next_testid': 'page-next-btn',
        # Issue #517 — mobile progress bar context. The bar is rendered
        # only on the non-gated branch; we still provide values on the
        # gated branch so any test that inspects the context after a
        # gated render gets stable defaults instead of KeyError.
        'reader_mobile_label': 'Workshop navigation',
        'reader_progress_kind': 'page',
        'reader_progress_current': idx + 1,
        'reader_progress_total': len(pages),
        'reader_progress_completed': len(completed_page_ids),
    })

    status = 200
    if is_gated:
        gated_extras, gated_status = _build_page_gated_context(
            request, workshop, page,
        )
        context.update(gated_extras)
        status = gated_status

    return render(
        request, 'content/workshop_page_detail.html', context, status=status,
    )


def _build_page_gated_context(request, workshop, page):
    """Build the teaser / sign-in / verify-email context for a gated page.

    Mirrors the course-unit teaser pattern (issue #248): the template
    expects ``teaser_body_html``, ``video_thumbnail_url``, ``has_video``,
    ``signup_cta_url``, ``signup_cta_label``, ``gated_heading``,
    ``gated_description``, ``gated_cta_url``, ``gated_cta_label``,
    ``gated_card_testid``, ``gated_cta_testid``, ``gated_reason``.

    Returns ``(context_extras, http_status)`` where the status is 200 for
    the unverified-email branch (the user can resolve it without leaving
    the page) and 403 otherwise.
    """
    user = request.user
    page_url = page.get_absolute_url()
    # Issue #571: use the page's effective level (override beats workshop
    # default) so a registered-wall page on a Basic-default workshop still
    # surfaces the "sign in" CTA, not the upgrade CTA.
    effective_level = page.effective_required_level
    gated_reason = _gated_reason_for_level(user, effective_level)

    if gated_reason == 'unverified_email':
        return (
            {
                'gated_reason': 'unverified_email',
                **build_verify_email_context(user),
            },
            200,
        )

    # Build teaser body (HTML-aware truncation). Empty body falls back
    # to the bare paywall card so we never render an empty fade-out.
    teaser_body_html = None
    if page.body_html:
        teaser_body_html = truncate_to_words(page.body_html, TEASER_WORD_LIMIT)

    # Locked-video thumbnail (YouTube hqdefault) when the page anchors a
    # section of the workshop recording. Loom is supported too via
    # ``get_video_thumbnail_url``.
    has_video = False
    video_thumbnail_url = None
    event = workshop.event
    if page.video_start and event and event.recording_url:
        thumb = get_video_thumbnail_url(event.recording_url)
        if thumb:
            has_video = True
            video_thumbnail_url = thumb

    # Issue #1335: one gated-banner copy builder. The registration wall
    # keeps "keep reading this tutorial"; the paid wall keeps the
    # "access this workshop" heading plus the tutorial-body upgrade copy.
    # Anonymous visitors on a paid-tier wall keep the "Create a free
    # account" companion the copy builder emits.
    is_auth_gate = gated_reason == 'authentication_required'
    copy = build_gated_access_copy(
        gated_reason=gated_reason,
        verb='keep reading this tutorial' if is_auth_gate else 'access this workshop',
        noun='tutorial',
        required_level=effective_level,
        user=user,
        resource_url=page_url,
        upgrade_description=(
            'The page title and workshop navigation are visible now; '
            'membership unlocks the tutorial body.'
        ),
        show_signin_on_paid_guest=False,
    )

    return (
        {
            'gated_reason': gated_reason,
            'teaser_body_html': teaser_body_html,
            'video_thumbnail_url': video_thumbnail_url,
            'has_video': has_video,
            'signup_cta_url': copy['signup_cta_url'],
            'signup_cta_label': copy['signup_cta_label'],
            'gated_card_testid': 'page-paywall',
            'gated_icon': 'book-open',
            'gated_heading': copy['gated_heading'],
            'gated_description': copy['gated_description'],
            'required_tier_name': copy['required_tier_name'],
            'current_user_state': copy['current_user_state'],
            'gated_cta_url': copy['gated_cta_url'],
            'gated_cta_label': copy['gated_cta_label'],
            'gated_cta_testid': 'page-upgrade-cta',
            'freestyle_evidence': _freestyle_evidence_for_workshop(
                workshop, gated_reason,
            ),
        },
        403,
    )


@require_POST
def api_workshop_page_complete(request, slug, page_slug):
    """POST /api/workshops/<slug>/pages/<page_slug>/complete — toggle.

    Mirrors :func:`content.views.courses.api_course_unit_complete` so
    the two content types share the same response contract:

    - 401 for anonymous callers.
    - 403 when the user is below ``pages_required_level``.
    - ``{"completed": true|false}`` on success.

    Toggle is delegated to the shared completion service so the write
    paths stay in one place.
    """
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required'}, status=401)

    # The completion API stays slug-only (internal endpoint, out of scope
    # for public dated-route redirects). ``Workshop.slug`` is ``unique=True``,
    # so a direct lookup resolves at most one published workshop per slug.
    workshop = get_object_or_404(Workshop, slug=slug, status='published')
    page = get_object_or_404(WorkshopPage, workshop=workshop, slug=page_slug)
    user = request.user

    # Issue #571: gate against the page's effective level (per-page override
    # wins over the workshop default) so a free user can mark an
    # ``access: open`` page complete even when the workshop-wide gate is
    # higher.
    if not workshop.user_can_access_pages(user, page=page):
        return JsonResponse({'error': 'Access denied'}, status=403)

    if completion_service.is_completed(user, page):
        completion_service.unmark_completed(user, page)
        return JsonResponse({'completed': False})

    completion_service.mark_completed(user, page)
    return JsonResponse({'completed': True})
