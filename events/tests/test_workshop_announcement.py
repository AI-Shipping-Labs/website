"""No-send fixture for the checklist-gated workshop announcement (intake cbf4c034).

Nothing here reaches a real inbox: Relay is the offline stub transport (a
fresh instance per test, so its campaign book starts empty), DataOps is a fake
gate or a fake HTTP session, and Django's test mail backend keeps alerts in
``mail.outbox``.
"""

import threading
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.db import connection, connections
from django.test import TestCase, TransactionTestCase, override_settings, tag
from django.utils import timezone

from content.models import Workshop
from email_app import testing_relay_transactional as relay_stub
from email_app.models import EmailLog
from events.models import Event, EventRegistration, WorkshopAnnouncement
from events.services import dataops_release, workshop_announcement
from events.services.dataops_release import DataOpsUnavailable, GateResult
from events.services.post_event_transitions import maybe_enqueue_ready_followup
from events.services.workshop_announcement import (
    AUTO_ANNOUNCE_START,
    run_workshop_announcement,
    sweep_workshop_announcements,
)
from events.tasks.send_post_event_followup import send_post_event_followup_fanout

RECORDING = 'https://recordings-bucket.s3.eu-west-1.amazonaws.com/events/w/test.mp4'
NOTES = 'Code at [repo](https://github.com/AI-Shipping-Labs/x) and https://s3.example/x.mp4'
EVIDENCE = 'events.services.dataops_release.add_task_note'


def gate_passed(event):
    return GateResult(True, card_id='card-1', announce_task_id='task-announce', steps={'prepare-workshop-draft': 'done'})


def gate_held(event):
    return GateResult(
        False, 'release_checklist_incomplete: prepare-workshop-draft=todo',
        card_id='card-1', announce_task_id='task-announce', steps={'prepare-workshop-draft': 'todo'},
    )


class FreshRelayStub:
    """Swap in an empty offline Relay campaign book and count submits."""

    def __enter__(self):
        from email_app.services import relay_campaigns

        self.stub = relay_stub.StubRelayCampaignRequests()
        self._patches = [
            patch.object(relay_stub, '_campaign_requests', self.stub),
            patch.object(relay_campaigns, 'requests', self.stub),
            patch.object(relay_campaigns, 'get_config', relay_stub._test_relay_config),
        ]
        for item in self._patches:
            item.start()
        return self

    def __exit__(self, *exc):
        for item in reversed(self._patches):
            item.stop()

    def submits(self):
        return [c for c in self.stub.calls if c['method'] == 'POST' and c['url'].endswith('/submit')]


def make_release(test_prefix, *, recording_level=0, start=None):
    now = timezone.now()
    start = start or max(now - timedelta(hours=4), AUTO_ANNOUNCE_START + timedelta(hours=1))
    event = Event.objects.create(
        title='Release workshop', slug=f'{test_prefix}-release', kind='workshop',
        published=True, status='completed', start_datetime=start,
        end_datetime=min(start + timedelta(hours=1), now - timedelta(minutes=5)),
        required_level=0, recording_s3_url=RECORDING,
    )
    Workshop.objects.create(
        slug=f'{test_prefix}-workshop', title='PII anonymization pipeline', date=start.date(),
        event=event, status='published', description=NOTES,
        landing_required_level=0, pages_required_level=recording_level,
        recording_required_level=recording_level,
    )
    return Event.objects.get(pk=event.pk)


@patch('events.services.post_event_transitions.enqueue_workshop_announcement')
@patch('events.services.post_event_transitions.enqueue_post_event_followup')
class WorkshopAnnouncementTests(TestCase):
    def setUp(self):
        self.event = make_release('wa')
        User = get_user_model()
        self.alice = User.objects.create_user(email='alice@example.test')
        self.bob = User.objects.create_user(email='bob@example.test')
        for user in (self.alice, self.bob):
            EventRegistration.objects.create(event=self.event, user=user)

    def test_publication_routes_new_workshops_to_the_gated_announcement(self, followup, announce):
        maybe_enqueue_ready_followup(self.event.pk)
        announce.assert_called_once_with(self.event.pk)
        followup.assert_not_called()

    def test_older_workshops_keep_the_existing_followup(self, followup, announce):
        self.event.start_datetime = AUTO_ANNOUNCE_START - timedelta(days=2)
        self.event.end_datetime = self.event.start_datetime + timedelta(hours=1)
        self.event.save()
        maybe_enqueue_ready_followup(self.event.pk)
        followup.assert_called_once_with(self.event.pk)
        announce.assert_not_called()
        self.assertEqual(run_workshop_announcement(self.event.pk)['reason'], 'not_gated_workshop_release')

    def test_unmet_checklist_holds_and_alerts_once(self, followup, announce):
        submit = MagicMock()
        first = run_workshop_announcement(self.event.pk, gate_check=gate_held, submit=submit)
        second = run_workshop_announcement(self.event.pk, gate_check=gate_held, submit=submit)
        self.assertEqual(first['status'], 'held')
        self.assertEqual(second['status'], 'held')
        submit.assert_not_called()
        self.assertFalse(EmailLog.objects.filter(event=self.event).exists())
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('HELD', mail.outbox[0].subject)
        self.assertEqual(mail.outbox[0].to, ['dev@dtcdev.click'])
        row = WorkshopAnnouncement.objects.get(event=self.event)
        self.assertEqual(row.status, 'held')
        self.assertIn('prepare-workshop-draft=todo', row.hold_reason)

    def test_dataops_unreachable_holds_instead_of_sending(self, followup, announce):
        def unreachable(event):
            raise DataOpsUnavailable('DATAOPS_API_URL / DATAOPS_API_TOKEN are not configured')

        submit = MagicMock()
        result = run_workshop_announcement(self.event.pk, gate_check=unreachable, submit=submit)
        self.assertEqual(result['status'], 'held')
        self.assertIn('dataops_unavailable', result['reason'])
        submit.assert_not_called()
        self.assertEqual(len(mail.outbox), 1)

    def test_gate_passed_sends_once_links_event_page_and_writes_evidence(self, followup, announce):
        with FreshRelayStub() as relay, patch(EVIDENCE) as evidence:
            first = run_workshop_announcement(self.event.pk, gate_check=gate_passed)
            retry = run_workshop_announcement(self.event.pk, gate_check=gate_passed)
            resync = send_post_event_followup_fanout(self.event.pk)
        self.assertEqual(first['status'], 'sent')
        self.assertEqual(first['recipients_count'], 2)
        self.assertEqual(retry['status'], 'already_sent')
        self.assertEqual(resync['status'], 'already_sent')
        (submit_call,) = relay.submits()
        payload = submit_call['json']
        self.assertTrue(submit_call['url'].endswith(f'/api/campaigns/workshop-announcement-{self.event.pk}/submit'))
        self.assertEqual(payload['template_key'], 'workshop_announcement')
        self.assertEqual(sorted(r['email'] for r in payload['recipients']), ['alice@example.test', 'bob@example.test'])
        context = payload['context']
        self.assertEqual(context['workshop_url'], self.event.get_absolute_url())
        self.assertEqual(context['event_url'], self.event.get_absolute_url())
        flat = repr(payload)
        self.assertNotIn('s3', flat.lower())
        self.assertNotIn('/workshops/', flat)
        self.assertNotIn('github', flat.lower())
        logs = EmailLog.objects.filter(event=self.event, email_type='workshop_announcement')
        self.assertEqual(logs.count(), 2)
        self.assertEqual(set(logs.values_list('ses_message_id', flat=True)), {f'workshop-announcement-{self.event.pk}'})
        evidence.assert_called_once()
        task_id, note = evidence.call_args.args
        self.assertEqual(task_id, 'task-announce')
        self.assertIn(f'Campaign: workshop-announcement-{self.event.pk}', note)
        self.assertIn('Recipients: 2', note)
        self.assertIn('Sent at: ', note)
        row = WorkshopAnnouncement.objects.get(event=self.event)
        self.assertEqual((row.status, row.recipients_count, row.attempts), ('sent', 2, 1))
        self.assertIsNotNone(row.dataops_evidence_at)
        self.assertEqual(len(mail.outbox), 0)

    def test_hold_then_checklist_done_then_sweep_sends_once(self, followup, announce):
        with FreshRelayStub() as relay, patch(EVIDENCE):
            with patch.object(dataops_release, 'check_release_gate', gate_held):
                sweep_workshop_announcements()
                sweep_workshop_announcements()
            self.assertEqual(relay.submits(), [])
            with patch.object(dataops_release, 'check_release_gate', gate_passed):
                sweep_workshop_announcements()
                sweep_workshop_announcements()
            self.assertEqual(len(relay.submits()), 1)
        self.assertEqual(WorkshopAnnouncement.objects.get(event=self.event).status, 'sent')

    def test_already_notified_registrant_gets_no_second_mail(self, followup, announce):
        EmailLog.objects.create(
            user=self.alice, event=self.event, recipient_email=self.alice.email,
            email_type='post_event_followup', dedupe_key=f'post_event_followup:{self.event.pk}:{self.alice.pk}',
        )
        with FreshRelayStub() as relay, patch(EVIDENCE):
            result = run_workshop_announcement(self.event.pk, gate_check=gate_passed)
        self.assertEqual(result['recipients_count'], 1)
        self.assertEqual([r['email'] for r in relay.submits()[0]['json']['recipients']], ['bob@example.test'])

    def test_only_registrants_entitled_to_the_recording(self, followup, announce):
        event = make_release('wa-gated', recording_level=20)
        free = get_user_model().objects.create_user(email='free@example.test')
        EventRegistration.objects.create(event=event, user=free)
        with FreshRelayStub() as relay, patch(EVIDENCE):
            result = run_workshop_announcement(event.pk, gate_check=gate_passed)
        self.assertEqual(result['status'], 'sent')
        self.assertEqual(result['recipients_count'], 0)
        self.assertEqual(relay.submits(), [])

    def test_waits_for_published_notes(self, followup, announce):
        Workshop.objects.filter(event=self.event).update(status='draft')
        submit = MagicMock()
        result = run_workshop_announcement(self.event.pk, gate_check=gate_passed, submit=submit)
        self.assertEqual(result, {'event_id': self.event.pk, 'status': 'skipped', 'reason': 'notes_unpublished'})
        submit.assert_not_called()
        self.assertFalse(WorkshopAnnouncement.objects.exists())

    def test_failed_send_alerts_and_retry_sends_exactly_once(self, followup, announce):
        boom = MagicMock(side_effect=RuntimeError('Relay 502'))
        failed = run_workshop_announcement(self.event.pk, gate_check=gate_passed, submit=boom)
        self.assertEqual(failed['status'], 'failed')
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('FAILED', mail.outbox[0].subject)
        self.assertFalse(EmailLog.objects.filter(event=self.event).exists())
        with FreshRelayStub() as relay, patch(EVIDENCE):
            again = run_workshop_announcement(self.event.pk, gate_check=gate_passed)
            once_more = run_workshop_announcement(self.event.pk, gate_check=gate_passed)
        self.assertEqual((again['status'], once_more['status']), ('sent', 'already_sent'))
        self.assertEqual(len(relay.submits()), 1)
        self.assertEqual(WorkshopAnnouncement.objects.get(event=self.event).attempts, 2)

    def test_crash_after_relay_accepted_replays_the_same_campaign(self, followup, announce):
        """Relay accepted, then the DB write was lost: the retry reuses the key."""
        with FreshRelayStub() as relay, patch(EVIDENCE):
            with patch.object(workshop_announcement, '_record_email_logs', side_effect=RuntimeError('db lost')):
                with self.assertRaises(RuntimeError):
                    run_workshop_announcement(self.event.pk, gate_check=gate_passed)
            result = run_workshop_announcement(self.event.pk, gate_check=gate_passed)
        self.assertEqual(result['status'], 'sent')
        keys = {c['url'] for c in relay.submits()}
        self.assertEqual(len(keys), 1)
        self.assertEqual(len(relay.stub._campaigns), 1)

    def test_evidence_failure_alerts_and_sweep_retries(self, followup, announce):
        with FreshRelayStub(), patch(EVIDENCE, side_effect=DataOpsUnavailable('answered 503')):
            run_workshop_announcement(self.event.pk, gate_check=gate_passed)
            sweep_workshop_announcements()
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('evidence NOT written', mail.outbox[0].subject)
        with patch(EVIDENCE) as evidence:
            sweep_workshop_announcements()
            sweep_workshop_announcements()
        evidence.assert_called_once()
        self.assertIsNotNone(WorkshopAnnouncement.objects.get(event=self.event).dataops_evidence_at)


class FakeResponse:
    def __init__(self, data, status_code=200):
        self._data = data
        self.status_code = status_code
        self.text = repr(data)

    def json(self):
        return self._data


class FakeDataOps:
    def __init__(self, cards, tasks, note_conflicts=0):
        self.cards = cards
        self.tasks = tasks
        self.note_conflicts = note_conflicts
        self.calls = []

    def request(self, method, url, *, params=None, json=None, headers=None, timeout=None):
        self.calls.append((method, url, params, json))
        assert headers == {'Authorization': 'Bearer synthetic-token'}
        if url.endswith('/api/cards'):
            return FakeResponse({'cards': {'items': self.cards}})
        if url.endswith('/api/tasks'):
            return FakeResponse({'tasks': self.tasks})
        if url.endswith('/actions/add-note'):
            if self.note_conflicts:
                self.note_conflicts -= 1
                return FakeResponse({'error': 'version_conflict'}, 409)
            return FakeResponse({'id': 't-announce', 'version': 8})
        if '/api/tasks/' in url:
            return FakeResponse({'id': 't-announce', 'version': 7})
        return FakeResponse({'error': 'not_found'}, 404)


def workshop_card(event_id, card_id='card-1', site='https://aishippinglabs.com'):
    return {
        'id': card_id, 'status': 'active', 'templateId': dataops_release.WORKSHOP_TEMPLATE_ID,
        'cardLinks': [
            {'name': 'Workshop page', 'url': f'{site}/workshops/x'},
            {'name': 'Event page', 'url': f'{site}/events/{event_id}/release'},
        ],
    }


@override_settings(DATAOPS_API_URL='https://dataops.test', DATAOPS_API_TOKEN='synthetic-token')
class DataOpsReleaseGateTests(TestCase):
    def setUp(self):
        self.event = make_release('gate')

    def tasks(self, draft_status):
        return [
            {'id': 't-draft', 'templateTaskRef': 'prepare-workshop-draft', 'status': draft_status},
            {'id': 't-announce', 'templateTaskRef': 'announce-published-workshop', 'status': 'todo'},
        ]

    def test_done_checklist_passes_and_finds_announce_task(self):
        other = workshop_card(self.event.pk + 1000, card_id='other')
        session = FakeDataOps([other, workshop_card(self.event.pk)], self.tasks('done'))
        result = dataops_release.check_release_gate(self.event, session=session)
        self.assertTrue(result.passed)
        self.assertEqual((result.card_id, result.announce_task_id), ('card-1', 't-announce'))
        self.assertIn(('GET', 'https://dataops.test/api/tasks', {'cardId': 'card-1'}, None), session.calls)

    def test_incomplete_or_skipped_checklist_holds(self):
        for status in ('todo', 'waiting', 'skipped'):
            session = FakeDataOps([workshop_card(self.event.pk)], self.tasks(status))
            result = dataops_release.check_release_gate(self.event, session=session)
            self.assertFalse(result.passed)
            self.assertEqual(result.reason, f'release_checklist_incomplete: prepare-workshop-draft={status}')

    def test_missing_or_ambiguous_card_holds(self):
        session = FakeDataOps([workshop_card(self.event.pk + 1)], [])
        self.assertEqual(dataops_release.check_release_gate(self.event, session=session).reason, 'dataops_card_not_found')
        session = FakeDataOps([workshop_card(self.event.pk, 'a'), workshop_card(self.event.pk, 'b')], [])
        self.assertTrue(dataops_release.check_release_gate(self.event, session=session).reason.startswith('dataops_card_ambiguous'))

    def test_other_site_links_do_not_match(self):
        session = FakeDataOps([workshop_card(self.event.pk, site='https://datatalks.club')], [])
        self.assertEqual(dataops_release.check_release_gate(self.event, session=session).reason, 'dataops_card_not_found')

    def test_note_retries_once_on_version_conflict(self):
        session = FakeDataOps([], [], note_conflicts=1)
        dataops_release.add_task_note('t-announce', 'receipt', session=session)
        notes = [c for c in session.calls if c[1].endswith('/actions/add-note')]
        self.assertEqual(len(notes), 2)
        self.assertEqual(notes[-1][3], {'expectedVersion': 7, 'note': 'receipt'})

    @override_settings(DATAOPS_API_URL='', DATAOPS_API_TOKEN='')
    def test_unconfigured_dataops_fails_closed(self):
        with self.assertRaises(DataOpsUnavailable):
            dataops_release.check_release_gate(self.event)


@tag('postgresql')
class WorkshopAnnouncementConcurrencyTests(TransactionTestCase):
    """Eight workers race the same publication; Relay sees one campaign submit."""

    def test_concurrent_runs_send_exactly_once(self):
        if connection.vendor != 'postgresql':
            self.skipTest('row locks need PostgreSQL')
        event = make_release('race')
        for index in range(3):
            user = get_user_model().objects.create_user(email=f'race{index}@example.test')
            EventRegistration.objects.create(event=event, user=user)
        barrier = threading.Barrier(8)
        results = []
        errors = []

        def worker():
            try:
                barrier.wait()
                results.append(run_workshop_announcement(event.pk, gate_check=gate_passed))
            except Exception as exc:  # noqa: BLE001 - surfaced by the assertion below
                errors.append(exc)
            finally:
                connections.close_all()

        with FreshRelayStub() as relay, patch(EVIDENCE):
            threads = [threading.Thread(target=worker) for _ in range(8)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(30)
        self.assertEqual(errors, [])
        statuses = sorted(item['status'] for item in results)
        self.assertEqual(statuses, ['already_sent'] * 7 + ['sent'])
        self.assertEqual(len(relay.submits()), 1)
        self.assertEqual(EmailLog.objects.filter(event=event, email_type='workshop_announcement').count(), 3)
        self.assertEqual(WorkshopAnnouncement.objects.filter(event=event).count(), 1)
