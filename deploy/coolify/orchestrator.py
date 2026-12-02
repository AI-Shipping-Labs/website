"""Ordered, fail-closed deployment of AISL's source Service and public web."""

import base64
import logging
import re
import time
from dataclasses import dataclass

from .contracts import (
    EXPECTED_WEB_APP_NAME,
    environment_fingerprint,
    pin_runtime_images,
    reject_version_override,
    service_runtime_ready,
    validate_service_identity,
    validate_web_application,
    validate_web_environment,
    verify_persisted_compose,
    web_runtime_fingerprint,
    without_release_identity,
)
from .errors import ReleaseError
from .public_readiness import public_endpoints_ready
from .source_readiness import (
    SourceReadinessWaiter,
)

logger = logging.getLogger("deploy.coolify.orchestrator")

# Retryable source rollout failures. GHCR pulls over IPv6 reset mid-download
# a few times a week (Coolify ``failed_jobs``: ``read: connection reset by
# peer`` from 2606:50c0:8000::154:443); the failed CoolifyTask leaves the
# desired compose on the new image while Docker still runs the old one, so
# the waiter sees new-image/healthy with stale boot evidence. Diagnostics
# can also briefly 503 while backends restart. All of these mean "re-trigger
# the deploy and keep polling", not "the release is bad". Anything else
# (contract mismatches, concurrent edits, auth) fails immediately.
_SOURCE_RETRYABLE_REASONS = (
    "source-image-mismatch",
    "source-status-not-ready",
    "source-boot-evidence-missing",
    "source-boot-evidence-not-current",
    "source-boot-evidence-stale",
    "source-diagnostics-unavailable",
    "source-runtime-not-ready",
    "source-runtime-not-exact",
)
_SOURCE_DEPLOY_MAX_ATTEMPTS = 3
from .verification import (
    application_deployment_uuid,
    describe_web_runtime_edit,
    diagnostics_cutoff,
    exact_deployment_finished,
    service_request_accepted,
    wait_for_consecutive,
    wait_until,
    web_application_ready,
)


@dataclass
class ReleasePlan:
    source_service: dict
    source_compose: str
    runtime_names: set
    source_env_fingerprint: tuple
    web_application: dict
    web_envs: list
    web_fingerprint: tuple


@dataclass(frozen=True)
class ReleaseResult:
    deployment_uuid: str
    source_receipt: dict


class ReleaseDeployer:
    def __init__(self, config, coolify, diagnostics, ping_reader):
        self.config = config
        self.coolify = coolify
        self.diagnostics = diagnostics
        self.ping_reader = ping_reader

    @property
    def service_path(self):
        return f"/api/v1/services/{self.config.service_uuid}"

    @property
    def app_path(self):
        return f"/api/v1/applications/{self.config.web_app_uuid}"

    def deploy(self, timeout=1500, interval=10):
        plan = self.preflight()
        receipt = self._deploy_source(plan, timeout, interval)
        deployment_uuid = self._deploy_web(plan, timeout, interval)
        return ReleaseResult(deployment_uuid, receipt)

    def preflight(self):
        self.config.validate()
        source = self.coolify.call("GET", self.service_path)
        validate_service_identity(source, self.config.service_uuid)
        source_envs = self.coolify.call("GET", f"{self.service_path}/envs")
        reject_version_override(source_envs, "source-service")
        compose, names = pin_runtime_images(source, self.config.image)
        app = self.coolify.call("GET", self.app_path)
        validate_web_application(app, self.config.web_app_uuid)
        app_envs = without_release_identity(self.coolify.call("GET", f"{self.app_path}/envs"))
        validate_web_environment(app_envs)
        self._reject_active_web_deployments()
        fingerprint = web_runtime_fingerprint(app, app_envs)
        source_fingerprint = environment_fingerprint(source_envs)
        return ReleasePlan(
            source,
            compose,
            names,
            source_fingerprint,
            app,
            app_envs,
            fingerprint,
        )

    def _reject_active_web_deployments(self):
        path = f"/api/v1/deployments/applications/{self.config.web_app_uuid}"
        payload = self.coolify.call("GET", f"{path}?skip=0&take=1")
        if not isinstance(payload, dict):
            raise ReleaseError("invalid-application-deployment-list")
        count = payload.get("count")
        deployments = payload.get("deployments")
        invalid_count = not isinstance(count, int) or isinstance(count, bool)
        if invalid_count or not isinstance(deployments, list):
            raise ReleaseError("invalid-application-deployment-list")
        if count < 1 or len(deployments) != 1:
            raise ReleaseError("missing-application-deployment-history")
        latest = deployments[0]
        if not isinstance(latest, dict):
            raise ReleaseError("invalid-application-deployment-identity")
        application_id = latest.get("application_id")
        if not isinstance(application_id, str) or not application_id:
            raise ReleaseError("invalid-application-deployment-identity")
        if latest.get("application_name") != EXPECTED_WEB_APP_NAME:
            raise ReleaseError("invalid-application-deployment-identity")
        active = self.coolify.call("GET", "/api/v1/deployments")
        self._reject_matching_active_deployment(active, application_id)

    @staticmethod
    def _reject_matching_active_deployment(active, application_id):
        if not isinstance(active, list):
            raise ReleaseError("invalid-active-deployment-list")
        for item in active:
            if not isinstance(item, dict):
                raise ReleaseError("invalid-active-deployment-list")
            matches_id = item.get("application_id") == application_id
            matches_name = item.get("application_name") == EXPECTED_WEB_APP_NAME
            if matches_id or matches_name:
                raise ReleaseError("concurrent-web-deployment")

    def _deploy_source(self, plan, timeout, interval):
        current = self.coolify.call("GET", self.service_path)
        validate_service_identity(current, self.config.service_uuid)
        self._guard_source_unchanged(plan.source_service, current)
        self._verify_source_envs(plan)
        encoded = base64.b64encode(plan.source_compose.encode()).decode()
        self.coolify.call("PATCH", self.service_path, {"docker_compose_raw": encoded})
        self._verify_source_persisted(plan)
        cutoff, cutoff_value = self._fetch_cutoff_with_retry(interval)
        per_attempt = timeout / _SOURCE_DEPLOY_MAX_ATTEMPTS
        last_error = None
        for attempt in range(1, _SOURCE_DEPLOY_MAX_ATTEMPTS + 1):
            response = self.coolify.call("POST", f"/api/v1/deploy?uuid={self.config.service_uuid}&force=true")
            service_request_accepted(response, self.config.service_uuid)
            try:
                return self._wait_for_source(plan, cutoff, cutoff_value, per_attempt, interval)
            except ReleaseError as error:
                last_error = error
                if attempt >= _SOURCE_DEPLOY_MAX_ATTEMPTS or not _is_retryable_source_error(error):
                    raise
                logger.info(
                    "Coolify source deploy attempt %d/%d not ready, re-triggering: %s",
                    attempt,
                    _SOURCE_DEPLOY_MAX_ATTEMPTS,
                    error,
                )
        raise last_error

    def _fetch_cutoff_with_retry(self, interval):
        """Read the diagnostics cutoff, retrying transient 5xx/transport errors.

        The public diagnostics endpoint can briefly 503 while backends
        restart. A 4xx (bad token, wrong path) is a configuration error and
        fails immediately.
        """
        last_error = None
        for _ in range(_SOURCE_DEPLOY_MAX_ATTEMPTS):
            try:
                cutoff_payload = self.diagnostics.call("GET", "/api/diagnostics/boot-timing")
            except ReleaseError as error:
                last_error = error
                if _is_retryable_source_error(error):
                    time.sleep(min(interval, 30))
                    continue
                raise
            cutoff = diagnostics_cutoff(cutoff_payload)
            return cutoff, cutoff_payload["generated_at"]
        raise last_error

    @staticmethod
    def _guard_source_unchanged(before, current):
        same_compose = before.get("docker_compose_raw") == current.get("docker_compose_raw")
        same_hash = before.get("config_hash") == current.get("config_hash")
        if not same_compose or not same_hash:
            raise ReleaseError("concurrent-source-compose-edit")

    def _verify_source_persisted(self, plan):
        service = self.coolify.call("GET", self.service_path)
        validate_service_identity(service, self.config.service_uuid)
        self._verify_source_envs(plan)
        verify_persisted_compose(
            service,
            plan.source_compose,
            self.config.image,
            plan.runtime_names,
        )
        return service

    def _verify_source_envs(self, plan):
        source_envs = self.coolify.call("GET", f"{self.service_path}/envs")
        reject_version_override(source_envs, "source-service")
        if environment_fingerprint(source_envs) != plan.source_env_fingerprint:
            raise ReleaseError("concurrent-source-environment-edit")

    def _wait_for_source(self, plan, cutoff, cutoff_value, timeout, interval):
        waiter = SourceReadinessWaiter(
            self._verify_source_persisted,
            self.diagnostics,
            self.config,
            plan,
            cutoff,
            cutoff_value,
        )
        wait_until(
            waiter.probe,
            timeout,
            interval,
            "source-runtime-not-exact",
            timeout_message=waiter.timeout_message,
        )
        return waiter.receipt

    def _clear_release_identity_override(self):
        """Remove a stale ``VERSION`` env so the deployed image's identity applies.

        The rolling follower mirrors the source container env, including its
        ``VERSION``; a copy taken before this deploy would otherwise shadow the
        new image's ``/ping`` identity. Application envs beat image ENV in
        Docker, so the stale entry must go before the rollout.
        """
        for item in self.coolify.call("GET", f"{self.app_path}/envs") or []:
            if isinstance(item, dict) and item.get("key") == "VERSION" and item.get("uuid"):
                self.coolify.call("DELETE", f"{self.app_path}/envs/{item['uuid']}")

    def _deploy_web(self, plan, timeout, interval):
        self._guard_web_unchanged(plan)
        self._require_source_runtime(plan)
        self._clear_release_identity_override()
        repository, tag = self.config.image.rsplit(":", 1)
        payload = {
            "docker_registry_image_name": repository,
            "docker_registry_image_tag": tag,
        }
        self.coolify.call("PATCH", self.app_path, payload)
        self._verify_web_runtime(plan, require_image=True)
        response = self.coolify.call("POST", f"/api/v1/deploy?uuid={self.config.web_app_uuid}&force=true")
        deployment_uuid = application_deployment_uuid(
            response,
            self.config.web_app_uuid,
        )
        self._wait_for_web_deployment(plan, deployment_uuid, timeout, interval)
        self._wait_for_public_web(plan, timeout, interval)
        return deployment_uuid

    def _guard_web_unchanged(self, plan):
        self._reject_active_web_deployments()
        current = self.coolify.call("GET", self.app_path)
        if current.get("config_hash") != plan.web_application.get("config_hash"):
            raise ReleaseError("concurrent-web-configuration-edit")
        current_envs = self.coolify.call("GET", f"{self.app_path}/envs")
        self._verify_web_fingerprint(plan, current, current_envs)

    def _verify_web_runtime(self, plan, require_image):
        current = self.coolify.call("GET", self.app_path)
        current_envs = self.coolify.call("GET", f"{self.app_path}/envs")
        self._verify_web_fingerprint(plan, current, current_envs)
        if require_image and not web_application_ready(
            current,
            self.config.web_app_uuid,
            self.config.image,
            require_healthy=False,
        ):
            raise ReleaseError("web-image-persistence-mismatch")
        return current

    def _verify_web_fingerprint(self, plan, current, current_envs):
        validate_web_application(current, self.config.web_app_uuid)
        current_envs = without_release_identity(current_envs)
        validate_web_environment(current_envs)
        actual_fingerprint = web_runtime_fingerprint(current, current_envs)
        if actual_fingerprint != plan.web_fingerprint:
            raise ReleaseError(describe_web_runtime_edit(plan.web_fingerprint, actual_fingerprint))

    def _wait_for_web_deployment(self, plan, deployment_uuid, timeout, interval):
        def deployment_finished():
            self._require_source_runtime(plan)
            self._verify_web_runtime(plan, require_image=True)
            path = f"/api/v1/deployments/{deployment_uuid}"
            payload = self.coolify.call("GET", path)
            return exact_deployment_finished(payload, deployment_uuid)

        wait_until(
            deployment_finished,
            timeout,
            interval,
            "application-deployment-not-terminal",
        )

    def _wait_for_public_web(self, plan, timeout, interval):
        def public_web_ready():
            self._require_source_runtime(plan)
            app = self._verify_web_runtime(plan, require_image=True)
            if not web_application_ready(app, self.config.web_app_uuid, self.config.image):
                return False
            return public_endpoints_ready(self.ping_reader, self.config.ping_url, self.config.sha)

        wait_for_consecutive(public_web_ready, 3, timeout, interval)
        self._require_source_runtime(plan)

    def _require_source_runtime(self, plan):
        service = self._verify_source_persisted(plan)
        if not service_runtime_ready(service, self.config.image, plan.runtime_names):
            raise ReleaseError("source-runtime-not-exact")


def _is_retryable_source_error(error):
    """Return True when a source deploy failure merits a re-triggered deploy.

    Transient GHCR pull resets and brief diagnostics 503s surface as
    verification timeouts with a retryable reason, or as direct 5xx /
    transport client errors. Contract mismatches, concurrent edits, and 4xx
    diagnostics failures are fail-closed and never retried.
    """
    message = str(error)
    if "api-transport-error" in message or "api-invalid-json" in message:
        return True
    if "api-http-error" in message:
        match = re.search(r"status=(\d{3})", message)
        if match:
            return match.group(1).startswith("5")
        return True
    return any(reason in message for reason in _SOURCE_RETRYABLE_REASONS)
