"""
Playwright E2E test configuration.

Provides fixtures to start the Django dev server in a background thread
for Playwright tests to run against.

The fixtures honor ``PLAYWRIGHT_BASE_URL``. When that env var points at a
remote host (e.g. ``https://dev.aishippinglabs.com``), the in-process
``runserver`` thread is NOT started and tests marked ``local_only`` or
``creates_data`` are skipped automatically. The ``django_db`` marker is
NOT auto-skipped — anonymous tests carrying it without actually issuing
queries still run against dev. Tests that genuinely need the local DB
must tag themselves ``local_only``. See
``.github/workflows/scheduled-playwright-dev.yml`` and
``_docs/testing-guidelines.md`` ("Marker taxonomy") for the dev-suite
policy.

Local-server port: when no remote ``PLAYWRIGHT_BASE_URL`` is configured the
in-process ``runserver`` binds a port resolved once per session by
``_resolved_local_port()``. If ``PLAYWRIGHT_DJANGO_PORT`` is set to a valid
positive port that exact port is used; otherwise (unset, empty, ``0``,
negative, out of range, or non-integer) the OS assigns a free ephemeral port
(``_pick_free_port()``). The same resolved port is used by ``runserver``, the
startup probe, and the base URL the browser navigates to — they are equal by
construction. This lets several worktrees use isolated ports. Aggregate
browser/server load is separately bounded by the common-Git-directory capacity
coordinator below. See ``_docs/testing-guidelines.md`` ("Running Playwright in
isolation / parallel across worktrees").

Local same-worktree guard: before local Playwright sessions can migrate the
SQLite test database, start ``runserver``, seed fixtures, or launch Chromium,
pytest claims a repo-local ``.tmp/playwright-session.lock``. A second local
session in the same git worktree fails fast with holder details. Non-local
``PLAYWRIGHT_BASE_URL`` runs do not claim this guard because they do not touch
the local SQLite test database.

pytest-xdist parallelism (issue #1470): ``make test-playwright[-core]`` runs
``pytest -n <workers> --dist loadfile``. Each xdist worker is a full pytest
session in its own subprocess, so it independently resolves its own free
``runserver`` port (above) AND its own SQLite test database file
(``test_playwright_db_gw0.sqlite3``, see ``playwright_test_database_name``).
Only the controller process claims the worktree guard; workers detect
``PYTEST_XDIST_WORKER`` and skip claiming, so sibling workers of one invocation
run together while a genuinely separate second invocation is still blocked.
"""

import logging
import os
import socket
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import pytest
from django.core.management import call_command
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from playwright_tests.cache_isolation import _reset_integration_config_cache as _reset_integration_config_cache
from playwright_tests.dev_site_auth import install_preemptive_authorization
from playwright_tests.local_capacity import (
    CapacityAdmissionError,
    CapacityConfigurationError,
    LocalPlaywrightCapacity,
)
from playwright_tests.navigation_diagnostics import (
    DjangoRequestJournal,
    append_navigation_diagnostics,
)
from playwright_tests.worktree_guard import (
    PlaywrightWorktreeGuard,
    WorktreeGuardAlreadyHeld,
    current_xdist_worker_id,
)
from scripts.browser_journey_policy import register_browser_journey_policy
from website.test_database_guard import assert_playwright_database_is_safe

os.environ.setdefault("DJANGO_ALLOW_ASYNC_UNSAFE", "true")

DJANGO_HOST = "127.0.0.1"

# Stem of the per-worktree SQLite test database file. Must keep "test" in the
# name: ``website.test_database_guard`` refuses to start the in-process
# runserver against anything that does not look test-owned.
PLAYWRIGHT_TEST_DB_STEM = "test_playwright_db"

# Sentinel for "read the worker id from the ambient environment". Distinct from
# ``None``, which explicitly means "serial run, no worker suffix" — the naming
# rule has to be assertable for both cases from inside a test that is itself
# running in an xdist worker.
_AMBIENT_WORKER = object()

_LOCAL_HOSTS = {"127.0.0.1", "localhost", "0.0.0.0", "::1"}
_DEV_SITE_AUTH_HOST = "dev.aishippinglabs.com"
_DEV_SITE_AUTH_USERNAME = "aisl-scheduled"
_DEV_SITE_AUTH_PASSWORD_ENV = "AISL_DEV_SITE_PASSWORD"

# Cached, session-scoped local-server port. Resolved lazily on the
# local-server path only (never allocated when running against a remote
# ``PLAYWRIGHT_BASE_URL``). ``runserver``, the startup probe, and the yielded
# base URL all read this same value so they are guaranteed identical.
_LOCAL_PORT = None


def _pick_free_port():
    """Ask the OS for a free TCP port on ``DJANGO_HOST``.

    Binds a socket to port 0, reads the kernel-assigned port from
    ``getsockname()``, closes the socket, and returns the port. There is a
    small TOCTOU window between closing this probe socket and ``runserver``
    binding the same port, but two concurrent worktrees landing on the same
    ephemeral port in that window is vanishingly unlikely — far safer than a
    deterministic worktree-path hash, which can collide outright.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((DJANGO_HOST, 0))
        return probe.getsockname()[1]


def _parse_port_override(raw):
    """Parse ``PLAYWRIGHT_DJANGO_PORT`` into a valid explicit port or ``None``.

    Returns the port only when ``raw`` is a positive integer (1-65535). Treats
    empty / whitespace-only, non-positive (``0`` or negative), out-of-range, and
    non-integer ("garbage") values as "not set" by returning ``None``, so the
    caller falls back to ``_pick_free_port()``. This guards against ``=0`` being
    bound literally as port 0, which makes ``runserver`` listen on an OS-picked
    port that the probe never finds — every test then errors with "Django dev
    server did not start in time" (issue #911).
    """
    try:
        port = int((raw or "").strip())
    except (TypeError, ValueError):
        return None
    if 0 < port <= 65535:
        return port
    return None


def _resolved_local_port():
    """Return the in-process Django server port, resolved once per session.

    Uses ``PLAYWRIGHT_DJANGO_PORT`` verbatim when it is a valid positive port
    (preserves pinned/CI usage and lets a developer force a known port).
    Otherwise — unset, empty, ``0``, negative, out of range, or non-integer —
    asks the OS for a free ephemeral port. The value is memoized so
    ``runserver``, the startup probe, and the browser base URL all use the
    identical port.
    """
    global _LOCAL_PORT
    if _LOCAL_PORT is None:
        override = _parse_port_override(os.environ.get("PLAYWRIGHT_DJANGO_PORT"))
        _LOCAL_PORT = override if override is not None else _pick_free_port()
    return _LOCAL_PORT


def _local_base_url():
    """Return the in-process Django dev server URL for the resolved port."""
    return f"http://{DJANGO_HOST}:{_resolved_local_port()}"


def _resolved_base_url():
    """Return the effective Playwright base URL.

    If ``PLAYWRIGHT_BASE_URL`` is set, use it verbatim. Otherwise fall back to
    the in-process Django dev server URL on the session-resolved local port
    (``http://127.0.0.1:<dynamic-port>``).
    """
    return os.environ.get("PLAYWRIGHT_BASE_URL", "").strip() or _local_base_url()


def _base_url_is_local(url):
    """Return True when the configured base URL points at a local host.

    Local hosts always use the in-process ``runserver`` thread + the SQLite
    test DB. Non-local hosts (dev / prod) must NOT start a local server and
    must skip tests that depend on local DB fixtures.
    """
    try:
        host = (urlparse(url).hostname or "").lower()
    except (ValueError, AttributeError):
        return True
    return host in _LOCAL_HOSTS


def base_url_is_local():
    """Public helper: True when running against a local Django runserver."""
    return _base_url_is_local(_resolved_base_url())


def requested_xdist_worker_count(config):
    """Return the ``-n`` worker count requested on the command line, or 0.

    ``-n auto`` / ``-n logical`` are resolved by xdist into an int before we
    see them; anything unparseable is reported as 0 (no parallelism claimed).
    """
    raw = getattr(config.option, "numprocesses", None)
    try:
        return max(int(raw), 0)
    except (TypeError, ValueError):
        return 0


def _assert_pinned_port_is_not_parallel(config):
    """Reject ``PLAYWRIGHT_DJANGO_PORT`` combined with ``-n`` (issue #1470).

    A pinned port is a single port. Every xdist worker starts its own
    ``runserver``, so under ``-n N`` all N workers would try to bind that one
    port: the first wins and the rest die with "Django dev server did not start
    in time" — N-1 workers' worth of confusing, unrelated-looking reds. Fail
    fast at configure time with an actionable message instead.
    """
    if getattr(getattr(config, "option", None), "collectonly", False):
        return
    if current_xdist_worker_id() is not None:
        return
    if not _base_url_is_local(_resolved_base_url()):
        return
    if _parse_port_override(os.environ.get("PLAYWRIGHT_DJANGO_PORT")) is None:
        return
    workers = requested_xdist_worker_count(config)
    if workers <= 0:
        return
    raise pytest.UsageError(
        "PLAYWRIGHT_DJANGO_PORT cannot be combined with pytest-xdist "
        f"parallelism (-n {workers}): a pinned port can only be bound by one "
        "Django server, but each xdist worker starts its own.\n"
        "Either drop PLAYWRIGHT_DJANGO_PORT and let each worker take a free "
        "OS-assigned port, or run serially with PLAYWRIGHT_XDIST_WORKERS=0 "
        "(equivalently -n 0)."
    )


def _claim_playwright_worktree_guard(config):
    """Claim the local worktree guard for this pytest session when needed."""
    if getattr(getattr(config, "option", None), "collectonly", False):
        return None
    if not _base_url_is_local(_resolved_base_url()):
        return None

    if current_xdist_worker_id() is not None:
        # pytest-xdist worker (issue #1470). The controller process of THIS
        # invocation already holds the worktree lock; its workers are siblings
        # of that single claim, not competing sessions, and each one owns a
        # private SQLite database + runserver port. Claiming again would
        # deadlock the run against its own controller. A genuinely separate
        # second invocation is still blocked, because its controller — which
        # never has PYTEST_XDIST_WORKER set — hits the held lock and exits
        # before it can spawn any workers.
        return None

    guard = PlaywrightWorktreeGuard.for_current_worktree()
    try:
        guard.acquire()
    except WorktreeGuardAlreadyHeld as exc:
        pytest.exit(str(exc), returncode=2)

    config._playwright_worktree_guard = guard
    return guard


def _release_playwright_worktree_guard(config):
    guard = getattr(config, "_playwright_worktree_guard", None)
    if guard is None:
        return
    guard.release()
    delattr(config, "_playwright_worktree_guard")


def _claim_playwright_local_capacity(config):
    """Atomically claim the controller's complete local xdist width."""
    if getattr(getattr(config, "option", None), "collectonly", False):
        return None
    if not _base_url_is_local(_resolved_base_url()):
        return None
    if current_xdist_worker_id() is not None:
        return None
    existing = getattr(config, "_playwright_local_capacity", None)
    if existing is not None:
        return existing

    requested_slots = max(1, requested_xdist_worker_count(config))
    try:
        capacity = LocalPlaywrightCapacity.for_current_worktree(requested_slots)
        capacity.acquire()
    except (CapacityAdmissionError, CapacityConfigurationError) as exc:
        _release_playwright_worktree_guard(config)
        pytest.exit(str(exc), returncode=2)
    except OSError as exc:
        _release_playwright_worktree_guard(config)
        pytest.exit(
            "Playwright local capacity admission failed before test collection: "
            f"unavailable ({type(exc).__name__}). Zero tests started.",
            returncode=2,
        )
    config._playwright_local_capacity = capacity
    return capacity


def _release_playwright_local_capacity(config):
    capacity = getattr(config, "_playwright_local_capacity", None)
    if capacity is None:
        return
    capacity.release()
    delattr(config, "_playwright_local_capacity")


def _claim_local_playwright_admission(config):
    """Fail fast on same-worktree reuse, then wait for aggregate capacity."""
    _claim_playwright_worktree_guard(config)
    _claim_playwright_local_capacity(config)


def pytest_configure(config):
    _assert_pinned_port_is_not_parallel(config)
    register_browser_journey_policy(config)
    _claim_local_playwright_admission(config)


@pytest.hookimpl(optionalhook=True)
def pytest_configure_node(node):
    """Give xdist workers read-only capacity evidence for failure reports."""
    capacity = getattr(node.config, "_playwright_local_capacity", None)
    if capacity is not None:
        node.workerinput["playwright_capacity"] = capacity.diagnostic_state()


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item, call):
    """Keep policy authority fail-closed after removable plugin hooks."""

    outcome = yield
    report = outcome.get_result()
    append_navigation_diagnostics(report, item, call)
    import sys as runtime_sys

    authority_dispatch = runtime_sys.audit
    if not (
        authority_dispatch.__class__ is [].append.__class__
        and authority_dispatch.__self__ is runtime_sys
        and authority_dispatch.__module__ == "sys"
        and authority_dispatch.__name__ == "audit"
    ):
        raise pytest.UsageError(
            "Playwright browser journey policy integrity failed: the process authority dispatch identity changed."
        )
    authority_dispatch("asl.browser_journey_policy.verify.v1", item.config)


def pytest_sessionfinish(session, exitstatus):
    _release_playwright_local_capacity(session.config)
    _release_playwright_worktree_guard(session.config)


def pytest_terminal_summary(terminalreporter):
    """Record the shared browser's final resource state when it was used."""
    final_resources = getattr(
        terminalreporter.config,
        "_playwright_final_browser_resources",
        None,
    )
    if final_resources is None:
        return
    contexts, pages = final_resources
    terminalreporter.write_line(f"Playwright session browser final state: {contexts} contexts / {pages} pages")


def playwright_test_database_name(base_dir, worker_id=_AMBIENT_WORKER):
    """Return the SQLite test database path for this pytest process.

    Serial runs (and the xdist controller) get ``test_playwright_db.sqlite3``,
    unchanged from before #1470, so the existing per-worktree isolation from
    #885 is untouched: each git worktree still owns exactly one such file under
    its own ``BASE_DIR``.

    Under ``pytest -n N`` every worker additionally gets its own suffixed file
    (``test_playwright_db_gw0.sqlite3``, ``test_playwright_db_gw1.sqlite3``, …).
    Workers run concurrently in one worktree, so without the suffix they would
    all migrate, seed, and truncate the same SQLite file and corrupt or lock
    each other's fixture state. The suffix is the standard pytest-django +
    pytest-xdist isolation pattern.

    ``worker_id`` defaults to the ambient ``current_xdist_worker_id()``; pass it
    explicitly (``None`` for a serial run, ``"gw0"`` for a worker) so the naming
    rule is assertable without spawning real workers.
    """
    if worker_id is _AMBIENT_WORKER:
        worker_id = current_xdist_worker_id()
    suffix = f"_{worker_id}" if worker_id else ""
    return str(Path(base_dir) / f"{PLAYWRIGHT_TEST_DB_STEM}{suffix}.sqlite3")


def apply_playwright_test_database(database_settings, base_dir, worker_id=_AMBIENT_WORKER):
    """Point ``database_settings`` at this process's Playwright test database.

    No-op for non-SQLite engines. For SQLite the Playwright name is
    authoritative and overwrites any earlier ``TEST['NAME']`` (including the
    ``DJANGO_TEST_DB_NAME`` value applied in ``website/settings.py``) — that is
    the pre-#1470 behavior, preserved verbatim so the Playwright suite can
    never be pointed at the Django unittest runner's database.
    """
    if database_settings.get("ENGINE") != "django.db.backends.sqlite3":
        return database_settings
    database_settings.setdefault("TEST", {})["NAME"] = playwright_test_database_name(base_dir, worker_id=worker_id)
    return database_settings


@pytest.fixture(scope="session")
def django_db_modify_db_settings():
    """Force Playwright pytest runs onto a dedicated test database file."""
    from django.conf import settings

    apply_playwright_test_database(settings.DATABASES["default"], settings.BASE_DIR)


def _start_django_server():
    """Start Django dev server in a thread."""
    import sys

    from django.conf import settings
    from django.core.management import execute_from_command_line
    from django.db import connection

    # Disable Slack API calls for E2E tests so no real messages are posted.
    # post_slack_announcement() exits early when token/channel are empty (line 102),
    # and SlackCommunityService reads SLACK_BOT_TOKEN from settings in __init__.
    settings.SLACK_BOT_TOKEN = ""
    settings.SLACK_ANNOUNCEMENTS_CHANNEL_ID = ""
    settings.SLACK_COMMUNITY_CHANNEL_IDS = []

    # Keep browser tests isolated from AWS. Mail uses the offline Relay and
    # local-render stubs installed below; blank credentials also prevent any
    # unrelated AWS client from reaching a real account.
    settings.AWS_ACCESS_KEY_ID = ""
    settings.AWS_SECRET_ACCESS_KEY = ""

    # Direct transactional paths validate Relay config before handing a
    # request to their transport. Give the local in-process server inert test
    # config and replace only the adapter's requests binding, so unrelated
    # HTTP clients keep their normal behavior and no provider is contacted.
    from email_app.testing_relay_transactional import (  # noqa: PLC0415
        install_test_relay_transactional_transport,
    )

    install_test_relay_transactional_transport()

    # A1.2: package mail defers to the durable worker, so with the default
    # django_q backend a deferred send never drains in a run that only starts
    # the web server. Run jobs inline and install the same offline mail stubs
    # the unit runner uses, so verification and reset mail reach EmailLog.
    settings.COMMUNITY_BASE = {
        **settings.COMMUNITY_BASE,
        "JOBS_BACKEND": "sync",
    }
    from email_app.testing import install_test_relay  # noqa: PLC0415

    install_test_relay()

    assert_playwright_database_is_safe(connection.settings_dict)

    # Run migrations first (uses in-memory or file-based sqlite)
    call_command("migrate", "--run-syncdb", verbosity=0)

    # Start the server in a daemon thread on the session-resolved port.
    port = _resolved_local_port()
    original_argv = sys.argv
    sys.argv = [
        "manage.py",
        "runserver",
        f"{DJANGO_HOST}:{port}",
        "--noreload",
        "--insecure",
    ]
    thread = threading.Thread(
        target=execute_from_command_line,
        args=(sys.argv,),
        daemon=True,
    )
    sys.argv = original_argv
    thread.start()

    # Wait for server to be ready
    import urllib.error
    import urllib.request

    base_url = _local_base_url()
    for _ in range(30):
        try:
            urllib.request.urlopen(f"{base_url}/", timeout=2)
            return thread
        except (urllib.error.URLError, ConnectionError, OSError):
            # Intentional: server-startup probe, not a test wait. There is
            # no Playwright `page` here (the server is starting up); we
            # poll the listening socket via urllib instead. See issue #290.
            time.sleep(0.5)  # noqa: PLR0915
    raise RuntimeError("Django dev server did not start in time")


@pytest.fixture(scope="session")
def _local_django_server(request, django_db_setup, django_db_blocker):
    """Start the local server only after pytest-django selects its test DB."""
    # ``django_db_setup`` is an explicit fixture dependency. Its value is not
    # used directly, but pytest must finish its setup before this body can run.
    del django_db_setup
    with django_db_blocker.unblock():
        journal = DjangoRequestJournal()
        server_logger = logging.getLogger("django.server")
        server_logger.addHandler(journal)
        request.config._playwright_request_journal = journal
        base_url = _local_base_url()
        request.config._playwright_django_server_base_url = base_url
        try:
            thread = _start_django_server()
            request.config._playwright_django_server_thread = thread
            yield base_url
        finally:
            server_logger.removeHandler(journal)
            for attribute in (
                "_playwright_request_journal",
                "_playwright_django_server_base_url",
                "_playwright_django_server_thread",
            ):
                if hasattr(request.config, attribute):
                    delattr(request.config, attribute)


@pytest.fixture(scope="session")
def django_server(request):
    """Provide a remote URL or the explicitly DB-dependent local server.

    When ``PLAYWRIGHT_BASE_URL`` is unset (or points at a local host), the
    local-only fixture starts the in-process Django server after pytest-django
    selects its test database. When it points at a remote host (dev / prod), no
    local database, port, or server fixture is requested.
    """
    base_url = _resolved_base_url()
    if not _base_url_is_local(base_url):
        yield base_url.rstrip("/")
        return

    yield request.getfixturevalue("_local_django_server")


# ---------------------------------------------------------------------------
# Session-scoped browser fixture (Step 6b: reuse browser across all tests)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="session")
def browser(request):
    """Launch a single Chromium instance for the entire test session.

    This avoids the ~1-2s overhead of launching a new browser per test.
    Each test gets a fresh browser context via the ``page`` fixture.
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            _add_remote_dev_auth(browser)
        except RuntimeError:
            browser.close()
            raise
        request.config._playwright_browser = browser
        try:
            yield browser
        finally:
            final_contexts, final_pages = _browser_resource_counts(browser)
            request.config._playwright_final_browser_resources = (
                final_contexts,
                final_pages,
            )
            browser.close()
            delattr(request.config, "_playwright_browser")


def _remote_dev_auth_credentials(base_url):
    """Build origin-scoped credentials from the scheduled workflow secret."""
    password = os.environ.get(_DEV_SITE_AUTH_PASSWORD_ENV, "")
    if not password:
        raise RuntimeError(
            f"Remote Playwright requires {_DEV_SITE_AUTH_PASSWORD_ENV}."
        )
    parsed = urlparse(base_url)
    if not parsed.scheme or not parsed.netloc:
        raise RuntimeError("Remote Playwright base URL must include an origin.")
    return {
        "username": _DEV_SITE_AUTH_USERNAME,
        "password": password,
        "origin": f"{parsed.scheme}://{parsed.netloc}",
        "send": "always",
    }


def _wrap_remote_auth_contexts(browser, credentials):
    """Attach credentials to browser-created contexts and pages by default.

    ``http_credentials`` only answers a ``401`` challenge; the preemptive route
    from ``dev_site_auth`` also covers each context's first request, which the
    dev proxy would otherwise send through its unauthenticated rate limit.
    """
    original_new_context = browser.new_context

    def new_context_with_dev_auth(*args, **kwargs):
        kwargs["http_credentials"] = credentials
        context = original_new_context(*args, **kwargs)
        return install_preemptive_authorization(context, credentials)

    def new_page_with_dev_auth(*args, **kwargs):
        kwargs["http_credentials"] = credentials
        context = original_new_context(*args, **kwargs)
        return install_preemptive_authorization(context, credentials).new_page()

    browser.new_context = new_context_with_dev_auth
    browser.new_page = new_page_with_dev_auth
    return browser


def _add_remote_dev_auth(browser):
    """Add dev-site BasicAuth to every remote context, keeping context options."""
    base_url = _resolved_base_url()
    if _base_url_is_local(base_url):
        return browser
    if (urlparse(base_url).hostname or "").lower().rstrip(".") != _DEV_SITE_AUTH_HOST:
        return browser
    credentials = _remote_dev_auth_credentials(base_url)
    return _wrap_remote_auth_contexts(browser, credentials)


def _browser_resource_snapshot(browser):
    """Return active contexts plus exact context/page counts."""
    contexts = list(browser.contexts)
    return contexts, len(contexts), sum(len(context.pages) for context in contexts)


def _browser_resource_counts(browser):
    """Return exact active context/page counts for the shared browser."""
    _contexts, context_count, page_count = _browser_resource_snapshot(browser)
    return context_count, page_count


def _close_browser_contexts(browser):
    """Close every context discovered on the shared browser.

    Contexts are closed in the stable order returned by Playwright. A failed
    close never prevents the remaining contexts from being attempted.
    """
    contexts, context_count, page_count = _browser_resource_snapshot(browser)
    close_errors = []
    for index, context in enumerate(contexts, start=1):
        try:
            context.close()
        except Exception as exc:  # noqa: BLE001 - aggregate every teardown failure
            close_errors.append(f"context {index}: {type(exc).__name__}: {exc}")

    _remaining, remaining_contexts, remaining_pages = _browser_resource_snapshot(browser)
    return {
        "before_contexts": context_count,
        "before_pages": page_count,
        "after_contexts": remaining_contexts,
        "after_pages": remaining_pages,
        "close_errors": close_errors,
    }


def _browser_lifecycle_error(nodeid, phase, cleanup):
    """Build one actionable error containing all browser cleanup evidence."""
    close_errors = cleanup["close_errors"]
    lines = [
        "Playwright per-node browser lifecycle violation.",
        f"Node: {nodeid}",
        f"Phase: {phase}",
        (f"Before cleanup: {cleanup['before_contexts']} contexts / {cleanup['before_pages']} pages"),
        (f"After cleanup: {cleanup['after_contexts']} contexts / {cleanup['after_pages']} pages"),
        f"Context close errors ({len(close_errors)}):",
    ]
    lines.extend(f"- {error}" for error in close_errors)
    if not close_errors:
        lines.append("- none")
    return "\n".join(lines)


@pytest.fixture(autouse=True)
def _browser_node_lifecycle(request):
    """Own all shared-browser resources for exactly one test node.

    The fixture stays dormant unless ``browser`` is already in the node's
    declared fixture closure, so static guards do not launch Chromium. As an
    autouse fixture it initializes before ordinary function fixtures and
    therefore finalizes after them: the normal ``page`` teardown runs first,
    then this boundary closes any contexts created directly by the test.
    """
    if "browser" not in request.fixturenames:
        yield
        return

    browser = request.getfixturevalue("browser")
    inherited_contexts, inherited_pages = _browser_resource_counts(browser)
    if (inherited_contexts, inherited_pages) != (0, 0):
        cleanup = _close_browser_contexts(browser)
        raise AssertionError(
            _browser_lifecycle_error(
                request.node.nodeid,
                "precondition: inherited resources from an earlier node",
                cleanup,
            )
        )

    yield

    cleanup = _close_browser_contexts(browser)
    if cleanup["close_errors"] or (cleanup["after_contexts"], cleanup["after_pages"]) != (0, 0):
        raise AssertionError(
            _browser_lifecycle_error(
                request.node.nodeid,
                "teardown",
                cleanup,
            )
        )


@pytest.fixture
def page(browser):
    """Provide a fresh browser page in its own context for each test.

    The context is created with a standard viewport and closed after
    the test finishes, ensuring full isolation between tests without
    re-launching the browser.
    """
    context = browser.new_context(viewport={"width": 1280, "height": 720})
    page = context.new_page()
    yield page
    context.close()


# ---------------------------------------------------------------------------
# Shared E2E helpers
# ---------------------------------------------------------------------------

# Dev-smoke bounded-retry navigation tuning (Issue #928). These are
# test-harness constants, not runtime product settings, so they are plain
# module-level defaults and do NOT go through the IntegrationSetting framework.
# Rationale: the scheduled dev suite runs against a live ECS service that can
# briefly serve a 5xx or time out while a rolling deploy swaps tasks. A bounded
# retry absorbs that transient blip; a persistent 5xx still returns the last
# response, while persistent navigation timeouts re-raise their final error.
GOTO_RETRY_ATTEMPTS = 3
GOTO_RETRY_BACKOFF_SECONDS = 2.0
DEV_GOTO_TIMEOUT_MS = 45_000


def _is_retryable_status(status):
    """Return True when a navigation result should be retried.

    Pure decision function (no Playwright coupling) so it is unit-testable
    without a browser. A result is retryable when:

    - ``status is None`` — navigation produced no response (network/nav error).
    - ``status >= 500`` — server error (500, 502, 503, 504): transient during
      an ECS rolling-deploy window.

    Every other status (2xx success, 3xx redirect, 401, 403, 404, etc.) is NOT
    retryable and must be returned to the caller immediately so it asserts on
    the real status exactly as before (the unknown-route test relies on a 404
    coming back as 404 on the first attempt).
    """
    if status is None:
        return True
    return status >= 500


def goto_with_retry(
    page,
    url,
    *,
    expected_status=200,
    wait_until="domcontentloaded",
    timeout=None,
    attempts=GOTO_RETRY_ATTEMPTS,
    backoff_seconds=GOTO_RETRY_BACKOFF_SECONDS,
):
    """Navigate to ``url`` with a bounded retry on transient server errors.

    Drop-in wrapper around ``page.goto`` for the dev-smoke tests (Issue #928).
    Behaves identically to ``page.goto`` on the happy path: a first-attempt
    non-5xx response (200, redirect, 401/403/404, ...) is returned immediately
    with zero added sleep.

    On a retryable result (``response is None`` or ``status >= 500``, decided by
    ``_is_retryable_status``), or a Playwright navigation ``TimeoutError``, it
    sleeps a constant ``backoff_seconds`` and retries, up to ``attempts`` total
    attempts. Persistent returned failures preserve the existing behavior and
    return the last response. Persistent timeouts re-raise the final exception
    with its Playwright diagnostic context. Other exceptions are never caught.

    ``expected_status`` is accepted so call sites read self-documentingly (e.g.
    ``expected_status=404`` for the unknown-route test) but it does NOT change
    the retry decision: only 5xx / ``None`` are retried, never the expected
    status itself.
    """
    goto_kwargs = {"wait_until": wait_until}
    if timeout is not None:
        goto_kwargs["timeout"] = timeout
    elif not base_url_is_local():
        goto_kwargs["timeout"] = DEV_GOTO_TIMEOUT_MS

    response = None
    for attempt in range(attempts):
        try:
            response = page.goto(url, **goto_kwargs)
        except PlaywrightTimeoutError:
            if attempt == attempts - 1:
                raise
            time.sleep(backoff_seconds)
            continue
        status = response.status if response is not None else None
        if not _is_retryable_status(status):
            return response
        if attempt < attempts - 1:
            time.sleep(backoff_seconds)
    return response


VIEWPORT = {"width": 1280, "height": 720}

DEFAULT_PASSWORD = "TestPass123!"

# Shared, load-tolerant settle budget for client-side UI waits
# (``wait_for_function`` / ``locator.click`` / ``expect(...).to_be_visible``).
#
# Rationale (issue #903): the full suite runs 4 shards in parallel on a single
# shared CI runner (``scheduled-playwright.yml``). A tight sub-3s poll that is
# correct in isolation can lose the CPU race on a contended shard — the page IS
# in the right state, but the repaint/scroll-settle lands after the wait budget
# expires, producing a spurious ``Timeout 2000ms exceeded`` red. These reds are
# never real product bugs; they rotate run-to-run to whichever test happens to
# starve. Reusing one generous-but-bounded budget for these settle waits keeps
# the happy path instant (a fast shard still resolves immediately) while giving
# a loaded shard enough headroom to settle.
#
# Do NOT re-introduce a 2000ms (or default-30s ``click``) settle poll for these
# load-sensitive waits — route them through this constant instead.
SETTLE_TIMEOUT_MS = 8000


def settle_click(locator, *, timeout=SETTLE_TIMEOUT_MS):
    """Wait for ``locator`` to be visible, then click it with a load-tolerant
    timeout.

    Thin helper for load-sensitive Studio-list / reader actions (issue #903).
    On a fast shard the visibility wait resolves instantly and the click is a
    no-op-fast; on a contended shard the explicit settle + raised click budget
    absorb the shard-contention delay instead of firing a spurious timeout.
    """
    locator.wait_for(state="visible", timeout=timeout)
    locator.click(timeout=timeout)


def expand_studio_sidebar_section(page, slug):
    """Expand a Studio sidebar section if it is currently collapsed."""
    button = page.locator(f'#studio-sidebar-nav [aria-controls="studio-section-{slug}"]')
    if button.get_attribute("aria-expanded") != "true":
        button.click()
    page.locator(f"#studio-sidebar-nav #studio-section-{slug}").wait_for(
        state="visible",
    )


def ensure_tiers():
    """Ensure membership tiers exist in the database.

    Closes the database connection afterward to release SQLite locks
    so the server thread can access the tiers table.
    """
    from django.db import connection

    from payments.models import Tier

    TIERS = [
        {"slug": "free", "name": "Free", "level": 0},
        {"slug": "basic", "name": "Basic", "level": 10},
        {"slug": "main", "name": "Main", "level": 20},
        {"slug": "premium", "name": "Premium", "level": 30},
    ]
    for tier_data in TIERS:
        Tier.objects.get_or_create(slug=tier_data["slug"], defaults=tier_data)
    connection.close()


def ensure_mentorship_tier():
    """Ensure the Project Mentorship tier row exists (issue #2161).

    Production gets this row from ``payments/migrations/0022``, but a
    transactional Playwright test flushes migration data, so pricing tests
    that assert the public card set (Free, Main, Premium, Project
    Mentorship) seed it explicitly. Basic stays in ``ensure_tiers`` for
    legacy members but is no longer rendered on public pricing.
    """
    from django.db import connection

    from payments.models import Tier

    Tier.objects.update_or_create(
        slug="mentorship",
        defaults={
            "name": "Project Mentorship",
            "level": 40,
            "price_eur_month": 300,
            "price_eur_year": 3000,
            "description": (
                "Monthly private project review with Alexey for one active AI "
                "project. Limited to 5 places across monthly and annual plans."
            ),
            "features": [
                "Everything in Premium",
                "Monthly private review with Alexey",
                "Limited to 5 places across monthly and annual plans",
            ],
        },
    )
    connection.close()


def ensure_site_config_tiers():
    """Seed the SiteConfig 'tiers' entry from the tiers.yaml fixture.

    This populates the homepage tier cards and activities page with
    real tier data (Basic, Main, Premium) so that E2E tests can assert
    on tier names and activity titles like 'Closed Community Access'.
    """
    from pathlib import Path

    import yaml
    from django.db import connection

    from content.models import SiteConfig

    fixture_path = Path(__file__).parent.parent / "content" / "tests" / "fixtures" / "tiers.yaml"
    with open(fixture_path) as f:
        tiers_data = yaml.safe_load(f)
    SiteConfig.objects.update_or_create(key="tiers", defaults={"data": tiers_data})
    connection.close()


def create_user(
    email,
    tier_slug="free",
    password=DEFAULT_PASSWORD,
    email_verified=True,
    unsubscribed=False,
    is_staff=False,
    first_name="",
):
    """Create a user with the given tier and options."""
    from django.db import connection

    from accounts.models import User
    from payments.models import Tier
    from tests.fixtures import set_membership

    ensure_tiers()
    user, created = User.objects.get_or_create(
        email=email,
        defaults={"email_verified": email_verified},
    )
    user.set_password(password)
    tier = Tier.objects.get(slug=tier_slug)
    set_membership(user, tier=tier)
    user.email_verified = email_verified
    user.unsubscribed = unsubscribed
    user.is_staff = is_staff
    if first_name:
        user.first_name = first_name
    user.save()
    connection.close()
    return user


def enroll_self_paced(email, course):
    """Enroll a learner into the course's default self-paced cohort.

    Mirrors the enrollment the product creates through the enroll/continue
    flow; cohort-scoped surfaces render empty without it.
    """
    from django.db import connection

    from accounts.models import User
    from content.services.enrollment import ensure_self_paced_cohort_enrollment

    user = User.objects.get(email=email)
    ensure_self_paced_cohort_enrollment(user, course)
    connection.close()


def create_staff_user(email="admin@test.com", password=DEFAULT_PASSWORD):
    """Create a staff/superuser for admin and studio tests."""
    from django.db import connection

    from accounts.models import User

    ensure_tiers()
    user, created = User.objects.get_or_create(
        email=email,
        defaults={
            "email_verified": True,
            "is_staff": True,
            "is_superuser": True,
        },
    )
    user.set_password(password)
    user.is_staff = True
    user.is_superuser = True
    user.email_verified = True
    user.save()
    connection.close()
    return user


def create_session_for_user(email):
    """Create a Django session for the given user and return the session key.

    Closes the database connection after creating the session to release
    any SQLite locks held by the test thread. This prevents
    ``database table is locked`` errors when the Django server thread
    (running in the same process) tries to read the session.
    """
    from django.contrib.auth import (
        BACKEND_SESSION_KEY,
        HASH_SESSION_KEY,
        SESSION_KEY,
    )
    from django.contrib.sessions.backends.db import SessionStore
    from django.db import connection

    from accounts.models import User

    user = User.objects.get(email=email)
    session = SessionStore()
    session[SESSION_KEY] = str(user.pk)
    session[BACKEND_SESSION_KEY] = "django.contrib.auth.backends.ModelBackend"
    session[HASH_SESSION_KEY] = user.get_session_auth_hash()
    session.create()
    session_key = session.session_key
    # Close the connection to release any SQLite locks before the
    # server thread tries to access the same tables.
    connection.close()
    return session_key


def auth_context(browser, email):
    """Create an authenticated browser context for the given user."""
    session_key = create_session_for_user(email)
    context = browser.new_context(viewport=VIEWPORT)
    context.add_cookies(
        [
            {
                "name": "sessionid",
                "value": session_key,
                "domain": "127.0.0.1",
                "path": "/",
            },
            {
                "name": "csrftoken",
                "value": "e2e-test-csrf-token-value",
                "domain": "127.0.0.1",
                "path": "/",
            },
        ]
    )
    return context
