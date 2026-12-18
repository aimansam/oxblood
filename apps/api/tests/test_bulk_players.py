"""Bulk account creation from a pasted list of names."""

from __future__ import annotations

import asyncio

import pytest
from app.core.auth import sign_token
from app.db.models import User
from app.db.models_drill import Drill, DrillParticipant, DrillTeam
from app.db.session import get_session
from app.routers.drills_v2.participants import router
from app.services.users import authenticate
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def world(tmp_path):
    engine = isolated_engine()
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def setup():
        async with maker() as db:
            db.add(Drill(title="Class", max_participants=5))
            db.add(DrillTeam(drill_id=1, name="Alpha", position=1))
            db.add(User(sub="ana", password_hash="x", role="red"))
            await db.commit()

    run(setup())
    app = FastAPI()
    app.include_router(router, prefix="/api/v2/drills")

    async def test_session():
        async with maker() as db:
            yield db

    app.dependency_overrides[get_session] = test_session
    with TestClient(app) as client:
        yield client, maker
    run(engine.dispose())


def admin():
    return {"X-Oxblood-Token": sign_token("root", "admin", 3600)}


def lead():
    return {"X-Oxblood-Token": sign_token("leader", "leader", 3600)}


def test_names_become_enrolled_accounts_with_one_time_passwords(world):
    client, maker = world
    body = {"names": ["Ana Smith", "Ben  Lee", "Ana Smith", "  "], "side": "red", "team_id": 1}
    res = client.post("/api/v2/drills/1/participants/bulk", json=body, headers=admin())
    assert res.status_code == 201, res.text
    players = res.json()["players"]
    assert [p["username"] for p in players] == [
        "ana.smith",
        "ben.lee",
        "ana.smith2",
    ]  # blank skipped, clash numbered
    assert all(len(p["password"]) == 12 and p["role"] == "red" for p in players)

    async def check():
        async with maker() as db:
            ok = await authenticate(db, sub="ben.lee", password=players[1]["password"])
            rows = (await db.execute(select(DrillParticipant))).scalars().all()
            team = await db.get(DrillTeam, 1)
            return ok is not None, [p.drill_team_id for p in rows], team.captain_user_id

    assert all(
        p["must_change_password"] for p in players
    )  # generated passwords must be replaced at first sign-in
    logged_in, teams, captain = run(check())
    assert logged_in and teams == [1, 1, 1]
    assert captain is not None  # the first member is elected captain


def test_it_refuses_what_does_not_fit_and_who_may_not(world):
    client, _ = world
    url = "/api/v2/drills/1/participants/bulk"
    player = {"X-Oxblood-Token": sign_token("a.player", "red", 3600)}
    assert (
        client.post(url, json={"names": ["a"]}, headers=player).status_code == 403
    )  # players cannot make accounts
    assert (
        client.post(url, json={"names": ["lead.made"]}, headers=lead()).status_code == 201
    )  # a leader can
    too_many = client.post(url, json={"names": [f"p{i}" for i in range(6)]}, headers=admin())
    assert too_many.status_code == 409 and "seats" in too_many.json()["detail"]
    assert (
        client.post(url, json={"names": ["a"], "team_id": 99}, headers=admin()).status_code == 404
    )
    assert (
        client.post(url, json={"names": ["a"], "side": "green"}, headers=admin()).status_code == 422
    )
    assert client.post(url, json={"names": []}, headers=admin()).status_code == 422


def test_rows_create_people_across_teams_in_one_request(world):
    client, maker = world

    async def add_team():
        async with maker() as db:
            db.add(DrillTeam(drill_id=1, name="Bravo", position=2))
            await db.commit()

    run(add_team())
    res = client.post(
        "/api/v2/drills/1/participants/bulk",
        json={
            "rows": [
                {"name": "Ana Smith", "side": "red", "team_id": 1},
                {"name": "Ben Lee", "side": "red", "team_id": 2},
                {"name": "Cara Jones", "side": "blue", "team_id": None},
            ]
        },
        headers=admin(),
    )
    assert res.status_code == 201, res.text
    players = res.json()["players"]
    assert [p["team_id"] for p in players] == [1, 2, None]

    async def check():
        async with maker() as db:
            parts = {p.user_id: p for p in (await db.execute(select(DrillParticipant))).scalars()}
            users = {u.id: u.sub for u in (await db.execute(select(User))).scalars()}
            by_sub = {users[uid]: p for uid, p in parts.items()}
            alpha = await db.get(DrillTeam, 1)
            bravo = await db.get(DrillTeam, 2)
            return (
                by_sub["ana.smith"].drill_team_id,
                by_sub["ben.lee"].drill_team_id,
                by_sub["cara.jones"].drill_team_id,
                alpha.captain_user_id,
                bravo.captain_user_id,
            )

    ana_team, ben_team, cara_team, alpha_captain, bravo_captain = run(check())
    assert (ana_team, ben_team, cara_team) == (1, 2, None)
    assert alpha_captain is not None and bravo_captain is not None


def test_invalid_row_team_rolls_back_everything(world):
    client, maker = world
    res = client.post(
        "/api/v2/drills/1/participants/bulk",
        json={
            "rows": [
                {"name": "Ana Smith", "side": "red", "team_id": 1},
                {"name": "Ben Lee", "side": "red", "team_id": 99},
            ]
        },
        headers=admin(),
    )
    assert res.status_code == 404

    async def count():
        async with maker() as db:
            return (
                await db.scalar(select(func.count(User.id))),
                await db.scalar(select(func.count(DrillParticipant.id))),
            )

    assert run(count()) == (1, 0)


def test_enrolling_an_existing_account_can_place_it_on_a_team_atomically(world):
    client, maker = world
    res = client.post(
        "/api/v2/drills/1/participants",
        json={"user_id": 1, "role": "red", "team_id": 1},
        headers=admin(),
    )
    assert res.status_code == 200, res.text
    assert res.json()["team_id"] == 1

    async def team_of_ana():
        async with maker() as db:
            row = (
                await db.execute(
                    select(DrillParticipant).where(
                        DrillParticipant.drill_id == 1, DrillParticipant.user_id == 1
                    )
                )
            ).scalar_one()
            team = await db.get(DrillTeam, 1)
            return row.drill_team_id, team.captain_user_id

    assert run(team_of_ana()) == (1, 1)
