"""Roster edits are allowed while scheduled/active/paused, locked after the drill ends."""

from __future__ import annotations

import asyncio

import pytest
from app.core.auth import sign_token
from app.db import models as auth_models
from app.db import models_drill as drill_models
from app.db.session import get_sessionmaker
from app.services.drill_service import create_drill
from app.services.users import create_user
from sqlalchemy import delete


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _headers() -> dict[str, str]:
    return {"X-Oxblood-Token": sign_token("operator", "leader", 3600)}


@pytest.fixture(autouse=True)
def _cleanup():
    sm = get_sessionmaker()
    yield

    async def _do():
        async with sm() as s:
            await s.execute(delete(drill_models.DrillEvent))
            await s.execute(delete(drill_models.DrillParticipant))
            await s.execute(delete(drill_models.DrillTeam))
            await s.execute(delete(drill_models.DrillRound))
            await s.execute(delete(drill_models.Drill))
            await s.execute(delete(auth_models.User))
            await s.commit()

    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(_do())
    except Exception:  # noqa: BLE001
        pass
    finally:
        loop.close()


async def _seed(status: str) -> tuple[int, int]:
    sm = get_sessionmaker()
    async with sm() as s:
        user = await create_user(s, sub=f"red-{status}", password="test-pass-1234", role="red")
        drill = await create_drill(s, title=f"Roster {status}")
        drill.status = drill_models.DrillStatus(status)
        await s.commit()
        return drill.id, user.id


@pytest.mark.parametrize("status", ["scheduled", "active", "paused"])
def test_roster_add_remove_allowed_while_editable(client, status) -> None:
    drill_id, user_id = _run(_seed(status))
    r = client.post(
        f"/api/v2/drills/{drill_id}/participants",
        headers=_headers(),
        json={"user_id": user_id, "role": "red"},
    )
    assert r.status_code == 200, r.text
    removed = client.delete(f"/api/v2/drills/{drill_id}/participants/{user_id}", headers=_headers())
    assert removed.status_code == 200, removed.text


@pytest.mark.parametrize("status", ["completed", "cancelled"])
def test_roster_locked_after_drill_ends(client, status) -> None:
    drill_id, user_id = _run(_seed(status))
    r = client.post(
        f"/api/v2/drills/{drill_id}/participants",
        headers=_headers(),
        json={"user_id": user_id, "role": "red"},
    )
    assert r.status_code == 409
    assert "locked after the drill ends" in r.text


async def _seed_team(status: str) -> tuple[int, int, int]:
    sm = get_sessionmaker()
    async with sm() as s:
        user = await create_user(s, sub=f"team-red-{status}", password="test-pass-1234", role="red")
        drill = await create_drill(s, title=f"Team roster {status}")
        drill.status = drill_models.DrillStatus(status)
        team = drill_models.DrillTeam(drill_id=drill.id, name="Alpha", position=1)
        s.add(team)
        if status in {"active", "paused", "completed", "cancelled"}:
            s.add(
                drill_models.DrillParticipant(
                    drill_id=drill.id,
                    user_id=user.id,
                    role="red",
                    status="registered",
                    drill_team_id=team.id,
                )
            )
        await s.commit()
        return drill.id, user.id, team.id


def test_enrolling_existing_account_with_team_assigns_it_atomically(client) -> None:
    drill_id, user_id, team_id = _run(_seed_team("scheduled"))
    r = client.post(
        f"/api/v2/drills/{drill_id}/participants",
        headers=_headers(),
        json={"user_id": user_id, "role": "red", "team_id": team_id},
    )
    assert r.status_code == 200, r.text
    assert r.json()["team_id"] == team_id

    async def check():
        sm = get_sessionmaker()
        async with sm() as s:
            part = (
                await s.execute(
                    drill_models.DrillParticipant.__table__.select().where(
                        drill_models.DrillParticipant.drill_id == drill_id,
                        drill_models.DrillParticipant.user_id == user_id,
                    )
                )
            ).first()
            team = await s.get(drill_models.DrillTeam, team_id)
            return part.drill_team_id, team.captain_user_id

    enrolled_team, captain = _run(check())
    assert enrolled_team == team_id and captain == user_id


@pytest.mark.parametrize("status", ["completed", "cancelled"])
def test_team_mutations_are_locked_after_drill_ends(client, status) -> None:
    drill_id, user_id, team_id = _run(_seed_team(status))
    base = f"/api/v2/drills/{drill_id}"
    assert (
        client.put(
            f"{base}/teams/{team_id}", headers=_headers(), json={"name": "Falcons"}
        ).status_code
        == 409
    )
    assert client.post(f"{base}/teams", headers=_headers(), json={"count": 2}).status_code == 409
    assert (
        client.put(f"{base}/matches", headers=_headers(), json={"mode": "shared"}).status_code
        == 409
    )
    assert (
        client.put(f"{base}/teams/{team_id}/members/{user_id}", headers=_headers()).status_code
        == 409
    )
    assert (
        client.put(
            f"{base}/teams/{team_id}/captain", headers=_headers(), json={"user_id": user_id}
        ).status_code
        == 409
    )
    assert (
        client.delete(f"{base}/teams/{team_id}/members/{user_id}", headers=_headers()).status_code
        == 409
    )
