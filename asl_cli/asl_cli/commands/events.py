"""``asl events`` -- events CRUD and explicit operator actions."""

from __future__ import annotations

import hashlib
from pathlib import Path

import click
import httpx

from asl_cli.commands._banner_notice import warn_banner_result
from asl_cli.commands._shared import (
    TIER_HELP,
    TierLevel,
    collect_flags,
    emit,
    format_option,
    get_client,
    json_option,
)

API = "/api"


@click.group()
def events():
    """Manage events."""


@events.command("list")
@click.option("--status", type=click.Choice(["draft", "upcoming", "completed", "cancelled"]))
@format_option
def events_list(status, fmt):
    """List events."""
    params = {}
    if status:
        params["status"] = status
    data = get_client().get(f"{API}/events", params=params or None)
    if fmt == "table":
        rows = data if isinstance(data, list) else data.get("events", []) if isinstance(data, dict) else data
        emit(rows, fmt, columns=["slug", "title", "start_datetime", "status", "kind"])
    else:
        emit(data, fmt)


@events.command("get")
@click.argument("slug")
@format_option
def events_get(slug, fmt):
    """Get a single event."""
    emit(get_client().get(f"{API}/events/{slug}"), fmt)


GUEST_SUMMARY_COLUMNS = [
    "event_id",
    "event_slug",
    "event_title",
    "guest_email",
    "registration_id",
    "registration_status",
    "email_status",
    "verified",
]


def _guest_summary(post_result, read_back=None):
    summary = {key: post_result.get(key) for key in GUEST_SUMMARY_COLUMNS[:-1]}
    if read_back is None:
        summary["verified"] = True
        return summary

    identity_matches = all(
        read_back.get(key) == post_result.get(key)
        for key in ("event_id", "event_slug", "event_title", "guest_email", "registration_id")
    )
    state_matches = (
        read_back.get("registration_status") == "registered"
        and read_back.get("email_status")
        == {
            "sent": "sent",
            "already_sent": "sent",
            "failed_retryable": "failed_retryable",
        }.get(post_result.get("email_status"))
    )
    summary["verified"] = identity_matches and state_matches
    return summary


@events.command("invite-guest")
@click.argument("event_id", type=click.IntRange(min=1))
@click.option("--email", required=True, help="Exact guest email address.")
@click.option(
    "--dry-run",
    is_flag=True,
    help="Validate and preview without creating or sending anything.",
)
@format_option
def events_invite_guest(event_id, email, dry_run, fmt):
    """Invite one ordinary guest to one event session by numeric ID.

    Performs GET-before, POST, and GET-after verification. Repeating a
    successful invitation is safe and does not send another calendar email.
    First success reports registered / sent; a repeat reports
    already_registered / already_sent. A failed_retryable delivery exits
    non-zero; run the same command again. verified confirms the read-back
    matched the requested event, guest, registration, and delivery state.
    """
    client = get_client()
    event = client.get(f"{API}/events/id/{event_id}")
    if event.get("id") != event_id:
        raise click.ClickException("Event identity verification failed before write.")

    post_result = client.post(
        f"{API}/events/id/{event_id}/guest-invitations",
        json_body={"email": email, "dry_run": dry_run},
    )
    if (
        post_result.get("event_id") != event_id
        or post_result.get("event_slug") != event.get("slug")
        or post_result.get("event_title") != event.get("title")
    ):
        raise click.ClickException("Guest invitation target verification failed.")

    if dry_run:
        summary = _guest_summary(post_result)
    else:
        registration_id = post_result.get("registration_id")
        if not isinstance(registration_id, int):
            raise click.ClickException("Guest invitation returned no registration ID.")
        read_back = client.get(
            f"{API}/events/id/{event_id}/guest-invitations/{registration_id}",
        )
        summary = _guest_summary(post_result, read_back)
        if not summary["verified"]:
            raise click.ClickException("Guest invitation read-after-write verification failed.")

    emit(summary, fmt, columns=GUEST_SUMMARY_COLUMNS)
    if summary["email_status"] == "failed_retryable":
        raise click.exceptions.Exit(1)


EVENT_FLAGS = [
    click.option("--title", default=None),
    click.option("--slug", default=None, help="URL slug (auto-derived from title if omitted)."),
    click.option("--description", default=None),
    click.option("--kind", type=click.Choice(["standard", "workshop", "meetup", "q_and_a"]), default=None),
    click.option("--platform", type=click.Choice(["zoom", "custom"]), default=None),
    click.option("--start-datetime", default=None, help="ISO 8601 datetime."),
    click.option("--end-datetime", default=None, help="ISO 8601 datetime."),
    click.option("--timezone", default=None, help="IANA timezone, e.g. Europe/Berlin."),
    click.option("--required-level", type=TierLevel(), default=None, help=TIER_HELP),
    click.option("--status", type=click.Choice(["draft", "upcoming", "completed", "cancelled"]),
                 default=None, help="Default: upcoming for create."),
    click.option("--external-host", default=None),
    click.option("--host-email", default=None, help="Auto-registers this user as host attendee."),
    click.option("--host-ids", default=None, help="Comma-separated host profile ids, e.g. 1,2."),
    click.option("--tags", default=None, help="Comma-separated tags, e.g. sprint:may-2026,workshop."),
    click.option("--zoom-join-url", default=None),
    click.option("--recording-url", default=None),
    click.option("--recap-notes", default=None, help="Recap notes in Markdown."),
    click.option("--event-series", "event_series", default=None,
                 help="Attach to a series by pk or slug. Pass an empty "
                      'string ("") to detach.'),
    json_option(
        "timestamps",
        required=False,
        help_text="JSON array of timestamp rows (or @file.json).",
    ),
    click.option("--create-zoom/--no-create-zoom", default=None,
                 help="Provision a real Zoom meeting."),
    click.option("--generate-banner/--no-generate-banner", default=None,
                 help="Auto-generate 1200x630 banner (default true on create)."),
    click.option("--publish/--no-publish", "published", default=None,
                 help="Publish the event (default: true for create)."),
]


def apply_event_flags(func):
    for decorator in reversed(EVENT_FLAGS):
        func = decorator(func)
    return func


def _split_csv(value):
    if value is None:
        return None
    return [v.strip() for v in value.split(",") if v.strip()]


def _split_csv_int(value):
    if value is None:
        return None
    return [int(v.strip()) for v in value.split(",") if v.strip()]


def _validate_timestamps_option(body):
    if "timestamps" in body and not isinstance(body["timestamps"], list):
        raise click.UsageError("--timestamps must be a JSON array.")


def _normalize_event_series(body):
    """Map ``--event-series ""`` to a JSON null so the API detaches the event.

    A non-empty value (pk or slug) is forwarded verbatim; the API resolves it.
    """
    if body.get("event_series") == "":
        body["event_series"] = None


def _recap_matches_after_terminal_newline(sent, returned):
    """Accept the API's optional-text strip of one final newline only."""
    return returned == sent or returned == sent.removesuffix("\n")


@events.command("create")
@apply_event_flags
@format_option
def events_create(fmt, **kwargs):
    """Create an event. Defaults: status=upcoming, published=true."""
    body = collect_flags(click.get_current_context())
    # CLI-level defaults for create (the model defaults to draft).
    body.setdefault("status", "upcoming")
    body.setdefault("published", True)
    # Split comma-separated list flags.
    if "tags" in body and isinstance(body["tags"], str):
        body["tags"] = _split_csv(body["tags"])
    if "host_ids" in body and isinstance(body["host_ids"], str):
        body["host_ids"] = _split_csv_int(body["host_ids"])
    _validate_timestamps_option(body)
    _normalize_event_series(body)
    payload = get_client().post(f"{API}/events", json_body=body)
    warn_banner_result(payload)
    emit(payload, fmt)


@events.command("update")
@click.argument("event_slug", metavar="SLUG")
@click.option(
    "--recap-notes-file",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    default=None,
    help="UTF-8 Markdown file to publish as the event recap.",
)
@apply_event_flags
@format_option
def events_update(event_slug, recap_notes_file, fmt, **kwargs):
    """Update an event. Only flags you pass are sent.

    ``--recap-notes-file`` performs GET-before, PATCH, and GET-after
    verification, and refuses to write GitHub-origin events.
    """
    ctx = click.get_current_context()
    body = collect_flags(ctx, exclude={"recap_notes_file", "event_slug"})
    direct_recap = body.get("recap_notes")
    if recap_notes_file is not None:
        if direct_recap is not None:
            raise click.UsageError(
                "Use either --recap-notes or --recap-notes-file, not both."
            )
        recap_notes = recap_notes_file.read_text(encoding="utf-8")
        body["recap_notes"] = recap_notes

        client = get_client()
        before = client.get(f"{API}/events/{event_slug}")
        if before.get("slug") != event_slug:
            raise click.ClickException(
                "Event identity verification failed before recap write."
            )
        if before.get("editable") is not True:
            raise click.ClickException(
                "GitHub-origin events are read-only; update the content repo recap instead."
            )
        before_id = before.get("id")
        client.patch(f"{API}/events/{event_slug}", json_body=body)
        expected_slug = body.get("slug", event_slug)
        after = client.get(f"{API}/events/{expected_slug}")
        if (
            after.get("slug") != expected_slug
            or (before_id is not None and after.get("id") != before_id)
            or not _recap_matches_after_terminal_newline(
                recap_notes, after.get("recap_notes")
            )
        ):
            raise click.ClickException(
                "Event recap read-after-write verification failed."
            )
        after["verified"] = True
        emit(after, fmt)
        return

    if "tags" in body and isinstance(body["tags"], str):
        body["tags"] = _split_csv(body["tags"])
    if "host_ids" in body and isinstance(body["host_ids"], str):
        body["host_ids"] = _split_csv_int(body["host_ids"])
    _validate_timestamps_option(body)
    _normalize_event_series(body)
    payload = get_client().patch(f"{API}/events/{event_slug}", json_body=body)
    warn_banner_result(payload)
    emit(payload, fmt)


@events.command("regenerate-banner")
@click.argument("slug")
@format_option
def events_regenerate_banner(slug, fmt):
    """Force-regenerate an event's banner image."""
    emit(get_client().post(f"{API}/events/{slug}/regenerate-banner"), fmt)


@events.command("notify-workshop-ready")
@click.argument("slug")
@format_option
def events_notify_workshop_ready(slug, fmt):
    """Notify that a workshop event is ready."""
    emit(get_client().post(f"{API}/events/{slug}/notify-workshop-ready"), fmt)


@events.command("notify-recap-ready")
@click.argument("slug")
@format_option
def events_notify_recap_ready(slug, fmt):
    """Notify everyone interested that a verified public recap is ready (by slug)."""
    client = get_client()
    before = client.get(f"{API}/events/{slug}")
    if before.get("slug") != slug:
        raise click.ClickException(
            "Event identity verification failed before recap notification."
        )
    result = client.post(f"{API}/events/{slug}/notify-recap-ready")
    event = result.get("event", {}) if isinstance(result, dict) else {}
    if (
        event.get("slug") != slug
        or (before.get("id") is not None and event.get("id") != before.get("id"))
        or event.get("title") != before.get("title")
    ):
        raise click.ClickException(
            "Recap notification target verification failed."
        )
    emit(result, fmt)
    if result.get("failed", 0):
        error_detail = result.get("email_error") or result.get("in_app_error")
        if error_detail:
            click.echo(f"Error: {error_detail}", err=True)
        raise click.exceptions.Exit(1)


@events.command("notify-recap")
@click.argument("event_id", type=int)
@click.option(
    "--dry-run",
    is_flag=True,
    help="List the audience with reasons and predicted statuses; send nothing.",
)
@format_option
def events_notify_recap(event_id, dry_run, fmt):
    """Email everyone interested in an event that its recap is ready.

    The audience is the event's registrants/attendees, members of cohorts
    linked to its series, and readers of a linked book club. Re-running
    never double-emails.
    """
    path = f"{API}/events/{event_id}/notify-recap"
    if dry_run:
        path += "?dry_run=true"
    result = get_client().post(path)
    event = result.get("event", {}) if isinstance(result, dict) else {}
    if event.get("id") != event_id:
        raise click.ClickException("Recap notification target verification failed.")
    emit(result, fmt)
    if result.get("failed", 0):
        error_detail = result.get("email_error") or result.get("in_app_error")
        if error_detail:
            click.echo(f"Error: {error_detail}", err=True)
        raise click.exceptions.Exit(1)


@events.command("sync-zoom")
@click.argument("slug")
@format_option
def events_sync_zoom(slug, fmt):
    """Force-sync stored event state to its existing Zoom meeting."""
    emit(get_client().post(f"{API}/events/{slug}/sync-zoom"), fmt)


@events.command("sync-calendar")
@click.argument("slug")
@format_option
def events_sync_calendar(slug, fmt):
    """Force-sync stored event schedule to Google Calendar."""
    emit(get_client().post(f"{API}/events/{slug}/sync-calendar"), fmt)


@events.command("promote-registrations")
@click.argument("slug")
@format_option
def events_promote_registrations(slug, fmt):
    """Promote an event's registrations to its series.

    For every user registered for the event, sets the standing series
    registration and fans it out across the series' upcoming occurrences so
    every event in the series shares the signups. The event's own
    registrations are left intact. Requires the event to be linked to a series.
    """
    emit(
        get_client().post(
            f"{API}/events/{slug}/promote-registrations-to-series"
        ),
        fmt,
    )


UPLOAD_CHUNK_BYTES = 1024 * 1024
UPLOAD_TIMEOUT_SECONDS = 1800.0


def _parse_duration(value):
    """Accept seconds (``2352.9``) or ``[h:]mm:ss`` (``39:13``)."""
    if value is None:
        return None
    try:
        parts = [float(p) for p in str(value).split(":")]
    except ValueError as exc:
        raise click.BadParameter("use seconds or [h:]mm:ss") from exc
    if not 1 <= len(parts) <= 3 or any(p < 0 for p in parts):
        raise click.BadParameter("use seconds or [h:]mm:ss")
    seconds = 0.0
    for part in parts:
        seconds = seconds * 60 + part
    return seconds


def _file_sha256_and_size(path):
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(UPLOAD_CHUNK_BYTES), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _put_file(upload, path, size):
    """PUT the file to the presigned URL. The staff token is never sent."""
    headers = dict(upload.get("headers") or {})
    headers["Content-Length"] = str(size)

    def body():
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(UPLOAD_CHUNK_BYTES), b""):
                yield chunk

    with httpx.Client(timeout=UPLOAD_TIMEOUT_SECONDS, follow_redirects=False) as http:
        response = http.request(
            upload.get("method", "PUT"), upload["url"], headers=headers, content=body(),
        )
    if response.status_code >= 300:
        raise click.ClickException(
            f"Upload to private storage failed: HTTP {response.status_code}"
        )


@events.command("attach-edited-recording")
@click.argument("slug")
@click.argument("mp4", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--sha256", "expected_sha256", help="Abort unless the local file has this SHA-256.")
@click.option(
    "--expect-duration",
    help="Expected length (seconds or [h:]mm:ss); the server rejects a >1.5 s mismatch.",
)
@click.option("--note", default="", help="Audit note stored on the revision.")
@click.option("--dry-run", is_flag=True, help="Hash and check the file and event; upload nothing.")
@format_option
def events_attach_edited_recording(slug, mp4, expected_sha256, expect_duration, note, dry_run, fmt):
    """Attach an edited MP4 as an event's protected recording.

    Uploads straight to the private recordings bucket under a new versioned
    key, then has the server verify size, SHA-256 and MP4 duration before it
    switches the served recording. The event is then locked so Zoom retries
    cannot restore the unedited original. No email is sent and no transcript
    is queued.
    """
    duration = _parse_duration(expect_duration)
    sha256, size = _file_sha256_and_size(mp4)
    if expected_sha256 and expected_sha256.strip().lower() != sha256:
        raise click.ClickException(
            f"Local SHA-256 {sha256} does not match --sha256 {expected_sha256}."
        )
    client = get_client()
    event = client.get(f"{API}/events/{slug}")
    if not isinstance(event, dict) or event.get("slug") != slug:
        raise click.ClickException("Event identity verification failed.")
    if dry_run:
        emit({
            "dry_run": True,
            "event_id": event.get("id"),
            "slug": slug,
            "sha256": sha256,
            "size_bytes": size,
            "expected_duration_seconds": duration,
            "recording_upload_status": event.get("recording_upload_status"),
            "recording_edited_at": event.get("recording_edited_at"),
        }, fmt)
        return

    body = {"sha256": sha256, "size_bytes": size, "note": note}
    if duration is not None:
        body["expected_duration_seconds"] = duration
    started = client.post(f"{API}/events/{slug}/recording-edits", json_body=body)
    revision_id = started["revision"]["id"]
    _put_file(started["upload"], mp4, size)
    result = client.post(f"{API}/events/{slug}/recording-edits/{revision_id}/complete")
    revision = result.get("revision", {})
    if (
        revision.get("status") != "active"
        or revision.get("sha256") != sha256
        or revision.get("size_bytes") != size
        or not result.get("event", {}).get("recording_edited")
    ):
        raise click.ClickException("Server read-back did not confirm the edited recording.")
    emit(result, fmt)


@events.command("recording-revisions")
@click.argument("slug")
@format_option
def events_recording_revisions(slug, fmt):
    """List an event's audited edited-recording revisions."""
    emit(get_client().get(f"{API}/events/{slug}/recording-edits"), fmt)


groups = [events]
