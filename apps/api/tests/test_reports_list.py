"""The list of reports: which exercises are in it, and who won each."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.core.auth import sign_token
from app.db.models import Scenario, User
from app.db.models_drill import (
    Drill,
    DrillParticipant,
    DrillScoreEvent,
    DrillStatus,
    DrillTeam,
    Score,
)
from app.db.session import get_session
from app.routers.drills_v2.competition import router as competition
from app.routers.reports import router
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

START = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)
DONE = DrillStatus.COMPLETED


def headers(role="admin"):
    return {"X-Oxblood-Token": sign_token("someone", role, 3600)}


@pytest.fixture
def world():
    engine = isolated_engine()
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def drill(db, title, *, status=DONE, hours=1, started=True, **more):
        row = Drill(
            title=title,
            status=status,
            actual_start_at=START if started else None,
            actual_end_at=START + timedelta(hours=hours) if status in {DONE} else None,
            **more,
        )
        db.add(row)
        await db.flush()
        return row.id

    async def team(db, drill_id, position, *scores):
        row = DrillTeam(drill_id=drill_id, name=["Alpha", "Bravo"][position - 1], position=position)
        db.add(row)
        await db.flush()
        for points, minutes in scores:
            db.add(
                DrillScoreEvent(
                    drill_id=drill_id,
                    team_id=row.id,
                    kind="award",
                    points=points,
                    created_at=START + timedelta(minutes=minutes),
                )
            )

    async def setup():
        async with maker() as db:
            db.add_all(User(sub=n, password_hash="x", role="red") for n in ("ana", "ben", "cai"))
            spec = {"metadata": {"organization": "Bank Harimau"}}
            db.add(
                Scenario(name="bank", title="Bank", difficulty="easy", duration_min=60, spec=spec)
            )
            await db.flush()
            won = await drill(db, "Teams", hours=2, drill_type="team", scenario_id=1)
            await team(db, won, 1, (40, 5), (10, 6))
            await team(db, won, 2, (80, 5), (-20, 9))
            tie = await drill(db, "Tie", hours=3, drill_type="team")
            await team(db, tie, 1, (50, 30))
            await team(db, tie, 2, (50, 10))
            sides = await drill(db, "Sides", hours=4)
            for user, side, points in ((1, "red", 30), (2, "blue", 70), (3, "red", 40)):
                db.add(DrillParticipant(drill_id=sides, user_id=user, role=side))
                db.add(Score(drill_id=sides, user_id=user, total_points=points))
            solo = await drill(db, "Solo", hours=5)
            for user, points in ((1, 30), (2, 70)):
                db.add(DrillParticipant(drill_id=solo, user_id=user, role="red"))
                db.add(Score(drill_id=solo, user_id=user, total_points=points))
            # The players' accounts are gone; one was removed before the exercise began.
            roster = [
                {"username": "x", "side": "red", "score": 10, "points": 10, "user_id": 98},
                {"username": "y", "side": "blue", "score": 5, "points": 5, "user_id": 99},
            ]
            saved = await drill(db, "Saved", hours=6, environment_config={"final_roster": roster})
            db.add(DrillParticipant(drill_id=saved, user_id=1, role="red", status="removed"))
            await drill(db, "Quiet", hours=7)
            await drill(db, "Never started", status=DrillStatus.CANCELLED, started=False)
            await drill(db, "Running", status=DrillStatus.ACTIVE)
            await drill(db, "Paused", status=DrillStatus.PAUSED)
            await drill(db, "Deleted", deleted_at=START)
            await db.commit()

    asyncio.run(setup())
    app = FastAPI()
    app.include_router(router, prefix="/api/v2/reports")
    app.include_router(competition, prefix="/api/v2/drills")

    async def test_session():
        async with maker() as db:
            yield db

    app.dependency_overrides[get_session] = test_session
    with TestClient(app) as client:
        yield client
    asyncio.run(engine.dispose())


def test_played_exercises_are_listed_with_their_winner(world):
    res = world.get("/api/v2/reports", headers=headers("leader"))
    assert res.status_code == 200, res.text
    rows = res.json()["reports"]
    assert [r["title"] for r in rows] == ["Quiet", "Saved", "Solo", "Sides", "Tie", "Teams"]
    won = {
        r["title"]: r["result"]
        and tuple(r["result"][k] for k in ("kind", "winner", "points", "second", "second_points"))
        for r in rows
    }
    assert won == {
        "Quiet": None,
        "Saved": ("side", "red", 10, "blue", 5),
        "Solo": ("player", "ben", 70, "ana", 30),
        # Red and Blue have 70 each, so neither won.
        "Sides": ("side", None, 70, "blue", 70),
        # Bravo had its points first.
        "Tie": ("team", "Bravo", 50, "Alpha", 50),
        "Teams": ("team", "Bravo", 60, "Alpha", 50),
    }
    assert {r["title"]: r["players"] for r in rows}["Saved"] == 2
    assert rows[-1]["organization"] == "Bank Harimau" and rows[-1]["ended_at"]


def test_the_list_and_the_report_name_the_same_winner(world):
    for row in world.get("/api/v2/reports", headers=headers()).json()["reports"]:
        report = world.get(f"/api/v2/drills/{row['id']}/quality", headers=headers()).json()
        assert report["result"] == row["result"], row["title"]
        assert len(report["players"]) == row["players"]
        assert report["drill"]["organization"] == row["organization"]


def test_players_cannot_read_the_list(world):
    assert world.get("/api/v2/reports", headers=headers("red")).status_code == 403
    assert world.get("/api/v2/reports").status_code == 401
