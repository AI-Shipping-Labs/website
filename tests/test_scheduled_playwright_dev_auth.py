"""Contracts for authenticated scheduled browsing of the protected dev site."""

import base64
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import yaml
from django.test import SimpleTestCase

from playwright_tests import conftest as playwright_config

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/scheduled-playwright-dev.yml"
DEV_PASSWORD = "AISL_DEV_SITE_PASSWORD"
DEV_ORIGIN = "https://dev.aishippinglabs.com"
TEST_PASSWORD = "test-only-password"


def _step(workflow, job, name):
    return next(
        step for step in workflow["jobs"][job]["steps"]
        if step.get("name") == name
    )


@contextmanager
def _remote_dev_browser(base_url=DEV_ORIGIN):
    """Yield a fake browser whose remote base URL is ``base_url``."""
    browser = _FakeBrowser()
    with (
        patch.object(playwright_config, "_resolved_base_url", return_value=base_url),
        patch.object(playwright_config, "_base_url_is_local", return_value=False),
        patch.dict("os.environ", {DEV_PASSWORD: TEST_PASSWORD}),
    ):
        yield browser


def _dev_basic_authorization():
    """Return the Basic header value the dev-site credentials must encode to."""
    pair = f"{playwright_config._DEV_SITE_AUTH_USERNAME}:{TEST_PASSWORD}"
    return f"Basic {base64.b64encode(pair.encode()).decode()}"


class _FakeContext:
    def __init__(self, browser, options):
        self.browser = browser
        self.options = options
        self.routes = []

    def route(self, pattern, handler):
        self.routes.append((pattern, handler))

    def new_page(self):
        return "authenticated-page"


class _FakeRequest:
    def __init__(self, headers):
        self._headers = headers

    def all_headers(self):
        return dict(self._headers)


class _FakeRoute:
    """Paused request whose ``continue_`` headers are recorded, not sent."""

    def __init__(self, headers):
        self.request = _FakeRequest(headers)
        self.resumed_with = None

    def continue_(self, *, headers):
        self.resumed_with = dict(headers)


class _FakeBrowser:
    def __init__(self):
        self.contexts = []
        self.options = []

    def new_context(self, *args, **kwargs):
        self.options.append((args, kwargs))
        context = _FakeContext(self, kwargs)
        self.contexts.append(context)
        return context

    def new_page(self, **kwargs):
        return "unauthenticated-page"


class ScheduledPlaywrightDevWorkflowTest(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.workflow = yaml.safe_load(WORKFLOW.read_text())

    def test_required_secret_authenticates_warmups_and_browser_suite(self):
        missing = _step(self.workflow, "dev-readiness", "Require dev-site access secret")
        ping = _step(self.workflow, "dev-readiness", "Wait for Contabo dev endpoint")
        warm = _step(self.workflow, "dev-readiness", "Warm dev application endpoints")
        suite = _step(self.workflow, "playwright-dev", "Run Playwright dev shard")

        self.assertEqual(missing["env"][DEV_PASSWORD], "${{ secrets.AISL_DEV_SITE_PASSWORD }}")
        self.assertEqual(
            self.workflow["env"]["AISL_DEV_SITE_USERNAME"],
            playwright_config._DEV_SITE_AUTH_USERNAME,
        )
        self.assertIn('if [ -z "${AISL_DEV_SITE_PASSWORD}" ]', missing["run"])
        self.assertIn(DEV_PASSWORD, missing["run"])
        self.assertNotIn(DEV_PASSWORD, ping.get("env", {}))
        self.assertNotIn("--user", ping["run"])
        self.assertIn("--user", warm["run"])
        self.assertEqual(warm["env"][DEV_PASSWORD], "${{ secrets.AISL_DEV_SITE_PASSWORD }}")
        self.assertEqual(suite["env"][DEV_PASSWORD], "${{ secrets.AISL_DEV_SITE_PASSWORD }}")

    def test_remote_contexts_add_auth_without_replacing_context_options(self):
        with _remote_dev_browser() as browser:
            playwright_config._add_remote_dev_auth(browser)
            context = browser.new_context(viewport={"width": 800, "height": 600}, locale="en-GB")
            page = browser.new_page(viewport={"width": 400, "height": 700})

        credentials = context.options["http_credentials"]
        self.assertEqual(credentials["username"], "aisl-scheduled")
        self.assertEqual(credentials["origin"], DEV_ORIGIN)
        self.assertEqual(credentials["send"], "always")
        self.assertEqual(context.options["viewport"], {"width": 800, "height": 600})
        self.assertEqual(context.options["locale"], "en-GB")
        self.assertEqual(page, "authenticated-page")
        self.assertEqual(browser.options[-1][1]["viewport"], {"width": 400, "height": 700})
        # Both context-creation paths get exactly one route, scoped to the dev
        # origin, so no other origin can ever receive the credential.
        for created in browser.contexts:
            with self.subTest(options=created.options["viewport"]):
                self.assertEqual(
                    [pattern for pattern, _handler in created.routes],
                    [f"{DEV_ORIGIN}/**"],
                )

    def test_remote_context_fails_clearly_when_secret_is_missing(self):
        with (
            patch.object(playwright_config, "_resolved_base_url", return_value=DEV_ORIGIN),
            patch.object(playwright_config, "_base_url_is_local", return_value=False),
            patch.dict("os.environ", {}, clear=True),
        ):
            with self.assertRaisesRegex(RuntimeError, DEV_PASSWORD):
                playwright_config._add_remote_dev_auth(_FakeBrowser())

    def test_other_remote_hosts_do_not_receive_the_dev_credential(self):
        browser = _FakeBrowser()
        with (
            patch.object(playwright_config, "_resolved_base_url", return_value="https://aishippinglabs.com"),
            patch.object(playwright_config, "_base_url_is_local", return_value=False),
            patch.dict("os.environ", {}, clear=True),
        ):
            playwright_config._add_remote_dev_auth(browser)
            context = browser.new_context(locale="en-GB")

        self.assertNotIn("http_credentials", context.options)
        self.assertEqual(context.options["locale"], "en-GB")
        self.assertEqual(context.routes, [])


class PreemptiveDevAuthTest(SimpleTestCase):
    """The suite's first request must already be authenticated.

    The dev proxy rate-limits only unauthenticated requests, with one bucket
    shared by every client, and Playwright's ``http_credentials`` is sent only
    after a ``401`` challenge. A fresh context that opens without the header
    therefore depends on that shared bucket; an empty one answers ``429``, no
    challenge follows, and the test fails. These tests pin the route that adds
    the header before the first request leaves the browser.
    """

    def _dev_route(self):
        with _remote_dev_browser() as browser:
            playwright_config._add_remote_dev_auth(browser)
            context = browser.new_context()
        self.assertEqual(len(context.routes), 1)
        return context.routes[0][1]

    def test_first_request_carries_the_dev_credentials(self):
        handler = self._dev_route()
        route = _FakeRoute({"accept": "text/html", "user-agent": "pytest"})

        handler(route)

        self.assertEqual(
            route.resumed_with,
            {
                "accept": "text/html",
                "user-agent": "pytest",
                "authorization": _dev_basic_authorization(),
            },
        )

    def test_request_with_its_own_authorization_keeps_it(self):
        handler = self._dev_route()
        route = _FakeRoute({"authorization": "Bearer member-token"})

        handler(route)

        self.assertEqual(route.resumed_with, {"authorization": "Bearer member-token"})

    def test_local_runs_do_not_route_requests(self):
        browser = _FakeBrowser()
        with (
            patch.object(playwright_config, "_resolved_base_url", return_value="http://127.0.0.1:8765"),
            patch.object(playwright_config, "_base_url_is_local", return_value=True),
        ):
            playwright_config._add_remote_dev_auth(browser)
            context = browser.new_context()

        self.assertNotIn("http_credentials", context.options)
        self.assertEqual(context.routes, [])
