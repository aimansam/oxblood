"""The Overview's recent activity: every line names its exercise, and routine steps do not bury the rest."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from app.core.auth import sign_token
from app.db.models_drill import Drill, DrillEvent, DrillStatus
from app.db.session import get_sessionmaker
from fastapi.testclient import TestClient

URL = "/api/v2/drills/activity"


@pytest.fixture
def client():
    from app.main import app

    return TestClient(app)


def as_(role):
    return {"X-Oxblood-Token": sign_token("nadia", role, 600)}


async def exercise(title, *events, **extra):
    """An exercise with these (kind, title, detail, actor) events, oldest first."""
    async with get_sessionmaker()() as db:
        drill = Drill(title=title, status=extra.pop("status", DrillStatus.SCHEDULED), **extra)
        db.add(drill)
        await db.flush()
        for kind, name, detail, actor in events:
            db.add(DrillEvent(drill_id=drill.id, kind=kind, title=name, detail=detail, actor=actor))
            await db.flush()
        await db.commit()
        return drill.id


def step(title, detail=None, actor=None):
    return ("lifecycle", title, detail, actor)


def enrolled(name, actor="admin"):
    return ("roster", "Red participant created and enrolled", name, actor)


def lines(client, query=""):
    response = client.get(URL + query, headers=as_("leader"))
    assert response.status_code == 200
    return response.json()["items"]


@pytest.mark.parametrize("role", ["red", "blue"])
def test_players_cannot_read_it(client, role):
    assert client.get(URL, headers=as_(role)).status_code == 403


@pytest.mark.asyncio
async def test_a_whole_exercise_reads_as_a_few_plain_lines(client):
    drill_id = await exercise(
        "Friday league",
        enrolled("a"),
        ("roster", "Blue participant enrolled", "b", "admin"),
        enrolled("c"),
        step("Provisioning started"),
        step("Provisioning started", "Checking clean snapshots."),
        step("Range validation started"),
        step("Provisioning completed"),
        step("Drill started", actor="nadia"),
        ("first-blood", "First blood: red-user (+100 pts)", None, "a"),
        (
            "objective",
            "Objective completed: red-user",
            "Completed automatically from a correct flag capture.",
            "a",
        ),
        step("Drill completed", actor="nadia"),
        step("Provisioned VMs cleanup started", "Stopping provision run 1"),
        step("Provisioned VMs cleaned up", "Stopped and destroyed VMs for provision run 1"),
        ("roster", "Temporary accounts destroyed", "2 account(s) removed", "system"),
    )
    items = lines(client, "?limit=50")
    assert [(i["text"], i["actor"]) for i in items] == [
        ("Temporary player accounts removed", None),
        ("Range machines removed", None),
        ("Exercise finished", "nadia"),
        ("First blood: red-user (+100 pts)", "a"),
        ("Exercise started", "nadia"),
        ("Range is ready", None),
        ("Range preparation started", None),
        ("3 players added", "admin"),
    ]
    assert {(i["drill_id"], i["drill_title"]) for i in items} == {(drill_id, "Friday league")}
    assert all(i["at"] and i["problem"] is None for i in items)


@pytest.mark.asyncio
async def test_a_big_roster_does_not_push_older_news_out(client):
    await exercise("Old", step("Drill completed", actor="admin"))
    await exercise("Big", *(enrolled(f"p{n}") for n in range(60)))
    await exercise("Next", enrolled("x"))
    assert [(i["drill_title"], i["text"]) for i in lines(client)] == [
        ("Next", "1 player added"),
        ("Big", "60 players added"),
        ("Old", "Exercise finished"),
    ]
    # The last line that fits still counts everyone.
    assert lines(client, "?limit=2")[1]["text"] == "60 players added"


@pytest.mark.asyncio
async def test_failures_say_why_and_deleted_exercises_are_left_out(client):
    await exercise("Gone", step("Drill completed"), deleted_at=datetime.now(UTC))
    await exercise("Broken", step("Provisioning failed", "storage is busy"))
    assert [(i["text"], i["problem"]) for i in lines(client)] == [
        ("Range could not be built", "storage is busy")
    ]


@pytest.mark.asyncio
async def test_starting_pausing_and_stopping_record_who_did_it(client):
    drill_id = await exercise("Named")
    for action in ("start", "pause", "resume", "stop"):
        response = client.post(f"/api/v2/drills/{drill_id}/{action}", headers=as_("admin"))
        assert response.status_code == 200, response.text
    cancelled = await exercise("Cancelled")
    assert client.post(f"/api/v2/drills/{cancelled}/stop", headers=as_("admin")).status_code == 200
    assert [(i["text"], i["actor"]) for i in lines(client)] == [
        ("Exercise cancelled before it started", "nadia"),
        ("Exercise finished", "nadia"),
        ("Exercise resumed", "nadia"),
        ("Exercise paused", "nadia"),
        ("Exercise started", "nadia"),
    ]
