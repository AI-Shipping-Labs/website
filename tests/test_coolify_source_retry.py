"""Regression tests for transient source rollout retry handling.

Covers the Deploy Dev stall where GHCR pulls reset over IPv6 (leaving
desired compose new while Docker still runs old) and brief diagnostics
503s abort the run. The waiter maps 5xx/transport/invalid-json to a
retryable poll state and the orchestrator re-triggers the deploy.
"""

from unittest.mock import patch

from django.test import SimpleTestCase, tag

from deploy.coolify.errors import ReleaseError
from deploy.coolify.orchestrator import (
    _SOURCE_DEPLOY_MAX_ATTEMPTS,
    _is_retryable_source_error,
)
from deploy.coolify.orchestrator import (
    ReleaseDeployer as FakeDeployer,
)
from deploy.coolify.source_readiness import _transient_diagnostics_issue
from tests.test_coolify_release_contracts import release_config
from tests.test_coolify_release_orchestrator import FakeCoolify, FakeDiagnostics


def _error(message):
    return ReleaseError(message)


@tag("core")
class RetryableSourceErrorTest(SimpleTestCase):
    def test_retryable_reasons_cover_incident_signatures(self):
        for reason in (
            "source-boot-evidence-not-current",
            "source-boot-evidence-stale",
            "source-boot-evidence-missing",
            "source-diagnostics-unavailable",
            "source-image-mismatch",
            "source-status-not-ready",
        ):
            with self.subTest(reason=reason):
                self.assertTrue(
                    _is_retryable_source_error(_error(f"verification-timeout reason={reason} last-observed=..."))
                )

    def test_transient_client_errors_are_retryable(self):
        self.assertTrue(
            _is_retryable_source_error(_error("api-http-error method=GET path=/api/diagnostics/boot-timing status=503"))
        )
        self.assertTrue(
            _is_retryable_source_error(_error("api-transport-error method=GET path=/api/diagnostics/boot-timing"))
        )
        self.assertTrue(_is_retryable_source_error(_error("api-invalid-json method=GET")))

    def test_config_errors_are_fail_closed(self):
        self.assertFalse(
            _is_retryable_source_error(_error("api-http-error method=GET path=/api/diagnostics/boot-timing status=401"))
        )
        self.assertFalse(
            _is_retryable_source_error(_error("api-http-error method=GET path=/api/diagnostics/boot-timing status=404"))
        )
        self.assertFalse(_is_retryable_source_error(_error("concurrent-source-compose-edit")))
        self.assertFalse(_is_retryable_source_error(_error("web-image-persistence-mismatch")))


@tag("core")
class TransientDiagnosticsIssueTest(SimpleTestCase):
    def test_503_transport_and_invalid_json_map_to_retryable_issue(self):
        for message in (
            "api-http-error method=GET path=/api/diagnostics/boot-timing status=503",
            "api-transport-error method=GET path=/api/diagnostics/boot-timing",
            "api-invalid-json method=GET",
        ):
            with self.subTest(message=message):
                issue = _transient_diagnostics_issue(_error(message))
                self.assertIsNotNone(issue)
                self.assertEqual(issue["condition"], "diagnostics-unavailable")

    def test_4xx_returns_none_for_fail_closed(self):
        for message in (
            "api-http-error method=GET path=/api/diagnostics/boot-timing status=401",
            "api-http-error method=GET path=/api/diagnostics/boot-timing status=404",
        ):
            with self.subTest(message=message):
                self.assertIsNone(_transient_diagnostics_issue(_error(message)))


@tag("core")
class SourceRetriggerTest(SimpleTestCase):
    def test_cutoff_503_then_success(self):
        diagnostics = FakeDiagnostics()
        original = diagnostics.call
        calls = {"count": 0}

        def flaky(method, path):
            calls["count"] += 1
            if calls["count"] == 1:
                raise ReleaseError("api-http-error method=GET path=/api/diagnostics/boot-timing status=503")
            return original(method, path)

        diagnostics.call = flaky
        deployer = FakeDeployer(release_config(), FakeCoolify(), diagnostics, lambda _url: "a" * 40)
        with patch("deploy.coolify.orchestrator.time.sleep", return_value=None):
            cutoff, value = deployer._fetch_cutoff_with_retry(0.01)
        self.assertEqual(calls["count"], 2)
        self.assertEqual(value, "2026-10-23T14:00:00+00:00")
        self.assertIsNotNone(cutoff)

    def test_cutoff_401_fails_fast(self):
        diagnostics = FakeDiagnostics()

        def unauthorized(method, path):
            raise ReleaseError("api-http-error method=GET path=/api/diagnostics/boot-timing status=401")

        diagnostics.call = unauthorized
        deployer = FakeDeployer(release_config(), FakeCoolify(), diagnostics, lambda _url: "a" * 40)
        with self.assertRaisesMessage(ReleaseError, "status=401"):
            with patch("deploy.coolify.orchestrator.time.sleep", return_value=None):
                deployer._fetch_cutoff_with_retry(0.01)

    def test_retryable_rollout_retriggers_deploy(self):
        coolify = FakeCoolify()
        deployer = FakeDeployer(release_config(), coolify, FakeDiagnostics(), lambda _url: "a" * 40)
        plan = deployer.preflight()
        attempts = {"waits": 0}

        def flaky_wait(*args, **kwargs):
            attempts["waits"] += 1
            if attempts["waits"] == 1:
                raise ReleaseError(
                    "verification-timeout reason=source-boot-evidence-not-current "
                    "last-observed=boot-evidence-not-current"
                )
            return {"cutoff": "x", "roles": []}

        deployer._wait_for_source = flaky_wait
        with patch.object(deployer, "_fetch_cutoff_with_retry", return_value=(None, "2026-10-23T14:00:00+00:00")):
            deployer._deploy_source(plan, timeout=1, interval=0.01)
        posts = [c for c in coolify.calls if c[0] == "POST"]
        self.assertEqual(len(posts), 2)
        self.assertEqual(attempts["waits"], 2)

    def test_non_retryable_rollout_does_not_retrigger(self):
        coolify = FakeCoolify()
        deployer = FakeDeployer(release_config(), coolify, FakeDiagnostics(), lambda _url: "a" * 40)
        plan = deployer.preflight()

        def bad_wait(*args, **kwargs):
            raise ReleaseError("concurrent-source-compose-edit")

        deployer._wait_for_source = bad_wait
        with patch.object(deployer, "_fetch_cutoff_with_retry", return_value=(None, "2026-10-23T14:00:00+00:00")):
            with self.assertRaisesMessage(ReleaseError, "concurrent-source-compose-edit"):
                deployer._deploy_source(plan, timeout=1, interval=0.01)
        posts = [c for c in coolify.calls if c[0] == "POST"]
        self.assertEqual(len(posts), 1)

    def test_max_attempts_is_bounded(self):
        self.assertEqual(_SOURCE_DEPLOY_MAX_ATTEMPTS, 3)
