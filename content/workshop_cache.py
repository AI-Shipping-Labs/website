"""Anonymous page-cache groups for workshop landing and catalog HTML.

Workshop landing pages are cached for an hour per Gunicorn worker. The
page cache itself is ``LocMemCache`` (per process), but each group's
version lives in the shared ``django_q`` cache, so bumping a version here
makes every worker miss its stale copy within the shared-cache memo TTL.

Invalidation is driven by ``content.signals`` when a workshop's access
gates, publication status or slug change, and by content sync when it
drafts stale workshops with a bulk ``update()``.
"""

from django.db import transaction

from content.caching import invalidate_anonymous_page_cache

WORKSHOP_LISTING_CACHE_GROUP = 'workshops-listing'

# Fields whose change alters what an anonymous visitor sees about access
# on the landing page and the catalog cards.
WORKSHOP_GATE_FIELDS = (
    'status',
    'slug',
    'landing_required_level',
    'pages_required_level',
    'recording_required_level',
)


def workshop_detail_cache_group(slug):
    """Return the cache group for one workshop landing page."""
    return f'workshop:{slug}'


def workshop_detail_request_cache_group(request, slug, *args, **kwargs):
    """``cache_anonymous_page`` resolver for ``workshop_detail``."""
    return workshop_detail_cache_group(slug)


def invalidate_workshop_pages(slugs):
    """Invalidate the landing pages for ``slugs`` plus the workshop listings.

    Runs after the surrounding transaction commits so a worker rendering
    during a content-sync transaction cannot re-cache the old gate under
    the new version.
    """
    slugs = sorted({slug for slug in slugs if slug})

    def _invalidate():
        for slug in slugs:
            invalidate_anonymous_page_cache(workshop_detail_cache_group(slug))
        invalidate_anonymous_page_cache(WORKSHOP_LISTING_CACHE_GROUP)

    transaction.on_commit(_invalidate)
