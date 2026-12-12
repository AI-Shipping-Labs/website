"""Verify callback writes and replay against a labelled DataOps fixture card."""

import re

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from events.services.dataops_completion import (
    DEFAULT_URL,
    RECORDING_READY,
    TOKEN_KEY,
    URL_KEY,
    _hash,
    record_completion,
)
from events.services.dataops_completion_client import CompletionError, DataOpsCompletionClient
from integrations.config import get_config, site_base_url


class Command(BaseCommand):
    help = 'Write test evidence twice to a labelled DataOps fixture card. No email or AISL event writes.'

    def add_arguments(self, parser):
        parser.add_argument('--card-id', required=True)
        parser.add_argument('--fixture-event-id', type=int, required=True)
        parser.add_argument('--delivery-id', required=True)

    def handle(self, *args, **options):
        delivery_id = options['delivery_id']
        if not re.fullmatch(r'fixture-[a-zA-Z0-9-]+', delivery_id):
            raise CommandError('Supply a unique delivery ID beginning with fixture-')
        try:
            self._verify(options, delivery_id)
        except (CompletionError, KeyError, TypeError, ValueError) as error:
            raise CommandError(str(error)) from error

    def _verify(self, options, delivery_id):
        client = DataOpsCompletionClient(get_config(URL_KEY, DEFAULT_URL), get_config(TOKEN_KEY))
        event_id = options['fixture_event_id']
        payload = {
            'base_url': site_base_url(),
            'event_id': event_id,
            'stage': RECORDING_READY,
            'delivery_id': delivery_id,
            'commit_sha': settings.VERSION,
            'manifest_hash': _hash({'kind': 'no-send-fixture', 'delivery_id': delivery_id}),
            'fixture_card_id': options['card_id'],
        }
        result = record_completion(client, **payload)
        record_completion(client, **payload)
        saved = client.task(result['task_id'])
        marker = f'AISL pipeline completion {_hash([event_id, delivery_id, RECORDING_READY])}'
        count = sum(entry['text'].partition('\n')[0] == marker for entry in saved['notesLog'])
        if count != 1:
            raise CommandError(f'Expected one fixture note after replay, found {count}')
        self.stdout.write(
            f'card={result["card_id"]} task={result["task_id"]} notes={count} '
            f'status={saved["status"]} version={saved["version"]} sha={settings.VERSION}'
        )
