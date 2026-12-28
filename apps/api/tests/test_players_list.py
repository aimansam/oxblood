"""The list of every player: who may read it and what it holds."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from app.core.auth import sign_token
from app.db import models as auth_models
from app.db import models_drill as drill_models
from app.db.session import get_sessionmaker
from app.services.drill_service import add_participant, create_drill
from app.services.users import create_user
from sqlalchemy import delete


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _get(client, role: str):
    return client.get(
        "/api/v2/players", headers={"X-Oxblood-Token": sign_token("someone", role, 3600)}
    )


async def _wipe() -> None:
    async with get_sessionmaker()() as s:
        for model in (
            drill_models.DrillEvent,
            drill_models.DrillParticipant,
            drill_models.DrillTeam,
            drill_models.Drill,
            auth_models.User,
        ):
            await s.execute(delete(model))
        await s.commit()


@pytest.fixture(autouse=True)
def _cleanup():
    yield
    _run(_wipe())


async def _seed() -> dict[str, int]:
    async with get_sessionmaker()() as s:
        ids = {}
        for sub, role in [
            ("zed", "red"),
            ("amy", "blue"),
            ("off", "red"),
            ("lead", "leader"),
            ("boss", "admin"),
        ]:
            user = await create_user(s, sub=sub, password="test-pass-1234", role=role)
            ids[sub] = user.id
            if sub == "zed":
                user.last_login_at = datetime(2026, 12, 28, tzinfo=UTC)
            user.disabled = sub == "off"
        for name in ("old", "new", "deleted", "left"):
            drill = await create_drill(s, title=name)
            ids[name] = drill.id
        await s.commit()
        team = drill_models.DrillTeam(drill_id=ids["new"], name="Falcons", position=1)
        s.add(team)
        await s.commit()
        for name in ("old", "deleted", "left"):
            await add_participant(s, ids[name], ids["zed"], role="red")
        await add_participant(s, ids["new"], ids["zed"], role="blue", drill_team_id=team.id)
        gone = await s.get(drill_models.Drill, ids["deleted"])
        gone.deleted_at = datetime.now(UTC)
        old = await s.get(drill_models.Drill, ids["old"])
        old.status = drill_models.DrillStatus.COMPLETED
        for p in (await s.execute(drill_models.DrillParticipant.__table__.select())).all():
            if p.drill_id == ids["left"]:
                (await s.get(drill_models.DrillParticipant, p.id)).status = "removed"
        await s.commit()
        return ids


@pytest.mark.parametrize("role", ["admin", "leader"])
def test_operators_see_every_player_and_their_exercises(client, role) -> None:
    ids = _run(_seed())
    r = _get(client, role)
    assert r.status_code == 200, r.text
    players = r.json()["players"]
    # Only Red and Blue accounts, by name, including disabled ones.
    assert [(p["sub"], p["role"], p["disabled"]) for p in players] == [
        ("amy", "blue", False),
        ("off", "red", True),
        ("zed", "red", False),
    ]
    amy, _, zed = players
    assert amy["exercises"] == [] and amy["last_login_at"] is None
    assert zed["last_login_at"].startswith("2026-12-28")
    # Newest first; the deleted exercise and the one they were removed from are left out.
    assert zed["exercises"] == [
        {
            "drill_id": ids["new"],
            "title": "new",
            "status": "scheduled",
            "side": "blue",
            "team": "Falcons",
        },
        {
            "drill_id": ids["old"],
            "title": "old",
            "status": "completed",
            "side": "red",
            "team": None,
        },
    ]
    assert "password" not in r.text


@pytest.mark.parametrize("role", ["red", "blue"])
def test_players_cannot_read_the_list(client, role) -> None:
    assert _get(client, role).status_code == 403


def test_the_list_needs_a_sign_in(client) -> None:
    assert client.get("/api/v2/players").status_code == 401
