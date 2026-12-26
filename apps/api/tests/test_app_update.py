"""The Update page: what it shows, and that all it can do is leave a well-formed request for the server."""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime

import httpx
import pytest
from app.core.auth import Role, sign_token
from app.core.config import settings
from app.services import app_update as svc

OLD, NEW = "a" * 40, "b" * 40
REAL_CLIENT = httpx.AsyncClient
URL = "/api/v1/admin/update"


@pytest.fixture
def admin() -> dict[str, str]:
    """Signed per test: another test file sets the signing secret while the files load."""
    return {"X-Oxblood-Token": sign_token("boss", Role.ADMIN.value, 3600)}


@pytest.fixture
def server(tmp_path, monkeypatch):
    """A server where setup was run, on version OLD, with NEW published."""
    (tmp_path / "requests").mkdir()
    (tmp_path / "status").mkdir()
    (tmp_path / "status" / "service").write_text("1\n")
    monkeypatch.setattr(settings, "update_dir", str(tmp_path))
    monkeypatch.setattr(settings, "update_image", "ghcr.io/someone/oxblood")
    monkeypatch.setattr(settings, "version", "v1.0.0")
    monkeypatch.setattr(settings, "build_sha", OLD)
    monkeypatch.setattr(settings, "build_date", "2026-12-01T00:00:00Z")
    published(monkeypatch)
    svc.clear_cache()
    yield tmp_path
    svc.clear_cache()


def published(
    monkeypatch, *, sha=NEW, name="v1.1.0", created="2026-12-02T00:00:00Z", compare=200, fail=False
):
    seen: list[httpx.Request] = []
    labels = {
        "org.opencontainers.image.revision": sha,
        "org.opencontainers.image.version": name,
        "org.opencontainers.image.created": created,
        "org.opencontainers.image.source": "https://github.com/someone/oxblood",
    }

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if fail:
            raise httpx.ConnectError("offline")
        path = request.url.path
        if request.url.host == "api.github.com":
            titles = ("fix(web)!: first\n\nbody", "docs: x", "feat: second", "fix: third", "Bump y")
            commits = [{"commit": {"message": m}} for m in titles]
            return httpx.Response(
                compare, json={"status": "ahead", "commits": commits, "total_commits": 9}
            )
        if path == "/token":
            return httpx.Response(200, json={"token": "t"})
        if path.endswith("/manifests/latest"):
            platforms = [("unknown", "sha256:x"), ("amd64", "sha256:m")]
            return httpx.Response(
                200,
                json={
                    "manifests": [
                        {"digest": d, "platform": {"architecture": a}} for a, d in platforms
                    ]
                },
            )
        if path.endswith("/manifests/sha256:m"):
            return httpx.Response(200, json={"config": {"digest": "sha256:c"}})
        assert path.endswith("/blobs/sha256:c")
        return httpx.Response(200, json={"config": {"Labels": labels}})

    monkeypatch.setattr(
        svc.httpx,
        "AsyncClient",
        lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(answer), **kw),
    )
    return seen


def write_status(server, **values):
    stamp = datetime.now(UTC).isoformat()
    (server / "status" / "status.json").write_text(json.dumps({"updated_at": stamp, **values}))


def test_only_admins_may_look_or_update(client, server):
    leader = {"X-Oxblood-Token": sign_token("lee", Role.LEADER.value, 3600)}
    for headers, code in (({}, 401), (leader, 403)):
        assert client.get(URL, headers=headers).status_code == code
        assert client.post(URL, headers=headers, json={"action": "back"}).status_code == code


def test_shows_the_new_version_and_what_changed(client, server, admin):
    body = client.get(URL, headers=admin).json()
    assert (body["current"], body["current_build"]) == ("v1.0.0", "aaaaaaa")
    assert (body["latest"], body["latest_build"]) == ("v1.1.0", "bbbbbbb")
    assert body["available"] and body["ready"] and body["blocked"] is None
    assert body["changes"] == {"features": ["Second"], "fixes": ["Third", "First"], "other": 6}
    assert body["progress"] is None and body["previous"] == ""


def test_the_lookup_is_remembered_until_asked_again(client, server, admin, monkeypatch):
    seen = published(monkeypatch)
    client.get(URL, headers=admin)
    count = len(seen)
    client.get(URL, headers=admin)
    assert len(seen) == count
    client.get(f"{URL}?refresh=true", headers=admin)
    assert len(seen) == 2 * count


@pytest.mark.parametrize(
    ("created", "newer"), [("2026-12-02T00:00:00Z", True), ("2026-11-01T00:00:00Z", False)]
)
def test_without_github_the_build_dates_decide(client, server, admin, monkeypatch, created, newer):
    published(monkeypatch, created=created, compare=403)
    body = client.get(URL, headers=admin).json()
    assert body["available"] is newer
    assert (
        body["changes"] == {"features": [], "fixes": [], "other": 0}
        and body["lookup_error"] is None
    )


def test_offline_or_built_from_source_is_explained(client, server, admin, monkeypatch):
    published(monkeypatch, fail=True)
    body = client.get(URL, headers=admin).json()
    assert not body["available"] and "internet" in body["lookup_error"]
    svc.clear_cache()
    monkeypatch.setattr(settings, "build_sha", "")
    assert "built from source" in client.get(URL, headers=admin).json()["lookup_error"]


def test_asking_leaves_one_request_and_a_second_one_is_refused(client, server, admin):
    ask = {"action": "update", "version": "v1.1.0"}
    assert client.post(URL, headers=admin, json=ask).status_code == 202
    request = server / "requests" / "request"
    assert request.read_text() == "update v1.1.0\n"
    assert client.get(URL, headers=admin).json()["progress"]["state"] == "requested"
    assert client.post(URL, headers=admin, json=ask).status_code == 409

    long_ago = time.time() - 120
    os.utime(request, (long_ago, long_ago))
    progress = client.get(URL, headers=admin).json()["progress"]
    assert progress["state"] == "no_answer" and "systemctl" in progress["message"]
    assert client.post(URL, headers=admin, json=ask).status_code == 202


@pytest.mark.parametrize(
    ("ask", "code"),
    [
        ({"action": "update", "version": "sha-ccccccc"}, 409),  # not the newest
        ({"action": "update", "version": "sha-bbbbbbb"}, 409),  # it has a name
        ({"action": "update", "version": "v1.1.0-rc1"}, 422),
        ({"action": "update", "version": "v1.1.0\n"}, 422),
        ({"action": "update"}, 409),
        ({"action": "back"}, 409),  # nothing to go back to
        ({"action": "update", "version": "v1.1.0\nback"}, 422),
        ({"action": "update", "version": "latest; reboot"}, 422),
        ({"action": "remove"}, 422),
    ],
)
def test_anything_else_is_refused(client, server, admin, ask, code):
    assert client.post(URL, headers=admin, json=ask).status_code == code
    assert not (server / "requests" / "request").exists()


def test_going_back_needs_a_version_the_server_recorded(client, server, admin):
    previous = server / "status" / "previous"
    previous.write_text("../../etc\n")
    assert client.get(URL, headers=admin).json()["previous"] == ""
    for name in ("sha-1234567", "v0.9.0"):
        previous.write_text(f"{name}\n")
        assert client.get(URL, headers=admin).json()["previous"] == name
    assert client.post(URL, headers=admin, json={"action": "back"}).status_code == 202
    assert (server / "requests" / "request").read_text() == "back\n"


def test_refused_without_the_service_and_while_one_runs(client, server, admin):
    write_status(server, state="running", step="backup", message="Backing up")
    previous = server / "status" / "previous"
    previous.write_text("sha-1234567\n")
    assert client.get(URL, headers=admin).json()["progress"]["step"] == "backup"
    assert client.post(URL, headers=admin, json={"action": "back"}).status_code == 409
    write_status(server, state="done")
    (server / "status" / "service").unlink()
    assert client.get(URL, headers=admin).json()["ready"] is False
    reply = client.post(URL, headers=admin, json={"action": "back"})
    assert reply.status_code == 409 and "not set up" in reply.json()["detail"]


def test_an_interrupted_update_does_not_look_busy_forever(client, server, admin):
    write_status(server, state="running", updated_at="2026-01-01T00:00:00Z")
    progress = client.get(URL, headers=admin).json()["progress"]
    assert progress["state"] == "failed" and "interrupted" in progress["message"]
    (server / "status" / "status.json").write_text("{half")
    assert client.get(URL, headers=admin).json()["progress"] is None


async def _add(row) -> None:
    from app.db.session import get_sessionmaker

    async with get_sessionmaker()() as session:
        session.add(row)
        await session.commit()


@pytest.mark.parametrize(
    ("status", "blocked"), [("active", True), ("paused", True), ("scheduled", False)]
)
async def test_a_live_exercise_blocks_an_update(server, status, blocked):
    from app.db.models_drill import Drill, DrillStatus
    from app.db.session import get_sessionmaker

    await _add(Drill(title="Friday", drill_type="individual", status=DrillStatus(status)))
    async with get_sessionmaker()() as session:
        reason = await svc.blocked_reason(session)
        assert bool(reason) is blocked
        if blocked:
            assert "Friday" in reason
            with pytest.raises(svc.UpdateError, match="Friday"):
                await svc.request("update", "v1.1.0", "boss", session)
    assert not (server / "requests" / "request").exists()


async def test_running_setup_work_blocks_an_update_and_finished_work_does_not(server):
    from app.db.session import get_sessionmaker
    from app.services.admin import set_job_progress

    async with get_sessionmaker()() as session:
        await set_job_progress("scenario", "1", {"status": "success"})
        assert await svc.blocked_reason(session) is None
        await set_job_progress("scenario", "2", {"status": "running"})
        assert "setup work" in (await svc.blocked_reason(session) or "")


def test_healthz_says_which_version_runs(client, server):
    assert client.get("/healthz").json()["version"] == "v1.0.0"


@pytest.mark.parametrize("name", ["main", "", "1.1.0", "v1.1.0; x"])
def test_versions_between_releases_go_by_their_commit(client, server, admin, monkeypatch, name):
    monkeypatch.setattr(settings, "version", "")
    published(monkeypatch, name=name)
    body = client.get(URL, headers=admin).json()
    assert (body["current"], body["latest"]) == ("sha-aaaaaaa", "sha-bbbbbbb")
    assert client.get("/healthz").json()["version"] == "aaaaaaa"
