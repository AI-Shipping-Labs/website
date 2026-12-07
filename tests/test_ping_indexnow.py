"""Tests for deploy/ping_indexnow.py."""

import json
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

from deploy.ping_indexnow import (
    INDEXNOW_ENDPOINT,
    diff_urls,
    main,
    ping_indexnow,
)

VALID_KEY = 'a1b2c3d4e5f60718293a4b5c6d7e8f90'
HOST = 'aishippinglabs.com'
SITEMAP_URL = 'https://aishippinglabs.com/sitemap.xml'

SAMPLE_SITEMAP = b"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>https://aishippinglabs.com/</loc>
    <lastmod>2026-12-01</lastmod>
  </url>
  <url>
    <loc>https://aishippinglabs.com/blog/post-1</loc>
    <lastmod>2026-12-04</lastmod>
  </url>
  <url>
    <loc>https://aishippinglabs.com/about</loc>
  </url>
  <url>
    <loc>https://other.example.com/ignored</loc>
    <lastmod>2026-12-04</lastmod>
  </url>
</urlset>
"""

UPDATED_SITEMAP = b"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url>
    <loc>https://aishippinglabs.com/</loc>
    <lastmod>2026-12-01</lastmod>
  </url>
  <url>
    <loc>https://aishippinglabs.com/blog/post-1</loc>
    <lastmod>2026-12-07</lastmod>
  </url>
  <url>
    <loc>https://aishippinglabs.com/about</loc>
  </url>
  <url>
    <loc>https://aishippinglabs.com/blog/post-2</loc>
    <lastmod>2026-12-07</lastmod>
  </url>
</urlset>
"""

SITEMAP_INDEX = b"""<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <sitemap><loc>https://aishippinglabs.com/sitemap-posts.xml</loc></sitemap>
</sitemapindex>
"""


class PingIndexNowTest(unittest.TestCase):
    def test_first_run_submits_all_matching_host_urls_and_second_run_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / 'state.json'
            calls = []

            def fake_poster(endpoint, payload, timeout):
                calls.append((endpoint, payload))
                return 200, ''

            first = ping_indexnow(
                sitemap_url=SITEMAP_URL,
                host=HOST,
                key=VALID_KEY,
                state_path=state_path,
                fetcher=lambda url, timeout: SAMPLE_SITEMAP,
                poster=fake_poster,
            )

            self.assertEqual(first['checked'], 3)
            self.assertEqual(first['changed'], 3)
            self.assertEqual(first['submitted'], 3)
            self.assertEqual(first['statuses'], [200])
            self.assertEqual(first['errors'], [])
            self.assertEqual(len(calls), 1)
            endpoint, payload = calls[0]
            self.assertEqual(endpoint, INDEXNOW_ENDPOINT)
            self.assertEqual(payload['host'], HOST)
            self.assertEqual(payload['key'], VALID_KEY)
            self.assertEqual(payload['keyLocation'], f'https://{HOST}/{VALID_KEY}.txt')
            self.assertEqual(
                payload['urlList'],
                [
                    'https://aishippinglabs.com/',
                    'https://aishippinglabs.com/about',
                    'https://aishippinglabs.com/blog/post-1',
                ],
            )

            second = ping_indexnow(
                sitemap_url=SITEMAP_URL,
                host=HOST,
                key=VALID_KEY,
                state_path=state_path,
                fetcher=lambda url, timeout: SAMPLE_SITEMAP,
                poster=fake_poster,
            )

            self.assertEqual(second['checked'], 3)
            self.assertEqual(second['changed'], 0)
            self.assertEqual(second['submitted'], 0)
            self.assertEqual(len(calls), 1)

    def test_submits_only_new_and_updated_lastmod_urls(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / 'state.json'
            calls = []

            def fake_poster(endpoint, payload, timeout):
                calls.append(payload)
                return 202, ''

            ping_indexnow(
                sitemap_url=SITEMAP_URL,
                host=HOST,
                key=VALID_KEY,
                state_path=state_path,
                fetcher=lambda url, timeout: SAMPLE_SITEMAP,
                poster=fake_poster,
            )
            calls.clear()

            result = ping_indexnow(
                sitemap_url=SITEMAP_URL,
                host=HOST,
                key=VALID_KEY,
                state_path=state_path,
                fetcher=lambda url, timeout: UPDATED_SITEMAP,
                poster=fake_poster,
            )

            self.assertEqual(result['changed'], 2)
            self.assertEqual(result['submitted'], 2)
            self.assertEqual(result['statuses'], [202])
            self.assertEqual(
                calls[0]['urlList'],
                [
                    'https://aishippinglabs.com/blog/post-1',
                    'https://aishippinglabs.com/blog/post-2',
                ],
            )

    def test_batches_large_url_lists_and_persists_only_succeeded_batches(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / 'state.json'
            calls = []

            def fake_poster(endpoint, payload, timeout):
                calls.append(payload['urlList'])
                if len(calls) == 1:
                    return 200, ''
                return 503, 'HTTP 503: Service Unavailable'

            result = ping_indexnow(
                sitemap_url=SITEMAP_URL,
                host=HOST,
                key=VALID_KEY,
                state_path=state_path,
                batch_size=2,
                fetcher=lambda url, timeout: SAMPLE_SITEMAP,
                poster=fake_poster,
            )

            self.assertEqual(result['changed'], 3)
            self.assertEqual(result['submitted'], 2)
            self.assertEqual(result['statuses'], [200, 503])
            self.assertEqual(len(result['errors']), 1)

            saved = json.loads(state_path.read_text(encoding='utf-8'))['urls']
            self.assertEqual(
                sorted(saved.keys()),
                ['https://aishippinglabs.com/', 'https://aishippinglabs.com/about'],
            )

    def test_supports_sitemap_index(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / 'state.json'
            responses = {
                SITEMAP_URL: SITEMAP_INDEX,
                'https://aishippinglabs.com/sitemap-posts.xml': SAMPLE_SITEMAP,
            }
            calls = []

            result = ping_indexnow(
                sitemap_url=SITEMAP_URL,
                host=HOST,
                key=VALID_KEY,
                state_path=state_path,
                fetcher=lambda url, timeout: responses[url],
                poster=lambda ep, payload, timeout: (calls.append(payload) or (200, '')),
            )

            self.assertEqual(result['submitted'], 3)
            self.assertEqual(len(calls), 1)

    def test_main_exits_zero_when_key_missing(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / 'state.json'
            exit_code = main([
                '--sitemap-url', SITEMAP_URL,
                '--host', HOST,
                '--state-file', str(state_path),
            ])
            self.assertEqual(exit_code, 0)

    def test_main_exits_zero_on_sitemap_network_error_without_strict(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = Path(tmpdir) / 'state.json'

            def failing_fetch(url, timeout):
                raise urllib.error.URLError('connection refused')

            with mock.patch('deploy.ping_indexnow._fetch_bytes', side_effect=failing_fetch):
                exit_code = main([
                    '--sitemap-url', SITEMAP_URL,
                    '--host', HOST,
                    '--key', VALID_KEY,
                    '--state-file', str(state_path),
                ])

            self.assertEqual(exit_code, 0)

    def test_diff_urls_detects_added_and_modified_entries(self):
        current = {'https://aishippinglabs.com/a': '2026-12-02', 'https://aishippinglabs.com/b': ''}
        previous = {'https://aishippinglabs.com/a': '2026-12-01'}
        self.assertEqual(
            diff_urls(current, previous),
            ['https://aishippinglabs.com/a', 'https://aishippinglabs.com/b'],
        )
