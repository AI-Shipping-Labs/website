"""Versioned DataOps work API used by the recording completion worker."""

from urllib.parse import quote, urlsplit

import requests

MAX_CARD_PAGES = 20
REQUEST_TIMEOUT = 8
CARD_PAGE_SIZE = 100


class CompletionError(RuntimeError):
    """Report a failure without including response bodies or credentials."""


class RetryableCompletionError(CompletionError):
    pass


class DataOpsCompletionClient:
    def __init__(self, base_url, token):
        parsed = urlsplit(base_url)
        if parsed.scheme != 'https' or not parsed.hostname or parsed.netloc != parsed.hostname:
            raise CompletionError('DataOps completion URL must be an HTTPS origin')
        if parsed.path not in ('', '/') or parsed.query or parsed.fragment or not token.strip():
            raise CompletionError('DataOps completion requires an HTTPS origin and a work API token')
        self.url = base_url.rstrip('/')
        self.headers = {'Authorization': f'Bearer {token.strip()}'}

    def _request(self, method, path, **kwargs):
        try:
            response = requests.request(
                method, f'{self.url}/api/{path}', headers=self.headers,
                timeout=REQUEST_TIMEOUT, allow_redirects=False, **kwargs,
            )
        except requests.RequestException:
            raise RetryableCompletionError(f'DataOps {method} request failed') from None
        status = response.status_code
        if status in (409, 429) or status >= 500:
            raise RetryableCompletionError(f'DataOps {method} returned HTTP {status}')
        if status != 200:
            raise CompletionError(f'DataOps {method} returned HTTP {status}')
        try:
            return response.json()
        except ValueError:
            raise CompletionError('DataOps returned invalid JSON') from None

    def cards(self):
        params = {'limit': CARD_PAGE_SIZE}
        for _ in range(MAX_CARD_PAGES):
            page = self._request('GET', 'cards', params=params)['cards']
            yield from page['items']
            cursor = page.get('nextCursor')
            if not cursor:
                return
            params['cursor'] = cursor
        raise CompletionError('DataOps card lookup exceeded its page limit')

    def card_tasks(self, card_id):
        return self._request('GET', f'cards/{quote(card_id, safe="")}/tasks')['tasks']

    def task(self, task_id):
        return self._request('GET', f'tasks/{quote(task_id, safe="")}')

    def write(self, task, note, *, mark_done):
        path = f'tasks/{quote(task["id"], safe="")}'
        body = {'expectedVersion': task['version']}
        if mark_done:
            body.update(status='done', comment=note)
            self._request('PUT', path, json=body)
            return
        body['note'] = note
        self._request('POST', f'{path}/actions/add-note', json=body)
