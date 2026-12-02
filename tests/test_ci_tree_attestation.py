"""Unit and workflow-contract tests for exact-tree CI attestation reuse."""

from __future__ import annotations

import os
import tempfile
import urllib.error
from pathlib import Path
from unittest.mock import patch

import yaml
from django.test import SimpleTestCase, tag

from scripts import check_ci_tree_attestation as att

REPO_ROOT = Path(__file__).resolve().parent.parent
CI_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "ci.yml"
DEPLOY_DEV_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "deploy-dev.yml"

REPO = "AI-Shipping-Labs/website"
TREE_SHA = "a" * 40
OTHER_TREE_SHA = "b" * 40
HEAD_SHA = "c" * 40
PREV_SHA = "d" * 40


def _ci_run(
    *,
    run_id: int = 1001,
    head_sha: str = HEAD_SHA,
    event: str = "pull_request",
    conclusion: str = "success",
    status: str = "completed",
    head_repo: str = REPO,
    path: str = att.CI_WORKFLOW_PATH,
) -> dict:
    return {
        "id": run_id,
        "run_attempt": 1,
        "head_sha": head_sha,
        "event": event,
        "status": status,
        "conclusion": conclusion,
        "path": path,
        "head_repository": {"full_name": head_repo},
    }


def _jobs_payload(names: tuple[str, ...], override: dict[str, tuple[str, str]] | None = None) -> dict:
    override = override or {}
    return {
        "jobs": [
            {
                "name": name,
                "status": override.get(name, ("completed", "success"))[0],
                "conclusion": override.get(name, ("completed", "success"))[1],
            }
            for name in names
        ]
    }


@tag("core")
class CiTreeAttestationLogicTest(SimpleTestCase):
    def test_exact_tree_ci_run_verifies_each_ci_mode(self):
        all_jobs = (
            "Lint & Static Checks",
            "Unit & Integration Tests (shard 1/4)",
            "Unit & Integration Tests (shard 2/4)",
            "Unit & Integration Tests (shard 3/4)",
            "Unit & Integration Tests (shard 4/4)",
            "Combined coverage (fail-under 85)",
            "PostgreSQL 16 Verification",
            "Playwright E2E Tests (shard 1/4)",
            "Playwright E2E Tests (shard 2/4)",
            "Playwright E2E Tests (shard 3/4)",
            "Playwright E2E Tests (shard 4/4)",
        )
        responses = {
            f"/repos/{REPO}/actions/workflows/ci.yml/runs?status=success&per_page=30": {
                "workflow_runs": [_ci_run()]
            },
            f"/repos/{REPO}/git/commits/{HEAD_SHA}": {"tree": {"sha": TREE_SHA}},
            f"/repos/{REPO}/actions/runs/1001/attempts/1/jobs?per_page=100": _jobs_payload(all_jobs),
        }

        for mode in att.CI_REQUIRED_JOBS_BY_MODE:
            with self.subTest(mode=mode):
                result = att.check_ci_exact_tree_attestation(
                    mode=mode,
                    repo=REPO,
                    target_tree_sha=TREE_SHA,
                    github_get=responses.__getitem__,
                )
                self.assertEqual(result["verified"], "true")
                self.assertEqual(result["source_run_id"], "1001")
                self.assertEqual(result["tree_sha"], TREE_SHA)

    def test_rejects_fork_pr_mismatched_tree_and_missing_required_job(self):
        # Fork PR must never be trusted.
        fork_responses = {
            f"/repos/{REPO}/actions/workflows/ci.yml/runs?status=success&per_page=30": {
                "workflow_runs": [_ci_run(head_repo="attacker/website")]
            },
        }
        result = att.check_ci_exact_tree_attestation(
            mode="ci-unit-tests",
            repo=REPO,
            target_tree_sha=TREE_SHA,
            github_get=fork_responses.__getitem__,
        )
        self.assertEqual(result["verified"], "false")

        # Tree mismatch fails closed.
        mismatch_responses = {
            f"/repos/{REPO}/actions/workflows/ci.yml/runs?status=success&per_page=30": {
                "workflow_runs": [_ci_run()]
            },
            f"/repos/{REPO}/git/commits/{HEAD_SHA}": {"tree": {"sha": OTHER_TREE_SHA}},
        }
        result = att.check_ci_exact_tree_attestation(
            mode="ci-unit-tests",
            repo=REPO,
            target_tree_sha=TREE_SHA,
            github_get=mismatch_responses.__getitem__,
        )
        self.assertEqual(result["verified"], "false")

        # Missing coverage job fails closed for ci-unit-tests and ci-coverage.
        incomplete_jobs = (
            "Unit & Integration Tests (shard 1/4)",
            "Unit & Integration Tests (shard 2/4)",
            "Unit & Integration Tests (shard 3/4)",
            "Unit & Integration Tests (shard 4/4)",
        )
        incomplete_responses = {
            f"/repos/{REPO}/actions/workflows/ci.yml/runs?status=success&per_page=30": {
                "workflow_runs": [_ci_run()]
            },
            f"/repos/{REPO}/git/commits/{HEAD_SHA}": {"tree": {"sha": TREE_SHA}},
            f"/repos/{REPO}/actions/runs/1001/attempts/1/jobs?per_page=100": _jobs_payload(incomplete_jobs),
        }
        for mode in ("ci-unit-tests", "ci-coverage"):
            result = att.check_ci_exact_tree_attestation(
                mode=mode,
                repo=REPO,
                target_tree_sha=TREE_SHA,
                github_get=incomplete_responses.__getitem__,
            )
            self.assertEqual(result["verified"], "false")

    def test_r1_sensitive_path_detection(self):
        sensitive = (
            "events/migrations/0045_new_field.py",
            "migrations/0001_initial.py",
            "community/models.py",
            "payments/models/tier.py",
            "tests/test_r1_migration_compatibility.py",
            "tests/r1_original_dev_drift_fixture.py",
            "triggers/management/commands/reconcile_r1_expand.py",
            "website/settings.py",
            "pyproject.toml",
            "uv.lock",
            "",
        )
        for path in sensitive:
            with self.subTest(sensitive=path):
                self.assertTrue(att.is_r1_migration_sensitive_path(path))

        non_sensitive = (
            "studio/views/peer_reviews.py",
            "templates/courses/detail.html",
            ".github/workflows/deploy-dev.yml",
            "scripts/check_ci_tree_attestation.py",
            "tests/test_ci_tree_attestation.py",
        )
        for path in non_sensitive:
            with self.subTest(non_sensitive=path):
                self.assertFalse(att.is_r1_migration_sensitive_path(path))

    def test_main_r1_migration_attestation_verifies_when_no_sensitive_paths_changed(self):
        responses = {
            f"/repos/{REPO}/actions/workflows/deploy-dev.yml/runs?branch=main&per_page=20": {
                "workflow_runs": [
                    {
                        "id": 2002,
                        "run_attempt": 1,
                        "head_sha": HEAD_SHA,
                        "head_branch": "main",
                        "event": "push",
                        "path": att.DEPLOY_DEV_WORKFLOW_PATH,
                    },
                    {
                        "id": 2001,
                        "run_attempt": 1,
                        "head_sha": PREV_SHA,
                        "head_branch": "main",
                        "event": "push",
                        "path": att.DEPLOY_DEV_WORKFLOW_PATH,
                    },
                ]
            },
            f"/repos/{REPO}/actions/runs/2001/attempts/1/jobs?per_page=100": _jobs_payload(
                (att.POSTGRES_VERIFICATION_JOB,)
            ),
            f"/repos/{REPO}/compare/{PREV_SHA}...{HEAD_SHA}": {
                "status": "ahead",
                "files": [{"filename": "studio/views.py"}],
            },
        }
        result = att.check_main_r1_migration_attestation(
            repo=REPO,
            target_sha=HEAD_SHA,
            current_run_id="2002",
            github_get=responses.__getitem__,
        )
        self.assertEqual(result["verified"], "true")
        self.assertEqual(result["source_run_id"], "2001")

    def test_main_r1_migration_attestation_fails_closed_on_migration_change_or_truncation(self):
        base_runs = {
            "workflow_runs": [
                {
                    "id": 2001,
                    "run_attempt": 1,
                    "head_sha": PREV_SHA,
                    "head_branch": "main",
                    "event": "push",
                    "path": att.DEPLOY_DEV_WORKFLOW_PATH,
                }
            ]
        }
        base_jobs = _jobs_payload((att.POSTGRES_VERIFICATION_JOB,))

        for label, compare_payload in (
            ("migration-added", {"status": "ahead", "files": [{"filename": "events/migrations/0099_x.py"}]}),
            ("model-renamed", {"status": "ahead", "files": [{"filename": "a.py", "previous_filename": "events/models.py"}]}),
            ("truncated", {"status": "ahead", "files": [{"filename": f"f{i}.py"} for i in range(300)]}),
            ("diverged", {"status": "diverged", "files": []}),
        ):
            with self.subTest(case=label):
                responses = {
                    f"/repos/{REPO}/actions/workflows/deploy-dev.yml/runs?branch=main&per_page=20": base_runs,
                    f"/repos/{REPO}/actions/runs/2001/attempts/1/jobs?per_page=100": base_jobs,
                    f"/repos/{REPO}/compare/{PREV_SHA}...{HEAD_SHA}": compare_payload,
                }
                result = att.check_main_r1_migration_attestation(
                    repo=REPO,
                    target_sha=HEAD_SHA,
                    current_run_id="2002",
                    github_get=responses.__getitem__,
                )
                self.assertEqual(result["verified"], "false")

    def test_cli_fails_closed_on_force_full_missing_token_or_network_error(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            out_file = Path(tmpdir) / "out.txt"
            with patch.dict(os.environ, {"GITHUB_OUTPUT": str(out_file), "GITHUB_TOKEN": "tok"}, clear=False):
                rc = att.main(["--mode", "ci-unit-tests", "--force-full", "true"])
            self.assertEqual(rc, 0)
            self.assertIn("verified=false\n", out_file.read_text())

            out_file.write_text("")
            with patch.dict(os.environ, {"GITHUB_OUTPUT": str(out_file), "GITHUB_TOKEN": ""}, clear=False):
                rc = att.main(["--mode", "ci-unit-tests"])
            self.assertEqual(rc, 0)
            self.assertIn("verified=false\n", out_file.read_text())

            out_file.write_text("")
            with (
                patch.dict(os.environ, {"GITHUB_OUTPUT": str(out_file), "GITHUB_TOKEN": "tok"}, clear=False),
                patch.object(att, "resolve_git_tree_sha", return_value=TREE_SHA),
                patch.object(att, "make_github_getter", return_value=lambda _p: (_ for _ in ()).throw(urllib.error.URLError("down"))),
            ):
                rc = att.main(["--mode", "ci-unit-tests"])
            self.assertEqual(rc, 0)
            self.assertIn("verified=false\n", out_file.read_text())


@tag("core")
class CiAttestationWorkflowWiringTest(SimpleTestCase):
    def test_ci_workflow_collects_and_checks_combined_coverage(self):
        ci = yaml.safe_load(CI_WORKFLOW.read_text())
        self.assertIn("coverage", ci["jobs"])
        cov = ci["jobs"]["coverage"]
        self.assertEqual(cov["name"], "Combined coverage (fail-under 85)")
        self.assertEqual(cov["needs"], ["unit-tests"])

    def test_deploy_dev_wires_fail_closed_attestation_and_keeps_checks_always_on(self):
        deploy_dev = yaml.safe_load(DEPLOY_DEV_WORKFLOW.read_text())
        checks_steps = [s.get("name", "") for s in deploy_dev["jobs"]["checks"]["steps"]]
        self.assertNotIn("Check PR CI exact-tree attestation", checks_steps)

        for job_key in ("test", "coverage", "playwright-core", "postgres-verification"):
            with self.subTest(job=job_key):
                job = deploy_dev["jobs"][job_key]
                self.assertEqual(job["permissions"].get("actions"), "read")
                self.assertEqual(job["permissions"].get("contents"), "read")
                step_runs = "\n".join(s.get("run", "") for s in job["steps"])
                self.assertIn("scripts/check_ci_tree_attestation.py", step_runs)
