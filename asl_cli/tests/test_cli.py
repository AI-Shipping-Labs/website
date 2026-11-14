"""CLI wiring tests via Click's ``CliRunner`` (in-process, no HTTP)."""

from __future__ import annotations

import json

import click
import pytest
from asl_cli.cli import cli
from asl_cli.commands import event_series as event_series_module
from asl_cli.commands import events as events_module
from asl_cli.commands import groups
from asl_cli.commands import sync as sync_module
from asl_cli.commands._shared import TIER_LEVELS, TierLevel
from click.testing import CliRunner

# Pinned contract: every command group that must stay registered. A removed
# or renamed group makes ``test_expected_groups_are_registered`` fail before
# the parametrized help guard even runs.
EXPECTED_GROUPS = {
    "analytics",
    "announcement",
    "announcements",
    "articles",
    "campaigns",
    "comments",
    "cleanup-gates",
    "contacts",
    "content",
    "crm-export",
    "event-series",
    "events",
    "homework",
    "hosts",
    "integrations",
    "login",
    "logout",
    "onboarding",
    "openapi",
    "plans",
    "raw",
    "redirects",
    "ses-events",
    "sprints",
    "sync",
    "tier-overrides",
    "tier-reconcile",
    "triggers",
    "users",
    "utm-campaigns",
    "whoami",
    "worker",
}

GROUP_NAMES = sorted(g.name for g in groups)


def test_help_exits_zero():
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "asl" in result.output


def test_version_exits_zero():
    result = CliRunner().invoke(cli, ["--version"])
    assert result.exit_code == 0
    assert "asl" in result.output


def test_expected_groups_are_registered():
    assert {g.name for g in groups} == EXPECTED_GROUPS


@pytest.mark.parametrize("group", GROUP_NAMES)
def test_every_group_help_exits_zero(group):
    result = CliRunner().invoke(cli, [group, "--help"])
    assert result.exit_code == 0, result.output


def test_raw_help_documents_method_path_escape_hatch():
    result = CliRunner().invoke(cli, ["raw", "--help"])
    assert result.exit_code == 0
    # Usage shows the METHOD choices followed by the PATH argument.
    assert "PATH" in result.output
    assert "get|post|patch|put|delete" in result.output.lower()
    assert "/api/events" in result.output


class RecordingSyncClient:
    def __init__(self):
        self.calls = []

    def get(self, path, **kwargs):
        self.calls.append((path, kwargs))
        return {"ok": True}


def test_sync_history_constructs_all_filter_and_paging_flags(monkeypatch):
    client = RecordingSyncClient()
    monkeypatch.setattr(sync_module, "get_client", lambda: client)
    result = CliRunner().invoke(cli, [
        "sync", "history", "--source", "source-id", "--status", "failed",
        "--page", "3", "--page-size", "75", "--format", "json",
    ])
    assert result.exit_code == 0, result.output
    assert client.calls == [
        ("/api/sync/history", {"params": {
            "page": 3, "page_size": 75, "source": "source-id", "status": "failed",
        }}),
    ]


def test_sync_history_detail_constructs_history_id_path(monkeypatch):
    client = RecordingSyncClient()
    monkeypatch.setattr(sync_module, "get_client", lambda: client)
    result = CliRunner().invoke(
        cli, ["sync", "history-detail", "batch-id", "--format", "json"],
    )
    assert result.exit_code == 0, result.output
    assert client.calls == [("/api/sync/history/batch-id", {})]


class RecordingEventsClient:
    def __init__(self):
        self.calls = []
        self.get_results = []
        self.post_results = []

    def get(self, path, **kwargs):
        self.calls.append(("GET", path, kwargs))
        if self.get_results:
            return self.get_results.pop(0)
        return {"ok": True}

    def post(self, path, *, json_body=None):
        self.calls.append(("POST", path, json_body))
        if self.post_results:
            return self.post_results.pop(0)
        return {"ok": True, "received": json_body}

    def patch(self, path, *, json_body=None):
        self.calls.append(("PATCH", path, json_body))
        return {"ok": True, "received": json_body}


def test_events_update_timestamps_parses_inline_json_array(monkeypatch):
    client = RecordingEventsClient()
    monkeypatch.setattr(events_module, "get_client", lambda: client)

    result = CliRunner().invoke(
        cli,
        [
            "events",
            "update",
            "office-hours",
            "--recording-url",
            "https://www.youtube.com/watch?v=abc",
            "--timestamps",
            '[{"time":"16:00","title":"Setup"}]',
            "--format",
            "json",
        ],
    )

    assert result.exit_code == 0, result.output
    assert len(client.calls) == 1
    method, path, body = client.calls[0]
    assert method == "PATCH"
    assert path == "/api/events/office-hours"
    assert body["recording_url"] == "https://www.youtube.com/watch?v=abc"
    assert body["timestamps"] == [{"time": "16:00", "title": "Setup"}]
    assert isinstance(body["timestamps"], list)
    assert not isinstance(body["timestamps"], str)


def test_events_create_timestamps_parses_json_file(monkeypatch, tmp_path):
    client = RecordingEventsClient()
    monkeypatch.setattr(events_module, "get_client", lambda: client)
    chapters_path = tmp_path / "chapters.json"
    chapters = [{"time_seconds": 125, "label": "Build"}]
    chapters_path.write_text(json.dumps(chapters), encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "events",
            "create",
            "--title",
            "File Chapters Event",
            "--start-datetime",
            "2026-05-05T17:00:00+02:00",
            "--timestamps",
            f"@{chapters_path}",
            "--format",
            "raw",
        ],
    )

    assert result.exit_code == 0, result.output
    assert client.calls == [
        (
            "POST",
            "/api/events",
            {
                "title": "File Chapters Event",
                "start_datetime": "2026-05-05T17:00:00+02:00",
                "timestamps": chapters,
                "status": "upcoming",
                "published": True,
            },
        )
    ]
    assert isinstance(client.calls[0][2]["timestamps"], list)


def test_events_update_event_series_forwarded_as_id_or_slug(monkeypatch):
    client = RecordingEventsClient()
    monkeypatch.setattr(events_module, "get_client", lambda: client)

    result = CliRunner().invoke(
        cli,
        [
            "events",
            "update",
            "book-club-kickoff",
            "--event-series",
            "inference-engineering-book-club",
        ],
    )

    assert result.exit_code == 0, result.output
    method, path, body = client.calls[0]
    assert method == "PATCH"
    assert path == "/api/events/book-club-kickoff"
    assert body["event_series"] == "inference-engineering-book-club"


def test_events_update_empty_event_series_detaches_via_null(monkeypatch):
    client = RecordingEventsClient()
    monkeypatch.setattr(events_module, "get_client", lambda: client)

    result = CliRunner().invoke(
        cli,
        ["events", "update", "book-club-kickoff", "--event-series", ""],
    )

    assert result.exit_code == 0, result.output
    _method, _path, body = client.calls[0]
    assert "event_series" in body
    assert body["event_series"] is None


def test_events_update_slug_option_reaches_patch_body(monkeypatch):
    """Regression: the ``--slug`` option must not be swallowed by the
    positional ``SLUG`` argument (click param name collision)."""
    client = RecordingEventsClient()
    monkeypatch.setattr(events_module, "get_client", lambda: client)

    result = CliRunner().invoke(
        cli,
        ["events", "update", "old-slug", "--slug", "new-slug"],
    )

    assert result.exit_code == 0, result.output
    method, path, body = client.calls[0]
    assert method == "PATCH"
    assert path == "/api/events/old-slug"
    assert body == {"slug": "new-slug"}


def test_events_update_recap_file_verifies_source_and_read_after_write(
    monkeypatch, tmp_path,
):
    client = RecordingEventsClient()
    client.get_results = [
        {
            "id": 7,
            "slug": "recap-event",
            "title": "Recap Event",
            "editable": True,
            "recap_notes": "",
        },
        {
            "id": 7,
            "slug": "recap-event",
            "title": "Recap Event",
            "editable": True,
            "recap_notes": "## What we covered\n\nBatching.",
            "has_recap": True,
            "recap_published": True,
            "recap_url": "/events/7/recap-event/recap",
        },
    ]
    monkeypatch.setattr(events_module, "get_client", lambda: client)
    recap_path = tmp_path / "recap.md"
    recap_path.write_text("## What we covered\n\nBatching.", encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "events",
            "update",
            "recap-event",
            "--recap-notes-file",
            str(recap_path),
            "--format",
            "json",
        ],
    )

    assert result.exit_code == 0, result.output
    assert [call[0:2] for call in client.calls] == [
        ("GET", "/api/events/recap-event"),
        ("PATCH", "/api/events/recap-event"),
        ("GET", "/api/events/recap-event"),
    ]
    assert client.calls[1][2] == {
        "recap_notes": "## What we covered\n\nBatching.",
    }
    assert '"verified": true' in result.output


@pytest.mark.parametrize(
    "read_back",
    [
        "## What we covered\n\nBatching.\n",
        "## What we covered\n\nBatching.",
    ],
)
def test_events_update_recap_file_sends_final_newline_and_accepts_valid_read_back(
    monkeypatch, tmp_path, read_back,
):
    recap_notes = "## What we covered\n\nBatching.\n"
    client = RecordingEventsClient()
    client.get_results = [
        {"id": 7, "slug": "recap-event", "editable": True},
        {
            "id": 7,
            "slug": "recap-event",
            "editable": True,
            "recap_notes": read_back,
        },
    ]
    monkeypatch.setattr(events_module, "get_client", lambda: client)
    recap_path = tmp_path / "recap.md"
    recap_path.write_text(recap_notes, encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "events", "update", "recap-event",
            "--recap-notes-file", str(recap_path),
            "--format", "json",
        ],
    )

    assert result.exit_code == 0, result.output
    assert client.calls[1][2]["recap_notes"] == recap_notes
    assert json.loads(result.output)["verified"] is True


@pytest.mark.parametrize(
    ("read_back", "expected_excerpt"),
    [
        ("## Changed\n\nBatching.", "read-after-write"),
        ("## What we covered", "read-after-write"),
        ("## What we covered\n\n  Batching.  ", "read-after-write"),
        ("## What we covered\n\nBatching. ", "read-after-write"),
    ],
)
def test_events_update_recap_file_rejects_meaningful_drift(
    monkeypatch, tmp_path, read_back, expected_excerpt,
):
    recap_notes = "## What we covered\n\nBatching.\n"
    client = RecordingEventsClient()
    client.get_results = [
        {"id": 7, "slug": "recap-event", "editable": True},
        {"id": 7, "slug": "recap-event", "editable": True, "recap_notes": read_back},
    ]
    monkeypatch.setattr(events_module, "get_client", lambda: client)
    recap_path = tmp_path / "recap.md"
    recap_path.write_text(recap_notes, encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "events", "update", "recap-event",
            "--recap-notes-file", str(recap_path),
        ],
    )

    assert result.exit_code != 0
    assert expected_excerpt in result.output


@pytest.mark.parametrize(
    ("before", "after", "expected_calls", "expected_message"),
    [
        (
            {"id": 7, "slug": "other-event", "editable": True},
            {
                "id": 7,
                "slug": "other-event",
                "editable": True,
                "recap_notes": "Notes.",
            },
            1,
            "identity verification failed before recap write",
        ),
        (
            {"id": 7, "slug": "recap-event", "editable": True},
            {
                "id": 8,
                "slug": "recap-event",
                "editable": True,
                "recap_notes": "Notes.",
            },
            3,
            "read-after-write verification failed",
        ),
        (
            {"id": 7, "slug": "recap-event", "editable": True},
            {
                "id": 7,
                "slug": "other-event",
                "editable": True,
                "recap_notes": "Notes.",
            },
            3,
            "read-after-write verification failed",
        ),
    ],
)
def test_events_update_recap_file_rejects_identity_mismatch(
    monkeypatch, tmp_path, before, after, expected_calls, expected_message,
):
    client = RecordingEventsClient()
    client.get_results = [before, after]
    monkeypatch.setattr(events_module, "get_client", lambda: client)
    recap_path = tmp_path / "recap.md"
    recap_path.write_text("Notes.\n", encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "events", "update", "recap-event",
            "--recap-notes-file", str(recap_path),
        ],
    )

    assert result.exit_code != 0
    assert expected_message in result.output.lower()
    assert len(client.calls) == expected_calls


def test_events_update_recap_file_allows_after_id_when_before_id_is_absent(
    monkeypatch, tmp_path,
):
    client = RecordingEventsClient()
    client.get_results = [
        {"slug": "recap-event", "editable": True},
        {
            "id": 8,
            "slug": "recap-event",
            "editable": True,
            "recap_notes": "Notes.",
        },
    ]
    monkeypatch.setattr(events_module, "get_client", lambda: client)
    recap_path = tmp_path / "recap.md"
    recap_path.write_text("Notes.\n", encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "events", "update", "recap-event",
            "--recap-notes-file", str(recap_path),
            "--format", "json",
        ],
    )

    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["verified"] is True
    assert len(client.calls) == 3


def test_events_update_rejects_both_recap_options(monkeypatch, tmp_path):
    client = RecordingEventsClient()
    monkeypatch.setattr(events_module, "get_client", lambda: client)
    recap_path = tmp_path / "recap.md"
    recap_path.write_text("Notes.\n", encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "events", "update", "recap-event",
            "--recap-notes", "Direct notes.",
            "--recap-notes-file", str(recap_path),
        ],
    )

    assert result.exit_code != 0
    assert "Use either --recap-notes or --recap-notes-file" in result.output
    assert client.calls == []


def test_events_update_recap_file_rejects_non_editable_source(monkeypatch, tmp_path):
    client = RecordingEventsClient()
    client.get_results = [{
        "id": 8,
        "slug": "synced-event",
        "title": "Synced Event",
        "editable": False,
    }]
    monkeypatch.setattr(events_module, "get_client", lambda: client)
    recap_path = tmp_path / "recap.md"
    recap_path.write_text("Notes.", encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "events", "update", "synced-event",
            "--recap-notes-file", str(recap_path),
        ],
    )

    assert result.exit_code != 0
    assert "GitHub-origin events are read-only" in result.output
    assert len(client.calls) == 1


def test_events_notify_recap_ready_verifies_event_identity(monkeypatch):
    client = RecordingEventsClient()
    client.get_results = [{
        "id": 9,
        "slug": "recap-event",
        "title": "Recap Event",
    }]
    client.post_results = [{
        "event": {"id": 9, "slug": "recap-event", "title": "Recap Event"},
        "eligible": 1,
        "emailed": 1,
        "notified": 1,
        "failed": 0,
    }]
    monkeypatch.setattr(events_module, "get_client", lambda: client)

    result = CliRunner().invoke(
        cli,
        ["events", "notify-recap-ready", "recap-event", "--format", "json"],
    )

    assert result.exit_code == 0, result.output
    assert client.calls == [
        ("GET", "/api/events/recap-event", {}),
        ("POST", "/api/events/recap-event/notify-recap-ready", None),
    ]
    assert '"failed": 0' in result.output


def test_events_notify_recap_dry_run_posts_dry_run_query(monkeypatch):
    client = RecordingEventsClient()
    client.post_results = [{
        "dry_run": True,
        "event": {"id": 58, "slug": "office-hours", "title": "Office Hours"},
        "eligible": 2,
        "would_email": 2,
    }]
    monkeypatch.setattr(events_module, "get_client", lambda: client)

    result = CliRunner().invoke(
        cli,
        ["events", "notify-recap", "58", "--dry-run", "--format", "json"],
    )

    assert result.exit_code == 0, result.output
    assert client.calls == [
        ("POST", "/api/events/58/notify-recap?dry_run=true", None),
    ]
    assert '"would_email": 2' in result.output


def test_events_notify_recap_send_fails_on_target_mismatch_and_failures(monkeypatch):
    client = RecordingEventsClient()
    client.post_results = [
        {"event": {"id": 59}, "failed": 0},
        {
            "event": {"id": 58},
            "emailed": 0,
            "failed": 2,
            "email_error": "RelayCampaignApiError: HTTP 404",
        },
    ]
    monkeypatch.setattr(events_module, "get_client", lambda: client)

    mismatch = CliRunner().invoke(cli, ["events", "notify-recap", "58"])
    partial = CliRunner().invoke(cli, ["events", "notify-recap", "58"])

    assert mismatch.exit_code != 0
    assert "target verification failed" in mismatch.output
    assert partial.exit_code == 1
    assert "RelayCampaignApiError: HTTP 404" in partial.output
    assert client.calls[-1] == ("POST", "/api/events/58/notify-recap", None)


def test_event_series_create_accepts_cadence_none(monkeypatch):
    client = RecordingEventsClient()
    monkeypatch.setattr(event_series_module, "get_client", lambda: client)

    result = CliRunner().invoke(
        cli,
        ["event-series", "create", "--name", "Book Club", "--cadence", "none"],
    )

    assert result.exit_code == 0, result.output
    method, path, body = client.calls[0]
    assert method == "POST"
    assert path == "/api/event-series"
    assert body["cadence"] == "none"
    assert "day_of_week" not in body
    assert "start_time" not in body


def test_events_timestamps_rejects_non_array(monkeypatch):
    client = RecordingEventsClient()
    monkeypatch.setattr(events_module, "get_client", lambda: client)

    result = CliRunner().invoke(
        cli,
        [
            "events",
            "update",
            "office-hours",
            "--timestamps",
            '{"time":"16:00","title":"Setup"}',
        ],
    )

    assert result.exit_code != 0
    assert "--timestamps must be a JSON array" in result.output
    assert client.calls == []


def test_events_sync_zoom_posts_explicit_action(monkeypatch):
    client = RecordingEventsClient()
    monkeypatch.setattr(events_module, "get_client", lambda: client)

    result = CliRunner().invoke(
        cli,
        ["events", "sync-zoom", "office-hours", "--format", "json"],
    )

    assert result.exit_code == 0, result.output
    assert client.calls == [
        ("POST", "/api/events/office-hours/sync-zoom", None),
    ]


# --- Tier-name parsing (used by --required-level / --target-min-level) ---


@pytest.mark.parametrize(
    "name,expected",
    [
        ("open", 0),
        ("registered", 5),
        ("basic", 10),
        ("main", 20),
        ("premium", 30),
    ],
)
def test_tier_names_map_to_levels(name, expected):
    assert TierLevel().convert(name, None, None) == expected
    # The mapping table stays the single source of truth.
    assert TIER_LEVELS[name] == expected


def test_tier_name_parsing_is_case_insensitive():
    assert TierLevel().convert("PREMIUM", None, None) == 30


@pytest.mark.parametrize("raw", ["0", "5", "10", "20", "30", "15"])
def test_tier_accepts_raw_integers(raw):
    assert TierLevel().convert(raw, None, None) == int(raw)


def test_tier_passthrough_of_none_and_int():
    assert TierLevel().convert(None, None, None) is None
    assert TierLevel().convert(25, None, None) == 25


def test_tier_rejects_unknown_value():
    with pytest.raises(click.exceptions.UsageError):
        TierLevel().convert("nonsense", None, None)


# -- sync webhook-secret (issue #1766) -------------------------------------


class SequencedSyncClient:
    """Returns queued GET results in order and records the paths."""

    def __init__(self, results):
        self.calls = []
        self.results = list(results)

    def get(self, path, **kwargs):
        self.calls.append(path)
        return self.results.pop(0)


SECRET_LISTING = {
    "sources": [
        {
            "id": "uuid-wiki",
            "repo_name": "AI-Shipping-Labs/wiki",
            "short_name": "wiki",
        },
    ],
}


def test_sync_webhook_secret_resolves_short_name_and_prints_only_value(
    monkeypatch,
):
    client = SequencedSyncClient([
        SECRET_LISTING,
        {"repo_name": "AI-Shipping-Labs/wiki", "webhook_secret": "whsec-test"},
    ])
    monkeypatch.setattr(sync_module, "get_client", lambda: client)
    result = CliRunner().invoke(cli, ["sync", "webhook-secret", "wiki"])
    assert result.exit_code == 0, result.output
    assert client.calls == [
        "/api/sync/sources",
        "/api/sync/sources/uuid-wiki/webhook-secret",
    ]
    assert result.stdout == "whsec-test\n"


def test_sync_webhook_secret_accepts_full_repo_name_and_uuid(monkeypatch):
    client = SequencedSyncClient([
        SECRET_LISTING,
        {"webhook_secret": "whsec-test"},
    ])
    monkeypatch.setattr(sync_module, "get_client", lambda: client)
    result = CliRunner().invoke(
        cli, ["sync", "webhook-secret", "AI-Shipping-Labs/wiki"],
    )
    assert result.exit_code == 0, result.output
    assert client.calls[-1] == "/api/sync/sources/uuid-wiki/webhook-secret"


def test_sync_webhook_secret_fails_closed_on_unknown_source(monkeypatch):
    client = SequencedSyncClient([SECRET_LISTING])
    monkeypatch.setattr(sync_module, "get_client", lambda: client)
    result = CliRunner().invoke(cli, ["sync", "webhook-secret", "nope"])
    assert result.exit_code == 1
    combined = result.output + (result.stderr or "")
    assert "Unknown content source" in combined
    assert "whsec" not in combined


def test_sync_webhook_secret_fails_closed_on_blank_secret(monkeypatch):
    client = SequencedSyncClient([
        SECRET_LISTING,
        {"repo_name": "AI-Shipping-Labs/wiki", "webhook_secret": "  "},
    ])
    monkeypatch.setattr(sync_module, "get_client", lambda: client)
    result = CliRunner().invoke(cli, ["sync", "webhook-secret", "wiki"])
    assert result.exit_code == 1
    assert "No webhook secret configured" in result.output + (result.stderr or "")


def test_events_create_surfaces_banner_error(monkeypatch):
    client = RecordingEventsClient()
    client.post_results.append({
        "id": 67,
        "slug": "aishl-workshop-tracing",
        "banner_error": (
            "Banner generator is not configured; no banner was generated."
        ),
    })
    monkeypatch.setattr(events_module, "get_client", lambda: client)

    result = CliRunner().invoke(cli, [
        "events", "create",
        "--title", "Tracing",
        "--start-datetime", "2026-11-04T12:00:00+01:00",
    ])

    assert result.exit_code == 0, result.output
    combined = result.output + (result.stderr or "")
    assert "WARNING: banner generation did not run" in combined
    assert "Banner generator is not configured" in combined


def test_events_create_reports_enqueued_banner_task(monkeypatch):
    client = RecordingEventsClient()
    client.post_results.append({"id": 68, "slug": "evals", "banner_task_id": "task-9"})
    monkeypatch.setattr(events_module, "get_client", lambda: client)

    result = CliRunner().invoke(cli, [
        "events", "create",
        "--title", "Evals",
        "--start-datetime", "2026-11-11T12:00:00+01:00",
    ])

    assert result.exit_code == 0, result.output
    combined = result.output + (result.stderr or "")
    assert "Banner render enqueued (task task-9)." in combined
    assert "WARNING" not in combined


class BannerPatchingEventsClient(RecordingEventsClient):
    def patch(self, path, *, json_body=None):
        self.calls.append(("PATCH", path, json_body))
        return {
            "slug": "aishl-workshop-tracing",
            "banner_error": (
                "Banner generator is not configured; no banner was generated."
            ),
        }


def test_events_update_surfaces_banner_error(monkeypatch):
    client = BannerPatchingEventsClient()
    monkeypatch.setattr(events_module, "get_client", lambda: client)

    result = CliRunner().invoke(cli, [
        "events", "update", "aishl-workshop-tracing",
        "--title", "Tracing",
    ])

    assert result.exit_code == 0, result.output
    combined = result.output + (result.stderr or "")
    assert "WARNING: banner generation did not run" in combined
