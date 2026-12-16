"""Deploy-time serving settings for the gunicorn web process (issue #1854).

Every value here is read from ``os.environ`` on the gunicorn master BEFORE the
app serves a request, so none of them go through ``get_config``: the
IntegrationSetting override cannot be consulted pre-boot, and querying RDS
here would re-introduce the pre-bind DB round trip removed in #1141. A bad
value falls back to the default with a logged warning so a typo in the task
definition can never crash boot.

Why these defaults (prod is one 0.25 vCPU / 1 GB task):

* ``gthread`` with 3 workers x 4 threads gives 12 request slots for the same
  three processes (no extra memory per thread worth counting). Threads do not
  add CPU, but a thread blocked on Postgres or a slow staff call no longer
  holds the whole worker, so ``/ping`` and ordinary page views still find a
  free slot and the ALB health check keeps passing while the site is slow.
  12 slots also means at most 12 web DB connections, far below RDS limits.
* ``--timeout 30``: with ``gthread`` the heartbeat comes from the worker's
  main loop, so this restarts a worker whose loop is wedged rather than
  capping a single request. It stays below the default 60 s ALB idle
  timeout. Runaway SQL is capped separately by ``statement_timeout``.
* ``--graceful-timeout 20``: in-flight requests get 20 s to finish on a
  deploy or scale-in, which fits inside the default 30 s ECS stop timeout.
* ``--keep-alive 0``: close each connection after its response, exactly as
  the previous sync workers did. gthread's default 2 s keep-alive is shorter
  than the ALB idle timeout, which lets the ALB reuse a connection gunicorn
  is closing and return sporadic 502s.
* ``WEB_DB_STATEMENT_TIMEOUT_MS`` 10000: no web request should run a single
  statement for more than 10 s; anything longer is a runaway query that
  would otherwise hold a request slot and an RDS backend. ``0`` disables.
  The limit is installed by ``apply_web_statement_timeout`` right before the
  gunicorn handoff, never from ``settings.py``, so the django-q worker,
  ``migrate`` (including the legacy path that migrates in this same process
  first), and management commands keep Postgres' unlimited default. SQLite
  connections are left untouched.
"""

import logging
import os

from django.db import connections

logger = logging.getLogger(__name__)

DEFAULT_WORKERS = 3
DEFAULT_THREADS = 4
WORKER_TIMEOUT_SECONDS = 30
GRACEFUL_TIMEOUT_SECONDS = 20
KEEP_ALIVE_SECONDS = 0
DEFAULT_WEB_STATEMENT_TIMEOUT_MS = 10_000

GUNICORN_ACCESS_LOG_FORMAT = (
    '%(h)s %(t)s "%(m)s %(U)s" q="%(q)s" %(s)s %(b)s %(D)s '
    'ua="%(a)s" '
    'request_id="%({x-request-id}o)s" correlation_id="%({x-correlation-id}o)s" '
    'status=%(s)s duration_ms=%(M)s auth=%({aisl.auth}e)s authenticated=%({aisl.authenticated}e)s '
    'route="%({aisl.route}e)s" queue_ms=%({aisl.queue_ms}e)s app_ms=%({aisl.app_ms}e)s '
    'cpu_ms=%({aisl.cpu_ms}e)s db_n=%({aisl.db_n}e)s db_ms=%({aisl.db_ms}e)s '
    'cache_n=%({aisl.cache_n}e)s cache_ms=%({aisl.cache_ms}e)s render_ms=%({aisl.render_ms}e)s render_n=%({aisl.render_n}e)s'
)
GUNICORN_LOGGER_CLASS = 'website.gunicorn_logging.RecipientTokenSafeLogger'


def _int_env(name, default, *, minimum):
    """Return ``int(os.environ[name])`` or ``default`` when unset/invalid."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = minimum - 1
    if value < minimum:
        logger.warning("Invalid %s=%r; falling back to %s", name, raw, default)
        return default
    return value


def gunicorn_worker_count():
    """Return ``GUNICORN_WORKERS`` (default 3)."""
    return _int_env("GUNICORN_WORKERS", DEFAULT_WORKERS, minimum=1)


def gunicorn_thread_count():
    """Return ``GUNICORN_THREADS`` per worker (default 4)."""
    return _int_env("GUNICORN_THREADS", DEFAULT_THREADS, minimum=1)


def web_statement_timeout_ms():
    """Return ``WEB_DB_STATEMENT_TIMEOUT_MS`` (default 10000, ``0`` = off)."""
    return _int_env(
        "WEB_DB_STATEMENT_TIMEOUT_MS",
        DEFAULT_WEB_STATEMENT_TIMEOUT_MS,
        minimum=0,
    )


def gunicorn_argv(workers, threads):
    """Return the gunicorn CLI argv for the web serving process."""
    return [
        "gunicorn",
        "website.wsgi:application",
        "--bind", "0.0.0.0:8000",
        "--worker-class", "gthread",
        "--config", "python:website.request_timing",
        "--workers", str(workers),
        "--threads", str(threads),
        "--timeout", str(WORKER_TIMEOUT_SECONDS),
        "--graceful-timeout", str(GRACEFUL_TIMEOUT_SECONDS),
        "--keep-alive", str(KEEP_ALIVE_SECONDS),
        "--preload",
        "--access-logfile", "-",
        "--access-logformat", GUNICORN_ACCESS_LOG_FORMAT,
        "--logger-class", GUNICORN_LOGGER_CLASS,
        "--error-logfile", "-",
    ]


def warm_url_resolver(connection_handler=connections):
    """Build Django's URL resolver in the gunicorn master before it forks.

    Django imports the root URLconf, every included URLconf and every view
    module on the first request a process serves. With ``--preload`` the
    master never serves a request, so each forked worker paid that cost on
    its first public request. On 2026-12-12 21:25 UTC a fresh rolling replica
    took ~2.2 s for its first anonymous requests while
    ``AnonymousRequestLoadShedMiddleware`` (two anonymous slots per worker)
    rejected the rest of a crawler burst with 23 ``503 Temporarily busy``
    responses; every public replica boot since 2026-12-10 shows the same
    burst. Populating the resolver here lets every worker inherit it warm.

    Best effort: a failure is logged and the server still starts, so the
    behavior falls back to the previous lazy first-request build. Any database
    connection opened while importing is closed so no socket crosses the
    fork. Returns ``True`` when the resolver was populated.
    """
    from django.urls import get_resolver

    try:
        resolver = get_resolver()
        # Public properties that run ``_populate()``: imports every URLconf
        # and view module and fills the reverse/namespace/app lookups.
        resolver.reverse_dict
        resolver.namespace_dict
        resolver.app_dict
        return True
    except Exception:
        logger.exception("URL resolver warm-up failed; workers build it lazily")
        return False
    finally:
        connection_handler.close_all()


def statement_timeout_option(timeout_ms):
    """Return the libpq ``options`` flag for ``timeout_ms`` milliseconds."""
    return f"-c statement_timeout={int(timeout_ms)}"


def apply_web_statement_timeout(timeout_ms, connection_handler=connections):
    """Add the timeout to every Postgres alias and drop open connections.

    The flag is passed as a libpq startup option, so it costs no extra round
    trip and survives ``CONN_MAX_AGE`` reuse. Closing the existing (boot-time)
    connections makes every forked worker open a fresh one that carries the
    limit. Returns the aliases that were changed.
    """
    if timeout_ms <= 0:
        return []
    applied = []
    for alias in connection_handler:
        connection = connection_handler[alias]
        if connection.vendor != "postgresql":
            continue
        options = connection.settings_dict.setdefault("OPTIONS", {})
        existing = options.get("options", "")
        flag = statement_timeout_option(timeout_ms)
        options["options"] = f"{existing} {flag}".strip()
        connection.close()
        applied.append(alias)
    return applied
