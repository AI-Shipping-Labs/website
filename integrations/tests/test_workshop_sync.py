"""Tests for the workshop sync pipeline (issue #295).

Covers the parser and Event-linking behavior called out in the spec:
- Recording-backed happy path: one workshop.yaml + two pages -> 1 Workshop,
  2 WorkshopPage, 1 linked Event with kind='workshop', status='completed'
  and recording fields populated.
- Tutorial-only workshops create Workshop + WorkshopPage rows only.
- Re-sync is idempotent: running sync twice does NOT create a second Event
  or a second Workshop.
- Pre-existing Event with matching slug is reused (not re-created); content
  fields update, operational fields (start_datetime, zoom_*, status) do not.
- Folder without workshop.yaml is silently skipped — no Workshop row, no
  error in the sync log.
- Parser rejects a workshop.yaml missing a required field (error logged,
  no Workshop row created, sync keeps going).
- Parser rejects a recording.url set without a recording.required_level
  (fails closed per spec).
- Parser rejects a recording.required_level < pages_required_level
  (fails closed per spec).

The parser-level tests operate on a local temp directory via
``sync_content_source(source, repo_dir=...)`` — same pattern used by
existing course sync tests.
"""

import os
import shutil
import uuid
from datetime import datetime
from datetime import timezone as dt_timezone
from unittest.mock import patch

from community_base.content_sync.models import (
    ContentSource as PackageContentSource,
)
from django.test import TestCase

from content.models import Instructor, Workshop, WorkshopPage
from events.models import Event
from integrations.tests.sync_fixtures import make_sync_repo, sync_repo

SAMPLE_WORKSHOP_UUID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'


class _WorkshopSyncFixtureBase(TestCase):
    """Helpers to assemble a workshops-content-shaped repo on disk."""

    def setUp(self):
        self.source, self.repo = make_sync_repo(
            self,
            repo_name='AI-Shipping-Labs/workshops-content',
            is_private=False,
            prefix='workshop-sync-',
        )
        self.temp_dir = str(self.repo.path)
        # Pre-create the instructor referenced by ``_write_workshop_yaml``
        # so the M2M attach succeeds. Prior to issue #423 the legacy
        # ``instructor_name:`` yaml field was a string, no Instructor row
        # was needed.
        Instructor.objects.get_or_create(
            instructor_id='alexey-grigorev',
            defaults={
                'name': 'Alexey Grigorev',
                'status': 'published',
            },
        )

    def _write(self, rel_path, text):
        return self.repo.write_text(rel_path, text)

    def _write_workshop_yaml(
        self, folder='2026/2026-04-21-demo', *, content_id=SAMPLE_WORKSHOP_UUID,
        slug='demo', title='Demo Workshop',
        pages_required_level=10, landing_required_level=None, extra_yaml='',
    ):
        data = {
            'content_id': content_id,
            'slug': slug,
            'title': title,
            'date': '2026-04-21',
            'pages_required_level': pages_required_level,
        }
        if landing_required_level is not None:
            data['landing_required_level'] = landing_required_level
        # Issue #423 removed legacy instructor_name yaml field; the
        # canonical input is now ``instructors: [<id>]``.
        data['instructors'] = ['alexey-grigorev']
        path = self.repo.write_yaml(f'{folder}/workshop.yaml', data)
        if extra_yaml:
            with path.open('a', encoding='utf-8') as f:
                f.write(extra_yaml)

    def _write_page(self, folder, filename, *, title, body='Page body.\n',
                    extra_frontmatter=''):
        if extra_frontmatter:
            text = '---\n' f'title: "{title}"\n' + extra_frontmatter + '---\n' + body
            return self._write(f'{folder}/{filename}', text)
        return self.repo.write_markdown(
            f'{folder}/{filename}',
            {'title': title},
            body,
            ensure_content_id=False,
        )


class WorkshopSyncHappyPathTest(_WorkshopSyncFixtureBase):
    """End-to-end: one valid workshop folder -> Workshop + pages + Event."""

    def test_happy_path_creates_workshop_pages_and_event(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml=(
                'recording:\n'
                '  url: https://www.youtube.com/watch?v=h84rcRezNM4\n'
                '  embed_url: https://www.youtube.com/embed/h84rcRezNM4\n'
                '  required_level: 20\n'
                '  timestamps:\n'
                '    - { time: "00:00", title: "Intro" }\n'
                '  materials:\n'
                '    - { title: "Slides", url: "https://example.com/slides", type: "slides" }\n'
            ),
        )
        self._write_page(folder, '01-overview.md', title='Overview',
                         body='# Overview\n\nHello.\n')
        self._write_page(folder, '02-setup.md', title='Setup',
                         body='# Setup\n\nRun this.\n')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(
            sync_log.errors, [],
            f'Expected no errors, got: {sync_log.errors}',
        )
        self.assertEqual(Workshop.objects.count(), 1)
        workshop = Workshop.objects.get()
        self.assertEqual(workshop.slug, 'demo')
        self.assertEqual(workshop.title, 'Demo Workshop')
        self.assertEqual(workshop.pages_required_level, 10)
        self.assertEqual(workshop.recording_required_level, 20)
        self.assertEqual(workshop.primary_instructor.name, 'Alexey Grigorev')

        pages = list(WorkshopPage.objects.filter(workshop=workshop).order_by('sort_order'))
        self.assertEqual(len(pages), 2)
        self.assertEqual(pages[0].slug, 'overview')
        self.assertEqual(pages[0].sort_order, 1)
        self.assertEqual(pages[0].title, 'Overview')
        self.assertEqual(pages[0].source_repo, 'AI-Shipping-Labs/workshops-content')
        self.assertEqual(pages[1].slug, 'setup')
        self.assertEqual(pages[1].sort_order, 2)

        # Linked event
        self.assertIsNotNone(workshop.event_id)
        event = Event.objects.get(pk=workshop.event_id)
        self.assertEqual(event.slug, 'demo')
        self.assertEqual(event.kind, 'workshop')
        self.assertEqual(event.status, 'completed')
        self.assertEqual(
            event.recording_url,
            'https://www.youtube.com/watch?v=h84rcRezNM4',
        )
        self.assertEqual(
            event.recording_embed_url,
            'https://www.youtube.com/embed/h84rcRezNM4',
        )
        self.assertEqual(event.required_level, 20)
        self.assertEqual(
            event.timestamps,
            [{'time_seconds': 0, 'label': 'Intro'}],
        )
        self.assertEqual(len(event.materials), 1)
        self.assertTrue(event.published)


class WorkshopSyncFlatRootLayoutTest(_WorkshopSyncFixtureBase):
    """Flat layout at repo root — ``YYYY-MM-DD-slug/`` with no ``YYYY/`` wrapper.

    This is the real layout used by the ``workshops-content`` repo. The
    sync walker must recognise any ``^\\d{4}-\\d{2}-\\d{2}-`` dir at the
    repo root as a candidate workshop folder.
    """

    def test_flat_root_folder_syncs_to_workshop_and_event(self):
        folder = '2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml=(
                'recording:\n'
                '  url: https://www.youtube.com/watch?v=h84rcRezNM4\n'
                '  embed_url: https://www.youtube.com/embed/h84rcRezNM4\n'
                '  required_level: 20\n'
                '  timestamps:\n'
                '    - { time: "00:00", title: "Intro" }\n'
            ),
        )
        self._write_page(folder, '01-overview.md', title='Overview',
                         body='Body.\n')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(
            sync_log.errors, [],
            f'Expected no errors, got: {sync_log.errors}',
        )
        self.assertEqual(
            Workshop.objects.count(), 1,
            'Flat-root folder must sync into exactly one Workshop.',
        )
        workshop = Workshop.objects.get()
        self.assertEqual(workshop.slug, 'demo')
        self.assertEqual(workshop.source_path, folder)

        self.assertEqual(
            Event.objects.filter(slug='demo').count(), 1,
            'Flat-root folder must produce exactly one linked Event.',
        )
        event = Event.objects.get(slug='demo')
        self.assertEqual(workshop.event_id, event.pk)
        self.assertEqual(event.kind, 'workshop')


class WorkshopSyncIdempotencyTest(_WorkshopSyncFixtureBase):
    """Running sync twice must not create duplicate Workshops / Events."""

    def test_second_sync_creates_no_duplicates(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml=(
                'recording:\n'
                '  url: https://www.youtube.com/watch?v=h84rcRezNM4\n'
                '  required_level: 20\n'
            ),
        )
        self._write_page(folder, '01-overview.md', title='Overview')
        self._write_page(folder, '02-setup.md', title='Setup')

        sync_repo(self.source, self.repo)
        self.assertEqual(Workshop.objects.count(), 1)
        self.assertEqual(Event.objects.filter(slug='demo').count(), 1)
        self.assertEqual(WorkshopPage.objects.count(), 2)
        event_pk_before = Event.objects.get(slug='demo').pk
        workshop_pk_before = Workshop.objects.get().pk

        # Second run — everything unchanged.
        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(sync_log.errors, [])
        self.assertEqual(
            Workshop.objects.count(), 1,
            'Second sync must not create a duplicate Workshop.',
        )
        self.assertEqual(
            Event.objects.filter(slug='demo').count(), 1,
            'Second sync must not create a duplicate Event.',
        )
        self.assertEqual(WorkshopPage.objects.count(), 2)
        self.assertEqual(Event.objects.get(slug='demo').pk, event_pk_before)
        self.assertEqual(Workshop.objects.get().pk, workshop_pk_before)


class WorkshopSyncTutorialOnlyNoEventTest(_WorkshopSyncFixtureBase):
    """Tutorial-only workshops do not create or link Events."""

    def test_tutorial_only_workshop_creates_pages_but_no_event(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder)
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.errors, [])
        workshop = Workshop.objects.get(slug='demo')
        self.assertIsNone(workshop.event_id)
        self.assertEqual(WorkshopPage.objects.filter(workshop=workshop).count(), 1)
        self.assertEqual(Event.objects.count(), 0)

    def test_workshop_page_expands_local_html_includes(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder)
        self._write(
            f'{folder}/_includes/show-example-open.html',
            '<details class="example"><summary>Show example</summary>',
        )
        self._write(
            f'{folder}/_includes/show-example-close.html',
            '</details>',
        )
        self._write_page(
            folder,
            '01-overview.md',
            title='Overview',
            body=(
                'Before.\n\n'
                '<!-- include:_includes/show-example-open.html -->\n\n'
                'Hidden example.\n\n'
                '<!-- include:_includes/show-example-close.html -->\n\n'
                'After.\n'
            ),
        )

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.errors, [])
        page = WorkshopPage.objects.get(slug='overview')
        self.assertIn('<details class="example">', page.body_html)
        self.assertIn('Hidden example.', page.body_html)
        self.assertNotIn('<!-- include:', page.body_html)

    def test_empty_recording_url_is_treated_as_tutorial_only(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml=(
                'recording:\n'
                '  url: ""\n'
                '  required_level: 20\n'
            ),
        )
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.errors, [])
        workshop = Workshop.objects.get(slug='demo')
        self.assertIsNone(workshop.event_id)
        self.assertEqual(Event.objects.count(), 0)

    def test_second_sync_still_has_no_event(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder)
        self._write_page(folder, '01-overview.md', title='Overview')

        first = sync_repo(self.source, self.repo)
        second = sync_repo(self.source, self.repo)

        self.assertEqual(first.errors, [])
        self.assertEqual(second.errors, [])
        self.assertEqual(Workshop.objects.count(), 1)
        self.assertEqual(WorkshopPage.objects.count(), 1)
        self.assertEqual(Event.objects.count(), 0)
        self.assertIsNone(Workshop.objects.get(slug='demo').event_id)

    def test_resync_unlinks_legacy_generated_empty_event(self):
        from content.sync_parsers.families.workshops import (
            _derive_workshop_event_content_id,
        )

        folder = '2026/2026-04-21-demo'
        yaml_rel_path = f'{folder}/workshop.yaml'
        legacy_event = Event.objects.create(
            slug='demo',
            title='Demo Workshop',
            start_datetime=datetime(2026, 4, 21, tzinfo=dt_timezone.utc),
            status='completed',
            published=True,
            kind='workshop',
            origin='github',
            source_repo=self.source.repo_name,
            source_path=yaml_rel_path,
            source_commit='oldsha',
            content_id=_derive_workshop_event_content_id(
                self.source.repo_name, folder,
            ),
        )
        Workshop.objects.create(
            slug='demo',
            title='Old Demo Workshop',
            date='2026-04-21',
            status='published',
            landing_required_level=0,
            pages_required_level=10,
            recording_required_level=10,
            source_repo=self.source.repo_name,
            source_path=folder,
            content_id=SAMPLE_WORKSHOP_UUID,
            event=legacy_event,
        )
        self._write_workshop_yaml(folder=folder)
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.errors, [])
        workshop = Workshop.objects.get(slug='demo')
        self.assertIsNone(workshop.event_id)
        legacy_event.refresh_from_db()
        self.assertEqual(legacy_event.status, 'draft')
        self.assertFalse(legacy_event.published)

        response = self.client.get('/events')
        self.assertNotContains(response, 'Demo Workshop')

    def test_tutorial_only_does_not_link_or_touch_studio_event_same_slug(self):
        studio_event = Event.objects.create(
            slug='demo',
            title='Studio Demo',
            start_datetime=datetime(2026, 4, 21, tzinfo=dt_timezone.utc),
            status='upcoming',
            published=True,
            origin='studio',
        )
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder)
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.errors, [])
        workshop = Workshop.objects.get(slug='demo')
        self.assertIsNone(workshop.event_id)
        studio_event.refresh_from_db()
        self.assertEqual(studio_event.title, 'Studio Demo')
        self.assertEqual(studio_event.status, 'upcoming')
        self.assertTrue(studio_event.published)


class WorkshopSyncCoreToolsTest(_WorkshopSyncFixtureBase):
    """Workshop ``core_tools:`` frontmatter normalization and validation."""

    def test_sync_normalizes_core_tools_list(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml=(
                'core_tools:\n'
                '  - " Claude Code "\n'
                '  - ""\n'
                '  - "OpenAI API"\n'
                '  - "claude code"\n'
                '  - "Django"\n'
            ),
        )
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.errors, [])
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(
            workshop.core_tools,
            ['Claude Code', 'OpenAI API', 'Django'],
        )

    def test_sync_accepts_missing_and_empty_core_tools(self):
        missing_folder = '2026/2026-04-21-missing-tools'
        empty_folder = '2026/2026-04-22-empty-tools'
        self._write_workshop_yaml(
            folder=missing_folder,
            slug='missing-tools',
            title='Missing Tools',
            content_id='bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
        )
        self._write_page(missing_folder, '01-overview.md', title='Overview')
        self._write_workshop_yaml(
            folder=empty_folder,
            slug='empty-tools',
            title='Empty Tools',
            content_id='cccccccc-cccc-cccc-cccc-cccccccccccc',
            extra_yaml='core_tools: []\n',
        )
        self._write_page(empty_folder, '01-overview.md', title='Overview')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.errors, [])
        self.assertEqual(
            Workshop.objects.get(slug='missing-tools').core_tools,
            [],
        )
        self.assertEqual(
            Workshop.objects.get(slug='empty-tools').core_tools,
            [],
        )

    def test_sync_reports_error_for_non_list_core_tools(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml='core_tools: Claude Code\n',
        )

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(Workshop.objects.count(), 0)
        self.assertTrue(
            any('core_tools' in err.get('error', '') for err in sync_log.errors),
            f'Expected a core_tools error, got: {sync_log.errors}',
        )

    def test_sync_reports_error_for_non_string_core_tool_item(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml=(
                'core_tools:\n'
                '  - Claude Code\n'
                '  - 123\n'
            ),
        )

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(Workshop.objects.count(), 0)
        self.assertTrue(
            any(
                'core_tools[1]' in err.get('error', '')
                for err in sync_log.errors
            ),
            f'Expected a core_tools[1] error, got: {sync_log.errors}',
        )


class WorkshopSyncReusesExistingEventTest(_WorkshopSyncFixtureBase):
    """If an Event with the same slug exists, reuse it — don't overwrite ops fields."""

    def test_existing_event_is_linked_not_recreated(self):
        # Pre-create an Event with distinct operational fields.
        existing_start = datetime(2026, 1, 1, 10, 0, tzinfo=dt_timezone.utc)
        existing = Event.objects.create(
            slug='demo',
            title='Stale Title',
            start_datetime=existing_start,
            status='upcoming',
            timezone='America/New_York',
            platform='custom',
            location='Studio-managed room',
            zoom_meeting_id='999-999-999',
            zoom_join_url='https://zoom.us/j/9999',
            published=False,
        )

        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            slug='demo',
            title='Demo Workshop',
            extra_yaml=(
                'recording:\n'
                '  url: https://www.youtube.com/watch?v=h84rcRezNM4\n'
                '  required_level: 20\n'
            ),
        )
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_repo(self.source, self.repo)

        self.assertEqual(
            Event.objects.filter(slug='demo').count(), 1,
            'Should reuse the existing Event — not create a second one.',
        )
        reloaded = Event.objects.get(slug='demo')
        self.assertEqual(reloaded.pk, existing.pk)

        # Content fields DID update
        self.assertEqual(reloaded.title, 'Demo Workshop')
        self.assertEqual(
            reloaded.recording_url,
            'https://www.youtube.com/watch?v=h84rcRezNM4',
        )
        self.assertEqual(reloaded.required_level, 20)

        # Operational fields must NOT have been overwritten
        self.assertEqual(reloaded.start_datetime, existing_start)
        self.assertEqual(reloaded.status, 'upcoming')
        self.assertEqual(reloaded.timezone, 'America/New_York')
        self.assertEqual(reloaded.platform, 'custom')
        self.assertEqual(reloaded.location, 'Studio-managed room')
        self.assertEqual(reloaded.zoom_meeting_id, '999-999-999')
        self.assertEqual(reloaded.zoom_join_url, 'https://zoom.us/j/9999')
        self.assertFalse(reloaded.published)

        # Workshop is linked to the existing event
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.event_id, existing.pk)

    def test_existing_linked_event_content_update_preserves_ops_and_link(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            slug='demo',
            title='Demo Workshop',
            extra_yaml=(
                'recording:\n'
                '  url: https://www.youtube.com/watch?v=original\n'
                '  embed_url: https://www.youtube.com/embed/original\n'
                '  required_level: 20\n'
            ),
        )
        self._write_page(folder, '01-overview.md', title='Overview')
        sync_repo(self.source, self.repo)

        workshop = Workshop.objects.get(slug='demo')
        event = Event.objects.get(pk=workshop.event_id)
        event_pk = event.pk
        existing_start = datetime(2026, 1, 1, 10, 0, tzinfo=dt_timezone.utc)
        event.start_datetime = existing_start
        event.status = 'upcoming'
        event.zoom_join_url = 'https://zoom.us/j/kept'
        event.published = False
        event.save()

        self._write_workshop_yaml(
            folder=folder,
            slug='demo',
            title='Updated Demo Workshop',
            extra_yaml=(
                'recording:\n'
                '  url: https://www.youtube.com/watch?v=updated\n'
                '  embed_url: https://www.youtube.com/embed/updated\n'
                '  required_level: 20\n'
                '  timestamps:\n'
                '    - { time: "00:00", title: "Intro" }\n'
            ),
        )

        sync_log = sync_repo(self.source, self.repo)

        workshop.refresh_from_db()
        event.refresh_from_db()
        self.assertEqual(workshop.event_id, event_pk)
        self.assertEqual(event.title, 'Updated Demo Workshop')
        self.assertEqual(
            event.recording_url,
            'https://www.youtube.com/watch?v=updated',
        )
        self.assertEqual(
            event.timestamps,
            [{'time_seconds': 0, 'label': 'Intro'}],
        )
        self.assertEqual(event.start_datetime, existing_start)
        self.assertEqual(event.status, 'upcoming')
        self.assertEqual(event.zoom_join_url, 'https://zoom.us/j/kept')
        self.assertFalse(event.published)
        self.assertTrue(any(
            item['content_type'] == 'event'
            and item['slug'] == 'demo'
            and item['action'] == 'updated'
            for item in sync_log.items_detail
        ), sync_log.items_detail)


class WorkshopSyncSkipsFolderWithoutYamlTest(_WorkshopSyncFixtureBase):
    """A folder without workshop.yaml is code-only and silently skipped."""

    def test_code_only_folder_is_skipped(self):
        # One valid workshop, one code-only folder next to it.
        self._write_workshop_yaml(
            folder='2026/2026-04-21-demo', slug='demo', title='Demo',
        )
        self._write_page('2026/2026-04-21-demo', '01-overview.md', title='Overview')
        # Code-only folder — has .md files but NO workshop.yaml.
        self._write('2026/2026-05-12-code-only/README.md', '# Just code')
        self._write('2026/2026-05-12-code-only/app.py', 'print("hi")\n')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.errors, [])
        self.assertEqual(Workshop.objects.count(), 1)
        self.assertEqual(Workshop.objects.get().slug, 'demo')


class WorkshopSyncMissingRequiredFieldTest(_WorkshopSyncFixtureBase):
    """Missing required frontmatter -> per-file error, no Workshop row."""

    def test_missing_title_logged_and_no_workshop_created(self):
        folder = '2026/2026-04-21-demo'
        # Omit `title` from the yaml.
        self._write(
            f'{folder}/workshop.yaml',
            'content_id: ' + str(uuid.uuid4()) + '\n'
            'slug: demo\n'
            'date: 2026-04-21\n'
            'pages_required_level: 10\n',
        )
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(Workshop.objects.count(), 0)
        self.assertTrue(
            any('title' in err.get('error', '') for err in sync_log.errors),
            f'Expected a "title"-related error, got: {sync_log.errors}',
        )

    def test_missing_content_id_logged_and_no_workshop_created(self):
        folder = '2026/2026-04-21-demo'
        self._write(
            f'{folder}/workshop.yaml',
            'slug: demo\n'
            'title: Demo\n'
            'date: 2026-04-21\n'
            'pages_required_level: 10\n',
        )

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(Workshop.objects.count(), 0)
        self.assertTrue(
            any('content_id' in err.get('error', '') for err in sync_log.errors),
            f'Expected a "content_id"-related error, got: {sync_log.errors}',
        )

    def test_missing_content_id_does_not_update_existing_same_slug_workshop(self):
        folder = '2026/2026-04-21-demo'
        existing_content_id = '11111111-1111-1111-1111-111111111111'
        existing = Workshop.objects.create(
            slug='demo',
            title='Existing Workshop',
            date='2026-04-21',
            status='published',
            landing_required_level=0,
            pages_required_level=10,
            recording_required_level=10,
            source_repo=self.source.repo_name,
            source_path=folder,
            content_id=existing_content_id,
        )
        self._write(
            f'{folder}/workshop.yaml',
            'slug: demo\n'
            'title: Incoming Without Content ID\n'
            'date: 2026-04-21\n'
            'pages_required_level: 10\n',
        )

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(Workshop.objects.count(), 1)
        existing.refresh_from_db()
        self.assertEqual(existing.title, 'Existing Workshop')
        self.assertEqual(str(existing.content_id), existing_content_id)
        self.assertTrue(
            any('content_id' in err.get('error', '') for err in sync_log.errors),
            f'Expected a "content_id"-related error, got: {sync_log.errors}',
        )

    def test_missing_pages_required_level_logged(self):
        folder = '2026/2026-04-21-demo'
        self._write(
            f'{folder}/workshop.yaml',
            'content_id: ' + str(uuid.uuid4()) + '\n'
            'slug: demo\n'
            'title: Demo\n'
            'date: 2026-04-21\n',
        )

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(Workshop.objects.count(), 0)
        self.assertTrue(
            any('pages_required_level' in err.get('error', '')
                for err in sync_log.errors),
            f'Expected a pages_required_level error, got: {sync_log.errors}',
        )

    def test_other_workshops_still_sync_when_one_fails(self):
        """A bad workshop.yaml must not abort the whole sync."""
        # Bad one
        self._write(
            '2026/2026-04-21-bad/workshop.yaml',
            'slug: bad\npages_required_level: 10\ndate: 2026-04-21\n',  # no content_id, no title
        )
        # Good one
        self._write_workshop_yaml(
            folder='2026/2026-04-22-good', slug='good', title='Good',
        )
        self._write_page('2026/2026-04-22-good', '01-p.md', title='P')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(Workshop.objects.count(), 1)
        self.assertEqual(Workshop.objects.get().slug, 'good')
        # The bad one produced an error entry.
        self.assertGreater(len(sync_log.errors), 0)


class WorkshopSyncReservedVideoSlugTest(_WorkshopSyncFixtureBase):
    """Issue #1720: ``video`` is a reserved ``WorkshopPage`` slug.

    Now that the canonical page URL is ``/workshops/<slug>/<page_slug>``
    (the ``/tutorial/`` segment is gone), a page slugged ``video`` would
    collide with the workshop's own ``/workshops/<slug>/video`` route.
    Sync must fail loudly, per file, naming the file and the reason —
    not rely on route ordering alone.
    """

    def test_video_slugged_page_is_skipped_with_named_error(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder)
        # Filename derives slug 'video' (01-... numeric-prefix stripping).
        self._write_page(folder, '02-video.md', title='Video')
        self._write_page(folder, '01-intro.md', title='Intro')

        sync_log = sync_repo(self.source, self.repo)

        workshop = Workshop.objects.get(slug='demo')
        self.assertFalse(
            WorkshopPage.objects.filter(
                workshop=workshop, slug='video',
            ).exists(),
        )
        # A sibling page in the same folder still syncs — one bad file
        # must not abort the rest of the workshop's pages.
        self.assertTrue(
            WorkshopPage.objects.filter(
                workshop=workshop, slug='intro',
            ).exists(),
        )
        video_errors = [
            e for e in sync_log.errors
            if '02-video.md' in e.get('file', '')
            and 'reserved' in e.get('error', '').lower()
        ]
        self.assertEqual(
            len(video_errors), 1,
            f'Expected exactly one named per-file error for the video '
            f'slug, got: {sync_log.errors}',
        )

    def test_explicit_slug_override_to_video_is_also_reserved(self):
        # Filename doesn't derive to 'video', but an explicit frontmatter
        # `slug: video` override still hits the reserved-word check —
        # the check runs on the resolved slug, not the filename.
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder)
        self._write_page(
            folder, '02-recording.md', title='Recording',
            extra_frontmatter='slug: video\n',
        )

        sync_log = sync_repo(self.source, self.repo)

        workshop = Workshop.objects.get(slug='demo')
        self.assertFalse(
            WorkshopPage.objects.filter(
                workshop=workshop, slug='video',
            ).exists(),
        )
        video_errors = [
            e for e in sync_log.errors
            if '02-recording.md' in e.get('file', '')
            and 'reserved' in e.get('error', '').lower()
        ]
        self.assertEqual(len(video_errors), 1, sync_log.errors)


class WorkshopSyncContentIdIdentityTest(_WorkshopSyncFixtureBase):
    """Workshop row identity comes only from ``content_id``."""

    def test_changed_slug_with_same_content_id_updates_existing_workshop(self):
        original_folder = '2026/2026-04-21-demo'
        renamed_folder = '2026/2026-04-21-renamed-demo'
        content_id = SAMPLE_WORKSHOP_UUID

        self._write_workshop_yaml(
            folder=original_folder, content_id=content_id,
            slug='demo', title='Demo Workshop',
        )
        self._write_page(original_folder, '01-overview.md', title='Overview')
        first_log = sync_repo(self.source, self.repo)
        self.assertEqual(first_log.errors, [])

        workshop = Workshop.objects.get(slug='demo')
        workshop_pk = workshop.pk

        shutil.move(
            os.path.join(self.temp_dir, original_folder),
            os.path.join(self.temp_dir, renamed_folder),
        )
        self._write_workshop_yaml(
            folder=renamed_folder, content_id=content_id,
            slug='renamed-demo', title='Renamed Demo Workshop',
        )

        second_log = sync_repo(self.source, self.repo)

        self.assertEqual(second_log.errors, [])
        self.assertEqual(Workshop.objects.count(), 1)
        workshop.refresh_from_db()
        self.assertEqual(workshop.pk, workshop_pk)
        self.assertEqual(workshop.slug, 'renamed-demo')
        self.assertEqual(workshop.title, 'Renamed Demo Workshop')
        self.assertEqual(workshop.source_path, renamed_folder)
        self.assertEqual(str(workshop.content_id), content_id)

    def test_same_slug_with_different_content_id_does_not_slug_match(self):
        folder = '2026/2026-04-21-demo'
        original_content_id = '11111111-1111-1111-1111-111111111111'
        incoming_content_id = '22222222-2222-2222-2222-222222222222'
        existing = Workshop.objects.create(
            slug='demo',
            title='Existing Workshop',
            date='2026-04-21',
            status='published',
            landing_required_level=0,
            pages_required_level=10,
            recording_required_level=10,
            source_repo=self.source.repo_name,
            source_path=folder,
            content_id=original_content_id,
        )
        self._write_workshop_yaml(
            folder=folder, content_id=incoming_content_id,
            slug='demo', title='Incoming Workshop',
        )
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(Workshop.objects.count(), 1)
        existing.refresh_from_db()
        self.assertEqual(existing.title, 'Existing Workshop')
        self.assertEqual(str(existing.content_id), original_content_id)
        self.assertTrue(
            any('Refusing to match by slug' in err.get('error', '')
                for err in sync_log.errors),
            f'Expected slug-match refusal error, got: {sync_log.errors}',
        )


class WorkshopSyncRecordingGateValidationTest(_WorkshopSyncFixtureBase):
    """Recording gate must be set and >= pages gate when url is set."""

    def test_missing_recording_required_level_rejects_workshop(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml=(
                'recording:\n'
                '  url: https://www.youtube.com/watch?v=abc\n'
                # required_level deliberately omitted
            ),
        )
        self._write_page(folder, '01-p.md', title='P')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(
            Workshop.objects.count(), 0,
            'Fails closed: no workshop row when recording gate is missing.',
        )
        self.assertTrue(
            any('required_level' in err.get('error', '') for err in sync_log.errors),
            f'Expected a required_level error, got: {sync_log.errors}',
        )

    def test_recording_gate_below_pages_gate_rejects_workshop(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            pages_required_level=20,  # Main
            extra_yaml=(
                'recording:\n'
                '  url: https://www.youtube.com/watch?v=abc\n'
                '  required_level: 10\n'  # Basic — too low!
            ),
        )
        self._write_page(folder, '01-p.md', title='P')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(
            Workshop.objects.count(), 0,
            'Fails closed: recording gate must be >= pages gate.',
        )
        self.assertTrue(
            any('required_level' in err.get('error', '') for err in sync_log.errors),
            f'Expected a gate-ordering error, got: {sync_log.errors}',
        )


class WorkshopSyncLandingGateValidationTest(_WorkshopSyncFixtureBase):
    """Landing gate is optional, defaults to 0, must be <= pages gate."""

    def test_landing_required_level_defaults_to_zero_when_omitted(self):
        """workshop.yaml without the key syncs and yields landing=0."""
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder)
        self._write_page(folder, '01-p.md', title='P')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(
            sync_log.errors, [],
            f'Expected no errors, got: {sync_log.errors}',
        )
        self.assertEqual(Workshop.objects.count(), 1)
        self.assertEqual(
            Workshop.objects.get().landing_required_level, 0,
        )

    def test_landing_required_level_explicit_value_persists(self):
        """Explicit landing=10 with pages=20 is valid and persisted."""
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            pages_required_level=20,
            landing_required_level=10,
        )
        self._write_page(folder, '01-p.md', title='P')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(
            sync_log.errors, [],
            f'Expected no errors, got: {sync_log.errors}',
        )
        self.assertEqual(Workshop.objects.count(), 1)
        workshop = Workshop.objects.get()
        self.assertEqual(workshop.landing_required_level, 10)
        self.assertEqual(workshop.pages_required_level, 20)

    def test_landing_gate_above_pages_gate_rejects_workshop(self):
        """landing=20 with pages=10 fails closed — no Workshop row."""
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            pages_required_level=10,
            landing_required_level=20,
        )
        self._write_page(folder, '01-p.md', title='P')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(
            Workshop.objects.count(), 0,
            'Fails closed: landing gate must be <= pages gate.',
        )
        self.assertTrue(
            any('landing_required_level' in err.get('error', '')
                for err in sync_log.errors),
            f'Expected a landing_required_level error, got: {sync_log.errors}',
        )

    def test_invalid_landing_required_level_rejects_workshop(self):
        """A landing_required_level not in VISIBILITY_CHOICES is rejected."""
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            pages_required_level=10,
            landing_required_level=7,  # not a valid tier level
        )
        self._write_page(folder, '01-p.md', title='P')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(
            Workshop.objects.count(), 0,
            'Fails closed: invalid landing_required_level rejects workshop.',
        )
        self.assertTrue(
            any('landing_required_level' in err.get('error', '')
                for err in sync_log.errors),
            f'Expected a landing_required_level error, got: {sync_log.errors}',
        )


class WorkshopSyncSkillLevelTest(_WorkshopSyncFixtureBase):
    """Top-level ``skill_level:`` parsing for workshop metadata."""

    def test_sync_normalizes_and_persists_skill_level(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml='skill_level: " Intermediate "\n',
        )
        self._write_page(folder, '01-p.md', title='P')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(
            sync_log.errors, [],
            f'Expected no errors, got: {sync_log.errors}',
        )
        self.assertEqual(Workshop.objects.get().skill_level, 'intermediate')

    def test_sync_missing_or_blank_skill_level_stays_blank(self):
        first_folder = '2026/2026-04-21-demo'
        second_folder = '2026/2026-04-22-blank'
        self._write_workshop_yaml(folder=first_folder)
        self._write_page(first_folder, '01-p.md', title='P')
        self._write_workshop_yaml(
            folder=second_folder,
            content_id=str(uuid.uuid4()),
            slug='blank',
            title='Blank Skill',
            extra_yaml='skill_level: " "\n',
        )
        self._write_page(second_folder, '01-p.md', title='P')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(
            sync_log.errors, [],
            f'Expected no errors, got: {sync_log.errors}',
        )
        self.assertEqual(
            set(Workshop.objects.values_list('skill_level', flat=True)),
            {''},
        )

    def test_invalid_skill_level_logs_error_and_sibling_still_syncs(self):
        bad_path = '2026/2026-04-21-bad/workshop.yaml'
        self._write(
            bad_path,
            'content_id: ' + str(uuid.uuid4()) + '\n'
            'slug: bad-skill\n'
            'title: Bad Skill\n'
            'date: 2026-04-21\n'
            'pages_required_level: 10\n'
            'skill_level: expert\n',
        )
        self._write_workshop_yaml(
            folder='2026/2026-04-22-good',
            content_id=str(uuid.uuid4()),
            slug='good-skill',
            title='Good Skill',
            extra_yaml='skill_level: advanced\n',
        )
        self._write_page('2026/2026-04-22-good', '01-p.md', title='P')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(Workshop.objects.count(), 1)
        workshop = Workshop.objects.get()
        self.assertEqual(workshop.slug, 'good-skill')
        self.assertEqual(workshop.skill_level, 'advanced')
        self.assertTrue(
            any(
                err.get('file') == bad_path
                and 'allowed values: beginner, intermediate, advanced'
                in err.get('error', '')
                and bad_path in err.get('error', '')
                for err in sync_log.errors
            ),
            f'Expected a skill_level error for {bad_path}, got: '
            f'{sync_log.errors}',
        )


class WorkshopSyncStaleCleanupTest(_WorkshopSyncFixtureBase):
    """Workshops whose source folder disappeared are marked draft."""

    def test_stale_cleanup_only_marks_current_source_workshops(self):
        Workshop.objects.create(
            slug='owned-demo',
            title='Owned Demo',
            date='2026-04-21',
            status='published',
            landing_required_level=0,
            pages_required_level=10,
            recording_required_level=10,
            source_repo=self.source.repo_name,
            source_path='2026/2026-04-21-owned-demo',
            content_id='11111111-1111-1111-1111-111111111111',
        )
        Workshop.objects.create(
            slug='other-demo',
            title='Other Demo',
            date='2026-04-22',
            status='published',
            landing_required_level=0,
            pages_required_level=10,
            recording_required_level=10,
            source_repo='AI-Shipping-Labs/other-workshops',
            source_path='2026/2026-04-22-other-demo',
            content_id='22222222-2222-2222-2222-222222222222',
        )

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.errors, [])
        self.assertEqual(Workshop.objects.get(slug='owned-demo').status, 'draft')
        self.assertEqual(
            Workshop.objects.get(slug='other-demo').status, 'published',
        )

    def test_stale_workshop_set_to_draft(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder, slug='demo')
        self._write_page(folder, '01-p.md', title='P')

        sync_repo(self.source, self.repo)
        self.assertEqual(
            Workshop.objects.get(slug='demo').status, 'published',
        )

        # Delete the workshop folder, re-sync.
        shutil.rmtree(os.path.join(self.temp_dir, folder))
        sync_repo(self.source, self.repo)

        self.assertEqual(
            Workshop.objects.get(slug='demo').status, 'draft',
            'Stale workshop should be soft-deleted to draft.',
        )

    def test_workshop_round_trip_remove_then_restore(self):
        """write -> sync -> remove -> sync -> re-write -> sync for workshops.

        Tutorial-only workshops no longer create linked Event rows. This
        asserts ``Workshop.status`` still flips through published -> draft
        -> published without needing an Event as a side effect.
        """
        folder = '2026/2026-04-21-demo'
        unique_title = 'Round Trip Workshop ZZQQ-RT-4'
        self._write_workshop_yaml(
            folder=folder, slug='demo', title=unique_title,
            pages_required_level=0,
        )
        self._write_page(folder, '01-p.md', title='P')

        # Step 1: write -> sync -> published
        sync_repo(self.source, self.repo)
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.status, 'published')
        self.assertIsNone(workshop.event_id)
        self.assertFalse(Event.objects.filter(slug='demo').exists())

        # Step 2: remove the workshop folder -> sync -> draft
        shutil.rmtree(os.path.join(self.temp_dir, folder))
        sync_repo(self.source, self.repo)
        workshop.refresh_from_db()
        self.assertEqual(
            workshop.status, 'draft',
            'Stale workshop should be soft-deleted to draft.',
        )

        # Step 3: re-create the same folder (same slug + content_id) ->
        # sync -> assert workshop status flips back to published.
        self._write_workshop_yaml(
            folder=folder, slug='demo', title=unique_title,
            pages_required_level=0,
        )
        self._write_page(folder, '01-p.md', title='P')
        sync_repo(self.source, self.repo)
        workshop.refresh_from_db()
        self.assertEqual(
            workshop.status, 'published',
            'Re-added workshop folder must restore status to published.',
        )


class WorkshopSyncPageRemovalTest(_WorkshopSyncFixtureBase):
    """Pages whose source file disappeared are hard-deleted."""

    def test_removed_page_is_deleted(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder, slug='demo')
        self._write_page(folder, '01-a.md', title='A')
        self._write_page(folder, '02-b.md', title='B')

        sync_repo(self.source, self.repo)
        self.assertEqual(WorkshopPage.objects.count(), 2)

        # Remove page 02-b.md, re-sync.
        os.remove(os.path.join(self.temp_dir, folder, '02-b.md'))
        sync_repo(self.source, self.repo)

        self.assertEqual(WorkshopPage.objects.count(), 1)
        self.assertEqual(WorkshopPage.objects.get().slug, 'a')


class WorkshopPageSourcePathChangeTest(_WorkshopSyncFixtureBase):
    """A page whose ``source_path`` changes (e.g. repo restructuring) but
    whose ``(workshop, slug)`` stays the same must be updated in place,
    not deleted by the stale-page cleanup.

    Regression: ``source_path`` is in
    :data:`_NO_CHANGE_IGNORED_FIELDS`, so without ``identity_changed``/
    ``apply_identity`` on the page upsert the new ``source_path`` was
    never written to the row. The stale cleanup then deleted the row
    because its old ``source_path`` was no longer on disk.
    """

    def test_page_survives_source_path_change(self):
        folder = '2026/2026-04-21-demo'
        content_id = SAMPLE_WORKSHOP_UUID

        self._write_workshop_yaml(folder=folder, content_id=content_id,
                                  slug='demo')
        self._write_page(folder, '01-overview.md', title='Overview')

        first_log = sync_repo(self.source, self.repo)
        self.assertEqual(first_log.errors, [])

        page = WorkshopPage.objects.get(slug='overview')
        self.assertEqual(
            page.source_path, f'{folder}/01-overview.md',
        )

        # Simulate a repo restructure: move the folder one level deeper.
        # Same workshop slug, same page filename/slug — only the parent
        # path changed.
        moved_folder = '2026/04/2026-04-21-demo'
        os.makedirs(os.path.join(self.temp_dir, moved_folder))
        shutil.move(
            os.path.join(self.temp_dir, folder, 'workshop.yaml'),
            os.path.join(self.temp_dir, moved_folder, 'workshop.yaml'),
        )
        shutil.move(
            os.path.join(self.temp_dir, folder, '01-overview.md'),
            os.path.join(self.temp_dir, moved_folder, '01-overview.md'),
        )

        second_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            second_log.errors, [],
            f'Expected no errors, got: {second_log.errors}',
        )

        # The page survived — same pk, updated source_path.
        page_after = WorkshopPage.objects.get(slug='overview')
        self.assertEqual(page_after.pk, page.pk)
        self.assertEqual(
            page_after.source_path,
            f'{moved_folder}/01-overview.md',
        )

class WorkshopSeedContentSourceTest(TestCase):
    """seed_content_sources registers the workshops-content repo idempotently."""

    def test_seed_creates_workshop_source(self):
        from io import StringIO

        from django.core.management import call_command

        call_command('seed_content_sources', stdout=StringIO())
        qs = PackageContentSource.objects.filter(
            repo_name='AI-Shipping-Labs/workshops-content',
        )
        self.assertEqual(qs.count(), 1)
        source = qs.get()
        self.assertTrue(source.is_private)

    def test_seed_is_idempotent(self):
        from io import StringIO

        from django.core.management import call_command

        call_command('seed_content_sources', stdout=StringIO())
        call_command('seed_content_sources', stdout=StringIO())

        self.assertEqual(
            PackageContentSource.objects.filter(
                repo_name='AI-Shipping-Labs/workshops-content',
            ).count(),
            1,
        )


class WorkshopPageVideoStartSyncTest(_WorkshopSyncFixtureBase):
    """Sync parses ``video_start`` from page frontmatter (issue #302).

    Valid timestamps are stored verbatim. Invalid timestamps log to
    ``stats['errors']`` and the field is stored empty (so the watch bar
    is not shown for that page until the author fixes the value).
    """

    def test_valid_video_start_persisted(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder)
        self._write_page(
            folder, '01-page.md', title='P',
            extra_frontmatter='video_start: "16:00"\n',
        )

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.errors, [])
        page = WorkshopPage.objects.get(slug='page')
        self.assertEqual(page.video_start, '16:00')

    def test_invalid_video_start_logged_and_stored_empty(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder)
        self._write_page(
            folder, '01-page.md', title='P',
            extra_frontmatter='video_start: "not-a-time"\n',
        )

        sync_log = sync_repo(self.source, self.repo)

        page = WorkshopPage.objects.get(slug='page')
        # Field stored empty so the watch bar is hidden until fixed.
        self.assertEqual(page.video_start, '')
        # Error is logged with the offending value and the file path.
        self.assertTrue(
            any(
                'video_start' in err.get('error', '')
                and 'not-a-time' in err.get('error', '')
                for err in sync_log.errors
            ),
            f'Expected a video_start error, got: {sync_log.errors}',
        )

    def test_missing_video_start_is_not_an_error(self):
        # Pages without the key sync cleanly with video_start=''.
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder)
        self._write_page(folder, '01-page.md', title='P')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.errors, [])
        page = WorkshopPage.objects.get(slug='page')
        self.assertEqual(page.video_start, '')

    def test_resync_with_unchanged_video_start_is_idempotent(self):
        # Acceptance criterion: re-syncing a workshop with the same
        # content does not bump items_updated.
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder)
        self._write_page(
            folder, '01-page.md', title='P',
            extra_frontmatter='video_start: "16:00"\n',
        )

        first = sync_repo(self.source, self.repo)
        self.assertEqual(first.errors, [])
        self.assertGreaterEqual(first.items_created, 1)

        second = sync_repo(self.source, self.repo)
        self.assertEqual(second.errors, [])
        # Second sync is a no-op — no updates and no creates.
        self.assertEqual(second.items_created, 0)
        self.assertEqual(second.items_updated, 0)


class WorkshopSyncMdLinkRewriteTest(_WorkshopSyncFixtureBase):
    """Integration: cross-page ``.md`` links are rewritten at sync time (issue #301).

    The rewriter is the only thing standing between authors writing
    ``[10-qa.md](10-qa.md)`` and the rendered page producing a 404 link.
    Validates that after sync:
    - The stored markdown body has the rewritten URL.
    - The rendered ``body_html`` has the rewritten URL and substituted title.
    - Custom labels are preserved verbatim; only the URL is swapped.
    - Anchor fragments survive.
    - Broken sibling links surface as ``SyncLog.errors`` entries naming the
      missing filename and the workshop slug.
    """

    def test_cross_page_links_resolve_to_platform_urls(self):
        folder = '2026-04-21-end-to-end-agent-deployment'
        self._write_workshop_yaml(
            folder=folder,
            slug='end-to-end-agent-deployment',
            title='End-to-end agent deployment',
        )
        # Three pages cross-linking each other so we cover forward,
        # backward, and self-named-text references.
        self._write_page(
            folder, '01-overview.md', title='Welcome and overview',
            body=(
                'The agentic-RAG explanation is in '
                '[02-starting-notebook.md](02-starting-notebook.md).\n'
                'See [10-qa.md](10-qa.md) for why and how.\n'
                'For tmux details see [the Q&A page](10-qa.md#tmux).\n'
            ),
        )
        self._write_page(
            folder, '02-starting-notebook.md',
            title='Part 1: The starting notebook',
            body='Background lives in [01-overview.md](01-overview.md).\n',
        )
        self._write_page(
            folder, '10-qa.md', title='Q&A: side discussions',
            body='Back to the [start](01-overview.md).\n',
        )

        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            sync_log.errors, [],
            f'Expected no errors, got: {sync_log.errors}',
        )

        workshop = Workshop.objects.get(slug='end-to-end-agent-deployment')
        overview = WorkshopPage.objects.get(workshop=workshop, slug='overview')

        # Stored markdown has the rewritten links — the bare filename is
        # gone and replaced with the title.
        self.assertIn(
            '[Part 1: The starting notebook]'
            '(/workshops/end-to-end-agent-deployment/starting-notebook)',
            overview.body,
        )
        self.assertIn(
            '[Q&A: side discussions]'
            '(/workshops/end-to-end-agent-deployment/qa)',
            overview.body,
        )
        self.assertIn(
            '[the Q&A page]'
            '(/workshops/end-to-end-agent-deployment/qa#tmux)',
            overview.body,
        )
        self.assertNotIn('](10-qa.md)', overview.body)
        self.assertNotIn('](02-starting-notebook.md)', overview.body)

        # Rendered HTML carries the right hrefs.
        self.assertIn(
            'href="/workshops/end-to-end-agent-deployment/qa"',
            overview.body_html,
        )
        self.assertIn(
            'href="/workshops/end-to-end-agent-deployment/qa#tmux"',
            overview.body_html,
        )
        self.assertIn(
            'href="/workshops/end-to-end-agent-deployment/starting-notebook"',
            overview.body_html,
        )
        # And no leftover bare-filename hrefs.
        self.assertNotIn('href="10-qa.md"', overview.body_html)
        self.assertNotIn('href="02-starting-notebook.md"', overview.body_html)

        # Backward reference (page 02 -> page 01) resolves too.
        starting = WorkshopPage.objects.get(
            workshop=workshop, slug='starting-notebook',
        )
        self.assertIn(
            'href="/workshops/end-to-end-agent-deployment/overview"',
            starting.body_html,
        )

    def test_broken_cross_page_link_surfaces_in_sync_log(self):
        folder = '2026-04-21-end-to-end-agent-deployment'
        self._write_workshop_yaml(
            folder=folder,
            slug='end-to-end-agent-deployment',
            title='End-to-end agent deployment',
        )
        # 99-deleted.md does not exist on disk.
        self._write_page(
            folder, '01-overview.md', title='Welcome and overview',
            body='Old: [gone](99-deleted.md).\n',
        )
        self._write_page(
            folder, '10-qa.md', title='Q&A: side discussions',
            body='Body.\n',
        )

        sync_log = sync_repo(self.source, self.repo)

        # The page itself still synced — the rewriter never aborts the page.
        workshop = Workshop.objects.get(slug='end-to-end-agent-deployment')
        overview = WorkshopPage.objects.get(workshop=workshop, slug='overview')
        # Broken link is left intact (visible to the author in the rendered
        # page) so they can spot it.
        self.assertIn('[gone](99-deleted.md)', overview.body)
        self.assertIn('href="99-deleted.md"', overview.body_html)

        # And the SyncLog has a warning naming the missing file and workshop.
        broken_link_errors = [
            e for e in sync_log.errors
            if '99-deleted.md' in e.get('error', '')
        ]
        self.assertEqual(len(broken_link_errors), 1)
        msg = broken_link_errors[0]['error']
        self.assertIn('99-deleted.md', msg)
        self.assertIn('end-to-end-agent-deployment', msg)
        # The error is attributed to the source page that contained the link.
        self.assertIn('01-overview.md', broken_link_errors[0]['file'])


class WorkshopSyncCopyFileTest(_WorkshopSyncFixtureBase):
    """Workshop landing description sourced from copy_file / README (issue #304).

    Resolution priority:
    1. ``copy_file: <name>`` set in workshop.yaml
    2. Implicit ``README.md`` at the workshop folder root
    3. Yaml ``description:``
    4. Empty string (no error)

    File source wins over yaml ``description:``; processing strips
    frontmatter, leading H1, rewrites image URLs and intra-workshop
    .md links. ``Workshop.save()`` then renders ``description_html``
    once via ``render_markdown``.
    """

    def _write_yaml_no_description(self, folder, slug='demo', extra=''):
        """Write a minimal workshop.yaml WITHOUT a description: field."""
        self._write_workshop_yaml(
            folder=folder, slug=slug, extra_yaml=extra,
        )

    def test_implicit_readme_becomes_description(self):
        folder = '2026/2026-04-21-demo'
        self._write_yaml_no_description(folder)
        # README starts with an H1 (GitHub-friendly) and contains a paragraph
        # plus a fenced code block. The H1 should be stripped by sync;
        # paragraphs and code block are preserved.
        self._write(
            f'{folder}/README.md',
            '# Demo Workshop\n\n'
            'Welcome to the demo workshop.\n\n'
            'A second paragraph here.\n\n'
            '```python\nprint("hi")\n```\n',
        )

        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            [e for e in sync_log.errors if e.get('severity') != 'info'],
            [],
            f'Expected no errors, got: {sync_log.errors}',
        )

        workshop = Workshop.objects.get(slug='demo')
        # Markdown body excludes the leading H1 (we don't want to duplicate
        # the workshop title rendered above the description).
        self.assertNotIn('# Demo Workshop', workshop.description)
        self.assertIn('Welcome to the demo workshop.', workshop.description)
        self.assertIn('A second paragraph here.', workshop.description)
        self.assertIn('```python', workshop.description)

        # description_html was rendered through render_markdown — codehilite
        # class on the fenced code block confirms the pipeline ran.
        self.assertIn('codehilite', workshop.description_html)
        self.assertIn('Welcome to the demo workshop.', workshop.description_html)
        # The leading H1 must NOT be re-introduced in the rendered HTML.
        self.assertNotRegex(workshop.description_html, r'<h1(?: id="[^"]*")?>Demo Workshop</h1>')

    def test_explicit_copy_file_wins(self):
        folder = '2026/2026-04-21-demo'
        self._write_yaml_no_description(
            folder, extra='copy_file: 01-intro.md\n',
        )
        # README also exists but copy_file overrides it.
        self._write(f'{folder}/README.md', '# README body\n\nReadme content.\n')
        self._write_page(
            folder, '01-intro.md', title='Intro',
            body='# Intro heading\n\nIntro body content.\n',
        )

        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            [e for e in sync_log.errors if e.get('severity') != 'info'],
            [],
        )

        workshop = Workshop.objects.get(slug='demo')
        self.assertIn('Intro body content.', workshop.description)
        self.assertNotIn('Readme content.', workshop.description)
        # Leading H1 from the source file should still be stripped.
        self.assertNotIn('# Intro heading', workshop.description)

        # 01-intro.md is also still synced as a tutorial page.
        page = WorkshopPage.objects.get(workshop=workshop, slug='intro')
        self.assertEqual(page.title, 'Intro')

    def test_yaml_description_used_when_no_file_source(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml='description: "Plain yaml description."\n',
        )
        # No README, no copy_file -> falls through to yaml description.

        sync_repo(self.source, self.repo)

        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.description, 'Plain yaml description.')
        self.assertIn('Plain yaml description.', workshop.description_html)

    def test_no_description_no_readme_no_copy_file_yields_empty(self):
        folder = '2026/2026-04-21-demo'
        self._write_yaml_no_description(folder)
        # Need at least one tutorial page to make the sync produce a
        # workshop row (workshop sync requires no pages, but include one
        # to mirror real layouts).
        self._write_page(folder, '01-only.md', title='Only')

        sync_log = sync_repo(self.source, self.repo)
        # No errors at all when nothing is configured.
        self.assertEqual(sync_log.errors, [])

        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.description, '')
        self.assertEqual(workshop.description_html, '')

    def test_file_wins_over_yaml_description_with_info_log(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml='description: "Stale yaml description."\n',
        )
        self._write(
            f'{folder}/README.md',
            'README body wins.\n',
        )

        sync_log = sync_repo(self.source, self.repo)

        workshop = Workshop.objects.get(slug='demo')
        self.assertIn('README body wins.', workshop.description)
        self.assertNotIn('Stale yaml description.', workshop.description)

        # An info-level note flags the shadowed yaml description.
        info_entries = [
            e for e in sync_log.errors
            if e.get('severity') == 'info'
            and 'shadowed' in e.get('error', '')
        ]
        self.assertEqual(
            len(info_entries), 1,
            f'Expected exactly one shadowing info note, got: {sync_log.errors}',
        )

    def test_copy_file_missing_logs_error_workshop_still_synced(self):
        folder = '2026/2026-04-21-demo'
        self._write_yaml_no_description(
            folder, extra='copy_file: missing.md\n',
        )
        # Add a page so the workshop is non-trivial.
        self._write_page(folder, '01-page.md', title='Page')

        sync_log = sync_repo(self.source, self.repo)

        # The workshop row IS still created; copy_file errors do NOT skip.
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.description, '')
        self.assertEqual(workshop.description_html, '')
        # Page sync still ran.
        self.assertTrue(
            WorkshopPage.objects.filter(workshop=workshop, slug='page').exists(),
        )

        not_found = [
            e for e in sync_log.errors
            if 'missing.md' in e.get('error', '')
            and 'not found' in e.get('error', '')
        ]
        self.assertEqual(len(not_found), 1, sync_log.errors)

    def test_copy_file_non_md_logs_error(self):
        folder = '2026/2026-04-21-demo'
        self._write_yaml_no_description(
            folder, extra='copy_file: notes.txt\n',
        )
        self._write(f'{folder}/notes.txt', 'plain text body')

        sync_log = sync_repo(self.source, self.repo)

        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.description, '')
        self.assertTrue(
            any(
                'notes.txt' in e.get('error', '')
                and '.md' in e.get('error', '')
                for e in sync_log.errors
            ),
            sync_log.errors,
        )

    def test_copy_file_path_traversal_fails_repo_before_workshop_mutation(self):
        folder = '2026/2026-04-21-demo'
        self._write_yaml_no_description(
            folder, extra='copy_file: ../other/README.md\n',
        )

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.status, 'failed')
        self.assertEqual(sync_log.errors[0]['step'], 'filesystem_boundary')
        self.assertEqual(sync_log.errors[0]['kind'], 'outside_checkout')
        self.assertFalse(Workshop.objects.filter(slug='demo').exists())

    def test_copy_file_subdir_logs_error(self):
        folder = '2026/2026-04-21-demo'
        self._write_yaml_no_description(
            folder, extra='copy_file: subdir/foo.md\n',
        )
        self._write(f'{folder}/subdir/foo.md', 'body')

        sync_log = sync_repo(self.source, self.repo)

        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.description, '')
        self.assertTrue(
            any(
                'must be a filename' in e.get('error', '')
                for e in sync_log.errors
            ),
            sync_log.errors,
        )

    def test_copy_file_empty_file_no_error_empty_description(self):
        # Use README.md for the empty-file case so it doesn't also get
        # picked up by the tutorial-page sync (page sync ignores README.md
        # by name; arbitrary blank .md files would fail title validation).
        folder = '2026/2026-04-21-demo'
        self._write_yaml_no_description(folder)
        self._write(f'{folder}/README.md', '')

        sync_log = sync_repo(self.source, self.repo)

        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.description, '')
        # No error when the file exists but is blank — the spec is explicit.
        self.assertEqual(
            [
                e for e in sync_log.errors
                if 'README.md' in e.get('error', '')
                and e.get('severity') != 'info'
            ],
            [],
            sync_log.errors,
        )

    def test_copy_file_only_frontmatter_no_error_empty_description(self):
        # Use the README.md path for the only-frontmatter case so the
        # workshop-page sync doesn't ALSO try to ingest the file (workshop
        # pages skip README.md by filename, so we don't get crossover noise).
        folder = '2026/2026-04-21-demo'
        self._write_yaml_no_description(folder)
        self._write(
            f'{folder}/README.md',
            '---\ntitle: Stub\n---\n',
        )

        sync_log = sync_repo(self.source, self.repo)

        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.description, '')
        self.assertEqual(
            [
                e for e in sync_log.errors
                if 'README.md' in e.get('error', '')
                and e.get('severity') != 'info'
            ],
            [],
            sync_log.errors,
        )

    def test_copy_file_error_isolated_other_workshops_sync(self):
        # Workshop A has a broken copy_file; workshop B is fine.
        self._write_workshop_yaml(
            folder='2026/2026-04-21-broken',
            content_id='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaa1',
            slug='broken',
            extra_yaml='copy_file: nope.md\n',
        )
        self._write_page(
            '2026/2026-04-21-broken', '01-x.md', title='X',
        )
        self._write_workshop_yaml(
            folder='2026/2026-04-21-good',
            content_id='aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaa2',
            slug='good',
        )
        self._write(
            '2026/2026-04-21-good/README.md',
            'Good workshop description.\n',
        )

        sync_repo(self.source, self.repo)

        # Both workshops created.
        broken = Workshop.objects.get(slug='broken')
        good = Workshop.objects.get(slug='good')
        self.assertEqual(broken.description, '')
        self.assertIn('Good workshop description.', good.description)

    def test_readme_link_resolves_to_workshop_landing(self):
        folder = '2026/2026-04-21-demo'
        self._write_yaml_no_description(folder, slug='ws')
        self._write(
            f'{folder}/README.md',
            'README content.\n',
        )
        self._write_page(
            folder, '10-qa.md', title='Q&A',
            body=(
                'See [README.md](README.md) and '
                '[the overview](README.md#getting-started) and '
                '[case-insensitive](readme.MD).\n'
            ),
        )

        sync_log = sync_repo(self.source, self.repo)

        # No "Unresolvable .md link" warning naming README.md.
        readme_link_errors = [
            e for e in sync_log.errors
            if 'README.md' in e.get('error', '')
            and 'Unresolvable' in e.get('error', '')
        ]
        self.assertEqual(
            readme_link_errors, [],
            f'Expected no README.md unresolvable warnings, got: '
            f'{readme_link_errors}',
        )

        page = WorkshopPage.objects.get(slug='qa')
        # Bare-filename label gets title-substituted to the workshop title.
        self.assertIn('[Demo Workshop](/workshops/ws)', page.body)
        # Custom label preserved with anchor.
        self.assertIn(
            '[the overview](/workshops/ws#getting-started)',
            page.body,
        )
        # Case-insensitive match still resolves.
        self.assertIn('](/workshops/ws)', page.body)

    def test_copy_file_links_to_landing_via_virtual_lookup(self):
        # When copy_file points at 01-intro.md, that filename also routes
        # to the landing for cross-page links (the file IS still synced as
        # a tutorial page, but a `[01-intro.md](01-intro.md)` reference
        # is treated as "the canonical landing source").
        folder = '2026/2026-04-21-demo'
        self._write_yaml_no_description(
            folder, slug='ws', extra='copy_file: 01-intro.md\n',
        )
        self._write_page(
            folder, '01-intro.md', title='Intro',
            body='Intro body.\n',
        )
        self._write_page(
            folder, '02-next.md', title='Next',
            body='Read [01-intro.md](01-intro.md).\n',
        )

        sync_repo(self.source, self.repo)

        next_page = WorkshopPage.objects.get(slug='next')
        # 01-intro.md routes to the workshop landing, not the tutorial URL,
        # and the visible label is title-substituted to the workshop title.
        self.assertIn('[Demo Workshop](/workshops/ws)', next_page.body)
        self.assertNotIn(
            '/workshops/ws/intro', next_page.body,
        )

    def test_readme_image_url_rewritten_on_landing(self):
        folder = '2026/2026-04-21-demo'
        self._write_yaml_no_description(folder, slug='ws')
        self._write(
            f'{folder}/README.md',
            'See ![arch](images/architecture.png)\n',
        )

        sync_repo(self.source, self.repo)

        workshop = Workshop.objects.get(slug='ws')
        # The image path is rewritten to a CDN-prefixed URL — bare path
        # is gone.
        self.assertNotIn('](images/architecture.png)', workshop.description)
        self.assertIn('architecture.png', workshop.description)
        # The rewrite uses the configured CDN base; check the prefix.
        from integrations.config import get_config
        cdn_base = get_config('CONTENT_CDN_BASE', '/static/content-images')
        self.assertIn(cdn_base, workshop.description)

    def test_resync_with_unchanged_readme_is_idempotent(self):
        folder = '2026/2026-04-21-demo'
        self._write_yaml_no_description(folder, slug='ws')
        self._write(f'{folder}/README.md', '# Title\n\nBody.\n')
        self._write_page(folder, '01-only.md', title='Only')

        first = sync_repo(self.source, self.repo)
        # Filter out info-level shadowing notes when counting errors.
        self.assertEqual(
            [e for e in first.errors if e.get('severity') != 'info'], [],
        )
        self.assertGreaterEqual(first.items_created, 1)

        second = sync_repo(self.source, self.repo)
        self.assertEqual(
            [e for e in second.errors if e.get('severity') != 'info'], [],
        )
        # No work to do on the second sync — description stays the same.
        self.assertEqual(second.items_created, 0)
        self.assertEqual(second.items_updated, 0)


class WorkshopRenameIdempotencyTest(_WorkshopSyncFixtureBase):
    """Renaming a workshop folder while keeping the same ``content_id`` and
    ``slug`` updates the existing Workshop row in place — no duplicate, no
    soft-delete of pages, no errors, no orphan Event row.

    Counterpart to ``CourseRenameIdempotencyTest`` /
    ``UnitRenameIdempotencyTest`` in ``test_github_sync.py`` /
    ``test_sync_edge_cases.py``. The class is named by intent so an
    engineer searching for "where is the workshop-rename idempotency
    test" can find it in one ``grep``.
    """

    def test_rename_workshop_folder_preserves_workshop_and_event_pks(self):
        original_folder = '2026/2026-04-21-demo'
        renamed_folder = '2026/2026-04-21-demo-renamed'
        content_id = SAMPLE_WORKSHOP_UUID

        # First sync at the original folder.
        self._write_workshop_yaml(
            folder=original_folder, content_id=content_id,
            slug='demo', title='Demo Workshop',
            extra_yaml=(
                'recording:\n'
                '  url: https://www.youtube.com/watch?v=h84rcRezNM4\n'
                '  required_level: 20\n'
            ),
        )
        self._write_page(original_folder, '01-overview.md', title='Overview')
        self._write_page(original_folder, '02-setup.md', title='Setup')

        first_log = sync_repo(self.source, self.repo)
        self.assertEqual(first_log.errors, [])

        original_workshop = Workshop.objects.get(slug='demo')
        original_workshop_pk = original_workshop.pk
        original_event_pk = original_workshop.event_id
        self.assertIsNotNone(original_event_pk)
        self.assertEqual(original_workshop.source_path, original_folder)
        original_page_pks = set(
            WorkshopPage.objects.filter(workshop=original_workshop)
            .values_list('pk', flat=True)
        )
        self.assertEqual(len(original_page_pks), 2)

        # Move the folder on disk: same ``content_id``, same ``slug``,
        # same page filenames — only the parent path changes.
        shutil.move(
            os.path.join(self.temp_dir, original_folder),
            os.path.join(self.temp_dir, renamed_folder),
        )

        # Second sync after the rename.
        second_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            second_log.errors, [],
            f'Expected no errors after rename, got: {second_log.errors}',
        )

        # No duplicate Workshop, no duplicate Event.
        self.assertEqual(
            Workshop.objects.count(), 1,
            'Folder rename must not create a duplicate Workshop.',
        )
        self.assertEqual(
            Event.objects.filter(slug='demo').count(), 1,
            'Folder rename must not create a duplicate Event.',
        )

        # Same Workshop pk, same Event pk — match by content_id / slug,
        # not by source_path.
        workshop_after = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop_after.pk, original_workshop_pk)
        self.assertEqual(workshop_after.event_id, original_event_pk)

        # ``source_path`` updated to the new folder — proves the lookup
        # went through the ``content_id`` path (not the legacy
        # ``source_path`` path which would have missed and inserted).
        self.assertEqual(workshop_after.source_path, renamed_folder)
        self.assertEqual(str(workshop_after.content_id), content_id)

        # Workshop is still published (no soft-delete to ``draft``).
        self.assertEqual(workshop_after.status, 'published')

        # Pages preserved — same pks, no duplicates.
        page_pks_after = set(
            WorkshopPage.objects.filter(workshop=workshop_after)
            .values_list('pk', flat=True)
        )
        self.assertEqual(
            page_pks_after, original_page_pks,
            'Workshop pages must keep their pks after a folder rename.',
        )


class WorkshopSyncCrossWorkshopLinkRewriteTest(_WorkshopSyncFixtureBase):
    """Issue #526: cross-workshop ``..``-relative and absolute-GitHub-URL
    links are rewritten at sync time to native ``/workshops/<slug>`` URLs.

    Two sibling workshops are synced from one repo so the cross-workshop
    lookup contains both. Workshop A's page body links to workshop B
    using the on-disk dated-slug folder name; the rewriter must turn the
    rendered ``href`` into the platform URL.
    """

    target_folder = '2026/2026-04-21-end-to-end-agent-deployment'
    source_folder = '2026/2026-05-05-lambda-agent-deployment'

    def _write_two_workshops(self, source_body):
        # Target workshop (linked TO).
        self._write_workshop_yaml(
            folder=self.target_folder,
            content_id='d754ae83-3f43-4c35-9737-f89205de5e3c',
            slug='end-to-end-agent-deployment',
            title='End-to-End Agent Deployment',
        )
        self._write_page(
            self.target_folder, '01-overview.md',
            title='Welcome and overview',
            body='Body of overview.\n',
        )
        self._write_page(
            self.target_folder, '10-qa.md', title='Q&A: side discussions',
            body='Body of Q&A.\n',
        )
        # Source workshop (linking FROM).
        self._write_workshop_yaml(
            folder=self.source_folder,
            content_id='3fe4f80c-dba1-4d20-a4dc-bbfc014bbf16',
            slug='lambda-agent-deployment',
            title='Deploying an Agent to AWS Lambda',
        )
        self._write_page(
            self.source_folder, '01-overview.md',
            title='Overview and setup',
            body=source_body,
        )

    def test_relative_cross_workshop_link_rewrites_to_native_url(self):
        body = (
            'A follow-up to '
            '[the previous workshop]'
            '(../2026-04-21-end-to-end-agent-deployment/).\n'
        )
        self._write_two_workshops(source_body=body)

        sync_log = sync_repo(self.source, self.repo)
        # Empty list — no warnings about cross-workshop being out-of-tree.
        cross_warnings = [
            e for e in sync_log.errors
            if 'Cross-workshop' in e.get('error', '')
        ]
        self.assertEqual(
            cross_warnings, [],
            f'Cross-workshop pass should resolve cleanly, got: {cross_warnings}',
        )

        source = Workshop.objects.get(slug='lambda-agent-deployment')
        page = WorkshopPage.objects.get(workshop=source, slug='overview')

        # Stored markdown body has the rewritten URL.
        self.assertIn(
            '[the previous workshop](/workshops/end-to-end-agent-deployment)',
            page.body,
        )
        # And the rendered HTML carries the right href.
        self.assertIn(
            'href="/workshops/end-to-end-agent-deployment"',
            page.body_html,
        )
        # The pre-rewrite URL must NOT appear in the rendered HTML.
        self.assertNotIn(
            'href="../2026-04-21-end-to-end-agent-deployment/"',
            page.body_html,
        )
        self.assertNotIn(
            'href="../2026-04-21-end-to-end-agent-deployment"',
            page.body_html,
        )

    def test_relative_cross_workshop_subpage_link_with_anchor(self):
        body = (
            '[setup details]'
            '(../2026-04-21-end-to-end-agent-deployment/'
            '01-overview.md#prerequisites)\n'
        )
        self._write_two_workshops(source_body=body)
        sync_repo(self.source, self.repo)
        source = Workshop.objects.get(slug='lambda-agent-deployment')
        page = WorkshopPage.objects.get(workshop=source, slug='overview')
        # Sub-page resolves through the target's pages map; anchor preserved.
        self.assertIn(
            '[setup details](/workshops/end-to-end-agent-deployment/'
            'overview#prerequisites)',
            page.body,
        )
        self.assertIn(
            'href="/workshops/end-to-end-agent-deployment/'
            'overview#prerequisites"',
            page.body_html,
        )

    def test_github_tree_url_cross_workshop_link_is_rewritten(self):
        body = (
            '[the workshop repo]'
            '(https://github.com/AI-Shipping-Labs/workshops-content/'
            'tree/main/2026/2026-04-21-end-to-end-agent-deployment)\n'
        )
        self._write_two_workshops(source_body=body)
        sync_repo(self.source, self.repo)
        source = Workshop.objects.get(slug='lambda-agent-deployment')
        page = WorkshopPage.objects.get(workshop=source, slug='overview')
        self.assertIn(
            '[the workshop repo](/workshops/end-to-end-agent-deployment)',
            page.body,
        )
        self.assertIn(
            'href="/workshops/end-to-end-agent-deployment"',
            page.body_html,
        )

    def test_unresolvable_cross_workshop_folder_surfaces_in_sync_log(self):
        body = '[gone](../2099-12-31-deleted-workshop/)\n'
        self._write_two_workshops(source_body=body)

        sync_log = sync_repo(self.source, self.repo)

        source = Workshop.objects.get(slug='lambda-agent-deployment')
        page = WorkshopPage.objects.get(workshop=source, slug='overview')
        # Original link is preserved verbatim.
        self.assertIn(
            '[gone](../2099-12-31-deleted-workshop/)',
            page.body,
        )

        broken = [
            e for e in sync_log.errors
            if '2099-12-31-deleted-workshop' in e.get('error', '')
        ]
        self.assertEqual(
            len(broken), 1,
            f'Expected one broken-link warning, got: {sync_log.errors}',
        )
        msg = broken[0]['error']
        self.assertIn('not found', msg)
        # The error is attributed to the source page that contained the link.
        self.assertIn('01-overview.md', broken[0]['file'])

    def test_unresolvable_single_level_link_does_not_double_warn(self):
        """Issue #1342 Part B: the sync-time relative-link detector must NOT
        add a second warning for a single-level ``../<folder>/`` link that the
        cross-workshop rewriter already flagged. The rewriter's "not found"
        warning is the single source of truth for these links."""
        body = '[gone](../2099-12-31-deleted-workshop/)\n'
        self._write_two_workshops(source_body=body)

        sync_log = sync_repo(self.source, self.repo)

        # The cross-workshop rewriter emits exactly one warning...
        cross = [
            e for e in sync_log.errors
            if 'Cross-workshop link' in e.get('error', '')
            and '2099-12-31-deleted-workshop' in e.get('error', '')
        ]
        self.assertEqual(len(cross), 1, f'got: {sync_log.errors}')
        # ...and the detect_relative_links guard adds NONE for the same link.
        relative = [
            e for e in sync_log.errors
            if 'Relative content-repo link' in e.get('error', '')
        ]
        self.assertEqual(
            relative, [],
            f'Detector must not double-warn on a rewriter-handled link, '
            f'got: {relative}',
        )

    def test_deeper_two_level_relative_link_still_warns(self):
        """Issue #1342 Part B's unique value: a DEEPER ``../../<month>/
        <workshop>/`` link is NOT processed by the cross-workshop rewriter
        (it 404s silently) — the relative-link detector must still catch it."""
        body = '[gone](../../2099/2099-12-31-deleted-workshop/)\n'
        self._write_two_workshops(source_body=body)

        sync_log = sync_repo(self.source, self.repo)

        source = Workshop.objects.get(slug='lambda-agent-deployment')
        page = WorkshopPage.objects.get(workshop=source, slug='overview')
        # The rewriter leaves the deeper link verbatim (out of its scope).
        self.assertIn(
            'href="../../2099/2099-12-31-deleted-workshop/"',
            page.body_html,
        )
        # The cross-workshop rewriter emits NO warning for a two-level link.
        cross = [
            e for e in sync_log.errors
            if 'Cross-workshop' in e.get('error', '')
        ]
        self.assertEqual(cross, [], f'got: {cross}')
        # But the relative-link detector must warn exactly once.
        relative = [
            e for e in sync_log.errors
            if 'Relative content-repo link' in e.get('error', '')
            and '../../2099/2099-12-31-deleted-workshop/' in e.get('error', '')
        ]
        self.assertEqual(len(relative), 1, f'got: {sync_log.errors}')

    def test_workshop_landing_description_cross_workshop_link_rewrites(self):
        """The README -> Workshop.description path is also rewritten."""
        # Target workshop (linked TO).
        self._write_workshop_yaml(
            folder=self.target_folder,
            content_id='d754ae83-3f43-4c35-9737-f89205de5e3c',
            slug='end-to-end-agent-deployment',
            title='End-to-End Agent Deployment',
        )
        self._write_page(
            self.target_folder, '01-overview.md', title='Overview',
            body='Body.\n',
        )
        # Source workshop with a README that points at the target.
        self._write_workshop_yaml(
            folder=self.source_folder,
            content_id='3fe4f80c-dba1-4d20-a4dc-bbfc014bbf16',
            slug='lambda-agent-deployment',
            title='Deploying an Agent to AWS Lambda',
        )
        # README.md becomes the workshop landing description (issue #304).
        self._write(
            f'{self.source_folder}/README.md',
            '# Lambda Agent Deployment\n\n'
            '[Previous workshop: end-to-end agent deployment]'
            '(../2026-04-21-end-to-end-agent-deployment/)\n',
        )
        self._write_page(
            self.source_folder, '01-overview.md', title='Overview',
            body='Body.\n',
        )

        sync_repo(self.source, self.repo)

        source = Workshop.objects.get(slug='lambda-agent-deployment')
        # Workshop.description is the rewritten markdown body.
        self.assertIn(
            '[Previous workshop: end-to-end agent deployment]'
            '(/workshops/end-to-end-agent-deployment)',
            source.description,
        )
        # And the rendered description_html carries the right href.
        self.assertIn(
            'href="/workshops/end-to-end-agent-deployment"',
            source.description_html,
        )


class WorkshopPageAccessOverrideSyncTest(_WorkshopSyncFixtureBase):
    """Sync tests for the per-page ``access:`` frontmatter key (issue #571).

    Covers all four shapes the dispatcher must handle:
    - ``access: open`` produces ``required_level=0``.
    - ``access: registered`` produces ``required_level=5``.
    - Missing ``access:`` produces ``required_level=None`` (inherit).
    - Invalid string and landing-invariant violations land in
      ``stats['errors']`` without mutating rows.
    """

    def test_access_open_registered_and_inherit(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            pages_required_level=10,  # Basic by default
            landing_required_level=0,
        )
        self._write_page(
            folder, '01-overview.md', title='Overview',
            extra_frontmatter='access: open\n',
            body='Body.\n',
        )
        self._write_page(
            folder, '02-deep-dive.md', title='Deep Dive',
            body='Body.\n',
        )
        self._write_page(
            folder, '03-wrap-up.md', title='Wrap Up',
            extra_frontmatter='access: registered\n',
            body='Body.\n',
        )

        sync_log = sync_repo(self.source, self.repo)

        # No errors for these three files.
        error_files = {e.get('file') for e in (sync_log.errors or [])}
        self.assertNotIn(f'{folder}/01-overview.md', error_files)
        self.assertNotIn(f'{folder}/02-deep-dive.md', error_files)
        self.assertNotIn(f'{folder}/03-wrap-up.md', error_files)

        overview = WorkshopPage.objects.get(slug='overview')
        deep_dive = WorkshopPage.objects.get(slug='deep-dive')
        wrap_up = WorkshopPage.objects.get(slug='wrap-up')

        self.assertEqual(overview.required_level, 0)
        self.assertIsNone(deep_dive.required_level)
        self.assertEqual(wrap_up.required_level, 5)

    def test_invalid_access_value_logs_error_and_skips_page(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder, pages_required_level=10)
        self._write_page(
            folder, '01-overview.md', title='Overview',
            extra_frontmatter='access: invalid-name\n',
            body='Body.\n',
        )

        sync_log = sync_repo(self.source, self.repo)

        # A per-file error entry must mention the offending file.
        bad_entries = [
            e for e in (sync_log.errors or [])
            if e.get('file') == f'{folder}/01-overview.md'
        ]
        self.assertTrue(
            bad_entries,
            f'Expected a sync error for the bad access value, got: '
            f'{sync_log.errors}',
        )
        # The error message references the invalid value.
        self.assertIn('invalid-name', bad_entries[0]['error'])
        # No WorkshopPage row was created for the bad file.
        self.assertFalse(
            WorkshopPage.objects.filter(slug='overview').exists(),
            'Workshop page must not be created when access value is invalid.',
        )

    def test_override_below_landing_logs_error_and_skips(self):
        folder = '2026/2026-04-21-demo'
        # Workshop landing gate is 10 (Basic); ``access: open`` (0) on a
        # page would be more accessible than the landing → reject.
        self._write_workshop_yaml(
            folder=folder, pages_required_level=10,
            landing_required_level=10,
        )
        self._write_page(
            folder, '01-overview.md', title='Overview',
            extra_frontmatter='access: open\n',
            body='Body.\n',
        )

        sync_log = sync_repo(self.source, self.repo)

        bad_entries = [
            e for e in (sync_log.errors or [])
            if e.get('file') == f'{folder}/01-overview.md'
        ]
        self.assertTrue(
            bad_entries,
            f'Expected a sync error for the landing-invariant violation, '
            f'got: {sync_log.errors}',
        )
        # The error message names the violation.
        self.assertIn(
            'landing_required_level', bad_entries[0]['error'],
        )
        # No row created for the rejected page.
        self.assertFalse(
            WorkshopPage.objects.filter(slug='overview').exists(),
        )

    def test_resync_preserves_existing_row_when_override_invalid(self):
        """A previously-valid row must not be mutated when its frontmatter
        becomes invalid on a re-sync — landing-invariant violations skip
        the page rather than corrupting the stored value."""
        folder = '2026/2026-04-21-demo'
        # First sync: valid open override against landing=0.
        self._write_workshop_yaml(
            folder=folder, pages_required_level=10,
            landing_required_level=0,
        )
        self._write_page(
            folder, '01-overview.md', title='Overview',
            extra_frontmatter='access: open\n',
            body='Body.\n',
        )
        sync_repo(self.source, self.repo)
        page = WorkshopPage.objects.get(slug='overview')
        self.assertEqual(page.required_level, 0)
        page_pk = page.pk

        # Re-sync with a stricter landing: ``access: open`` now violates
        # the invariant. The dispatcher records an error and skips the
        # page so the stored row is left alone (idempotency / fail-safe).
        # Rewrite the yaml with a new landing level.
        from pathlib import Path

        yaml_text = (
            'content_id: aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa\n'
            'slug: demo\n'
            'title: Demo Workshop\n'
            'date: 2026-04-21\n'
            'pages_required_level: 10\n'
            'landing_required_level: 10\n'
            'instructors: [alexey-grigorev]\n'
        )
        Path(self.temp_dir, folder, 'workshop.yaml').write_text(yaml_text)
        sync_log = sync_repo(self.source, self.repo)

        bad_entries = [
            e for e in (sync_log.errors or [])
            if e.get('file') == f'{folder}/01-overview.md'
        ]
        self.assertTrue(
            bad_entries,
            'Re-sync must record a landing-invariant error for the bad page.',
        )
        # Row still exists, with its original required_level untouched.
        page_reloaded = WorkshopPage.objects.get(pk=page_pk)
        self.assertEqual(page_reloaded.required_level, 0)


class WorkshopSyncMaterialsTest(_WorkshopSyncFixtureBase):
    """Issue #646: workshop-level ``materials:`` parsing and validation.

    - Top-level ``materials:`` on workshop.yaml populates
      ``Workshop.materials``.
    - ``recording.materials`` continues to populate ``Event.materials``
      unchanged; both blocks can coexist on the same yaml.
    - Bad shape (string instead of dict, missing title/url) fails the
      workshop sync with an error in ``stats['errors']`` and no
      Workshop row written.
    """

    def test_sync_populates_workshop_materials_from_yaml(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml=(
                'materials:\n'
                '  - { title: "Slides", url: "https://example.com/slides", type: "slides" }\n'
                '  - { title: "Repo",   url: "https://github.com/example/repo" }\n'
            ),
        )
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.errors, [])
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(len(workshop.materials), 2)
        self.assertEqual(workshop.materials[0]['title'], 'Slides')
        self.assertEqual(
            workshop.materials[0]['url'], 'https://example.com/slides',
        )
        self.assertEqual(workshop.materials[0]['type'], 'slides')
        self.assertEqual(workshop.materials[1]['title'], 'Repo')
        # type is optional and omitted here.
        self.assertNotIn('type', workshop.materials[1])

    def test_sync_keeps_event_materials_from_recording_block(self):
        """Both ``materials:`` (workshop-level) and ``recording.materials:``
        (event-level) can coexist and are written to different stores."""
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml=(
                'materials:\n'
                '  - { title: "WorkshopDoc", url: "https://example.com/ws-doc" }\n'
                'recording:\n'
                '  url: https://www.youtube.com/watch?v=abc\n'
                '  required_level: 20\n'
                '  materials:\n'
                '    - { title: "RecordingDoc", url: "https://example.com/rec-doc" }\n'
            ),
        )
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.errors, [])
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(len(workshop.materials), 1)
        self.assertEqual(workshop.materials[0]['title'], 'WorkshopDoc')

        event = Event.objects.get(slug='demo')
        self.assertEqual(len(event.materials), 1)
        self.assertEqual(event.materials[0]['title'], 'RecordingDoc')

        # Resolution rule prefers workshop-level even when event has its own.
        self.assertEqual(
            workshop.resolved_materials[0]['title'], 'WorkshopDoc',
        )

    def test_sync_workshop_with_empty_materials_falls_back_to_event(self):
        """Empty ``materials:`` (or omitted) -> resolved_materials uses event."""
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml=(
                'recording:\n'
                '  url: https://www.youtube.com/watch?v=abc\n'
                '  required_level: 20\n'
                '  materials:\n'
                '    - { title: "OnlyEventDoc", url: "https://example.com/ev" }\n'
            ),
        )
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(sync_log.errors, [])
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.materials, [])
        # resolved_materials picks up the event materials.
        self.assertEqual(len(workshop.resolved_materials), 1)
        self.assertEqual(
            workshop.resolved_materials[0]['title'], 'OnlyEventDoc',
        )

    def test_sync_rejects_workshop_with_malformed_materials_item(self):
        folder = '2026/2026-04-21-demo'
        # A bare string instead of a dict in the materials list.
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml=(
                'materials:\n'
                '  - "not-a-dict"\n'
            ),
        )
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_log = sync_repo(self.source, self.repo)

        self.assertTrue(
            any('materials' in (e.get('error') or '') for e in sync_log.errors),
            f'Expected a materials error in sync_log.errors, got: '
            f'{sync_log.errors}',
        )
        # Workshop row is not written (whole workshop skipped on
        # validation error, matching other yaml errors).
        self.assertFalse(Workshop.objects.filter(slug='demo').exists())

    def test_sync_rejects_workshop_materials_missing_url(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml=(
                'materials:\n'
                '  - { title: "MissingURL" }\n'
            ),
        )
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_log = sync_repo(self.source, self.repo)

        self.assertTrue(
            any('url' in (e.get('error') or '') for e in sync_log.errors),
            f'Expected a url-missing error in sync_log.errors, got: '
            f'{sync_log.errors}',
        )
        self.assertFalse(Workshop.objects.filter(slug='demo').exists())

    def test_sync_rejects_workshop_materials_missing_title(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml=(
                'materials:\n'
                '  - { url: "https://example.com/notitle" }\n'
            ),
        )
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_log = sync_repo(self.source, self.repo)

        self.assertTrue(
            any('title' in (e.get('error') or '') for e in sync_log.errors),
            f'Expected a title-missing error in sync_log.errors, got: '
            f'{sync_log.errors}',
        )
        self.assertFalse(Workshop.objects.filter(slug='demo').exists())


class WorkshopSyncBannerBackfillTest(_WorkshopSyncFixtureBase):
    """Issue #900: the banner enqueue runs on every sync, not only on change.

    The enqueue helper is patched out so we assert purely on the gating:
    a previously-synced cover-less workshop with an empty ``auto_banner_url``
    must get a render enqueued again on a no-op re-sync (the helper's own
    short-circuit only holds once the render actually persisted a URL).
    """

    DISPATCH_PATCH = (
        'integrations.services.banner_generator.dispatch.async_task'
    )

    def setUp(self):
        super().setUp()
        from integrations.config import clear_config_cache
        from integrations.models import IntegrationSetting
        for key, value in (
            ('BANNER_GENERATOR_FUNCTION_URL', 'https://lambda.example.com/'),
            ('BANNER_GENERATOR_AUTH_TOKEN', 'token-abc'),
            ('AWS_S3_CONTENT_BUCKET', 'content-bucket'),
            ('CONTENT_CDN_BASE', 'https://cdn.example.com'),
        ):
            IntegrationSetting.objects.update_or_create(
                key=key,
                defaults={
                    'value': value, 'is_secret': False,
                    'group': 'banner_generator', 'description': '',
                },
            )
        clear_config_cache()
        self.addCleanup(clear_config_cache)

    def _write_demo_workshop(self):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder)
        self._write_page(folder, '01-overview.md', title='Overview')

    def _workshop_enqueue_calls(self, mock_async, workshop_pk):
        return [
            call for call in mock_async.call_args_list
            if len(call.args) >= 3
            and call.args[1] == 'workshop'
            and call.args[2] == workshop_pk
        ]

    @patch(DISPATCH_PATCH)
    def test_cover_less_workshop_re_enqueues_on_noop_resync(self, mock_async):
        self._write_demo_workshop()
        sync_repo(self.source, self.repo)
        workshop = Workshop.objects.get(slug='demo')
        # First render was "lost": auto_banner_url stays empty (the worker
        # never ran in the test). Simulate that state explicitly.
        self.assertEqual(workshop.auto_banner_url, '')
        mock_async.reset_mock()

        # Second sync with no content change.
        sync_repo(self.source, self.repo)

        calls = self._workshop_enqueue_calls(mock_async, workshop.pk)
        self.assertEqual(
            len(calls), 1,
            'A cover-less workshop with empty auto_banner_url must be '
            're-enqueued on a no-op re-sync (issue #900 backfill).',
        )

    @patch(DISPATCH_PATCH)
    def test_workshop_with_cover_image_is_not_enqueued(self, mock_async):
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(
            folder=folder,
            extra_yaml='cover_image: https://cdn.example.com/cover.png\n',
        )
        self._write_page(folder, '01-overview.md', title='Overview')
        sync_repo(self.source, self.repo)
        workshop = Workshop.objects.get(slug='demo')
        self.assertTrue(workshop.cover_image_url)
        calls = self._workshop_enqueue_calls(mock_async, workshop.pk)
        self.assertEqual(
            len(calls), 0,
            'A workshop with a cover image must not get a banner render '
            '(the cover-wins short-circuit holds).',
        )

    @patch(DISPATCH_PATCH)
    def test_workshop_with_matching_banner_hash_not_re_enqueued(
        self, mock_async,
    ):
        from integrations.services.banner_generator.dispatch import title_hash
        self._write_demo_workshop()
        sync_repo(self.source, self.repo)
        workshop = Workshop.objects.get(slug='demo')
        # Simulate a successful prior render: banner URL + matching hash.
        Workshop.objects.filter(pk=workshop.pk).update(
            auto_banner_url='https://cdn.example.com/banners/workshop/x.jpg',
            auto_banner_title_hash=title_hash(workshop.title),
        )
        mock_async.reset_mock()

        sync_repo(self.source, self.repo)

        calls = self._workshop_enqueue_calls(mock_async, workshop.pk)
        self.assertEqual(
            len(calls), 0,
            'A workshop with a populated banner + matching title hash must '
            'not be re-rendered on a no-op re-sync.',
        )


class WorkshopSyncExplicitEventLinkTest(_WorkshopSyncFixtureBase):
    """Issue #879: explicit ``event_id`` / ``event_slug`` link model.

    A GitHub workshop can declare which existing Studio event it belongs to.
    The reference binds the workshop to that exact event, updates content
    fields only, and never mints a duplicate or flips the event's origin.
    """

    def _make_studio_event(self, *, slug, title='Take-Home Assignment Live'):
        """A Studio-authored event (origin='studio', source_repo='')."""
        return Event.objects.create(
            slug=slug,
            title=title,
            start_datetime=datetime(2026, 4, 21, 15, 0, tzinfo=dt_timezone.utc),
            status='upcoming',
            timezone='America/New_York',
            platform='zoom',
            zoom_meeting_id='111-222-333',
            zoom_join_url='https://zoom.us/j/111222333',
            published=True,
        )

    def _write_recording_workshop(self, *, folder='2026/2026-04-21-demo',
                                   slug='demo', extra_link_yaml=''):
        self._write_workshop_yaml(
            folder=folder,
            slug=slug,
            title='Demo Workshop',
            extra_yaml=(
                extra_link_yaml +
                'recording:\n'
                '  url: https://www.youtube.com/watch?v=linked\n'
                '  embed_url: https://www.youtube.com/embed/linked\n'
                '  required_level: 20\n'
                '  timestamps:\n'
                '    - { time: "00:00", title: "Intro" }\n'
            ),
        )
        self._write_page(folder, '01-overview.md', title='Overview')

    def test_links_to_existing_studio_event_by_id(self):
        event = self._make_studio_event(slug='take-home-live')
        events_before = Event.objects.count()

        self._write_recording_workshop(
            extra_link_yaml=f'event_id: {event.pk}\n',
        )
        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            sync_log.errors, [], f'Unexpected errors: {sync_log.errors}',
        )

        # No new event minted.
        self.assertEqual(Event.objects.count(), events_before)
        self.assertEqual(
            Event.objects.filter(slug='demo').count(), 0,
            'A workshop-slug event must NOT be created when an explicit '
            'event_id resolves.',
        )

        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.event_id, event.pk)

        event.refresh_from_db()
        # Operational fields untouched.
        self.assertEqual(
            event.start_datetime,
            datetime(2026, 4, 21, 15, 0, tzinfo=dt_timezone.utc),
        )
        self.assertEqual(event.status, 'upcoming')
        self.assertEqual(event.zoom_meeting_id, '111-222-333')
        self.assertEqual(event.zoom_join_url, 'https://zoom.us/j/111222333')
        # Origin invariant preserved — no flip.
        self.assertEqual(event.origin, 'studio')
        self.assertFalse(event.source_repo)
        # Content fields DID carry over.
        self.assertEqual(event.title, 'Demo Workshop')
        self.assertEqual(
            event.recording_url, 'https://www.youtube.com/watch?v=linked',
        )
        self.assertEqual(
            event.timestamps,
            [{'time_seconds': 0, 'label': 'Intro'}],
        )

    def test_links_to_existing_studio_event_by_slug(self):
        event = self._make_studio_event(slug='take-home-live')
        events_before = Event.objects.count()

        self._write_recording_workshop(
            extra_link_yaml='event_slug: take-home-live\n',
        )
        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            sync_log.errors, [], f'Unexpected errors: {sync_log.errors}',
        )

        self.assertEqual(Event.objects.count(), events_before)
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.event_id, event.pk)

        event.refresh_from_db()
        self.assertEqual(event.origin, 'studio')
        self.assertFalse(event.source_repo)
        self.assertEqual(
            event.recording_url, 'https://www.youtube.com/watch?v=linked',
        )

    def test_event_id_takes_precedence_over_event_slug(self):
        target = self._make_studio_event(slug='target-event', title='Target')
        decoy = self._make_studio_event(slug='decoy-event', title='Decoy')

        self._write_recording_workshop(
            extra_link_yaml=(
                f'event_id: {target.pk}\n'
                'event_slug: decoy-event\n'
            ),
        )
        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            sync_log.errors, [], f'Unexpected errors: {sync_log.errors}',
        )

        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(
            workshop.event_id, target.pk,
            'event_id must win over a conflicting event_slug.',
        )
        decoy.refresh_from_db()
        self.assertNotEqual(decoy.title, 'Demo Workshop')
        self.assertEqual(decoy.recording_url, '')

    def test_unresolved_event_id_records_error_and_creates_no_event(self):
        events_before = Event.objects.count()

        self._write_recording_workshop(
            extra_link_yaml='event_id: 99999\n',
        )
        sync_log = sync_repo(self.source, self.repo)

        # No duplicate, no fallback create.
        self.assertEqual(Event.objects.count(), events_before)
        self.assertEqual(Event.objects.filter(slug='demo').count(), 0)

        workshop = Workshop.objects.get(slug='demo')
        self.assertIsNone(workshop.event_id)

        # A clear error is surfaced.
        self.assertTrue(
            any(
                '99999' in (err.get('error') or '')
                and 'demo' in (err.get('error') or '')
                for err in sync_log.errors
            ),
            f'Expected a bad-reference error, got: {sync_log.errors}',
        )

    def test_unresolved_event_slug_records_error_and_creates_no_event(self):
        events_before = Event.objects.count()

        self._write_recording_workshop(
            extra_link_yaml='event_slug: does-not-exist\n',
        )
        sync_log = sync_repo(self.source, self.repo)

        self.assertEqual(Event.objects.count(), events_before)
        self.assertEqual(Event.objects.filter(slug='demo').count(), 0)
        workshop = Workshop.objects.get(slug='demo')
        self.assertIsNone(workshop.event_id)
        self.assertTrue(
            any(
                'does-not-exist' in (err.get('error') or '')
                for err in sync_log.errors
            ),
            f'Expected a bad-reference error, got: {sync_log.errors}',
        )

    def test_no_reference_keeps_legacy_create_behaviour(self):
        """Regression guard: no event_id/event_slug -> legacy create path."""
        self._write_recording_workshop()  # no link keys
        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            sync_log.errors, [], f'Unexpected errors: {sync_log.errors}',
        )

        # The legacy path mints a workshop-slug event.
        event = Event.objects.get(slug='demo')
        self.assertEqual(event.kind, 'workshop')
        self.assertEqual(event.origin, 'github')
        self.assertEqual(event.source_repo, self.source.repo_name)
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.event_id, event.pk)

    def test_resync_with_event_id_is_idempotent(self):
        event = self._make_studio_event(slug='take-home-live')
        events_before = Event.objects.count()

        self._write_recording_workshop(
            extra_link_yaml=f'event_id: {event.pk}\n',
        )
        sync_repo(self.source, self.repo)
        self.assertEqual(Event.objects.count(), events_before)

        # Second sync — still exactly one event, link unchanged, origin kept.
        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            sync_log.errors, [], f'Unexpected errors: {sync_log.errors}',
        )
        self.assertEqual(Event.objects.count(), events_before)
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.event_id, event.pk)
        event.refresh_from_db()
        self.assertEqual(event.origin, 'studio')
        self.assertFalse(event.source_repo)


class WorkshopSyncTitleDateHeuristicTest(_WorkshopSyncFixtureBase):
    """Issue #880: title+date dedup heuristic for the no-reference case.

    Resolution order is explicit reference -> slug match -> single title+date
    heuristic match -> create. The heuristic links a GitHub workshop to an
    existing Studio event when EXACTLY ONE event matches on the same calendar
    day AND normalized title, even without an explicit ``event_id`` — so a
    forgotten link still does not mint a duplicate. Ambiguous matches refuse to
    guess; zero matches fall through to the logged auto-create.

    The fixture workshop is ``Demo Workshop`` dated ``2026-04-21`` (slug
    ``demo``) with a recording, so a matching event must share that title and
    day but a DIFFERENT slug (a same-slug event is covered by the slug-match
    path, not the heuristic).
    """

    def _make_studio_event(self, *, slug, title='Demo Workshop',
                           start_datetime=None):
        return Event.objects.create(
            slug=slug,
            title=title,
            start_datetime=start_datetime or datetime(
                2026, 4, 21, 15, 0, tzinfo=dt_timezone.utc,
            ),
            status='upcoming',
            timezone='America/New_York',
            platform='zoom',
            zoom_meeting_id='111-222-333',
            zoom_join_url='https://zoom.us/j/111222333',
            published=True,
        )

    def _write_recording_workshop(self, *, slug='demo', title='Demo Workshop',
                                  extra_link_yaml=''):
        self._write_workshop_yaml(
            folder='2026/2026-04-21-demo',
            slug=slug,
            title=title,
            extra_yaml=(
                extra_link_yaml +
                'recording:\n'
                '  url: https://www.youtube.com/watch?v=linked\n'
                '  embed_url: https://www.youtube.com/embed/linked\n'
                '  required_level: 20\n'
            ),
        )
        self._write_page('2026/2026-04-21-demo', '01-overview.md',
                         title='Overview')

    def test_single_title_date_match_links_without_creating(self):
        """Forgotten link still does not duplicate (title+date match)."""
        event = self._make_studio_event(slug='take-home-live')
        events_before = Event.objects.count()

        self._write_recording_workshop()  # no event_id
        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            sync_log.errors, [], f'Unexpected errors: {sync_log.errors}',
        )

        # No second event minted; the workshop-slug event is NOT created.
        self.assertEqual(Event.objects.count(), events_before)
        self.assertEqual(
            Event.objects.filter(slug='demo').count(), 0,
            'The heuristic must link the existing event, not mint a '
            'workshop-slug duplicate.',
        )

        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.event_id, event.pk)

        event.refresh_from_db()
        # Operational fields and origin untouched.
        self.assertEqual(
            event.start_datetime,
            datetime(2026, 4, 21, 15, 0, tzinfo=dt_timezone.utc),
        )
        self.assertEqual(event.status, 'upcoming')
        self.assertEqual(event.zoom_meeting_id, '111-222-333')
        self.assertEqual(event.origin, 'studio')
        self.assertFalse(event.source_repo)
        # Content fields carried over from the workshop.
        self.assertEqual(
            event.recording_url, 'https://www.youtube.com/watch?v=linked',
        )

    def test_case_and_whitespace_differences_still_match(self):
        """Normalized titles match across case/whitespace differences."""
        event = self._make_studio_event(
            slug='take-home-live', title='  Demo   Workshop ',
        )
        events_before = Event.objects.count()

        self._write_recording_workshop(title='demo workshop')
        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            sync_log.errors, [], f'Unexpected errors: {sync_log.errors}',
        )

        self.assertEqual(Event.objects.count(), events_before)
        self.assertEqual(Event.objects.filter(slug='demo').count(), 0)
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.event_id, event.pk)

    def test_ambiguous_match_refuses_to_guess(self):
        """Two same-day same-title events -> no link, no create, an error."""
        self._make_studio_event(slug='office-hours-a', title='Demo Workshop')
        self._make_studio_event(slug='office-hours-b', title='Demo Workshop')
        events_before = Event.objects.count()

        self._write_recording_workshop()  # no event_id
        sync_log = sync_repo(self.source, self.repo)

        # No link, no duplicate created.
        self.assertEqual(Event.objects.count(), events_before)
        self.assertEqual(Event.objects.filter(slug='demo').count(), 0)
        workshop = Workshop.objects.get(slug='demo')
        self.assertIsNone(workshop.event_id)

        # A clear error tells the author to set an explicit event_id.
        self.assertTrue(
            any(
                'event_id' in (err.get('error') or '')
                and 'demo' in (err.get('error') or '')
                for err in sync_log.errors
            ),
            f'Expected an ambiguity error, got: {sync_log.errors}',
        )

    def test_different_calendar_day_does_not_match(self):
        """A same-title event on a different day must not link."""
        other_day = self._make_studio_event(
            slug='take-home-live',
            start_datetime=datetime(2026, 4, 22, 15, 0, tzinfo=dt_timezone.utc),
        )
        events_before = Event.objects.count()

        self._write_recording_workshop()  # no event_id, workshop dated 04-21
        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            sync_log.errors, [], f'Unexpected errors: {sync_log.errors}',
        )

        # No wrong link; the fallback create mints exactly one new event.
        created = Event.objects.get(slug='demo')
        self.assertEqual(created.kind, 'workshop')
        self.assertEqual(created.origin, 'github')
        self.assertEqual(Event.objects.count(), events_before + 1)
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.event_id, created.pk)
        # The off-day event stays unlinked and untouched.
        other_day.refresh_from_db()
        self.assertEqual(other_day.origin, 'studio')
        self.assertEqual(other_day.recording_url, '')

    def test_zero_match_creates_logged_github_fallback(self):
        """No-match policy: auto-create one github-origin workshop event."""
        events_before = Event.objects.count()

        self._write_recording_workshop()  # no matching studio event at all
        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            sync_log.errors, [], f'Unexpected errors: {sync_log.errors}',
        )

        self.assertEqual(Event.objects.count(), events_before + 1)
        event = Event.objects.get(slug='demo')
        self.assertEqual(event.kind, 'workshop')
        self.assertEqual(event.origin, 'github')
        self.assertEqual(event.source_repo, self.source.repo_name)
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.event_id, event.pk)

    def test_explicit_reference_takes_priority_over_heuristic(self):
        """An explicit event_id wins even if another event would match."""
        target = self._make_studio_event(slug='target-event', title='Target')
        # A decoy that the title+date heuristic WOULD have matched.
        decoy = self._make_studio_event(
            slug='heuristic-decoy', title='Demo Workshop',
        )
        events_before = Event.objects.count()

        self._write_recording_workshop(
            extra_link_yaml=f'event_id: {target.pk}\n',
        )
        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            sync_log.errors, [], f'Unexpected errors: {sync_log.errors}',
        )

        self.assertEqual(Event.objects.count(), events_before)
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(
            workshop.event_id, target.pk,
            'Explicit event_id must win over the title+date heuristic.',
        )
        # The decoy is neither linked nor overwritten.
        decoy.refresh_from_db()
        self.assertNotEqual(workshop.event_id, decoy.pk)
        self.assertEqual(decoy.recording_url, '')

    def test_slug_match_still_wins_over_heuristic(self):
        """Regression: a slug-equal event links via the slug step, not the
        heuristic — even when a different-slug title+date event also exists."""
        slug_event = self._make_studio_event(slug='demo', title='Other Title')
        # A competing title+date heuristic candidate on a different slug.
        self._make_studio_event(slug='heuristic-candidate', title='Demo Workshop')
        events_before = Event.objects.count()

        self._write_recording_workshop()  # no event_id
        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            sync_log.errors, [], f'Unexpected errors: {sync_log.errors}',
        )

        self.assertEqual(Event.objects.count(), events_before)
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(
            workshop.event_id, slug_event.pk,
            'The slug-match step must take priority over the heuristic.',
        )

    def test_resync_after_heuristic_link_is_idempotent(self):
        """A heuristic link survives a second sync without duplicating."""
        event = self._make_studio_event(slug='take-home-live')
        events_before = Event.objects.count()

        self._write_recording_workshop()  # no event_id
        sync_repo(self.source, self.repo)
        self.assertEqual(Event.objects.count(), events_before)

        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            sync_log.errors, [], f'Unexpected errors: {sync_log.errors}',
        )
        self.assertEqual(Event.objects.count(), events_before)
        self.assertEqual(Event.objects.filter(slug='demo').count(), 0)
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.event_id, event.pk)
        event.refresh_from_db()
        self.assertEqual(event.origin, 'studio')
        self.assertFalse(event.source_repo)


class WorkshopSyncDoesNotResurrectMergedDuplicateTest(_WorkshopSyncFixtureBase):
    """Issue #881 §3: a post-merge re-sync must not resurrect the duplicate.

    Reproduces the May-19-style pre-fix state — a ``origin='github',
    kind='workshop'`` duplicate event minted with ``slug == workshop.slug`` and
    the workshop pointing at it, alongside the canonical Studio event for the
    same session — then merges the pair and re-syncs. After the merge the
    workshop links to the canonical event and the duplicate is retired; the
    re-sync (with #879/#880 in place) must leave exactly one published event
    (the canonical) and keep the workshop linked to it.
    """

    def _write_recording_workshop(self):
        self._write_workshop_yaml(
            folder='2026/2026-04-21-demo',
            slug='demo',
            title='Demo Workshop',
            extra_yaml=(
                'recording:\n'
                '  url: https://www.youtube.com/watch?v=linked\n'
                '  embed_url: https://www.youtube.com/embed/linked\n'
                '  required_level: 20\n'
            ),
        )
        self._write_page('2026/2026-04-21-demo', '01-overview.md',
                         title='Overview')

    def test_resync_after_merge_leaves_one_event_and_keeps_link(self):
        from events.services.event_merge import merge_duplicate_events

        # Canonical Studio event for the same session.
        canonical = Event.objects.create(
            slug='take-home-live', title='Demo Workshop',
            start_datetime=datetime(2026, 4, 21, 15, 0, tzinfo=dt_timezone.utc),
            origin='studio', source_repo='', status='upcoming', published=True,
        )
        # The pre-#879/#880 github duplicate minted with slug == workshop.slug.
        duplicate = Event.objects.create(
            slug='demo', title='Demo Workshop',
            start_datetime=datetime(2026, 4, 21, 0, 0, tzinfo=dt_timezone.utc),
            origin='github', source_repo=self.source.repo_name,
            kind='workshop', status='completed', published=True,
            source_path='2026/2026-04-21-demo/workshop.yaml',
            content_id=uuid.uuid4(),
        )
        self._write_recording_workshop()
        # Sync once: the slug-match step links the workshop to the duplicate.
        sync_repo(self.source, self.repo)
        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.event_id, duplicate.pk)

        # Merge the pair into the canonical Studio event.
        merge_duplicate_events(
            canonical, duplicate, actor_label='test', dry_run=False)
        workshop.refresh_from_db()
        self.assertEqual(workshop.event_id, canonical.pk)
        duplicate.refresh_from_db()
        self.assertEqual(duplicate.status, 'cancelled')

        # Re-sync: must NOT resurrect the retired duplicate and must keep the
        # workshop linked to the canonical event.
        sync_log = sync_repo(self.source, self.repo)
        self.assertEqual(
            sync_log.errors, [], f'Unexpected errors: {sync_log.errors}')

        workshop.refresh_from_db()
        self.assertEqual(
            workshop.event_id, canonical.pk,
            'Re-sync must keep the workshop linked to the canonical event.')

        duplicate.refresh_from_db()
        self.assertEqual(duplicate.status, 'cancelled')
        self.assertFalse(duplicate.published)

        # Exactly one published event for this session — the canonical.
        published = list(Event.objects.filter(
            start_datetime__date=datetime(2026, 4, 21).date(),
            published=True,
        ).values_list('pk', flat=True))
        self.assertEqual(published, [canonical.pk])


class WorkshopSyncReleasesReviewDraftLinkTest(_WorkshopSyncFixtureBase):
    """Intake 2bbe5d11: a recording-preparation review draft never blocks the release sync."""

    def test_reviewed_yaml_takes_the_event_link_from_the_review_draft(self):
        event = Event.objects.create(
            slug='memory-event', title='Memory',
            start_datetime=datetime(2026, 4, 21, 13, 0, tzinfo=dt_timezone.utc), status='completed',
        )
        draft = Workshop.objects.create(
            slug='memory-review', title='Memory draft', date=datetime(2026, 4, 21).date(),
            status='draft', event=event, content_id=uuid.uuid4(),
            source_repo='AI-Shipping-Labs/workshops-content', source_path=f'review-draft/event-{event.pk}',
            landing_required_level=20, pages_required_level=20, recording_required_level=20,
        )
        folder = '2026/2026-04-21-demo'
        self._write_workshop_yaml(folder=folder, slug='demo', extra_yaml=f'event_id: {event.pk}\n')
        self._write_page(folder, '01-overview.md', title='Overview')

        sync_repo(self.source, self.repo)

        workshop = Workshop.objects.get(slug='demo')
        self.assertEqual(workshop.event_id, event.pk)
        draft.refresh_from_db()
        self.assertIsNone(draft.event_id)
        self.assertEqual(draft.status, 'draft')
