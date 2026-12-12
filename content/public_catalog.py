"""Adapt AI Shipping Labs' published course and event records to the catalog."""

from decimal import Decimal
from functools import partial

from community_base.catalog.schema import CatalogEntry, CatalogPrice
from community_base.catalog.views import Catalog, catalog_urlpatterns
from django.utils import timezone

from content.access import LEVEL_OPEN, LEVEL_REGISTERED
from content.models import Cohort, Course
from content.models.course import ACCESS_MODE_ENTITLEMENT, ACCESS_MODE_TIER
from content.services.course_schedule import next_open_cohort
from events.models.event import PUBLIC_EVENT_STATUSES
from events.services.public_copy import strip_internal_description_notes
from events.services.time_windows import public_events_queryset, upcoming_events_queryset
from payments.models import Tier

_FREE = CatalogPrice(Decimal(0))


def _membership_prices():
    prices = {}
    for tier in Tier.objects.all():
        if tier.price_eur_year is not None:
            prices[tier.level] = CatalogPrice(Decimal(tier.price_eur_year), 'EUR', 'year')
        elif tier.price_eur_month is not None:
            prices[tier.level] = CatalogPrice(Decimal(tier.price_eur_month), 'EUR', 'month')
    return prices


def courses():
    today = timezone.localdate()
    membership_prices = _membership_prices()
    published = Course.objects.filter(
        status='published',
        aisl_extension__access_mode__in=(ACCESS_MODE_TIER, ACCESS_MODE_ENTITLEMENT),
    ).select_related('aisl_extension').order_by('-created_at', 'pk')
    self_paced_ids = set(Cohort.objects.filter(
        mode='self_paced', is_active=True,
    ).values_list('course_id', flat=True))
    for course in published:
        cohort = next_open_cohort(course, today=today)
        url = course.get_absolute_url()
        extension = course.aisl_extension
        if extension.access_mode == ACCESS_MODE_ENTITLEMENT:
            registration_url = extension.enroll_url or None
            price = None
        else:
            registration_url = url
            if course.required_level in (LEVEL_OPEN, LEVEL_REGISTERED):
                price = _FREE
            else:
                price = membership_prices.get(course.required_level)
        status = 'available'
        delivery_format = 'Self-paced' if course.pk in self_paced_ids else None
        if cohort is not None:
            delivery_format = 'Cohort'
            status = 'upcoming' if cohort.start_date and cohort.start_date > today else 'active'
        yield CatalogEntry(
            id=course.slug,
            name=course.title,
            description=course.description or None,
            starts_at=cohort.start_date if cohort is not None else None,
            ends_at=cohort.end_date if cohort is not None else None,
            price=price,
            format=delivery_format,
            status=status,
            url=url,
            registration_url=registration_url,
        )


def events(*, upcoming_only=False):
    now = timezone.now()
    membership_prices = _membership_prices()
    published = public_events_queryset().filter(published=True, status__in=PUBLIC_EVENT_STATUSES)
    if upcoming_only:
        published = upcoming_events_queryset(published, now=now).order_by('start_datetime', 'pk')
    else:
        published = published.order_by('-start_datetime', '-pk')
    public_fields = published.only(
        'slug', 'title', 'description', 'start_datetime', 'end_datetime', 'platform',
        'status', 'external_host', 'required_level',
    )
    for event in public_fields.iterator():
        url = event.get_absolute_url()
        is_upcoming = event.is_upcoming
        price = None
        if not event.is_external:
            if event.required_level in (LEVEL_OPEN, LEVEL_REGISTERED):
                price = _FREE
            else:
                price = membership_prices.get(event.required_level)
        yield CatalogEntry(
            id=str(event.pk),
            name=event.title,
            description=strip_internal_description_notes(event.description) or None,
            starts_at=event.start_datetime,
            ends_at=event.end_datetime,
            price=price,
            format=event.get_platform_display(),
            status=('upcoming' if event.start_datetime >= now else 'in_progress') if is_upcoming else 'past',
            url=url,
            registration_url=url if is_upcoming else None,
        )


urlpatterns = catalog_urlpatterns(
    Catalog(
        name='AI Shipping Labs',
        description='A community for building practical AI projects through courses and live events.',
        courses=courses,
        events=events,
        upcoming_events=partial(events, upcoming_only=True),
        template_name='content/public_catalog.html',
    )
)
