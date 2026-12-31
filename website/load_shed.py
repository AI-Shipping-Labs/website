"""Bound concurrent anonymous work while reserving capacity for course reads."""

import re
import threading

from django.http import HttpResponse

from scripts.gunicorn_runtime import gunicorn_thread_count
from website.middleware import HealthCheckMiddleware

COURSE_LANDING_PATH = re.compile(r'/(?:courses(?:/[a-zA-Z0-9_-]+)?|ai-buildcamp|product-shipping-with-ai)')


def _new_anonymous_request_semaphore():
    return threading.BoundedSemaphore(max(1, gunicorn_thread_count() // 2))


def _new_course_reserve():
    threads = gunicorn_thread_count()
    # Keep one thread for authenticated and operational requests.
    return threading.BoundedSemaphore(int(threads >= 3))


class AnonymousRequestLoadShedMiddleware:
    """Reserve part of each worker's request slots for operational traffic."""

    EXEMPT_PREFIXES = ('/studio/', '/admin/', '/api/webhooks/')
    _semaphore = _new_anonymous_request_semaphore()
    _course_reserve = _new_course_reserve()

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if self._bypasses_cap(request):
            return self.get_response(request)
        slot = self._acquire_slot(request.path_info)
        if slot is None:
            response = HttpResponse(
                'Temporarily busy. Retry shortly.\n',
                status=429,
                content_type='text/plain; charset=utf-8',
            )
            response['Retry-After'] = '1'
            response['Cache-Control'] = 'no-store'
            return response
        try:
            return self.get_response(request)
        finally:
            slot.release()

    def _acquire_slot(self, path):
        if self._semaphore.acquire(blocking=False):
            return self._semaphore
        if COURSE_LANDING_PATH.fullmatch(path) and self._course_reserve.acquire(blocking=False):
            return self._course_reserve
        return None

    def _bypasses_cap(self, request):
        path = request.path_info
        user = getattr(request, 'user', None)
        return (
            request.method not in ('GET', 'HEAD')
            or getattr(user, 'is_authenticated', False)
            or path == HealthCheckMiddleware.PATH
            or path == '/api/ses-events'
            or path.startswith(self.EXEMPT_PREFIXES)
        )
