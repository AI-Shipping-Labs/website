#!/usr/bin/env python3
"""Fail-closed exact git tree-SHA attestation check for Deploy Dev reuse.

When a pull request passes `.github/workflows/ci.yml` and is then merged to
`main` with an identical git tree (`HEAD^{tree}`), `Deploy Dev` can safely
reuse those verified green CI results instead of re-running 2+ hours of
identical unit, coverage, Playwright, and PostgreSQL tests on the 2 shared
Contabo runners.

Every check fails closed (`verified=false`) on any mismatch, missing token,
fork PR, API error, or forced full run, so unverified code always runs the full
suite.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

SHA_RE = re.compile(r"^[0-9a-f]{40}$")
API_BASE = "https://api.github.com"

CI_WORKFLOW_PATH = ".github/workflows/ci.yml"
DEPLOY_DEV_WORKFLOW_PATH = ".github/workflows/deploy-dev.yml"
POSTGRES_VERIFICATION_JOB = "PostgreSQL 16 Verification"

CI_REQUIRED_JOBS_BY_MODE: dict[str, tuple[str, ...]] = {
    "ci-unit-tests": (
        "Unit & Integration Tests (shard 1/4)",
        "Unit & Integration Tests (shard 2/4)",
        "Unit & Integration Tests (shard 3/4)",
        "Unit & Integration Tests (shard 4/4)",
        "Combined coverage (fail-under 85)",
    ),
    "ci-coverage": (
        "Combined coverage (fail-under 85)",
    ),
    "ci-playwright-core": (
        "Playwright E2E Tests (shard 1/4)",
        "Playwright E2E Tests (shard 2/4)",
        "Playwright E2E Tests (shard 3/4)",
        "Playwright E2E Tests (shard 4/4)",
    ),
    "ci-postgres-tagged": (
        POSTGRES_VERIFICATION_JOB,
    ),
}

R1_EXACT_SENSITIVE_PATHS: frozenset[str] = frozenset(
    {
        "tests/test_r1_migration_compatibility.py",
        "tests/r1_original_dev_drift_fixture.py",
        "triggers/management/commands/reconcile_r1_expand.py",
        "triggers/secrets.py",
        "website/settings.py",
        "website/release_phase.py",
        "pyproject.toml",
        "uv.lock",
    }
)


def is_r1_migration_sensitive_path(path: str) -> bool:
    """Return True if a changed file could affect R1 migration compatibility."""
    normalized = path.strip().lstrip("./")
    if not normalized:
        return True
    if normalized in R1_EXACT_SENSITIVE_PATHS:
        return True
    parts = normalized.split("/")
    if "migrations" in parts:
        return True
    if parts[-1] == "models.py" or "models" in parts[:-1]:
        return True
    return False


def resolve_git_tree_sha(sha: str = "HEAD") -> str:
    """Resolve the 40-char git tree SHA for the given commit-ish."""
    result = subprocess.run(
        ["git", "rev-parse", f"{sha}^{{tree}}"],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    tree_sha = result.stdout.strip()
    if not SHA_RE.fullmatch(tree_sha):
        raise ValueError(f"invalid-tree-sha:{tree_sha}")
    return tree_sha


def make_github_getter(token: str) -> Callable[[str], dict[str, Any]]:
    """Build a minimal stdlib GitHub REST API JSON getter."""
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "aisl-deploy-dev-attestation",
    }

    def get_json(path: str) -> dict[str, Any]:
        url = path if path.startswith("https://") else f"{API_BASE}{path}"
        request = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))

    return get_json


def _all_required_jobs_green(jobs_payload: dict[str, Any], required_jobs: tuple[str, ...]) -> bool:
    jobs = jobs_payload.get("jobs")
    if not isinstance(jobs, list):
        return False
    status_by_name = {
        job.get("name"): (job.get("status"), job.get("conclusion"))
        for job in jobs
        if isinstance(job, dict)
    }
    for name in required_jobs:
        if status_by_name.get(name) != ("completed", "success"):
            return False
    return True


def check_ci_exact_tree_attestation(
    *,
    mode: str,
    repo: str,
    target_tree_sha: str,
    github_get: Callable[[str], dict[str, Any]],
) -> dict[str, str]:
    """Verify a same-repo PR CI run passed all required jobs on the exact tree."""
    required_jobs = CI_REQUIRED_JOBS_BY_MODE[mode]
    runs_payload = github_get(
        f"/repos/{repo}/actions/workflows/ci.yml/runs?status=success&per_page=30"
    )
    runs = runs_payload.get("workflow_runs")
    if not isinstance(runs, list):
        return {"verified": "false", "reason": "no-ci-runs-list", "tree_sha": target_tree_sha}

    for run in runs:
        if not isinstance(run, dict):
            continue
        if run.get("status") != "completed" or run.get("conclusion") != "success":
            continue
        if run.get("event") != "pull_request":
            continue
        if run.get("path") != CI_WORKFLOW_PATH:
            continue
        head_repo = run.get("head_repository") or {}
        if head_repo.get("full_name") != repo:
            continue
        head_sha = run.get("head_sha")
        run_id = run.get("id")
        run_attempt = run.get("run_attempt", 1)
        if not isinstance(head_sha, str) or not SHA_RE.fullmatch(head_sha):
            continue
        if not isinstance(run_id, int):
            continue

        commit_payload = github_get(f"/repos/{repo}/git/commits/{head_sha}")
        commit_tree = (commit_payload.get("tree") or {}).get("sha")
        if commit_tree != target_tree_sha:
            continue

        jobs_payload = github_get(
            f"/repos/{repo}/actions/runs/{run_id}/attempts/{run_attempt}/jobs?per_page=100"
        )
        if _all_required_jobs_green(jobs_payload, required_jobs):
            return {
                "verified": "true",
                "reason": "exact-tree-ci-green",
                "source_run_id": str(run_id),
                "source_sha": head_sha,
                "tree_sha": target_tree_sha,
            }

    return {
        "verified": "false",
        "reason": "no-matching-green-pr-ci-for-tree",
        "tree_sha": target_tree_sha,
    }


def check_main_r1_migration_attestation(
    *,
    repo: str,
    target_sha: str,
    current_run_id: str,
    github_get: Callable[[str], dict[str, Any]],
) -> dict[str, str]:
    """Verify a recent main Deploy Dev run passed Postgres verification and no R1 paths changed."""
    if not SHA_RE.fullmatch(target_sha):
        return {"verified": "false", "reason": "invalid-target-sha"}

    runs_payload = github_get(
        f"/repos/{repo}/actions/workflows/deploy-dev.yml/runs?branch=main&per_page=20"
    )
    runs = runs_payload.get("workflow_runs")
    if not isinstance(runs, list):
        return {"verified": "false", "reason": "no-deploy-dev-runs-list"}

    for run in runs:
        if not isinstance(run, dict):
            continue
        if run.get("path") != DEPLOY_DEV_WORKFLOW_PATH:
            continue
        if run.get("head_branch") != "main":
            continue
        if run.get("event") not in {"push", "workflow_dispatch"}:
            continue
        run_id = run.get("id")
        if not isinstance(run_id, int) or str(run_id) == str(current_run_id):
            continue
        prev_sha = run.get("head_sha")
        if not isinstance(prev_sha, str) or not SHA_RE.fullmatch(prev_sha):
            continue
        run_attempt = run.get("run_attempt", 1)

        jobs_payload = github_get(
            f"/repos/{repo}/actions/runs/{run_id}/attempts/{run_attempt}/jobs?per_page=100"
        )
        if not _all_required_jobs_green(jobs_payload, (POSTGRES_VERIFICATION_JOB,)):
            continue

        if prev_sha == target_sha:
            return {
                "verified": "true",
                "reason": "same-sha-main-postgres-green",
                "source_run_id": str(run_id),
                "source_sha": prev_sha,
            }

        compare_payload = github_get(
            f"/repos/{repo}/compare/{urllib.parse.quote(prev_sha)}...{urllib.parse.quote(target_sha)}"
        )
        compare_status = compare_payload.get("status")
        files = compare_payload.get("files")
        if compare_status not in {"ahead", "identical"} or not isinstance(files, list):
            return {
                "verified": "false",
                "reason": f"compare-not-linear:{compare_status}",
                "source_run_id": str(run_id),
                "source_sha": prev_sha,
            }
        # GitHub compare API caps `files` at 300 entries; fail closed if truncated.
        if len(files) >= 300:
            return {
                "verified": "false",
                "reason": "compare-file-list-truncated",
                "source_run_id": str(run_id),
                "source_sha": prev_sha,
            }

        for entry in files:
            if not isinstance(entry, dict):
                return {"verified": "false", "reason": "invalid-compare-entry"}
            for field in ("filename", "previous_filename"):
                candidate = entry.get(field)
                if candidate and is_r1_migration_sensitive_path(candidate):
                    return {
                        "verified": "false",
                        "reason": f"r1-sensitive-path-changed:{candidate}",
                        "source_run_id": str(run_id),
                        "source_sha": prev_sha,
                    }

        return {
            "verified": "true",
            "reason": "no-r1-sensitive-paths-changed-since-green-main",
            "source_run_id": str(run_id),
            "source_sha": prev_sha,
        }

    return {"verified": "false", "reason": "no-prior-green-main-postgres-verification"}


def write_outputs(result: dict[str, str], mode: str) -> None:
    """Emit GitHub Actions outputs and a concise summary line."""
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with Path(output_path).open("a", encoding="utf-8") as handle:
            for key in ("verified", "reason", "source_run_id", "source_sha", "tree_sha"):
                value = result.get(key, "").replace("\n", " ")
                handle.write(f"{key}={value}\n")

    verified = result.get("verified", "false")
    reason = result.get("reason", "unknown")
    source_run = result.get("source_run_id", "")
    tree_sha = result.get("tree_sha", "")
    line = (
        f"CI_ATTESTATION mode={mode} verified={verified} reason={reason}"
        + (f" source_run_id={source_run}" if source_run else "")
        + (f" tree_sha={tree_sha}" if tree_sha else "")
    )
    print(line)

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path and verified == "true":
        with Path(summary_path).open("a", encoding="utf-8") as handle:
            handle.write(
                f"- Attestation `{mode}`: **reused verified green run `{source_run}`** "
                f"(`{reason}`)\n"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        required=True,
        choices=(*CI_REQUIRED_JOBS_BY_MODE.keys(), "main-r1-migration-matrix"),
    )
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "AI-Shipping-Labs/website"))
    parser.add_argument("--sha", default=os.environ.get("GITHUB_SHA", "HEAD"))
    parser.add_argument("--current-run-id", default=os.environ.get("GITHUB_RUN_ID", ""))
    parser.add_argument("--force-full", default="false")
    args = parser.parse_args(argv)

    if str(args.force_full).strip().lower() == "true":
        write_outputs({"verified": "false", "reason": "forced-full-run"}, args.mode)
        return 0

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        write_outputs({"verified": "false", "reason": "missing-github-token"}, args.mode)
        return 0

    try:
        github_get = make_github_getter(token)
        if args.mode == "main-r1-migration-matrix":
            result = check_main_r1_migration_attestation(
                repo=args.repo,
                target_sha=args.sha,
                current_run_id=args.current_run_id,
                github_get=github_get,
            )
        else:
            tree_sha = resolve_git_tree_sha(args.sha)
            result = check_ci_exact_tree_attestation(
                mode=args.mode,
                repo=args.repo,
                target_tree_sha=tree_sha,
                github_get=github_get,
            )
    except (urllib.error.URLError, TimeoutError, subprocess.SubprocessError, ValueError, json.JSONDecodeError) as exc:
        write_outputs(
            {"verified": "false", "reason": f"fail-closed-error:{type(exc).__name__}"},
            args.mode,
        )
        return 0

    write_outputs(result, args.mode)
    return 0


if __name__ == "__main__":
    sys.exit(main())
