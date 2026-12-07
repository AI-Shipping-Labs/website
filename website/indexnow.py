"""IndexNow root key-file verification endpoint."""

import hmac
import re

from django.http import Http404, HttpResponse
from django.views.decorators.http import require_GET

from integrations.config import get_config
from website.search_indexing import dev_serving_disabled

INDEXNOW_KEY_PATTERN = re.compile(r'^[A-Za-z0-9-]{8,128}$')


def is_valid_indexnow_key(value):
    """Return whether ``value`` satisfies the official IndexNow key format."""
    if not isinstance(value, str):
        return False
    return bool(INDEXNOW_KEY_PATTERN.fullmatch(value))


def configured_indexnow_key():
    """Return the validated runtime IndexNow key, or an empty string."""
    raw = str(get_config('INDEXNOW_KEY', '') or '').strip()
    if not is_valid_indexnow_key(raw):
        return ''
    return raw


@require_GET
def indexnow_key_txt(request, key):
    """Serve ``/<key>.txt`` with the key body when it matches ``INDEXNOW_KEY``."""
    if dev_serving_disabled(request):
        raise Http404

    configured = configured_indexnow_key()
    if not configured or not hmac.compare_digest(key, configured):
        raise Http404

    response = HttpResponse(
        configured,
        content_type='text/plain; charset=utf-8',
    )
    # INDEXNOW_KEY can rotate at runtime through IntegrationSetting.
    response['Cache-Control'] = 'no-store, max-age=0'
    response['Pragma'] = 'no-cache'
    return response
