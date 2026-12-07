"""Post-deploy IndexNow sitemap diff and batch submission script."""

import argparse
import json
import logging
import os
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit

INDEXNOW_ENDPOINT = 'https://api.indexnow.org/indexnow'
MAX_URLS_PER_BATCH = 10_000
SUCCESS_STATUSES = frozenset({200, 202})
INDEXNOW_KEY_PATTERN = re.compile(r'^[A-Za-z0-9-]{8,128}$')
USER_AGENT = 'aishippinglabs-indexnow/1.0'

logger = logging.getLogger(__name__)


def is_valid_key(value):
    """Return whether ``value`` satisfies the official IndexNow key format."""
    if not isinstance(value, str):
        return False
    return bool(INDEXNOW_KEY_PATTERN.fullmatch(value))


def _matches_host(url, expected_host):
    parsed = urlsplit(url)
    if parsed.scheme not in ('http', 'https'):
        return False
    hostname = (parsed.hostname or '').lower()
    return hostname == expected_host.lower()


def _fetch_bytes(url, timeout):
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
        return response.read()


def _extract_url_entries(root, expected_host):
    entries = {}
    for url_node in root.findall('.//{*}url'):
        loc_node = url_node.find('{*}loc')
        if loc_node is None or not (loc_node.text or '').strip():
            continue
        loc = loc_node.text.strip()
        if not _matches_host(loc, expected_host):
            continue
        lastmod_node = url_node.find('{*}lastmod')
        lastmod = ''
        if lastmod_node is not None and lastmod_node.text:
            lastmod = lastmod_node.text.strip()
        entries[loc] = lastmod
    return entries


def _extract_child_sitemaps(root):
    children = []
    for sitemap_node in root.findall('.//{*}sitemap'):
        loc_node = sitemap_node.find('{*}loc')
        if loc_node is not None and (loc_node.text or '').strip():
            children.append(loc_node.text.strip())
    return children


def collect_sitemap_urls(sitemap_url, expected_host, timeout=30, fetcher=None):
    """Fetch a sitemap (or sitemap index) and return ``{url: lastmod}``."""
    fetch = fetcher
    if fetch is None:
        fetch = _fetch_bytes

    entries = {}
    pending = [sitemap_url]
    visited = set()

    while pending:
        current = pending.pop(0)
        if current in visited:
            continue
        visited.add(current)
        xml_body = fetch(current, timeout)
        root = ET.fromstring(xml_body)
        entries.update(_extract_url_entries(root, expected_host))
        for child_url in _extract_child_sitemaps(root):
            if child_url not in visited:
                pending.append(child_url)

    return entries


def load_state(state_path):
    """Load previously pinged ``{url: lastmod}`` mapping from ``state_path``."""
    path = Path(state_path)
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        logger.warning('IndexNow: ignoring unreadable state file %s: %s', path, exc)
        return {}
    urls = data.get('urls')
    if not isinstance(urls, dict):
        return {}
    result = {}
    for key, value in urls.items():
        if isinstance(key, str) and isinstance(value, str):
            result[key] = value
    return result


def save_state(state_path, urls_map):
    """Persist ``{url: lastmod}`` mapping to ``state_path`` atomically."""
    path = Path(state_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + '.tmp')
    payload = {'urls': dict(sorted(urls_map.items()))}
    tmp_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + '\n',
        encoding='utf-8',
    )
    tmp_path.replace(path)


def diff_urls(current_urls, previous_urls):
    """Return sorted URLs that are new or whose ``lastmod`` changed."""
    changed = []
    for url, lastmod in current_urls.items():
        if url not in previous_urls or previous_urls[url] != lastmod:
            changed.append(url)
    changed.sort()
    return changed


def chunk_urls(urls, batch_size=MAX_URLS_PER_BATCH):
    """Split ``urls`` into lists of at most ``batch_size`` items."""
    batches = []
    for start in range(0, len(urls), batch_size):
        batches.append(urls[start:start + batch_size])
    return batches


def build_payload(host, key, key_location, url_list):
    """Construct the official IndexNow JSON submission body."""
    return {
        'host': host,
        'key': key,
        'keyLocation': key_location,
        'urlList': url_list,
    }


def post_indexnow_batch(endpoint, payload, timeout=30):
    """POST one batch to IndexNow and return ``(status_code, error_message)``."""
    body = json.dumps(payload).encode('utf-8')
    request = urllib.request.Request(
        endpoint,
        data=body,
        headers={
            'Content-Type': 'application/json; charset=utf-8',
            'User-Agent': USER_AGENT,
        },
        method='POST',
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310
            return response.status, ''
    except urllib.error.HTTPError as exc:
        return exc.code, f'HTTP {exc.code}: {exc.reason}'
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return None, f'{type(exc).__name__}: {exc}'


def _submit_batches(batches, current_urls, next_state, config, poster):
    submitted = 0
    statuses = []
    errors = []
    total = len(batches)

    for index, batch in enumerate(batches, start=1):
        payload = build_payload(
            config['host'], config['key'], config['key_location'], batch,
        )
        status, error = poster(config['endpoint'], payload, config['timeout'])
        statuses.append(status)
        if status in SUCCESS_STATUSES:
            submitted += len(batch)
            for url in batch:
                next_state[url] = current_urls[url]
            logger.info(
                'IndexNow: batch %d/%d submitted %d URLs -> HTTP %d',
                index, total, len(batch), status,
            )
        else:
            errors.append(f'batch {index}/{total} failed ({error})')
            logger.error(
                'IndexNow: batch %d/%d failed for %d URLs (%s)',
                index, total, len(batch), error,
            )
            break
    return submitted, statuses, errors


def _carry_forward_unchanged(current_urls, previous_urls):
    preserved = {}
    for url, lastmod in current_urls.items():
        if url in previous_urls and previous_urls[url] == lastmod:
            preserved[url] = lastmod
    return preserved


def ping_indexnow(
    *,
    sitemap_url,
    host,
    key,
    state_path,
    key_location='',
    endpoint=INDEXNOW_ENDPOINT,
    timeout=30,
    batch_size=MAX_URLS_PER_BATCH,
    fetcher=None,
    poster=None,
):
    """Diff sitemap against ``state_path`` and submit changed URLs to IndexNow."""
    if not is_valid_key(key):
        logger.warning('IndexNow: key missing or invalid; skipping ping.')
        return {'checked': 0, 'changed': 0, 'submitted': 0, 'statuses': [], 'errors': ['invalid key']}

    resolved_key_location = key_location
    if not resolved_key_location:
        resolved_key_location = f'https://{host}/{key}.txt'

    current_urls = collect_sitemap_urls(sitemap_url, host, timeout=timeout, fetcher=fetcher)
    previous_urls = load_state(state_path)
    changed = diff_urls(current_urls, previous_urls)

    if not changed:
        logger.info('IndexNow: no new or updated URLs (checked %d); skipping ping.', len(current_urls))
        return {'checked': len(current_urls), 'changed': 0, 'submitted': 0, 'statuses': [], 'errors': []}

    send_fn = poster
    if send_fn is None:
        send_fn = post_indexnow_batch

    next_state = _carry_forward_unchanged(current_urls, previous_urls)
    batches = chunk_urls(changed, batch_size=batch_size)
    config = {
        'host': host,
        'key': key,
        'key_location': resolved_key_location,
        'endpoint': endpoint,
        'timeout': timeout,
    }
    submitted, statuses, errors = _submit_batches(batches, current_urls, next_state, config, send_fn)
    if submitted > 0:
        save_state(state_path, next_state)

    return {
        'checked': len(current_urls),
        'changed': len(changed),
        'submitted': submitted,
        'statuses': statuses,
        'errors': errors,
    }


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sitemap-url', required=True)
    parser.add_argument('--host', required=True)
    parser.add_argument('--key', default='')
    parser.add_argument('--key-location', default='')
    parser.add_argument('--state-file', required=True)
    parser.add_argument('--endpoint', default=INDEXNOW_ENDPOINT)
    parser.add_argument('--timeout', type=int, default=30)
    parser.add_argument('--strict', action='store_true')
    return parser.parse_args(argv)


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    args = parse_args(argv)
    key = (args.key or os.environ.get('INDEXNOW_KEY', '')).strip()

    try:
        result = ping_indexnow(
            sitemap_url=args.sitemap_url,
            host=args.host,
            key=key,
            key_location=args.key_location,
            state_path=args.state_file,
            endpoint=args.endpoint,
            timeout=args.timeout,
        )
    except (urllib.error.URLError, ET.ParseError, TimeoutError, OSError) as exc:
        logger.error('IndexNow: sitemap fetch or parse failed: %s', exc)
        if args.strict:
            return 1
        return 0

    if result['errors'] and args.strict:
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
