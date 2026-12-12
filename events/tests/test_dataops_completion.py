from copy import deepcopy
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from email_app.models import EmailLog
from events.models import RecordingPreparation
from events.services.dataops_completion import (
    ANNOUNCEMENT_SENT,
    PREPARATION_FINISHED,
    RECORDING_READY,
    WORKSHOP_DRAFT_CREATED,
    CompletionError,
    deliver_completion,
    record_completion,
)
from events.services.dataops_completion_client import RetryableCompletionError
from events.services.recording_pipeline_watch import refresh_host_notice
from events.services.recording_preparation import PreparationError, _store_receipt
from events.tests.test_recording_pipeline_watch import make_event


class FakeDataOpsClient:
    def __init__(self):
        self.card = {
            'id': 'workshop-card',
            'templateId': 'workshop-template',
            'templateDefinitionSnapshot': {'type': 'aishl-workshop'},
            'title': 'A workshop',
            'cardLinks': [{'name': 'Event page', 'url': 'https://aishippinglabs.com/events/71/stale-slug'}],
        }
        self.cards_list = [
            {**self.card, 'id': 'same-title', 'cardLinks': [
                {'name': 'Event page', 'url': 'https://aishippinglabs.com/events/711/same-title'},
                {'name': 'Recording', 'url': 'https://other.invalid/events/71/stale-slug'},
            ]},
            self.card,
        ]
        self.tasks = {}
        self.writes = []
        self.failure = None

    def add_task(self, ref, *, id=None):
        task = {
            'id': id or ref, 'templateId': self.card['templateId'], 'cardId': self.card['id'],
            'templateTaskRef': ref, 'version': 7, 'status': 'todo', 'notesLog': [],
        }
        self.tasks[task['id']] = task
        return task

    def cards(self):
        return iter(self.cards_list)

    def card_tasks(self, card_id):
        return [task for task in self.tasks.values() if task['cardId'] == card_id]

    def task(self, task_id):
        return deepcopy(self.tasks[task_id])

    def write(self, snapshot, note, *, mark_done):
        task = self.tasks[snapshot['id']]
        if snapshot['version'] != task['version']:
            raise AssertionError('Callback attempted a stale version')
        self.writes.append((snapshot['version'], mark_done))
        task['version'] += 1
        if self.failure == 'conflict':
            self.failure = None
            raise RetryableCompletionError('Concurrent operator update')
        if mark_done:
            task['status'] = 'done'
        task['notesLog'].append({'text': note})
        if self.failure == 'lost-response':
            self.failure = None
            raise RetryableCompletionError('Write committed before connection closed')


class DataOpsCompletionTests(SimpleTestCase):
    def setUp(self):
        self.client = FakeDataOpsClient()
        self.arguments = {
            'base_url': 'https://aishippinglabs.com',
            'event_id': 71,
            'delivery_id': 'provider-delivery',
            'commit_sha': 'a' * 40,
            'manifest_hash': '1' * 64,
        }

    def complete(self, stage=RECORDING_READY, **changes):
        return record_completion(self.client, stage=stage, **{**self.arguments, **changes})

    def test_each_stage_adds_evidence_to_the_exact_review_task(self):
        cases = {
            RECORDING_READY: 'upload-video',
            PREPARATION_FINISHED: 'prepare-workshop-chapters',
            WORKSHOP_DRAFT_CREATED: 'prepare-workshop-draft',
            ANNOUNCEMENT_SENT: 'announce-published-workshop',
        }
        for stage, ref in cases.items():
            with self.subTest(stage=stage):
                task = self.client.add_task(ref)
                result = self.complete(stage)
                self.assertEqual(result['task_id'], ref)
                self.assertEqual(task['status'], 'todo')
                note = task['notesLog'][0]['text']
                self.assertIn(f'Stage: {stage}', note)
                self.assertIn('Delivery ID: provider-delivery', note)
                self.assertIn(f'Commit SHA: {"a" * 40}', note)
                self.assertIn(f'Artifact manifest SHA-256: {"1" * 64}', note)

    def test_automation_task_closes_and_gets_a_single_note_after_lost_response(self):
        task = self.client.add_task('recording-ready-automated')
        self.client.failure = 'lost-response'
        self.complete()
        self.complete()
        self.assertEqual(task['status'], 'done')
        self.assertEqual(len(task['notesLog']), 1)
        self.assertEqual(self.client.writes, [(7, True)])

    def test_announcement_note_preserves_confirmed_delivery_details(self):
        task = self.client.add_task('announce-published-workshop')
        details = 'Sent recipients: 2\nRelay confirmation checked at: 2026-12-12T18:00:00+00:00'
        self.complete(ANNOUNCEMENT_SENT, receipt_details=details)
        self.assertIn(details, task['notesLog'][0]['text'])

    def test_conflict_reloads_the_task_version_and_distinct_delivery_gets_a_note(self):
        task = self.client.add_task('upload-video')
        self.client.failure = 'conflict'
        self.complete()
        self.complete(delivery_id='second-delivery')
        self.assertEqual(self.client.writes, [(7, False), (8, False), (9, False)])
        self.assertEqual(len(task['notesLog']), 2)

    def test_missing_and_ambiguous_mappings_fail_before_any_write(self):
        with self.assertRaisesMessage(CompletionError, 'found 0'):
            self.complete(event_id=72)
        with self.assertRaisesMessage(CompletionError, 'has no Task ref'):
            self.complete()
        self.client.add_task('upload-video')
        self.client.add_task('upload-video', id='duplicate')
        with self.assertRaisesMessage(CompletionError, 'ambiguous Task ref'):
            self.complete()
        self.client.cards_list.append({**self.client.card, 'id': 'duplicate-card'})
        with self.assertRaisesMessage(CompletionError, 'found 2'):
            self.complete()
        self.assertEqual(self.client.writes, [])

    def test_fixture_refuses_real_card_and_production_refuses_test_card(self):
        self.client.add_task('upload-video')
        with self.assertRaisesMessage(CompletionError, 'labelled test card'):
            self.complete(fixture_card_id=self.client.card['id'])
        self.client.card['title'] = 'TEST ONLY - AISL DataOps completion'
        with self.assertRaisesMessage(CompletionError, 'matched a DataOps test card'):
            self.complete()
        self.complete(fixture_card_id=self.client.card['id'])
        self.assertEqual(self.client.writes, [(7, False)])

    def test_conflicting_event_links_on_the_same_card_fail_closed(self):
        self.client.card['references'] = [
            {'name': 'Recording', 'url': 'https://aishippinglabs.com/events/72/other-occurrence'},
        ]
        self.client.add_task('upload-video')
        with self.assertRaisesMessage(CompletionError, 'links to multiple AISL events'):
            self.complete()
        self.assertEqual(self.client.writes, [])

    def test_an_unrelated_template_with_the_same_ref_cannot_receive_production_evidence(self):
        self.client.card['templateDefinitionSnapshot'] = {'type': 'dtc-workshop'}
        self.client.add_task('upload-video')
        with self.assertRaisesMessage(CompletionError, 'does not use the AISL Workshop template'):
            self.complete()
        self.assertEqual(self.client.writes, [])

    def test_missing_evidence_cannot_close_even_an_automation_task(self):
        self.client.add_task('recording-ready-automated')
        with self.assertRaisesMessage(CompletionError, 'artifact manifest hash'):
            self.complete(manifest_hash='')
        self.assertEqual(self.client.writes, [])

    @patch('events.services.recording_pipeline_alerts.deliver_pipeline_alert')
    @patch('events.services.dataops_completion.DataOpsCompletionClient')
    @patch('events.services.dataops_completion.site_base_url', return_value='https://aishippinglabs.com')
    @patch('events.services.dataops_completion.get_config', return_value='fixture-token')
    @patch('events.models.Event.objects.get')
    def test_missing_task_raises_and_routes_an_alert(self, event, config, site_url, client, alert):
        client.return_value = self.client
        with self.assertRaisesMessage(CompletionError, 'has no Task ref'):
            deliver_completion(71, RECORDING_READY, 'delivery', '1' * 40, '2' * 64)
        self.assertEqual(alert.call_args.args[0], event.return_value)
        self.assertIn('upload-video', alert.call_args.args[2])


class RecordingCallbackTriggerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.event = make_event(kind='workshop', recording_s3_url='https://recording.invalid/fixture.mp4')
        EmailLog.objects.create(
            event=cls.event, recipient_email='host@example.com',
            email_type='event_recording_ready', subject='No-send fixture',
        )

    @patch('events.services.recording_ready_notification.notify_recording_ready')
    @patch('events.services.dataops_completion.enqueue_completion')
    @patch('email_app.services.relay_campaigns.get_native_campaign_stats')
    def test_only_confirmed_host_delivery_enqueues_the_callback_once(self, relay, enqueue, send):
        relay.return_value = {'sent_count': 0, 'pending_count': 1}
        refresh_host_notice(self.event.pk)
        enqueue.assert_not_called()
        relay.return_value = {'sent_count': 1, 'pending_count': 0}
        refresh_host_notice(self.event.pk)
        refresh_host_notice(self.event.pk)
        enqueue.assert_called_once_with(
            self.event, RECORDING_READY, f'event-recording-ready-{self.event.pk}',
            {'recording_s3_url': self.event.recording_s3_url, 'host_email_sent_count': 1},
        )
        send.assert_not_called()

    @patch('events.services.recording_preparation.queue_processing_started_notice')
    @patch('events.services.recording_preparation.enqueue_completion')
    def test_only_a_validated_finished_receipt_enqueues_preparation_evidence(self, enqueue, processing_started):
        now = timezone.now()
        preparation = RecordingPreparation.objects.create(
            event=self.event, ready_at=now, delivery_id='hub-delivery', status='queued',
        )
        receipt = {
            'delivery_id': preparation.delivery_id,
            'started_at': now.isoformat(),
            'status': 'running',
        }
        _store_receipt(preparation.pk, receipt)
        enqueue.assert_not_called()
        receipt.update(status='finished', finished_at=now.isoformat(), artifacts=[])
        with self.assertRaisesMessage(PreparationError, 'hub_incomplete_finish_proof'):
            _store_receipt(preparation.pk, receipt)
        enqueue.assert_not_called()
        receipt['artifacts'] = [{'kind': 'chapters', 'path': 'draft-chapters.json'}]
        _store_receipt(preparation.pk, receipt)
        _store_receipt(preparation.pk, receipt)
        enqueue.assert_called_once_with(
            self.event, PREPARATION_FINISHED, preparation.delivery_id, receipt['artifacts'],
        )
