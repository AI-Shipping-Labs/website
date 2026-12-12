"""``asl announcements`` submitter-audience flags (intake 585b36ff)."""

from __future__ import annotations

import pytest
from asl_cli.cli import cli
from asl_cli.commands import announcements as module
from click.testing import CliRunner


def _preview():
    return {
        "announcement_id": 4,
        "course": "ai-buildcamp",
        "status": "draft",
        "cohort": {"id": 1, "external_key": "4", "name": "Cohort 4"},
        "stored_cohort_id": 1,
        "recipient_count": 9,
        "recipient_emails": ["a@test.com", "b@test.com"],
        "recipient_emails_truncated": False,
        "course_active_enrollment_count": 167,
        "course_cohort_count": 5,
        "email_queued_at": None,
        "will_email": True,
        "blocked_reason": None,
        "audience": {
            "kind": "project_submitters",
            "project": {"id": 3, "slug": "attempt-1"},
            "homework": None,
        },
        "recipient_list_key": "ai-buildcamp:@e:@project:attempt-1",
    }


class FakeClient:
    def __init__(self):
        self.calls = []

    def get(self, path, **kwargs):
        self.calls.append(("GET", path, kwargs))
        return _preview()

    def post(self, path, **kwargs):
        self.calls.append(("POST", path, kwargs))
        return {"id": 9, "cohort": {"id": 1, "external_key": "4", "name": "Cohort 4"}}

    def patch(self, path, **kwargs):
        self.calls.append(("PATCH", path, kwargs))
        return {"id": 4, "status": "published"}


@pytest.fixture
def fake(monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(module, "get_client", lambda: client)
    return client


def run(*args):
    return CliRunner().invoke(cli, list(args))


def test_create_with_project_sends_slug(fake):
    result = run(
        "announcements", "create", "ai-buildcamp", "--cohort", "4",
        "--project", "attempt-1", "--title", "T", "--body", "B",
    )
    assert result.exit_code == 0, result.output
    assert fake.calls[0][2]["json_body"]["project"] == "attempt-1"


def test_create_with_project_and_homework_is_refused(fake):
    result = run(
        "announcements", "create", "ai-buildcamp", "--cohort", "4",
        "--project", "attempt-1", "--homework", "intro",
        "--title", "T", "--body", "B",
    )
    assert result.exit_code == 2
    assert fake.calls == []


def test_preview_with_project_prints_emails_and_key(fake):
    result = run(
        "announcements", "preview", "ai-buildcamp", "4",
        "--project", "attempt-1",
    )
    assert result.exit_code == 0, result.output
    assert fake.calls[0][2] == {"params": {"project": "attempt-1"}}
    assert "a@test.com" in result.output
    assert "ai-buildcamp:@e:@project:attempt-1" in result.output
