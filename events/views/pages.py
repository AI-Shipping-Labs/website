import calendar as cal_module
import hashlib
from datetime import date, datetime, timedelta
from datetime import timezone as dt_timezone
from urllib.parse import urlparse

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.paginator import Paginator
from django.core.validators import URLValidator
from django.db.models import Avg, Count, Prefetch
from django.http import Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from accounts.services.timezones import format_user_datetime, is_valid_timezone
from bookclub.models import (
    BOOK_STATUS_CANCELLED,
    BOOK_STATUS_CURRENT,
    BOOK_STATUS_DRAFT,
    BOOK_STATUS_FINISHED,
    BOOK_STATUS_UPCOMING,
    Book,
)
from content.access import (
    build_gating_context,
    can_access,
    get_required_tier_name,
)
from content.caching import cache_anonymous_page
from content.services.related_content import build_related_content_rail
from content.utils.tags import resolve_bounded_selected_tags
from content.views.pages import _filter_by_tags
from events.models import (
    Event,
    EventFeedback,
    EventHost,
    EventJoinClick,
    EventRegistration,
    EventSeries,
    SeriesOccurrenceOptOut,
    SeriesRegistration,
)
from events.models.event import (
    EVENT_JOIN_WINDOW_MINUTES,
    HIDDEN_FROM_PUBLIC_STATUSES,
    PUBLIC_EVENT_STATUSES,
)
from events.services.anon_registration_confirmation import (
    canonical_event_url_without_confirmation_params,
    confirmation_query_params_present,
    resolve_anon_registration_confirmation,
)
from events.services.calendar_feed import (
    build_subscribe_urls,
    feed_events_queryset,
)
from events.services.calendar_invite import generate_feed_ics, generate_ics
from events.services.cancel_token import (
    CancelTokenExpired,
    CancelTokenInvalid,
    decode_cancel_token,
)
from events.services.display_time import (
    build_event_time_display,
    should_display_event_location,
)
from events.services.event_join import user_can_join_event
from events.services.freestyle_evidence import build_freestyle_evidence
from events.services.post_event_attendees import can_watch_event_recording
from events.services.post_event_mail import published_event_has_protected_recording
from events.services.series_entitlement import is_entitled_for_series
from events.services.series_registration import _eligible_occurrences
from events.services.time_windows import past_public_events_queryset
from events.services.timeline import (
    build_public_upcoming_timeline,
    group_timeline_days,
    viewer_timezone,
)
from plans.models import Sprint

PUBLIC_EVENTS_PER_PAGE = 20
EVENTS_PAGE_TITLE = 'Events | AI Shipping Labs'
EVENTS_PAGE_DESCRIPTION = (
    'Scheduled live community sessions, registration, calendar view, and '
    'recordings from past AI Shipping Labs events.'
)
PAST_EVENTS_PAGE_TITLE = 'Past Events | AI Shipping Labs'
PAST_EVENTS_PAGE_DESCRIPTION = (
    'Browse past AI Shipping Labs workshops, community calls, book club '
    'sessions, and Q&As, with recordings highlighted when available.'
)
_validate_resource_url = URLValidator(schemes=['http', 'https'])

PUBLIC_BOOK_RELATIONSHIP_STATUSES = (
    BOOK_STATUS_CURRENT,
    BOOK_STATUS_UPCOMING,
    BOOK_STATUS_FINISHED,
)
PUBLIC_SPRINT_RELATIONSHIP_STATUSES = ('active', 'completed')


def _pagination_query_prefix(request):
    query = request.GET.copy()
    query.pop('page', None)
    encoded = query.urlencode()
    if not encoded:
        return ''
    return f'{encoded}&'


def _events_seo_context(filter_mode, selected_tags, page_obj):
    """Return normalized metadata for the rendered Events collection page."""
    is_past = filter_mode == 'past'
    query_parts = ['filter=past'] if is_past else []

    # A tag facet represents a narrower alternate view of its owning past
    # collection.  It must not claim equivalence with an unfiltered page N.
    if not selected_tags and page_obj is not None and page_obj.number > 1:
        query_parts.append(f'page={page_obj.number}')

    return {
        'events_seo_title': (
            PAST_EVENTS_PAGE_TITLE if is_past else EVENTS_PAGE_TITLE
        ),
        'events_seo_description': (
            PAST_EVENTS_PAGE_DESCRIPTION if is_past
            else EVENTS_PAGE_DESCRIPTION
        ),
        'events_canonical_query': '&'.join(query_parts),
    }


def _clean_event_materials(materials):
    """Return display-safe material dicts from Event.materials JSON."""
    clean_materials = []
    if not isinstance(materials, list):
        return clean_materials

    for material in materials:
        if not isinstance(material, dict):
            continue
        title = str(material.get('title') or '').strip()
        url = str(material.get('url') or '').strip()
        material_type = str(material.get('type') or '').strip()
        if not title or not url:
            continue
        try:
            _validate_resource_url(url)
        except ValidationError:
            continue
        clean_materials.append({
            'title': title,
            'url': url,
            'type': material_type,
        })
    return clean_materials


def _event_has_linked_workshop(event):
    try:
        return event.workshop is not None
    except ObjectDoesNotExist:
        return False


def _build_event_relationships(event):
    """Return public parent/program links for an Event detail page.

    The related rows are loaded onto ``event.event_series`` by the detail
    queryset below. Keeping this builder presentation-only means registration
    and tier state cannot affect discovery, and iterating over several Books or
    Sprints never issues one query per row.
    """
    series = event.event_series
    if series is None:
        return []

    relationships = []
    public_occurrences = getattr(
        series, 'public_relationship_occurrences', [],
    )
    if series.is_active and public_occurrences:
        relationships.append({
            'kind': 'event_series',
            'text': f'Event series · {series.name}',
            'url': series.get_absolute_url(),
        })

    for book in getattr(series, 'public_relationship_books', []):
        relationships.append({
            'kind': 'book',
            'text': f'Book Club · {book.title}',
            'url': book.get_absolute_url(),
        })

    for sprint in getattr(series, 'public_relationship_sprints', []):
        relationships.append({
            'kind': 'sprint',
            'text': f'Community Sprint · {sprint.name}',
            'url': sprint.get_absolute_url(),
        })

    return relationships


def _event_recording_player_context(request, event):
    """Offer the protected stream or a sign-in link on the canonical page."""
    if not published_event_has_protected_recording(event):
        return {}
    workshop = getattr(event, 'workshop', None)
    if workshop is not None and workshop.status != 'published':
        return {}
    if not can_watch_event_recording(event, request.user):
        return {'event_recording_needs_login': not request.user.is_authenticated}
    stream = reverse(
        'event_recording_stream',
        kwargs={'event_id': event.pk, 'slug': event.slug},
    )
    return {'event_recording_player_url': request.build_absolute_uri(stream)}


def _build_event_post_resources(event, *, has_access):
    """Structured resources for standalone past event detail pages.

    Linked workshops stay canonical for their recording/material surfaces.
    Upcoming events suppress these post-event resources even when operators
    pre-populate fields before the session.
    """
    if not has_access or not event.is_past or _event_has_linked_workshop(event):
        return {
            'recording_url': '',
            'recording_host': '',
            'materials': [],
            'has_resources': False,
        }

    recording_url = (event.recording_url or '').strip()
    recording_host = ''
    if recording_url:
        try:
            _validate_resource_url(recording_url)
        except ValidationError:
            recording_url = ''
        else:
            recording_host = urlparse(recording_url).netloc

    # Issue #1911: Zoom auto-uploads land on private S3 with no external
    # recording_url. Link the internal access-checked playback endpoint, never
    # the raw recording_s3_url or a presigned URL: the endpoint re-checks
    # access on every request and 302s authorized viewers to a short-lived
    # presigned GetObject URL. The reversed path is relative, so it skips
    # _validate_resource_url (which only accepts http/https).
    if not recording_url and event.recording_s3_url:
        recording_url = reverse(
            'event_recording_stream',
            kwargs={'event_id': event.pk, 'slug': event.slug},
        )
        recording_host = 'Streaming'

    materials = _clean_event_materials(event.materials)
    return {
        'recording_url': recording_url,
        'recording_host': recording_host,
        'materials': materials,
        'has_resources': bool(recording_url or materials),
    }


@cache_anonymous_page()
def events_calendar(request, year=None, month=None):
    """Monthly calendar grid view for events."""
    today = date.today()
    viewer_tz = viewer_timezone(request.user)
    events_display_timezone = str(viewer_tz) if viewer_tz is not None else ''
    if year is None:
        year = today.year
    if month is None:
        month = today.month

    # Bound crawler-visible calendar URLs before constructing any dates.
    if year < today.year - 3 or year > today.year + 2:
        raise Http404

    # Clamp month to valid range
    if month < 1 or month > 12:
        raise Http404

    # Build calendar grid (Monday start)
    cal = cal_module.Calendar(firstweekday=0)
    month_days = cal.monthdayscalendar(year, month)

    # Get events for this month. Issue #863: hide both draft and cancelled
    # occurrences from the public calendar grid and mobile agenda.
    month_start = date(year, month, 1)
    if month == 12:
        month_end = date(year + 1, 1, 1)
    else:
        month_end = date(year, month + 1, 1)

    # Issue #1660: also exclude occurrences of a hidden-visibility series.
    # This is an independent inline query (not routed through
    # ``public_events_queryset``), so the exclusion is duplicated here
    # rather than shared.
    events = Event.objects.filter(
        start_datetime__date__gte=month_start,
        start_datetime__date__lt=month_end,
    ).exclude(
        status__in=HIDDEN_FROM_PUBLIC_STATUSES,
    ).exclude(event_series__visibility='hidden').select_related(
        'event_series', 'workshop',
    ).order_by('start_datetime')

    # Map events to days
    events_by_day = {}
    for event in events:
        day = event.start_datetime.date().day
        events_by_day.setdefault(day, []).append(event)

    # Build grid with events
    weeks = []
    for week in month_days:
        week_data = []
        for day in week:
            if day == 0:
                week_data.append({'day': 0, 'events': [], 'is_today': False})
            else:
                week_data.append({
                    'day': day,
                    'events': events_by_day.get(day, []),
                    'is_today': (
                        day == today.day
                        and month == today.month
                        and year == today.year
                    ),
                })
        weeks.append(week_data)

    # Navigation
    if month == 1:
        prev_year, prev_month = year - 1, 12
    else:
        prev_year, prev_month = year, month - 1
    if month == 12:
        next_year, next_month = year + 1, 1
    else:
        next_year, next_month = year, month + 1

    month_name = cal_module.month_name[month]

    # Build agenda list for mobile: only days with events, sorted
    agenda_days = []
    for day_num in sorted(events_by_day.keys()):
        agenda_days.append({
            'day': day_num,
            'date': date(year, month, day_num),
            'events': events_by_day[day_num],
        })

    context = {
        'weeks': weeks,
        'month_name': month_name,
        'year': year,
        'month': month,
        'prev_year': prev_year,
        'prev_month': prev_month,
        'next_year': next_year,
        'next_month': next_month,
        'today': today,
        'events_list': events,
        'agenda_days': agenda_days,
        'events_display_timezone': events_display_timezone,
        'subscribe_urls': build_subscribe_urls(),
    }
    return render(request, 'events/events_calendar.html', context)


@cache_anonymous_page()
def events_list(request):
    """Luma-style events timeline with an Upcoming/Past toggle.

    Issue #1382: the page defaults to Upcoming ONLY (like Luma). Past events
    render exclusively under ``?filter=past``. Any other ``filter`` value
    (including the legacy ``all``) resolves to Upcoming, so old links keep
    working without showing a combined view. Both surfaces render as a single
    date-grouped timeline (``events/_events_timeline.html``). The Past surface
    lists every public published finished event, supports tag filtering via
    ``?tag=``, and paginates at 20 per page.
    """
    filter_mode = (
        'past'
        if request.GET.get('filter', '').strip().lower() == 'past'
        else 'upcoming'
    )

    selected_tags, invalid_response = resolve_bounded_selected_tags(request)
    if invalid_response is not None:
        return invalid_response
    now = timezone.now()
    user = request.user
    viewer_tz = viewer_timezone(user)
    events_display_timezone = str(viewer_tz) if viewer_tz is not None else ''
    registered_event_ids = set()

    # Issue #578: "Subscribe to all events" affordance. Three options resolved
    # server-side so the template stays free of URL-encoding logic.
    subscribe_urls = build_subscribe_urls()

    page_obj = None
    is_paginated = False
    upcoming_days = []
    upcoming_rows = []
    past_days = []
    all_past_tags = []

    if filter_mode == 'past':
        # Published finished events, whether or not a recording is available.
        # Issue #863: cancelled occurrences are hidden from every public list.
        past_public_qs = past_public_events_queryset(now=now)
        all_past_tags_set = set()
        for tags in past_public_qs.values_list('tags', flat=True):
            if tags:
                all_past_tags_set.update(tags)
        all_past_tags = sorted(all_past_tags_set)

        past_public_qs = (
            past_public_qs
            .annotate(_attendee_count=Count('registrations'))
            .select_related('workshop', 'event_series')
            .order_by('-start_datetime')
        )

        past_filtered = _filter_by_tags(past_public_qs, selected_tags)
        paginator = Paginator(past_filtered, PUBLIC_EVENTS_PER_PAGE)
        page_obj = paginator.get_page(request.GET.get('page'))
        is_paginated = page_obj.has_other_pages()
        past_rows = [{'kind': 'past', 'event': event} for event in page_obj]
        past_days = group_timeline_days(past_rows, viewer_tz)
    else:
        upcoming_timeline = build_public_upcoming_timeline(user, now=now)
        upcoming_rows = upcoming_timeline['upcoming_rows']
        upcoming_days = upcoming_timeline['upcoming_days']
        registered_event_ids = upcoming_timeline['registered_event_ids']
        events_display_timezone = upcoming_timeline['events_display_timezone']

    context = {
        'filter_mode': filter_mode,
        'upcoming_days': upcoming_days,
        'upcoming_rows': upcoming_rows,
        'past_days': past_days,
        'past_events': page_obj,
        'page_obj': page_obj,
        'is_paginated': is_paginated,
        'pagination_query_prefix': _pagination_query_prefix(request),
        'all_past_tags': all_past_tags,
        'selected_tags': selected_tags,
        'current_tag': selected_tags[0] if len(selected_tags) == 1 else '',
        'registered_event_ids': registered_event_ids,
        'events_display_timezone': events_display_timezone,
        'base_path': '/events',
        'subscribe_urls': subscribe_urls,
    }
    context.update(_events_seo_context(filter_mode, selected_tags, page_obj))
    return render(request, 'events/events_list.html', context)


@login_required
def event_join_redirect(request, slug, event_id=None):
    """Redirect registered users to the event join URL, tracking each click.

    Issue #1082: two route shapes reach this view —

    - The id-canonical ``events/<int:event_id>/<slug:slug>/join`` route
      passes ``event_id`` (the lookup key) plus a cosmetic ``slug``. On a
      slug mismatch we 301 to the canonical join URL, mirroring
      ``event_detail`` and ``event_feedback_submit``.
    - The legacy ``events/<slug>/join`` alias passes ``slug`` only and
      looks up by slug (unchanged behavior) so calendar ``.ics`` entries
      and stale emails never 404.

    All downstream behavior (draft 404, registration check, #704 time
    gating, past/no-url unavailable pages, click recording, ``joined_at``
    stamping) is identical regardless of which shape was used.
    """
    if event_id is not None:
        event = get_object_or_404(Event, pk=event_id)
        # Slug is cosmetic on the canonical route — 301 to the canonical
        # join URL on a mismatch, same pattern as event_detail / feedback.
        if slug != event.slug:
            return redirect(
                f'/events/{event.pk}/{event.slug}/join',
                permanent=True,
            )
    else:
        event = get_object_or_404(Event, slug=slug)

    # Draft events return 404 for non-staff users
    if event.status == 'draft' and not request.user.is_staff:
        raise Http404

    # Registrants and members of dated cohorts linked to the event's series
    # (the reminder audience) may join; everyone else goes to the event page.
    if not user_can_join_event(request.user, event):
        # Issue #673: ``event_detail`` is keyed on ``event_id`` + ``slug``
        # now. ``Event.get_absolute_url`` is the single source of truth
        # for the canonical URL shape.
        return redirect(event.get_absolute_url())

    # Past events show an unavailable page. The "Back to event" link there
    # already surfaces the inline recording on /events/<slug>.
    # Gate on the time-derived ``is_past`` so a stale ``status='upcoming'``
    # row whose ``end_datetime`` has passed is also treated as past without
    # waiting for the daily completion task.
    if event.is_past:
        return render(request, 'events/join_unavailable.html', {
            'event': event,
            'reason': 'past',
        })

    # No join URL yet
    if not event.zoom_join_url:
        return render(request, 'events/join_unavailable.html', {
            'event': event,
            'reason': 'no_url',
        })

    # Issue #704: time-gate the redirect to Zoom so a participant landing
    # on the platform Join link well before ``start_datetime`` does not
    # auto-start the Zoom cloud recording. Branches:
    #   - delta > 10 min -> too-early page (HTTP 200)
    #   - 5 min < delta <= 10 min -> live countdown page (HTTP 200)
    #   - delta <= 5 min AND now is still inside the live window -> 302
    #   - now is past the live-window cutoff -> 'past' unavailable page
    # Issue #712: the live window is ``[start, Event.effective_end_datetime]``
    # — ``end_datetime`` when set, otherwise ``start + 1h``. The 1h
    # fallback is shared with ``complete_finished_events``, the .ics
    # export, the calendar deep-link builders, and Studio's default
    # duration so every surface agrees on "this event is over".
    now = timezone.now()
    delta = event.start_datetime - now

    if now > event.effective_end_datetime:
        # Past the live window — treat as a past event even if the cron
        # has not yet flipped ``status`` to ``completed``. This branch
        # is intentionally evaluated against the timestamp only, not
        # ``event.status``, so a stale ``status='upcoming'`` row past
        # its end still blocks here.
        return render(request, 'events/join_unavailable.html', {
            'event': event,
            'reason': 'past',
        })

    if delta > timedelta(minutes=10):
        return render(request, 'events/join_too_early.html', {
            'event': event,
            'event_start_local': format_user_datetime(
                event.start_datetime, request.user,
            ),
        })

    if delta > timedelta(minutes=EVENT_JOIN_WINDOW_MINUTES):
        # Server-rendered initial seconds counts down to ``start - 5 min``.
        # The inline JS ticks the visible timer every 1s; the meta refresh
        # re-evaluates this branch every 30s so the next request 302s
        # once the join window opens.
        join_window = timedelta(minutes=EVENT_JOIN_WINDOW_MINUTES)
        seconds_until_open = max(
            int((delta - join_window).total_seconds()),
            0,
        )
        return render(request, 'events/join_countdown.html', {
            'event': event,
            'event_start_local': format_user_datetime(
                event.start_datetime, request.user,
            ),
            'seconds_until_open': seconds_until_open,
            'minutes_until_open': seconds_until_open // 60,
            'remaining_seconds': seconds_until_open % 60,
        })

    # delta <= 5 min AND now <= end_or_grace_cutoff: record click and
    # redirect to Zoom.
    EventJoinClick.objects.create(event=event, user=request.user)

    # Mirror the join click onto the CRM timeline (issue #853).
    # Defensive — never raises into the redirect path.
    from analytics.activity import record_event_join
    record_event_join(request.user, event)

    # Issue #936: mark this registration as "joined" on the first
    # live-window click. A guarded ``filter(joined_at__isnull=True)``
    # update is a single race-safe statement (first-join-wins): a second
    # click during the window matches zero rows and never overwrites the
    # original timestamp. A cohort member joining without a registration
    # row matches zero rows; their click is still in ``EventJoinClick``.
    # #853's per-user activity timeline reads the canonical
    # ``EventJoinClick`` log, not this field, so the two do not
    # double-instrument the same click.
    EventRegistration.objects.filter(
        event=event, user=request.user, joined_at__isnull=True,
    ).update(joined_at=timezone.now())
    return redirect(event.zoom_join_url)


@ensure_csrf_cookie
def event_detail(request, event_id, slug):
    """Event detail page - always visible to everyone.

    Issue #513: this view sets the ``csrftoken`` cookie for fresh
    anonymous visitors so the email-only registration form rendered in
    ``templates/events/event_detail.html`` can read it via
    ``getCookie('csrftoken')`` and POST successfully. Without this
    decorator the first POST from an anonymous session would return 403.

    Issue #673: lookup is by integer ``event_id`` only — the ``slug``
    segment is cosmetic. When the URL slug does not match the stored
    slug we 301 to the canonical form so external links survive
    rename-by-slug. The 301 (not 302) lets search engines collapse the
    two URLs into one.
    """
    event = get_object_or_404(
        Event.objects.select_related('workshop', 'event_series').prefetch_related(
            Prefetch(
                'event_host_links',
                queryset=EventHost.objects.select_related('host').order_by(
                    'position',
                ),
            ),
            Prefetch(
                'event_series__events',
                queryset=Event.objects.filter(
                    status__in=PUBLIC_EVENT_STATUSES,
                ).only('pk', 'event_series_id'),
                to_attr='public_relationship_occurrences',
            ),
            Prefetch(
                'event_series__books',
                queryset=Book.objects.filter(
                    status__in=PUBLIC_BOOK_RELATIONSHIP_STATUSES,
                ).only('pk', 'event_series_id', 'slug', 'title').order_by(
                    'title', 'pk',
                ),
                to_attr='public_relationship_books',
            ),
            Prefetch(
                'event_series__sprints',
                queryset=Sprint.objects.filter(
                    status__in=PUBLIC_SPRINT_RELATIONSHIP_STATUSES,
                ).only('pk', 'event_series_id', 'slug', 'name').order_by(
                    'name', 'pk',
                ),
                to_attr='public_relationship_sprints',
            ),
        ),
        pk=event_id,
    )

    # Issue #1508: legacy/spoofed ``?registered=`` / ``?account_created=``
    # URLs 302 (not 301) to the canonical event URL with those params
    # stripped. Do this before the slug 301 so a leaking bookmark is
    # not cached as a permanent redirect, and never copy the stripped
    # values into session.
    if confirmation_query_params_present(request):
        return redirect(
            canonical_event_url_without_confirmation_params(
                event, request.GET,
            ),
        )

    # Issue #673: redirect to canonical when the cosmetic slug doesn't
    # match the stored slug. The check runs BEFORE the draft gate so a
    # stale share-on-X link with the old slug still redirects rather
    # than 404s; the draft visibility check then applies on the
    # canonical URL.
    if slug != event.slug:
        return redirect(event.get_absolute_url(), permanent=True)

    # Draft events should not be publicly visible.
    if event.status == 'draft' and not request.user.is_staff:
        raise Http404

    # Issue #881: a retired duplicate event (cancelled AND unpublished by the
    # merge tool) 404s for visitors so the stale duplicate detail page
    # disappears, not just its listing entry. A legitimately cancelled event
    # that is still published keeps its detail page (the "X people attended"
    # social-proof surface, issue #863), so we gate on the retire signature
    # (cancelled + unpublished) rather than cancelled alone. Staff keep access
    # so they can manage retired rows.
    if (
        event.status == 'cancelled'
        and not event.published
        and not request.user.is_staff
    ):
        raise Http404

    # Issue #1660: a hidden-series occurrence 404s for anyone not staff or
    # entitled (enrolled in a linked Cohort/Sprint). Hidden means hidden
    # from discovery for everyone, but the page itself stays reachable to
    # the exact audience the series was built for.
    if (
        event.event_series_id is not None
        and event.event_series.is_hidden
        and not is_entitled_for_series(request.user, event.event_series)
    ):
        raise Http404

    user = request.user

    # Issue #572: external events bypass the in-app registration flow
    # entirely. The detail page renders an outbound Join card instead
    # of the registration card, ignoring ``required_level`` for access
    # control (the third-party platform handles access on their side).
    is_external = event.is_external

    # Check access for registration gating
    has_access = can_access(user, event)

    # Check if user is registered.
    #
    # Issue #1077: the event page must be series-aware. A viewer holding a
    # standing ``SeriesRegistration`` for the series this occurrence belongs
    # to is "effectively registered" even when they have no per-occurrence
    # ``EventRegistration`` row (the two legitimately diverge — see the
    # issue). We resolve both flags here, mirroring ``event_series_public``,
    # and pass an explicit ``registration_source`` so the template does not
    # re-derive it.
    #
    # ``is_registered`` keeps its meaning: the per-occurrence flag. The
    # template's registered block keys on ``is_effectively_registered``
    # instead, while still consulting ``registration_source`` to decide
    # which cancel control to render.
    is_registered = False
    is_series_registered = False
    is_series_opted_out = False
    if user.is_authenticated:
        is_registered = EventRegistration.objects.filter(
            event=event, user=user,
        ).exists()
        if event.event_series_id is not None:
            is_series_registered = SeriesRegistration.objects.filter(
                series_id=event.event_series_id, user=user,
            ).exists()
            if is_series_registered:
                # Issue #1460: a deliberate per-session cancel. The standing
                # flag still stands for the rest of the series, but THIS
                # session must offer registration again.
                is_series_opted_out = SeriesOccurrenceOptOut.objects.filter(
                    event=event, user=user,
                ).exists()

    # A per-occurrence row wins over the standing series flag so the
    # per-occurrence "Cancel registration" button stays available when both
    # exist (matches the dedupe precedent in ``notify_reschedule`` /
    # ``notify_cancellation``).
    if is_registered:
        registration_source = 'event'
    elif is_series_registered and not is_series_opted_out:
        registration_source = 'series'
    else:
        registration_source = 'none'
    is_effectively_registered = registration_source != 'none'

    # Issue #1460: session counts for the series-scoped registration copy.
    # Computed once here so the template never does arithmetic:
    #   M = every eligible upcoming session of the series (all tiers)
    #   N = the subset this viewer can access (includes this session)
    #   K = M - N, the gated remainder, named by the highest tier needed.
    #   R = the sessions this viewer is actually registered for.
    series_session_total = 0
    series_session_accessible = 0
    series_session_locked = 0
    series_session_registered = 0
    series_locked_tier_name = ''
    if event.event_series_id is not None and event.is_upcoming:
        occurrences = _eligible_occurrences(event.event_series)
        series_session_total = len(occurrences)
        locked_levels = []
        for occurrence in occurrences:
            if can_access(user, occurrence):
                series_session_accessible += 1
            else:
                locked_levels.append(occurrence.required_level)
        series_session_locked = len(locked_levels)
        if locked_levels:
            series_locked_tier_name = get_required_tier_name(
                max(locked_levels),
            )
        # R counts real ``EventRegistration`` rows, so a gated sibling or a
        # session the member deliberately cancelled is never claimed as
        # registered. The only addition is THIS session when the standing
        # flag alone covers it (``registration_source == 'series'``), which
        # is exactly what the card above it is telling the member.
        if user.is_authenticated and occurrences:
            registered_ids = set(
                EventRegistration.objects.filter(
                    user=user, event__in=occurrences,
                ).values_list('event_id', flat=True)
            )
            series_session_registered = len(registered_ids)
            if (
                registration_source == 'series'
                and event.id not in registered_ids
            ):
                series_session_registered += 1

    # "You're registered for ALL sessions" is only true when the standing
    # flag exists AND every eligible session is both accessible and really
    # registered. Anything less renders the "{R} of {M}" copy, and the
    # explainer line follows the same switch so the card cannot contradict
    # itself (issue #1460, tester finding on the first review round).
    series_fully_registered = (
        is_series_registered
        and series_session_total > 0
        and series_session_registered == series_session_total
        and series_session_accessible == series_session_total
    )

    # A pre-#1460 signup (per-occurrence row, no standing flag) is offered
    # the rest of the series rather than being stuck on one session.
    show_register_rest_of_series = (
        registration_source == 'event'
        and event.event_series_id is not None
        and not is_series_registered
    )

    # Build gating context for the upcoming-event registration CTA. The
    # event detail page is announcement-only (issue #426) — recording
    # playback and its paywall live on the linked Workshop, so we always
    # use the 'event' gating copy here.
    gating = build_gating_context(user, event, 'event')

    # Determine if we should show the join link.
    # Issue #713: gate on time-derived ``is_upcoming`` so a stale
    # ``status='upcoming'`` row whose end has passed no longer offers
    # the join link.
    show_join_link = (
        is_effectively_registered
        and event.can_show_zoom_link()
        and event.is_upcoming
    )

    # Determine required tier name for CTA
    required_tier_name = get_required_tier_name(event.required_level)

    # Issue #1508: anonymous confirmation is a session flash bound to
    # event_id + user_id, set only on HTTP 201 from anonymous register.
    # Display email comes from the User / EventRegistration row, never
    # from GET. Issue #572: external events never offer in-app
    # registration, so the confirmation block stays suppressed.
    anon_registered_email, anon_registered_account_created = (
        resolve_anon_registration_confirmation(request, event)
    )

    # Issue #679: feedback surface — only meaningful once the event has
    # ended. The public aggregate counts only rated entries (rating IS
    # NOT NULL); comment-only rows don't move the rating average.
    # Issue #713: gate on the model's time-derived ``is_past`` so the
    # feedback form opens automatically once the effective end passes,
    # without a cron run.
    event_is_past = event.is_past
    feedback_qs = event.feedback.all()
    feedback_aggregate = feedback_qs.aggregate(avg=Avg('rating'))
    feedback_avg = feedback_aggregate['avg']
    if feedback_avg is not None:
        feedback_avg = round(feedback_avg, 1)
    feedback_count = feedback_qs.filter(rating__isnull=False).count()
    user_feedback = None
    if user.is_authenticated:
        user_feedback = feedback_qs.filter(user=user).first()
    can_submit_feedback = is_effectively_registered and event_is_past
    feedback_thanks = request.GET.get('feedback') == 'thanks'
    # Issue #1137: only render the wrapping feedback card when at least one
    # inner block will appear — otherwise a past event with zero ratings,
    # viewed by an anonymous/non-attendee visitor, leaves an empty bordered
    # "Feedback" card. Computed here (not in the template) because Django's
    # ``{% if %}`` has no parentheses: the naive
    # ``event_is_past and can_submit_feedback or feedback_count >= 1``
    # mis-parses and leaks the count clause outside the past-event gate.
    # ``can_submit_feedback`` already implies ``event_is_past``.
    show_feedback_section = event_is_past and (
        can_submit_feedback or feedback_count >= 1
    )
    post_event_resources = _build_event_post_resources(
        event,
        has_access=has_access,
    )
    source_articles = []
    if event.published and event.status in PUBLIC_EVENT_STATUSES:
        source_articles = list(
            event.source_articles.filter(
                published=True,
                page_type='blog',
            ).order_by('-date', 'pk')
        )
    show_no_recording_closure = (
        event.is_past
        and not event.has_recording
        and not event.has_recap
        and not _event_has_linked_workshop(event)
    )

    context = {
        'event': event,
        # Issue #1390: public navigation derived only from the existing parent
        # series and its filtered reverse Book/Sprint relationships.
        'event_relationships': _build_event_relationships(event),
        'event_time_display': build_event_time_display(event, user),
        'has_access': has_access,
        'is_registered': is_registered,
        # Issue #1077: series-aware registration state. The template's
        # registered block keys on ``is_effectively_registered``; it then
        # consults ``registration_source`` ('event' / 'series' / 'none') to
        # pick the heading copy and which cancel control to render.
        'is_series_registered': is_series_registered,
        'is_effectively_registered': is_effectively_registered,
        'registration_source': registration_source,
        # Issue #1460: whole-series registration is the default scope, so
        # the card needs the session counts, the gated remainder and its
        # tier name, and the "rest of the series" offer for legacy
        # single-session signups.
        'is_series_opted_out': is_series_opted_out,
        'series_session_total': series_session_total,
        'series_session_accessible': series_session_accessible,
        'series_session_locked': series_session_locked,
        'series_session_registered': series_session_registered,
        'series_fully_registered': series_fully_registered,
        'series_locked_tier_name': series_locked_tier_name,
        'show_register_rest_of_series': show_register_rest_of_series,
        'show_event_location': should_display_event_location(event),
        'show_zoom_link': show_join_link,
        'required_tier_name': required_tier_name,
        # Issue #484: ordered list of speakers/instructors for the
        # detail-page header. Pre-computed so the template can branch on
        # presence without re-querying the through-model.
        'event_instructors': event.ordered_instructors,
        'event_hosts': event.ordered_hosts,
        # Issue #484: surface a download URL for the .ics file so
        # registered users can re-add the event to their calendar
        # independent of email delivery. Issue #673: the .ics download
        # route still keys by slug (slug-keyed sibling routes were
        # intentionally left unchanged), so build the URL from
        # ``event.slug`` here rather than the new id+slug helper.
        'event_ics_url': f'/events/{event.slug}/calendar.ics',
        # Issue #513: post-registration confirmation copy for the
        # anonymous email-only flow.
        'anon_registered_email': anon_registered_email,
        'anon_registered_account_created': anon_registered_account_created,
        # Issue #572: pre-computed branch flag the template uses to swap
        # the registration card for the external Join card.
        'is_external_event': is_external,
        # Issue #679: post-event feedback surface. ``event_is_past`` is
        # the template-side gate for both the aggregate badge and the
        # form. ``user_feedback`` pre-populates the form on subsequent
        # visits; the submit-button label flips to "Update feedback"
        # when this is non-null.
        'event_is_past': event_is_past,
        'feedback_avg': feedback_avg,
        'feedback_count': feedback_count,
        'user_feedback': user_feedback,
        'can_submit_feedback': can_submit_feedback,
        'feedback_thanks': feedback_thanks,
        # Issue #1137: gate the wrapping feedback card on this pre-computed
        # boolean so the empty-card case never renders.
        'show_feedback_section': show_feedback_section,
        # Issue #1037: structured post-event resource links for standalone
        # completed events. No description scraping, no inline playback UI.
        'post_event_resources': post_event_resources,
        # Issue #1232: this is based on the event's real recording metadata,
        # not viewer-visible resources, so tier gating cannot produce a false
        # "No recording" message. Recaps and Workshop handoffs stay canonical.
        'show_no_recording_closure': show_no_recording_closure,
        'source_articles': source_articles,
        'related_content': (
            build_related_content_rail(event)
            if event.published and event.status not in HIDDEN_FROM_PUBLIC_STATUSES
            else None
        ),
        'freestyle_evidence': (
            build_freestyle_evidence(event)
            if event.is_upcoming and gating.get('gated_reason') == 'insufficient_tier'
            else []
        ),
    }
    context.update(gating)
    context.update(_event_recording_player_context(request, event))
    return render(request, 'events/event_detail.html', context)


@login_required
@require_POST
def event_feedback_submit(request, event_id, slug):
    """Accept a post-event feedback submission from a registered attendee.

    Issue #679. Gating (all rejections return ``HttpResponseForbidden``
    with a clear message; no row is created):

    - ``@login_required``: anonymous → redirect to login.
    - Registered for the event: a non-attendee gets 403.
    - ``event.end_datetime <= now``: submitting before the event ends
      gets 403 ("Feedback opens after the event ends").

    On valid POST, ``update_or_create`` overwrites any existing row for
    this (event, user) pair and redirects back to
    ``event.get_absolute_url() + '?feedback=thanks'`` so the detail
    template can render the confirmation block.

    The URL is registered BEFORE the canonical
    ``events/<int:event_id>/<slug:slug>`` route so the literal
    ``feedback`` segment is not swallowed (same pattern as
    ``events/<slug>/join``).
    """
    event = get_object_or_404(Event, pk=event_id)

    # Slug mismatch redirects to the canonical URL — same pattern as
    # event_detail. We redirect to the canonical feedback URL so the
    # subsequent POST goes through cleanly; in practice templates and
    # external callers should always mint the canonical form.
    if slug != event.slug:
        return redirect(
            f'/events/{event.pk}/{event.slug}/feedback',
            permanent=True,
        )

    # Issue #1077: feedback eligibility mirrors the detail page's combined
    # "effectively registered" flag — a series-registered attendee with no
    # per-occurrence row is a valid feedback author too, otherwise the form
    # shown by ``can_submit_feedback`` would 403 on submit.
    is_registered = EventRegistration.objects.filter(
        event=event, user=request.user,
    ).exists()
    if not is_registered and event.event_series_id is not None:
        is_registered = SeriesRegistration.objects.filter(
            series_id=event.event_series_id, user=request.user,
        ).exists()
    if not is_registered:
        return HttpResponseForbidden(
            'Only registered attendees can leave feedback.'
        )

    if event.end_datetime is None or event.end_datetime > timezone.now():
        return HttpResponseForbidden(
            'Feedback opens after the event ends.'
        )

    rating_raw = (request.POST.get('rating') or '').strip()
    comment = (request.POST.get('comment') or '').strip()
    would_change = (request.POST.get('would_change') or '').strip()

    rating = None
    if rating_raw:
        try:
            rating = int(rating_raw)
        except (TypeError, ValueError):
            return HttpResponseForbidden('Rating must be a number 1-5.')
        if rating < 1 or rating > 5:
            return HttpResponseForbidden('Rating must be between 1 and 5.')

    if rating is None and not comment and not would_change:
        return HttpResponseForbidden(
            'Please leave a rating or a comment.'
        )

    EventFeedback.objects.update_or_create(
        event=event,
        user=request.user,
        defaults={
            'rating': rating,
            'comment': comment,
            'would_change': would_change,
        },
    )
    return redirect(f'{event.get_absolute_url()}?feedback=thanks')


@cache_anonymous_page()
def event_recap(request, event_id, slug):
    """Public recap page for a single event.

    Issue #1458. The recap body used to render inline on the event detail
    page (#393); it now lives at its own ``/events/<id>/<slug>/recap`` URL
    so a recap never has to become an article and Studio-origin events
    (book club, sprint calls) can have notes at all.

    Gates mirror ``event_detail``, in this order:

    1. Cosmetic slug mismatch -> 301 to the canonical recap URL.
    2. Draft, unpublished, or cancelled events -> 404 for non-staff.
    3. No recap body at all -> 404.
    4. Recap body present but the event has not happened yet: staff get a
       preview with a "not visible to members yet" notice; everyone else
       is 302'd to the event detail page — the event exists and its page
       is the useful destination, so no dead end and no early leak.

    Access: public, no tier gate — parity with the previously ungated
    inline recap. Recording playback keeps its own gate on the
    event/workshop surfaces; this page never links a raw stream URL.
    """
    event = get_object_or_404(
        Event.objects.select_related('workshop', 'event_series'),
        pk=event_id,
    )

    if slug != event.slug:
        canonical = event.get_recap_url()
        if canonical:
            return redirect(canonical, permanent=True)
        # No recap body: fall through to the no-recap handling below on
        # the canonical id so we never mint an empty redirect target.
        raise Http404

    if event.status == 'draft' and not request.user.is_staff:
        raise Http404

    # Recap-ready delivery links only to a recap that an anonymous visitor can
    # actually open. Keep unpublished event rows available to staff preview,
    # but do not let the canonical public recap route leak their contents.
    if not event.published and not request.user.is_staff:
        raise Http404

    if event.status == 'cancelled' and not request.user.is_staff:
        raise Http404

    # Issue #1660: hidden-series recap 404s for anyone not staff or
    # entitled. Keep ``published=True`` untouched for hidden-series
    # events — ``published`` is never repurposed for hiding.
    if (
        event.event_series_id is not None
        and event.event_series.is_hidden
        and not is_entitled_for_series(request.user, event.event_series)
    ):
        raise Http404

    if not event.has_recap:
        raise Http404

    is_unpublished_preview = False
    if not event.is_past:
        if not request.user.is_staff:
            return redirect(event.get_absolute_url())
        is_unpublished_preview = True

    return render(request, 'events/event_recap.html', {
        'event': event,
        'event_time_display': build_event_time_display(event, request.user),
        # Staff-only "not visible to members yet" notice for the
        # pre-publication preview.
        'is_unpublished_preview': is_unpublished_preview,
    })


def event_recap_legacy(request, slug):
    """Permanent redirect for the slug-only ``/events/<slug>/recap`` URL.

    Issue #1458, mirroring the ``event_join_legacy`` precedent: stale
    recap links in old emails and external posts must land somewhere
    useful instead of 404ing. Redirects to the canonical recap URL when
    the event has a recap, otherwise to the event detail page. Only an
    unknown slug still 404s.
    """
    event = get_object_or_404(Event, slug=slug)
    target = event.get_recap_url() or event.get_absolute_url()
    return redirect(target, permanent=True)


def event_detail_no_slug_redirect(request, event_id):
    """Permanent redirect from ``/events/<id>`` to the canonical id+slug URL.

    Issue #673: a share-on-X link without the cosmetic slug segment
    (``/events/42`` or ``/events/42/``) still resolves to the canonical
    ``/events/42/<slug>`` form. The redirect is a 301 so search engines
    collapse the two URLs into one and crawlers don't re-fetch the bare
    id route.

    A draft event is treated the same as any other event here — the
    redirect itself does not gate on visibility, the canonical detail
    view does. This matches the slug-mismatch redirect inside
    ``event_detail`` so the two id-routes have a consistent shape.
    """
    event = get_object_or_404(Event, pk=event_id)
    return redirect(event.get_absolute_url(), permanent=True)


@ensure_csrf_cookie
def event_series_public(request, series_id, slug):
    """Public series index page.

    Issue #564 (renamed from ``event_group_public`` in #575). Shows the
    series' metadata and every published member event. Anonymous visitors
    see the page; per-event tier gating happens on the individual event
    detail / registration as today.

    Issue #1035: ``series_id`` is the lookup key and ``slug`` is cosmetic.
    Stale shared links with the right id 301 to the current id+slug URL.

    Issue #857: sets the ``csrftoken`` cookie so the inline series-register
    fetch can POST with a valid token, and surfaces per-occurrence
    registration state plus the standing series-registration flag.

    Draft and cancelled occurrences (issue #863) are hidden from anonymous
    and non-staff visitors. Staff see every member event so the page is
    useful for previewing a series and managing cancelled occurrences.
    """
    series = get_object_or_404(EventSeries, pk=series_id)
    if slug != series.slug:
        return redirect(series.get_absolute_url(), permanent=True)

    # Issue #858: an empty / hidden series 404s for the public so visitors
    # never land on a "no published events yet" placeholder or a series the
    # staff explicitly hid (``is_active=False``). Staff bypass this so they
    # can preview a series before publishing. The rule lives once on the
    # model (``is_publicly_visible``) so the view and tests share it.
    if not request.user.is_staff and not series.is_publicly_visible():
        raise Http404('Series is not publicly visible.')

    # Issue #1660: a hidden series 404s for anyone not staff or entitled
    # (enrolled in a linked Cohort/Sprint) — a stricter guard than
    # ``is_active=False``, which only staff bypass above.
    if series.is_hidden and not is_entitled_for_series(request.user, series):
        raise Http404('Series is not publicly visible.')
    # Issue #668: annotate Count('registrations') so the attendee-count
    # chip on every card resolves from the SELECT, not from N follow-up
    # `COUNT(*)` queries. The template reads `event.attendee_count`,
    # which prefers the annotation when set.
    # Issue #957: display occurrences in chronological order. ``series_position``
    # is a 1-indexed position recomputed only on create/reactivate/rename, so a
    # series rebuilt across multiple batches can carry stale positions that no
    # longer match date order. Sorting by ``start_datetime`` (ties by ``id``)
    # makes the page correct regardless of any position drift.
    events = list(
        series.events.annotate(
            _attendee_count=Count('registrations'),
        ).order_by('start_datetime', 'id')
    )
    if not request.user.is_staff:
        # Issue #863: hide both draft and cancelled occurrences from
        # anonymous / non-staff visitors. Staff keep the full list so they
        # can manage cancelled occurrences.
        events = [
            e for e in events
            if e.status not in HIDDEN_FROM_PUBLIC_STATUSES
        ]

    user = request.user

    # Show the timezone once above the occurrence list instead of repeating it
    # after every timestamp. Signed-in preferences take precedence; anonymous
    # visitors see the series' authored timezone.
    if user.is_authenticated and is_valid_timezone(user.preferred_timezone):
        series_display_timezone = user.preferred_timezone
    elif user.is_authenticated:
        series_display_timezone = 'UTC'
    elif is_valid_timezone(series.timezone):
        series_display_timezone = series.timezone
    else:
        series_display_timezone = 'UTC'

    # Issue #857: per-occurrence registration state and the standing
    # series-registration flag drive the register UI on this page.
    is_series_registered = False
    registered_event_ids = set()
    if user.is_authenticated:
        is_series_registered = SeriesRegistration.objects.filter(
            series=series, user=user,
        ).exists()
        registered_event_ids = set(
            EventRegistration.objects.filter(
                user=user, event__in=events,
            ).values_list('event_id', flat=True)
        )

    # Annotate each occurrence with the state the template renders:
    # ``registered`` / ``register`` / ``past`` / ``no_access``.
    for event in events:
        if event.is_past:
            event.user_reg_state = 'past'
        elif user.is_authenticated and event.id in registered_event_ids:
            event.user_reg_state = 'registered'
        elif user.is_authenticated and not can_access(user, event):
            event.user_reg_state = 'no_access'
        else:
            event.user_reg_state = 'register'

    # ``upcoming_registrable`` is what the "Register for all upcoming
    # sessions" button actually enrolls into — future, non-cancelled,
    # non-draft, accessible, not-already-registered occurrences. We use it
    # to decide whether the primary button is meaningful at all.
    has_upcoming_to_register = any(
        e.user_reg_state == 'register' for e in events
    )

    # Issue #857: surface partial-tier context on GET by counting
    # tier-locked upcoming occurrences for authenticated users so the
    # page can show the upgrade nudge alongside the register button.
    upcoming_count = sum(
        1 for e in events
        if not e.is_past and e.status not in ('draft', 'cancelled')
    )
    tier_locked_count = sum(
        1 for e in events if e.user_reg_state == 'no_access'
    )
    has_tier_locked = tier_locked_count > 0
    # Issue #1460 (D10): the note names the tier that unlocks the
    # highest-gated session, matching the event-page copy.
    tier_locked_tier_name = ''
    if has_tier_locked:
        tier_locked_tier_name = get_required_tier_name(max(
            e.required_level for e in events
            if e.user_reg_state == 'no_access'
        ))

    # Issue #1772: resolve one linked book for the series -> book
    # cross-link. ``cancelled`` never surfaces; ``draft`` surfaces only in
    # staff preview (mirroring ``book_detail`` in ``bookclub/views.py``).
    # First in ``Book`` default ordering (``-start_date``, ``-created_at``)
    # so multi-book links resolve deterministically. A single ``.first()``
    # query; ``None`` when no visible book exists.
    book_qs = series.books.exclude(status=BOOK_STATUS_CANCELLED)
    if not request.user.is_staff:
        book_qs = book_qs.exclude(status=BOOK_STATUS_DRAFT)
    book = book_qs.first()

    return render(request, 'events/event_series.html', {
        'series': series,
        'events': events,
        'book': book,
        'series_display_timezone': series_display_timezone,
        'is_series_registered': is_series_registered,
        'has_upcoming_to_register': has_upcoming_to_register,
        'upcoming_count': upcoming_count,
        'tier_locked_count': tier_locked_count,
        'has_tier_locked': has_tier_locked,
        'tier_locked_tier_name': tier_locked_tier_name,
        'series_register_url': f'/api/events/series/{series.slug}/register',
        # Login redirect target for anonymous visitors clicking register.
        'login_next': series.get_absolute_url(),
        'pricing_url': '/membership',
    })


def event_series_no_slug_redirect(request, series_id):
    """Permanent redirect from ``/events/series/<id>`` to id+slug URL."""
    series = get_object_or_404(EventSeries, pk=series_id)
    return redirect(series.get_absolute_url(), permanent=True)


def _resolve_cancel_state(slug, token):
    """Decode the token and load the registration row.

    Returns a tuple ``(state, context)`` where ``state`` is one of
    ``"confirm"``, ``"invalid"``, ``"expired"``, ``"already_cancelled"``,
    or ``"event_finished"`` and ``context`` is a dict of template
    variables. The view layer wraps the result in either the confirm or
    the result template.

    The same logic backs both the GET confirmation page and the POST
    action so the user sees consistent messaging across the two-step
    flow.

    Issue #673: the ``slug`` argument is the URL path segment, which
    still keys the slug-only cancel-registration sibling route. The
    cosmetic ``event_url`` we render in error states points to the
    canonical id+slug URL when we can resolve the event, and falls back
    to the events list when we can't (no id available).
    """
    # Fallback used by error branches that don't have an Event in
    # scope. ``/events`` is the public list and is always safe to
    # offer.
    event_url = '/events'

    if not token:
        return 'invalid', {
            'message': 'This cancellation link is incomplete.',
            'event_url': event_url,
        }

    try:
        payload = decode_cancel_token(token)
    except CancelTokenExpired:
        return 'expired', {
            'message': (
                'This cancellation link has expired. Open the event '
                'page to manage your registration.'
            ),
            'event_url': event_url,
        }
    except CancelTokenInvalid:
        return 'invalid', {
            'message': 'This cancellation link is invalid.',
            'event_url': event_url,
        }

    try:
        event = Event.objects.get(slug=slug)
    except Event.DoesNotExist:
        return 'invalid', {
            'message': 'This cancellation link is invalid.',
            'event_url': event_url,
        }

    # Once we have the event, switch to the canonical id+slug URL so
    # the user lands on the new route if they click through.
    event_url = event.get_absolute_url()

    if payload['event_id'] != event.pk:
        return 'invalid', {
            'message': 'This cancellation link is invalid.',
            'event_url': event_url,
        }

    registration = EventRegistration.objects.filter(
        pk=payload['registration_id'],
        event_id=payload['event_id'],
        user_id=payload['user_id'],
    ).first()

    if registration is None:
        return 'already_cancelled', {
            'event': event,
            'event_url': event_url,
            'message': "You're not registered for this event. No action needed.",
        }

    # The current host registration is operational lifecycle state. Letting
    # its attendee cancellation token delete it would silently disable all
    # later reschedule/cancellation delivery while host_email still claims
    # the user is responsible. Reassignment in Studio/API is the explicit
    # revocation path; ordinary/former hosts remain free to cancel.
    from events.services.host_registration import is_host_registration
    if is_host_registration(registration):
        return 'invalid', {
            'event': event,
            'event_url': event_url,
            'message': (
                'The current host registration cannot be cancelled. '
                'Ask an operator to reassign the event host first.'
            ),
        }

    # Issue #713: gate on the time-derived ``is_upcoming`` so a stale
    # ``status='upcoming'`` row whose end has passed lands on the
    # "already started or finished" branch even before the daily cron.
    if not event.is_upcoming:
        return 'event_finished', {
            'event': event,
            'event_url': event_url,
            'registration': registration,
            'message': (
                'This event has already started or finished. '
                'Cancellation is no longer available.'
            ),
        }

    return 'confirm', {
        'event': event,
        'event_url': event_url,
        'registration': registration,
        # Issue #666: render in the registered user's preferred timezone.
        # The visitor here is anonymous (token-authorized) so we look the
        # user up off the registration, NOT ``request.user``.
        'event_datetime': format_user_datetime(
            event.start_datetime, registration.user,
        ),
    }


def cancel_registration_page(request, slug):
    """Render the cancel-registration confirmation page (GET).

    The signed token in the URL is the authorization, so the user does
    NOT need to be signed in. A two-step GET-then-POST flow defeats
    email-prefetch auto-cancellation: the GET is read-only and only
    renders the form; the POST (issued by the visible button) performs
    the actual cancellation.
    """
    token = request.GET.get('token', '')
    state, ctx = _resolve_cancel_state(slug, token)
    ctx['state'] = state
    if state == 'confirm':
        ctx['action_url'] = (
            f'/api/events/{slug}/cancel-registration?token={token}'
        )
    return render(request, 'events/cancel_registration_confirm.html', ctx)


def event_calendar_ics(request, slug):
    """Return the ``.ics`` calendar invite for an event as a downloadable file.

    Issue #484: registered users get a calendar invite by email, but email
    delivery can fail or be filtered. Exposing a stable download URL on the
    event detail page lets the user add the event to their calendar without
    relying on email at all.

    The endpoint is public for non-draft events. The .ics file contains the
    title, start/end time, description, and the join URL — all the same
    information that already shows on the public detail page.
    """
    event = get_object_or_404(Event, slug=slug)
    if event.status == 'draft' and not request.user.is_staff:
        raise Http404

    ics_bytes = generate_ics(event)
    response = HttpResponse(ics_bytes, content_type='text/calendar; charset=utf-8')
    response['Content-Disposition'] = (
        f'attachment; filename="{event.slug}.ics"'
    )
    return response


def _format_http_date(dt):
    """Format ``dt`` as an RFC 7231 IMF-fixdate string (UTC, GMT suffix).

    Django ships ``http_date`` which expects an epoch float; we keep the
    datetime native to avoid a tz conversion round-trip and to make the
    output deterministic across Python versions.
    """
    from django.utils.http import http_date
    return http_date(dt.timestamp())


def _build_feed_etag(ics_bytes):
    """Build a strong ETag from the final anonymous-authorized feed bytes."""
    digest = hashlib.sha256(ics_bytes).hexdigest()
    return f'"feed-{digest}"'


def _etag_opaque_value(etag):
    """Return the opaque tag for weak comparison, or ``None`` if invalid."""
    candidate = etag.strip()
    if candidate.startswith('W/'):
        candidate = candidate[2:].strip()
    if len(candidate) < 2 or not (
        candidate.startswith('"') and candidate.endswith('"')
    ):
        return None
    return candidate[1:-1]


def _if_none_match_matches(header_value, current_etag):
    """Apply RFC weak comparison for an If-None-Match header."""
    if header_value.strip() == '*':
        return True
    current = _etag_opaque_value(current_etag)
    return any(
        _etag_opaque_value(candidate) == current
        for candidate in header_value.split(',')
    )


def events_calendar_feed(request):
    """Return the subscribable platform-wide events feed.

    Issues #578 / #726. Includes published, non-draft, non-cancelled
    events from the last 30 days through all future, at every tier
    level. Subscribers (Apple Calendar, Google Calendar, Outlook)
    refresh on their own polling cycle; we set short cache headers
    and honor content ``If-None-Match`` validators so a CDN in front can
    serve exact 304s when nothing has changed. ``If-Modified-Since`` alone
    is conservatively answered with 200 because timestamps cannot identify
    membership removals without retaining private/excluded row history.

    No login required. Tier-gated events (``required_level > 0``)
    appear in the feed with a ``[Members only]`` ``SUMMARY`` prefix
    and a stub ``DESCRIPTION`` (title + members-only sentence +
    detail URL) so visibility is preserved without leaking gated
    bodies into the anonymous feed. A signed-token per-user feed
    for full gated descriptions is a deferred follow-up.
    """
    now = timezone.now()
    events_qs = feed_events_queryset(now=now)
    events = list(events_qs)
    # Render before conditional handling. This intentionally trades the old
    # cheap 304 path for content-correct identity across membership removals
    # and same-count replacements. Feed work remains linear in feed size and
    # performs no subscriber fan-out or provider call.
    ics_bytes = generate_feed_ics(events)
    etag = _build_feed_etag(ics_bytes)
    last_modified = (
        max(event.updated_at for event in events)
        if events
        else datetime(1970, 1, 1, tzinfo=dt_timezone.utc)
    )

    # Honor conditional requests. ``If-None-Match`` takes precedence
    # over ``If-Modified-Since`` per RFC 7232.
    if_none_match = request.META.get('HTTP_IF_NONE_MATCH', '').strip()
    if if_none_match:
        if _if_none_match_matches(if_none_match, etag):
            not_modified = HttpResponse(status=304)
            not_modified['ETag'] = etag
            not_modified['Last-Modified'] = _format_http_date(last_modified)
            not_modified['Cache-Control'] = 'public, max-age=300'
            return not_modified
        # RFC 7232: If-Modified-Since MUST be ignored whenever
        # If-None-Match is present, even when its tag does not match.

    # Deliberately do not issue an IMS-only 304. A timestamp derived from
    # currently included rows cannot distinguish cancellation, unpublish,
    # same-count replacement, or passive window expiry without persistent
    # revision history. Aggregating excluded rows would also expose private
    # draft/edit timing through this anonymous endpoint. RFC 7232 permits a
    # server to ignore If-Modified-Since and return the full 200 response;
    # exact conditional caching remains available through the content ETag.

    response = HttpResponse(
        ics_bytes, content_type='text/calendar; charset=utf-8',
    )
    # Inline filename hint — subscriber clients fetch this URL on
    # their own schedule, never as a download. ``inline`` keeps
    # browsers from prompting "Save as".
    response['Content-Disposition'] = (
        'inline; filename="ai-shipping-labs.ics"'
    )
    response['Cache-Control'] = 'public, max-age=300'
    response['Last-Modified'] = _format_http_date(last_modified)
    response['ETag'] = etag
    return response
