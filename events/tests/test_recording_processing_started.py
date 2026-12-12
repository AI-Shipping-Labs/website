"""Host mail follows native start receipts and survives redelivery."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock, patch

import requests
from django.contrib.auth import get_user_model
from django.db import close_old_connections, connections
from django.template import Context, Template
from django.test import TestCase, TransactionTestCase, skipUnlessDBFeature, tag
from django_q.models import OrmQ

from accounts.models import EmailAlias
from email_app.models import EmailLog
from email_app.relay_transactional import RelayTransactionalError
from events.models import EventHost, EventRegistration, Host, RecordingPreparation
from events.services.recording_preparation import dispatch_preparation, refresh_preparation
from events.services.recording_processing_started import EMAIL_TYPE, send_processing_started_notice
from events.tests.test_recording_ready_notification import make_event

HUB = 'events.services.recording_preparation'
NOTICE = 'events.services.recording_processing_started'
RELAY = 'email_app.relay_transactional'
DELIVERY = 'fixture-delivery'
START = datetime(2026, 6, 12, 14, 27, 37, tzinfo=timezone.utc)
TEMPLATE = Path(__file__).resolve().parents[2] / 'email_app/relay_templates/workshop_processing_started.json'


def receipt(status='running', started_at=START.isoformat()):
    return Mock(status_code=200, json=lambda: {
        'delivery_id': DELIVERY, 'status': status, 'started_at': started_at,
    })


def make_preparation(event, delivery_id=DELIVERY):
    return RecordingPreparation.objects.create(
        event=event, ready_at=START, recording_uuid='fixture-zoom-recording', delivery_id=delivery_id,
    )


def render_fixture(context):
    # Relay's HTML, text and subject renderer uses Django templates with
    # implicit escaping off. HTML variables opt in through the escape filter.
    template = json.loads(TEMPLATE.read_text())
    return {
        field: Template(template[field]).render(Context(context, autoescape=False))
        for field in ('subject', 'text_body', 'html_body')
    }


class NoSendRelay:
    """Render the checked-in template and emulate Relay's idempotent ACK."""

    def __init__(self):
        self.messages = {}

    def preview(self, template_key, context, *, version):
        assert template_key == EMAIL_TYPE and version == 1
        return render_fixture(context)

    def accept(self, _url, *, json, **_kwargs):
        key = json['idempotency_key']
        replay = key in self.messages
        self.messages.setdefault(key, (json['email'], render_fixture(json['context'])))
        return Mock(status_code=202, json=lambda: {
            'message': {'id': 'fixture-message', 'status': 'queued', 'template_key': EMAIL_TYPE,
                        'idempotency_key': key},
            'idempotent_replay': replay,
        })


@patch(f'{HUB}._connection', side_effect=lambda: ('https://hub.example.com/webhooks/fixture', {}))
class ProcessingStartedTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user(email='host@example.com')
        EmailAlias.objects.create(user=cls.user, email='alias@example.com')
        cls.event = make_event(title='Workshop fixture', host_email=cls.user.email)
        attendee = get_user_model().objects.create_user(email='attendee@example.com')
        EventRegistration.objects.create(event=cls.event, user=attendee)
        alias_host = Host.objects.create(name='Same host', slug='same-host', email='alias@example.com')
        EventHost.objects.create(event=cls.event, host=alias_host)

    def setUp(self):
        self.relay = NoSendRelay()
        for target, replacement in (
            ('email_app.services.relay_templates.configured_template_client', self.relay),
            (f'{RELAY}._relay_send_url', 'https://relay.example.com/api/transactional/send'),
            (f'{RELAY}._relay_headers', {}),
        ):
            patcher = patch(target, return_value=replacement)
            patcher.start()
            self.addCleanup(patcher.stop)

    @patch(f'{HUB}.requests.post')
    @patch(f'{HUB}.requests.get')
    def test_dispatch_timeout_and_webhook_redelivery_wait_for_native_start(self, get, post, _connection):
        preparation = make_preparation(self.event, delivery_id='')
        post.side_effect = [requests.Timeout, receipt('queued')]
        with self.assertRaises(requests.Timeout):
            dispatch_preparation(self.event.pk)
        self.assertEqual(dispatch_preparation(self.event.pk), DELIVERY)
        self.assertEqual(dispatch_preparation(self.event.pk), DELIVERY)
        self.assertEqual(post.call_count, 2)
        for dispatch in post.call_args_list:
            self.assertEqual(
                dispatch.kwargs['headers']['X-Delivery-Id'],
                f'aisl-recording-preparation-{self.event.pk}',
            )
        self.assertFalse(OrmQ.objects.exists())
        preparation.refresh_from_db()
        get.return_value = receipt('queued')
        refresh_preparation(preparation)
        get.return_value = receipt('running', started_at=None)
        refresh_preparation(preparation)
        self.assertFalse(OrmQ.objects.exists())
        get.return_value = receipt()
        refresh_preparation(preparation)
        refresh_preparation(preparation)
        self.assertEqual(OrmQ.objects.count(), 1)

    @patch(f'{NOTICE}.deliver_pipeline_alert', return_value=True)
    @patch(f'{RELAY}._alert_operators')
    @patch(f'{RELAY}.requests.post')
    @patch(f'{HUB}.requests.get', return_value=receipt())
    def test_lost_relay_ack_reuses_delivery_and_renders_exactly_one_host_email(
        self, _get, post, _generic_alert, alert, _connection,
    ):
        preparation = make_preparation(self.event)
        refresh_preparation(preparation)

        def lose_ack(*args, **kwargs):
            self.relay.accept(*args, **kwargs)
            raise requests.Timeout

        post.side_effect = lose_ack
        with self.assertRaisesMessage(RelayTransactionalError, 'processing_started_notice_failed'):
            send_processing_started_notice(preparation.pk, DELIVERY)
        preparation.refresh_from_db()
        self.assertEqual(preparation.status, 'running')
        self.assertEqual(alert.call_count, 1)
        self.assertFalse(EmailLog.objects.filter(email_type=EMAIL_TYPE).exists())
        post.side_effect = self.relay.accept
        send_processing_started_notice(preparation.pk, DELIVERY)
        send_processing_started_notice(preparation.pk, DELIVERY)
        self._assert_fixture(post)

    def _assert_fixture(self, post):
        self.assertEqual(post.call_count, 2)
        self.assertEqual(len(self.relay.messages), 1)
        address, rendered = next(iter(self.relay.messages.values()))
        log = EmailLog.objects.get(event=self.event, email_type=EMAIL_TYPE)
        self.assertEqual((address, log.recipient_email, log.user), (self.user.email, self.user.email, self.user))
        self.assertEqual(log.subject, 'Recording preparation started for Workshop fixture')
        self.assertEqual(log.subject, rendered['subject'])
        self.assertEqual(rendered['text_body'], (
            'Hub started preparing the workshop materials for Workshop fixture.\n\n'
            'Zoom recording: fixture-zoom-recording\n'
            'Started: 2026-06-12 16:27:37 CEST (Europe/Berlin)\n\n'
            'Open the event in Studio: '
            f'https://aishippinglabs.com{self.event.get_studio_edit_url()}'
        ))
        self.assertNotIn('private-bucket', rendered['html_body'])

    @patch(f'{RELAY}.requests.post')
    @patch(f'{HUB}.requests.get', return_value=receipt())
    def test_event_with_no_host_never_uses_staff_fallback(self, _get, send, _connection):
        preparation = make_preparation(make_event(host_email=''))
        refresh_preparation(preparation)
        with patch('events.services.recording_ready_notification.get_config', return_value='staff@example.com'):
            send_processing_started_notice(preparation.pk, DELIVERY)
        send.assert_not_called()
        self.assertFalse(EmailLog.objects.filter(email_type=EMAIL_TYPE).exists())


@tag('postgres_migration', 'postgresql')
@skipUnlessDBFeature('has_select_for_update')
class ConcurrentPreparationConfirmationTest(TransactionTestCase):
    @patch(f'{HUB}._connection', return_value=('https://hub.example.com/webhooks/fixture', {}))
    @patch(f'{HUB}.requests.get')
    def test_two_confirmations_queue_one_host_notice(self, get, _connection):
        preparation = make_preparation(make_event(host_email='fixture-host@example.com'))
        barrier = Barrier(2, timeout=10)

        def confirmed(*_args, **_kwargs):
            barrier.wait()
            return receipt()

        def refresh():
            close_old_connections()
            try:
                refresh_preparation(RecordingPreparation.objects.get(pk=preparation.pk))
            finally:
                connections.close_all()

        get.side_effect = confirmed
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [pool.submit(refresh) for _ in range(2)]
            for task in tasks:
                task.result(timeout=20)
        self.assertEqual(OrmQ.objects.count(), 1)
