"""Per-request Gunicorn atoms. No SQL, cache keys, user IDs or URL parameters."""

import re
from collections import Counter
from contextlib import ExitStack
from contextvars import ContextVar
from functools import wraps
from time import perf_counter_ns, thread_time_ns

from django.core.cache.backends.db import DatabaseCache
from django.core.cache.backends.locmem import LocMemCache
from django.db import connections
from django.template.backends.django import Template

_current = ContextVar("aisl_phases", default=None)
_queue = ContextVar("aisl_queue", default="-")
_CACHE_METHODS = (
    "get", "get_many", "set", "set_many", "delete", "delete_many", "add",
    "touch", "has_key", "incr", "decr", "clear", "get_or_set",
)


def post_worker_init(worker):
    """Measure gthread dispatch delay, excluding socket reads and application time."""
    enqueue = getattr(worker, "enqueue_req", None)
    if enqueue is None or getattr(worker, "_aisl_timed", False):
        return
    handle = worker.handle

    def submit(conn):
        conn._aisl_start = perf_counter_ns()
        return enqueue(conn)

    def serve(conn):
        start = getattr(conn, "_aisl_start", None)
        delay = "-"
        if start is not None:
            delay = str((perf_counter_ns() - start) // 1_000_000)
        token = _queue.set(delay)
        try:
            return handle(conn)
        finally:
            _queue.reset(token)

    worker.enqueue_req = submit
    worker.handle = serve
    worker._aisl_timed = True


def _instrument(owner, name, kind):
    original = getattr(owner, name)
    if getattr(original, "_aisl_timed", False):
        return

    @wraps(original)
    def measured(*args, **kwargs):
        phases = _current.get()
        if phases is None or phases[kind]:
            return original(*args, **kwargs)
        phases[kind] = 1
        phases[kind + "_n"] += 1
        start = perf_counter_ns()
        try:
            return original(*args, **kwargs)
        finally:
            phases[kind + "_ns"] += perf_counter_ns() - start
            phases[kind] = 0

    measured._aisl_timed = True
    setattr(owner, name, measured)


def _sql(execute, sql, params, many, context):
    phases = _current.get()
    phases["db_n"] += 1
    start = perf_counter_ns()
    try:
        return execute(sql, params, many, context)
    finally:
        phases["db_ns"] += perf_counter_ns() - start


def _identity(request):
    # AuthenticationMiddleware resolves lazily. Reading request.user here would
    # trigger extra queries and could change Vary: Cookie on a public page.
    user = getattr(request, "_cached_user", None)
    if user is None:
        return "-", "-"
    if user.is_authenticated:
        return "user", "1"
    return "anon", "0"


def _publish(request, phases):
    meta = request.META
    meta["aisl.auth"], meta["aisl.authenticated"] = _identity(request)
    match = getattr(request, "resolver_match", None)
    route = getattr(match, "view_name", None) or "-"
    meta["aisl.route"] = re.sub(r"[^a-zA-Z0-9_.:-]", "_", route)[:160]
    meta["aisl.queue_ms"] = _queue.get()
    for name in ("app", "cpu", "db", "cache", "render"):
        meta[f"aisl.{name}_ms"] = str(round(phases[name + "_ns"] / 1_000_000))
    for name in ("db_n", "cache_n", "render_n"):
        meta["aisl." + name] = str(phases[name])


class RequestTimingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        _instrument(Template, "render", "render")
        for backend in (LocMemCache, DatabaseCache):
            for name in _CACHE_METHODS:
                _instrument(backend, name, "cache")

    def __call__(self, request):
        phases = Counter()
        token = _current.set(phases)
        start = perf_counter_ns()
        cpu = thread_time_ns()
        try:
            with ExitStack() as stack:
                for alias in connections:
                    stack.enter_context(connections[alias].execute_wrapper(_sql))
                return self.get_response(request)
        finally:
            phases["cpu_ns"] = thread_time_ns() - cpu
            phases["app_ns"] = perf_counter_ns() - start
            _current.reset(token)
            _publish(request, phases)
