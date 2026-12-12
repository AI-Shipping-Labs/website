import hashlib

import httpx
from asl_cli.cli import cli
from asl_cli.commands import events as events_module
from click.testing import CliRunner

FIXTURE = b"benign edited mp4 fixture bytes" * 100
FIXTURE_SHA = hashlib.sha256(FIXTURE).hexdigest()


class FakeClient:
    def __init__(self, *, activate=True):
        self.calls = []
        self.activate = activate

    def get(self, path, **kwargs):
        self.calls.append(("GET", path, None))
        return {"id": 71, "slug": "freestyle", "recording_upload_status": "idle"}

    def post(self, path, *, json_body=None):
        self.calls.append(("POST", path, json_body))
        if path.endswith("/complete"):
            return {
                "event": {"id": 71, "recording_edited": self.activate},
                "revision": {
                    "id": 5,
                    "status": "active" if self.activate else "failed",
                    "sha256": FIXTURE_SHA,
                    "size_bytes": len(FIXTURE),
                    "verified_duration_seconds": 2352.9,
                },
            }
        return {
            "revision": {"id": 5, "status": "pending"},
            "upload": {
                "method": "PUT",
                "url": "https://bucket.s3.example/key.mp4?X-Amz-Signature=x",
                "headers": {
                    "Content-Type": "video/mp4",
                    "x-amz-checksum-sha256": "abc=",
                },
            },
        }


def _run(monkeypatch, tmp_path, client, *extra):
    mp4 = tmp_path / "edited.mp4"
    mp4.write_bytes(FIXTURE)
    puts = []
    monkeypatch.setattr(events_module, "get_client", lambda: client)
    monkeypatch.setattr(
        events_module, "_put_file", lambda upload, path, size: puts.append((upload, path, size)),
    )
    result = CliRunner().invoke(
        cli,
        ["events", "attach-edited-recording", "freestyle", str(mp4), "--format", "json", *extra],
    )
    return result, puts


def test_attach_hashes_uploads_and_completes(monkeypatch, tmp_path):
    client = FakeClient()
    result, puts = _run(
        monkeypatch, tmp_path, client, "--expect-duration", "39:13", "--sha256", FIXTURE_SHA,
    )
    assert result.exit_code == 0, result.output
    start = client.calls[1]
    assert start[1] == "/api/events/freestyle/recording-edits"
    assert start[2]["sha256"] == FIXTURE_SHA
    assert start[2]["size_bytes"] == len(FIXTURE)
    assert start[2]["expected_duration_seconds"] == 2353.0
    assert len(puts) == 1 and puts[0][2] == len(FIXTURE)
    assert client.calls[2][1] == "/api/events/freestyle/recording-edits/5/complete"


def test_wrong_local_sha_aborts_before_any_request(monkeypatch, tmp_path):
    client = FakeClient()
    result, puts = _run(monkeypatch, tmp_path, client, "--sha256", "0" * 64)
    assert result.exit_code != 0
    assert client.calls == [] and puts == []


def test_dry_run_uploads_nothing(monkeypatch, tmp_path):
    client = FakeClient()
    result, puts = _run(monkeypatch, tmp_path, client, "--dry-run")
    assert result.exit_code == 0, result.output
    assert [c[0] for c in client.calls] == ["GET"]
    assert puts == []


def test_unconfirmed_read_back_fails(monkeypatch, tmp_path):
    result, _ = _run(monkeypatch, tmp_path, FakeClient(activate=False))
    assert result.exit_code != 0
    assert "did not confirm" in result.output


def test_put_sends_signed_headers_and_never_the_staff_token(monkeypatch, tmp_path):
    seen = {}

    def handler(request):
        seen["headers"] = dict(request.headers)
        seen["body"] = request.read()
        return httpx.Response(200)

    real_client = httpx.Client
    monkeypatch.setattr(
        events_module.httpx,
        "Client",
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
    )
    mp4 = tmp_path / "edited.mp4"
    mp4.write_bytes(FIXTURE)
    upload = FakeClient().post("/start")["upload"]
    events_module._put_file(upload, mp4, len(FIXTURE))
    assert seen["body"] == FIXTURE
    assert seen["headers"]["x-amz-checksum-sha256"] == "abc="
    assert seen["headers"]["content-length"] == str(len(FIXTURE))
    assert "authorization" not in {k.lower() for k in seen["headers"]}
