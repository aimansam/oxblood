"""Admin user edit/delete endpoint contract tests."""

from __future__ import annotations

import asyncio

import pytest
from app.core.auth import sign_token
from app.db import models as db_models
from app.db.session import get_sessionmaker
from sqlalchemy import delete


def _token(sub: str, role: str) -> str:
    return sign_token(sub, role, 3600)


def _run_async(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@pytest.fixture(autouse=True)
def _clean_db_after():
    sm = get_sessionmaker()
    yield

    async def _cleanup():
        async with sm() as s:
            await s.execute(delete(db_models.TelemetryEvent))
            await s.execute(delete(db_models.FlagSubmission))
            await s.execute(delete(db_models.AuditLog))
            await s.execute(delete(db_models.Asset))
            await s.execute(delete(db_models.Run))
            await s.execute(delete(db_models.Scenario))
            await s.execute(delete(db_models.User))
            await s.commit()

    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(_cleanup())
    except Exception:  # noqa: BLE001
        pass
    finally:
        loop.close()


async def _seed(sub: str, role: str, password: str = "test-pass-1234") -> None:
    from app.services.users import create_user

    sm = get_sessionmaker()
    async with sm() as s:
        await create_user(s, sub=sub, password=password, role=role)
        await s.commit()


def _admin_headers() -> dict[str, str]:
    return {"X-Oxblood-Token": _token("admin-1", "admin")}


def test_admin_edits_username_role_and_password(client) -> None:
    _run_async(_seed("admin-1", "admin"))
    _run_async(_seed("red-1", "red"))

    r = client.patch(
        "/api/v1/auth/users/red-1",
        headers=_admin_headers(),
        json={"new_sub": "red-renamed", "role": "blue", "password": "new-pass-9999"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sub"] == "red-renamed"
    assert body["role"] == "blue"
    assert "password_hash" not in body

    old_login = client.post(
        "/api/v1/auth/login", json={"sub": "red-1", "password": "test-pass-1234"}
    )
    assert old_login.status_code == 401
    new_login = client.post(
        "/api/v1/auth/login", json={"sub": "red-renamed", "password": "new-pass-9999"}
    )
    assert new_login.status_code == 200
    assert new_login.json()["role"] == "blue"


def test_admin_edit_disabled_flag(client) -> None:
    _run_async(_seed("admin-1", "admin"))
    _run_async(_seed("red-1", "red"))
    r = client.patch(
        "/api/v1/auth/users/red-1",
        headers=_admin_headers(),
        json={"disabled": True},
    )
    assert r.status_code == 200
    assert r.json()["disabled"] is True


def test_edit_duplicate_username_returns_409(client) -> None:
    _run_async(_seed("admin-1", "admin"))
    _run_async(_seed("red-1", "red"))
    _run_async(_seed("blue-1", "blue"))
    r = client.patch(
        "/api/v1/auth/users/red-1",
        headers=_admin_headers(),
        json={"new_sub": "blue-1"},
    )
    assert r.status_code == 409


def test_edit_invalid_role_returns_422(client) -> None:
    _run_async(_seed("admin-1", "admin"))
    _run_async(_seed("red-1", "red"))
    r = client.patch(
        "/api/v1/auth/users/red-1",
        headers=_admin_headers(),
        json={"role": "superuser"},
    )
    assert r.status_code == 422


def test_edit_unknown_user_returns_404(client) -> None:
    _run_async(_seed("admin-1", "admin"))
    r = client.patch(
        "/api/v1/auth/users/ghost",
        headers=_admin_headers(),
        json={"role": "blue"},
    )
    assert r.status_code == 404


def test_edit_protects_last_admin_and_self_delete(client) -> None:
    _run_async(_seed("admin-1", "admin"))
    demote = client.patch(
        "/api/v1/auth/users/admin-1",
        headers=_admin_headers(),
        json={"role": "red"},
    )
    assert demote.status_code == 409

    delete_self = client.delete("/api/v1/auth/users/admin-1", headers=_admin_headers())
    assert delete_self.status_code == 409


def test_admin_deletes_user(client) -> None:
    _run_async(_seed("admin-1", "admin"))
    _run_async(_seed("red-1", "red"))
    r = client.delete("/api/v1/auth/users/red-1", headers=_admin_headers())
    assert r.status_code == 204
    assert client.delete("/api/v1/auth/users/red-1", headers=_admin_headers()).status_code == 404

    listing = client.get("/api/v1/auth/users", headers=_admin_headers())
    assert [u["sub"] for u in listing.json()] == ["admin-1"]


def test_edit_delete_require_admin(client) -> None:
    _run_async(_seed("admin-1", "admin"))
    _run_async(_seed("red-1", "red"))
    headers = {"X-Oxblood-Token": _token("red-1", "red")}
    assert (
        client.patch(
            "/api/v1/auth/users/red-1", headers=headers, json={"role": "admin"}
        ).status_code
        == 403
    )
    assert client.delete("/api/v1/auth/users/red-1", headers=headers).status_code == 403
    assert client.patch("/api/v1/auth/users/red-1", json={"role": "admin"}).status_code == 401
    assert client.delete("/api/v1/auth/users/red-1").status_code == 401
