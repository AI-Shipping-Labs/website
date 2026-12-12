"""Linked workshop review draft and verified-code hand-off (intake 2bbe5d11, parent AC 13)."""

import json
import subprocess
import tempfile
from datetime import timedelta
from http import HTTPStatus
from pathlib import Path
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from accounts.models import Token
from content.models import Workshop
from events.models import RecordingPreparation
from events.services.dataops_completion import WORKSHOP_DRAFT_CREATED
from events.services.recording_preparation import refresh_preparation
from events.services.workshop_review_draft import (
    ReviewDraftError,
    draft_content_id,
    ensure_review_draft,
)
from events.tests.test_recording_pipeline_watch import make_event
from scripts import workshop_code_handoff as handoff

ALERT = 'events.services.recording_pipeline_alerts.deliver_pipeline_alert'


def prepared_event(delivery='delivery-one', **kwargs):
    event = make_event(kind='workshop', **kwargs)
    RecordingPreparation.objects.create(
        event=event, ready_at=timezone.now() - timedelta(minutes=30), delivery_id=delivery, status='running',
    )
    return event


class ReviewDraftServiceTests(TestCase):
    def test_creates_unpublished_main_level_draft_linked_to_event(self):
        event = prepared_event()
        workshop, created, key = ensure_review_draft(event, 'delivery-one')
        self.assertTrue(created)
        self.assertEqual(workshop.status, 'draft')
        self.assertEqual(workshop.event, event)
        self.assertEqual(
            (workshop.landing_required_level, workshop.pages_required_level, workshop.recording_required_level),
            (20, 20, 20),
        )
        self.assertEqual(workshop.content_id, draft_content_id(event.pk, 'delivery-one'))
        self.assertEqual(key, workshop.content_id)
        self.assertTrue(workshop.source_repo)
        event.refresh_from_db()
        self.assertEqual(mail.outbox, [])

    def test_replay_and_new_delivery_never_duplicate(self):
        event = prepared_event()
        first, _, _ = ensure_review_draft(event, 'delivery-one')
        again, created, _ = ensure_review_draft(event, 'delivery-one', {'title': 'Better title'})
        self.assertFalse(created)
        self.assertEqual(again.pk, first.pk)
        self.assertEqual(again.title, 'Better title')
        RecordingPreparation.objects.filter(event=event).update(delivery_id='delivery-two')
        other, created, _ = ensure_review_draft(event, 'delivery-two', {'title': 'Ignored'})
        self.assertFalse(created)
        self.assertEqual(other.pk, first.pk)
        other.refresh_from_db()
        self.assertEqual(other.title, 'Better title')
        self.assertEqual(Workshop.objects.filter(event=event).count(), 1)

    def test_existing_published_workshop_is_returned_unchanged(self):
        event = prepared_event()
        published = Workshop.objects.create(
            slug='already-live', title='Live', date=timezone.localdate(), status='published',
            event=event, pages_required_level=20, recording_required_level=20,
        )
        workshop, created, _ = ensure_review_draft(event, 'delivery-one', {'title': 'Overwrite?'})
        self.assertFalse(created)
        self.assertEqual(workshop.pk, published.pk)
        published.refresh_from_db()
        self.assertEqual((published.title, published.status), ('Live', 'published'))

    def test_refuses_wrong_delivery_and_non_workshop_events(self):
        event = prepared_event()
        with self.assertRaises(ReviewDraftError) as ctx:
            ensure_review_draft(event, 'someone-else')
        self.assertEqual(ctx.exception.code, 'delivery_mismatch')
        standard = make_event()
        RecordingPreparation.objects.create(event=standard, ready_at=timezone.now(), delivery_id='d')
        with self.assertRaises(ReviewDraftError) as ctx:
            ensure_review_draft(standard, 'd')
        self.assertEqual(ctx.exception.code, 'not_a_workshop')
        self.assertFalse(Workshop.objects.exists())

    @patch('events.services.recording_preparation._connection', return_value=('https://hub.example.com/w/r', {}))
    @patch('events.services.recording_preparation.requests.get')
    def test_finished_hub_receipt_creates_the_draft_once(self, get, _connection):
        event = prepared_event()
        now = timezone.now()
        get.return_value = Mock(status_code=200)
        get.return_value.json.return_value = {
            'delivery_id': 'delivery-one', 'status': 'finished',
            'started_at': (now - timedelta(minutes=20)).isoformat(),
            'finished_at': (now - timedelta(minutes=1)).isoformat(),
            'artifacts': [{'kind': 'video_chapters', 'path': '.local/x/chapters.md', 'sha256': 'a' * 64}],
        }
        preparation = RecordingPreparation.objects.get(event=event)
        refresh_preparation(preparation)
        refresh_preparation(preparation)
        self.assertEqual(Workshop.objects.filter(event=event, status='draft').count(), 1)
        self.assertEqual(mail.outbox, [])


class ReviewDraftApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = get_user_model().objects.create_user(email='staff-draft@example.com', is_staff=True)
        cls.token = Token.objects.create(user=user, name='workshop-draft-test')

    def post(self, event, body):
        return self.client.post(
            f'/api/events/{event.slug}/workshop-draft', data=json.dumps(body),
            content_type='application/json', HTTP_AUTHORIZATION=f'Token {self.token.key}',
        )

    @patch('events.services.workshop_review_draft.enqueue_completion')
    def test_create_then_replay(self, enqueue):
        event = prepared_event()
        body = {
            'delivery_id': 'delivery-one', 'slug': 'memory-review', 'title': 'Memory',
            'description': 'Summary.',
            'code_repo_url': 'https://github.com/AI-Shipping-Labs/workshops/tree/workshop-review/x/2026/x',
            'code_handoff': {'status': 'pushed'},
        }
        first = self.post(event, body)
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(first.json()['status'], 'draft')
        self.assertTrue(first.json()['is_review_draft'])
        replay = self.post(event, body)
        self.assertEqual(replay.status_code, HTTPStatus.OK)
        self.assertEqual(replay.json()['workshop_id'], first.json()['workshop_id'])
        self.assertEqual(Workshop.objects.count(), 1)
        enqueue.assert_not_called()

    @patch('events.services.workshop_review_draft.enqueue_completion')
    def test_pushed_commit_enqueues_evidence_for_the_linked_draft(self, enqueue):
        event = prepared_event()
        commit = 'a' * 40
        url = 'https://github.com/AI-Shipping-Labs/workshops/tree/workshop-review/x/2026/x'
        response = self.post(event, {
            'delivery_id': 'delivery-one', 'code_repo_url': url,
            'code_handoff': {'status': 'pushed', 'commit': commit},
        })
        self.assertEqual(response.status_code, 201, response.content)
        draft = Workshop.objects.get(event=event, status='draft')
        enqueue.assert_called_once_with(
            event, WORKSHOP_DRAFT_CREATED, 'delivery-one',
            {'workshop_id': draft.pk, 'content_id': str(draft.content_id), 'code_repo_url': url, 'code_commit': commit},
            commit_sha=commit,
        )

    def test_rejects_foreign_code_repo(self):
        event = prepared_event()
        response = self.post(event, {'delivery_id': 'delivery-one', 'code_repo_url': 'https://example.com/x'})
        self.assertEqual(response.status_code, 422)
        self.assertFalse(Workshop.objects.exists())

    def test_blocked_handoff_alerts_staff_once(self):
        event = prepared_event()
        body = {'delivery_id': 'delivery-one', 'code_handoff': {'status': 'blocked', 'detail': 'src import'}}
        with patch(ALERT, return_value=True) as alert:
            self.assertTrue(self.post(event, body).json()['alerted'])
            self.assertFalse(self.post(event, body).json()['alerted'])
        self.assertEqual(alert.call_count, 1)
        self.assertIn('blocked', alert.call_args.args[1])

    def test_requires_staff_token(self):
        event = prepared_event()
        response = self.client.post(f'/api/events/{event.slug}/workshop-draft', data='{}', content_type='application/json')
        self.assertEqual(response.status_code, 401)


CI_WORKFLOW = """name: Check workshop source
on: [push]
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v6
      - run: python3 scripts/check_python_imports.py
"""
CHECK_SCRIPT = """import subprocess, sys
bad = [f for f in subprocess.check_output(['git', 'ls-files', '*.py'], text=True).split() if 'from ' + 'src.' in open(f).read()]
print('\\n'.join(bad)); sys.exit(1 if bad else 0)
"""


class CodeHandoffScriptTests(SimpleTestCase):
    """Sandbox repository: a local bare clone stands in for AI-Shipping-Labs/workshops."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='handoff-test-'))
        seed = self.tmp / 'seed'
        (seed / '.github' / 'workflows').mkdir(parents=True)
        (seed / 'scripts').mkdir()
        (seed / '.github' / 'workflows' / 'check.yml').write_text(CI_WORKFLOW)
        (seed / 'scripts' / 'check_python_imports.py').write_text(CHECK_SCRIPT)
        (seed / 'README.md').write_text(
            '# Workshops\n\n## [Old](2026/2026-01-01-old)\n\nOld entry.\n\n## [New](2026/2026-12-30-new)\n\nNew entry.\n',
        )
        self.git(seed, 'init', '-q', '-b', 'main')
        self.git(seed, 'add', '-A')
        self.git(seed, '-c', 'user.name=t', '-c', 'user.email=t@e', 'commit', '-qm', 'seed')
        self.remote = self.tmp / 'remote.git'
        subprocess.run(['git', 'clone', '-q', '--bare', str(seed), str(self.remote)], check=True)
        self.main_head = self.git(self.remote, 'rev-parse', 'main')
        self.code = self.tmp / 'code'
        (self.code / 'memory').mkdir(parents=True)
        (self.code / 'README.md').write_text(
            '# Memory\n\n[Follow the workshop on AI Shipping Labs](https://aishippinglabs.com/events/73/memory-workshop).\n',
        )
        (self.code / 'memory' / 'agent.py').write_text('import memory\n')
        self.entry = self.tmp / 'entry.md'
        self.entry.write_text('## [Memory](2026/2026-12-14-memory)\n\nDecember 14, 2026\n')

    def git(self, repo, *args):
        return subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()

    def run_handoff(self, *extra, api_cmd=''):
        report = self.tmp / 'report.json'
        code = handoff.main([
            '--event-slug', 'memory-workshop', '--delivery-id', 'delivery-one',
            '--code-dir', str(self.code), '--folder', '2026-12-14-memory', '--index-entry', str(self.entry),
            '--repo-url', str(self.remote), '--api-cmd', api_cmd, '--work-dir', str(self.tmp),
            '--report-file', str(report),
            *extra,
        ])
        return code, json.loads(report.read_text())

    def test_pushes_review_branch_after_checks_and_replays_without_new_commit(self):
        code, report = self.run_handoff()
        self.assertEqual((code, report['status']), (0, 'pushed'), report)
        branch = 'workshop-review/2026-12-14-memory'
        self.assertEqual(self.git(self.remote, 'rev-parse', branch), report['commit'])
        self.assertEqual(self.git(self.remote, 'rev-parse', 'main'), self.main_head)
        readme = self.git(self.remote, 'show', f'{branch}:README.md')
        self.assertLess(readme.index('2026-01-01-old'), readme.index('2026-12-14-memory'))
        self.assertLess(readme.index('2026-12-14-memory'), readme.index('2026-12-30-new'))
        self.assertIn('2026/2026-12-14-memory/memory/agent.py', self.git(self.remote, 'ls-tree', '-r', '--name-only', branch))
        code, again = self.run_handoff()
        self.assertEqual((code, again['commit']), (0, report['commit']))

    def test_failed_check_blocks_the_push(self):
        (self.code / 'memory' / 'agent.py').write_text('from src.memory import x\n')
        code, report = self.run_handoff()
        self.assertEqual((code, report['status']), (2, 'blocked'))
        self.assertIn('check_python_imports', report['detail'])
        refs = self.git(self.remote, 'for-each-ref', '--format=%(refname)')
        self.assertEqual(refs, 'refs/heads/main')

    @patch.object(handoff, 'report_to_website')
    def test_no_push_cannot_report_successful_handoff_to_website(self, report_to_website):
        code, report = self.run_handoff('--no-push', api_cmd='fixture')
        self.assertEqual((code, report['status']), (0, 'verified'))
        self.assertEqual(self.git(self.remote, 'for-each-ref', '--format=%(refname)'), 'refs/heads/main')
        report_to_website.assert_not_called()

    def test_template_placeholder_blocks_the_push(self):
        (self.code / 'README.md').write_text('# T\n\n[Follow](<Verified event or tutorial URL>)\n')
        code, report = self.run_handoff()
        self.assertEqual(code, 2)
        self.assertIn('placeholder', report['detail'])
