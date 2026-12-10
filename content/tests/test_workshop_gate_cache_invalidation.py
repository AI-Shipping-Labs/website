"""A workshop tier change refreshes cached anonymous landing and catalog HTML.

The page cache is per-worker ``LocMemCache``; group versions live in the
shared ``django_q`` cache. These tests cover the stale "Free" badge that
event 71's workshop kept serving to anonymous visitors after its gates
moved to Main.
"""

import time
import uuid
from datetime import date
from unittest.mock import patch

from django.core.cache import caches
from django.test import TestCase, override_settings

from analytics.consent import ANALYTICS_CONSENT_COOKIE
from content.caching import _cache_group_version_key
from content.models import Workshop
from content.sync_parsers.families.workshops import _mark_stale_workshops_draft
from content.workshop_cache import (
    WORKSHOP_LISTING_CACHE_GROUP,
    workshop_detail_cache_group,
)
from integrations.shared_cache import (
    LOCAL_TTL_SECONDS,
    reset_local_shared_cache_memo,
    restore_local_shared_cache_memo,
    snapshot_local_shared_cache_memo,
)

FREE_BADGE = 'data-testid="workshop-free-badge"'
TIER_BADGE = 'data-testid="workshop-tier-badge"'
PAYWALL = 'data-testid="workshop-landing-paywall"'


@override_settings(PUBLIC_PAGE_CACHE_ENABLED=True)
class WorkshopGateCacheInvalidationTest(TestCase):
    def setUp(self):
        caches['default'].clear()
        caches['django_q'].clear()
        reset_local_shared_cache_memo()
        self.addCleanup(caches['default'].clear)
        self.workshop = Workshop.objects.create(
            content_id=uuid.uuid4(),
            slug='gate-cache-workshop',
            title='Gate cache workshop',
            description='Public landing description.',
            date=date(2026, 12, 10),
            status='published',
            landing_required_level=0,
            pages_required_level=0,
            recording_required_level=0,
        )
        self.url = '/workshops/gate-cache-workshop'

    def _set_gates_to_main(self):
        self.workshop.landing_required_level = 20
        self.workshop.pages_required_level = 20
        self.workshop.recording_required_level = 20
        with self.captureOnCommitCallbacks(execute=True):
            self.workshop.save()

    def _get(self, consent=None):
        self.client.cookies.clear()
        if consent:
            self.client.cookies[ANALYTICS_CONSENT_COOKIE] = consent
        return self.client.get(self.url)

    def _group_version(self, group):
        return caches['django_q'].get(_cache_group_version_key(group))

    def test_gate_change_refreshes_every_consent_variant_of_the_landing(self):
        variants = (None, 'denied', 'granted')
        for consent in variants:
            self.assertContains(self._get(consent), FREE_BADGE)

        self._set_gates_to_main()

        for consent in variants:
            with self.subTest(consent=consent):
                response = self._get(consent)
                self.assertNotContains(response, FREE_BADGE)
                self.assertContains(response, TIER_BADGE)
                self.assertContains(response, PAYWALL)

    def test_gate_change_refreshes_catalog_card_badge(self):
        first = self.client.get('/workshops/catalog')
        self.assertContains(first, FREE_BADGE)

        self._set_gates_to_main()

        refreshed = self.client.get('/workshops/catalog')
        self.assertNotContains(refreshed, FREE_BADGE)
        self.assertContains(refreshed, TIER_BADGE)

    def test_other_worker_drops_stale_landing_after_shared_memo_ttl(self):
        # Worker B rendered and memoized the old group version.
        self.assertContains(self._get(), FREE_BADGE)
        worker_b_memo = snapshot_local_shared_cache_memo()

        # Worker A applies the gate change; the version lives in django_q.
        self._set_gates_to_main()

        # Worker B still holds its memo of the old version ...
        restore_local_shared_cache_memo(worker_b_memo)
        self.assertContains(self._get(), FREE_BADGE)

        # ... and re-reads the shared version once the memo TTL lapses.
        later = time.monotonic() + LOCAL_TTL_SECONDS + 1
        with patch('integrations.shared_cache.monotonic_time', return_value=later):
            response = self._get()
        self.assertNotContains(response, FREE_BADGE)
        self.assertContains(response, TIER_BADGE)

    def test_non_gate_edit_keeps_cached_landing_versions(self):
        self._get()
        detail_group = workshop_detail_cache_group(self.workshop.slug)
        detail_before = self._group_version(detail_group)
        listing_before = self._group_version(WORKSHOP_LISTING_CACHE_GROUP)

        self.workshop.title = 'Renamed workshop'
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.workshop.save()

        self.assertEqual(callbacks, [])
        self.assertEqual(self._group_version(detail_group), detail_before)
        self.assertEqual(
            self._group_version(WORKSHOP_LISTING_CACHE_GROUP), listing_before,
        )

    def test_draft_gate_change_does_not_invalidate(self):
        Workshop.objects.filter(pk=self.workshop.pk).update(status='draft')
        self.workshop.refresh_from_db()
        self.workshop.pages_required_level = 20
        self.workshop.recording_required_level = 20
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.workshop.save()

        self.assertEqual(callbacks, [])

    def test_invalidation_waits_for_commit(self):
        detail_group = workshop_detail_cache_group(self.workshop.slug)
        before = self._group_version(detail_group)
        self.workshop.pages_required_level = 20
        self.workshop.recording_required_level = 20
        with self.captureOnCommitCallbacks(execute=False) as callbacks:
            self.workshop.save()

        self.assertEqual(len(callbacks), 1)
        self.assertEqual(self._group_version(detail_group), before)

    def test_sync_drafting_a_stale_workshop_removes_it_from_cached_catalog(self):
        self.assertContains(self.client.get('/workshops/catalog'), self.workshop.title)

        with self.captureOnCommitCallbacks(execute=True):
            _mark_stale_workshops_draft([self.workshop])

        self.assertNotContains(
            self.client.get('/workshops/catalog'), self.workshop.title,
        )
