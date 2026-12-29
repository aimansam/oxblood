"""What the Competition page relies on: rounds, freezes, resets, flags and score changes that stay right."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.core.auth import sign_token
from app.db.models import User
from app.db.models_drill import (
    Drill,
    DrillEvent,
    DrillFlag,
    DrillParticipant,
    DrillRound,
    DrillStatus,
    DrillTeam,
    DrillTeamFlag,
)
from app.db.session import get_session
from app.routers.drills_v2 import competition
from app.routers.drills_v2.provisioning import recover_interrupted_resets
from app.runners.mock_adapter import MockProxmoxAdapter
from app.services import drill_service, flag_rotation
from app.services import teams as svc
from app.services.exercise_clock import seconds_between
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

BASE = "/api/v2/drills/1"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(flag_rotation, "RETRY_AFTER_S", 0)
    engine = isolated_engine()
    maker = async_sessionmaker(engine, expire_on_commit=False)

    def in_db(work):
        async def go():
            async with maker() as db:
                result = await work(db)
                await db.commit()
                return result

        return run(go())

    async def setup(db):
        db.add(Drill(title="Cup", max_participants=20))
        db.add_all([User(sub=n, password_hash="x", role="red") for n in ("ana", "ben")])
        await db.commit()
        teams = await svc.ensure_teams(db, 1, 4)
        await svc.ensure_rounds(db, 1)
        for uid in (1, 2):
            db.add(DrillParticipant(drill_id=1, user_id=uid, role="red", status="registered"))
        await db.commit()
        await svc.assign_member(db, 1, 1, teams[0].id)

    in_db(setup)
    app = FastAPI()
    app.include_router(competition.router, prefix="/api/v2/drills")

    async def test_session():
        async with maker() as db:
            yield db

    app.dependency_overrides[get_session] = test_session
    operator = {"X-Oxblood-Token": sign_token("referee", "leader", 3600)}
    with TestClient(app, headers=operator) as client:
        yield client, in_db
    run(engine.dispose())


def ana():
    return {"X-Oxblood-Token": sign_token("ana", "red", 3600)}


def drill_is(in_db, status, **env):
    async def go(db):
        drill = await db.get(Drill, 1)
        drill.status = status
        drill.environment_config = {**(drill.environment_config or {}), **env}

    in_db(go)


def award(client, team=1, points=10, kind="award", reason="good report"):
    body = {"team_id": team, "points": points, "kind": kind, "reason": reason}
    return client.post(f"{BASE}/score-events", json=body)


def totals(client, headers=None):
    board = client.get(f"{BASE}/scoreboard", headers=headers).json()
    return board["frozen"], {t["name"]: t["total"] for t in board["teams"]}


@pytest.mark.parametrize("how", ["stop", "timeout", "sweep"])
def test_the_final_points_show_when_the_exercise_ends_during_a_freeze(world, how):
    client, in_db = world
    drill_is(in_db, DrillStatus.ACTIVE)
    client.post(f"{BASE}/rounds/1/start")
    now = datetime.now(UTC).isoformat()
    assert client.put(f"{BASE}/rounds/1/freeze", json={"freeze_at": now}).status_code == 200
    award(client, points=50)
    assert totals(client, ana()) == (True, {"Alpha": 0, "Bravo": 0, "Charlie": 0, "Delta": 0})

    async def end(db):
        if how == "stop":
            await drill_service.stop_drill(db, 1)
            return
        drill = await db.get(Drill, 1)
        drill.actual_start_at, drill.duration_limit_minutes = (
            datetime.now(UTC) - timedelta(hours=2),
            60,
        )
        await db.commit()
        if how == "timeout":
            await drill_service.timeout_drill(db, 1)
        else:
            await drill_service.timeout_overdue_drills(db)

    in_db(end)
    assert totals(client, ana()) == (False, {"Alpha": 50, "Bravo": 0, "Charlie": 0, "Delta": 0})
    first, second = client.get(f"{BASE}/rounds").json()["rounds"]
    assert first["status"] == "finished" and first["ended_at"] and second["status"] == "pending"


def test_an_exercise_that_ended_frozen_before_this_was_fixed_shows_its_result_too(world):
    client, in_db = world
    drill_is(in_db, DrillStatus.ACTIVE)
    client.post(f"{BASE}/rounds/1/start")
    client.put(f"{BASE}/rounds/1/freeze", json={"freeze_at": datetime.now(UTC).isoformat()})
    award(client, points=50)
    drill_is(in_db, DrillStatus.COMPLETED)  # the round was left running
    assert totals(client, ana()) == (False, {"Alpha": 50, "Bravo": 0, "Charlie": 0, "Delta": 0})


def test_a_reset_cut_off_by_a_restart_can_be_run_again(world, monkeypatch):
    client, in_db = world
    drill_is(in_db, DrillStatus.ACTIVE, provision_run_id=7, range_reset={"status": "resetting"})
    assert client.post(f"{BASE}/range/reset").status_code == 409
    assert in_db(recover_interrupted_resets) == 1
    assert in_db(recover_interrupted_resets) == 0
    blocked = client.post(f"{BASE}/rounds/1/start")
    assert blocked.status_code == 409 and "The server restarted" in blocked.json()["detail"]

    async def nothing(*args, **kwargs):
        return None

    monkeypatch.setattr(competition, "_set_range_reset", nothing)
    monkeypatch.setattr(competition, "_reset_range_background", nothing)
    assert client.post(f"{BASE}/range/reset").status_code == 202


def test_rounds_start_only_while_the_exercise_runs(world):
    client, in_db = world
    start = f"{BASE}/rounds/1/start"
    assert "Start the exercise first" in client.post(start).json()["detail"]
    drill_is(in_db, DrillStatus.PAUSED)
    assert "paused" in client.post(start).json()["detail"]
    drill_is(in_db, DrillStatus.COMPLETED)
    assert "over" in client.post(start).json()["detail"]
    assert client.post(f"{BASE}/rounds/plan", json={"rounds": 2}).status_code == 409
    assert client.put(f"{BASE}/rounds/1/freeze", json={"freeze_at": None}).status_code == 409
    drill_is(in_db, DrillStatus.ACTIVE)
    assert client.post(start).status_code == 200


def test_the_range_is_not_reset_after_the_end_or_while_it_is_built(world):
    client, in_db = world
    drill_is(in_db, DrillStatus.COMPLETED, provision_run_id=7)
    assert "over" in client.post(f"{BASE}/range/reset").json()["detail"]
    drill_is(in_db, DrillStatus.SCHEDULED, provision_status="starting")
    assert "still being prepared" in client.post(f"{BASE}/range/reset").json()["detail"]


def test_freeze_times_in_the_past_and_on_finished_rounds_are_refused(world):
    client, in_db = world
    drill_is(in_db, DrillStatus.ACTIVE)
    past = (datetime.now(UTC) - timedelta(minutes=5)).isoformat()
    url = f"{BASE}/rounds/1/freeze"
    assert client.put(url, json={"freeze_at": past}).status_code == 422

    async def planned_long_ago(db):
        row = (await db.execute(select(DrillRound).where(DrillRound.number == 1))).scalar_one()
        row.freeze_at = datetime.now(UTC) - timedelta(minutes=5)

    in_db(planned_long_ago)
    assert totals(client, ana())[0] is False  # the round is not running
    assert client.post(f"{BASE}/rounds/1/start").json()["freeze_at"] is None  # not frozen at once
    client.post(f"{BASE}/rounds/1/finish")
    soon = (datetime.now(UTC) + timedelta(minutes=5)).isoformat()
    assert client.put(url, json={"freeze_at": soon}).status_code == 409


def test_score_changes_have_limits_and_only_a_penalty_takes_points_away(world):
    client, _ = world
    assert award(client, points=3_000_000_000).status_code == 422
    assert award(client, points=10_001).status_code == 422
    assert award(client, points=10_000).status_code == 201
    refused = award(client, points=-5)
    assert refused.status_code == 422 and "penalty" in refused.json()["detail"]
    assert award(client, points=5, kind="penalty").json()["points"] == -5
    assert award(client, reason="x" * 501).status_code == 422
    assert award(client, reason="\x00\x00 \x00").status_code == 422
    assert award(client, reason="split\x00  text").status_code == 201
    assert client.get(f"{BASE}/score-events").json()["events"][0]["reason"] == "split text"


def test_a_referee_undoes_a_mistake_once_and_the_ledger_keeps_both(world):
    client, in_db = world
    drill_is(in_db, DrillStatus.ACTIVE)
    client.post(f"{BASE}/rounds/1/start")
    wrong = award(client, points=30).json()["id"]
    penalty = award(client, team=2, points=20, kind="penalty").json()["id"]
    client.post(f"{BASE}/rounds/1/finish")

    assert client.post(f"{BASE}/score-events/{wrong}/undo", headers=ana()).status_code == 403
    assert client.post(f"{BASE}/score-events/{wrong}/undo").json()["points"] == -30
    assert client.post(f"{BASE}/score-events/{penalty}/undo").json()["points"] == 20
    twice = client.post(f"{BASE}/score-events/{wrong}/undo")
    assert twice.status_code == 409 and "already undone" in twice.json()["detail"]
    assert client.post(f"{BASE}/score-events/999/undo").status_code == 404

    ledger = client.get(f"{BASE}/score-events").json()
    assert ledger["total"] == 4
    undo = ledger["events"][0]
    assert undo["kind"] == "undo" and undo["undoes_id"] == penalty and not undo["can_undo"]
    assert client.post(f"{BASE}/score-events/{undo['id']}/undo").status_code == 409
    by_id = {e["id"]: e for e in ledger["events"]}
    assert by_id[wrong]["undone"] and not by_id[wrong]["can_undo"]
    # Counted in the round of the mistake, and it leaves no trace in the ranking.
    board = client.get(f"{BASE}/scoreboard").json()
    assert all(set(t["by_round"].values()) <= {0} and t["total"] == 0 for t in board["teams"])
    assert [t["rank"] for t in board["teams"]] == [1, 1, 1, 1]


def test_teams_without_points_share_a_place(world):
    client, _ = world
    award(client, team=3, points=10)
    award(client, team=4, points=5, kind="penalty")
    board = client.get(f"{BASE}/scoreboard").json()["teams"]
    assert [(t["name"], t["rank"]) for t in board] == [
        ("Charlie", 1),
        ("Alpha", 2),
        ("Bravo", 2),
        ("Delta", 4),
    ]


def test_the_ledger_names_the_player_and_says_how_much_there_is(world):
    client, in_db = world

    async def capture(db):
        await svc.add_score_event(db, 1, kind="flag", points=5, team_id=1, user_id=1)

    in_db(capture)
    award(client)
    page = client.get(f"{BASE}/score-events?limit=1").json()
    assert len(page["events"]) == 1 and page["total"] == 2
    events = client.get(f"{BASE}/score-events").json()["events"]
    assert [e["player"] for e in events] == [None, "ana"]
    assert events[1]["can_undo"] is False  # flags are not a referee's to take back


def test_rounds_are_in_the_timeline_and_their_clock_stops_in_a_pause(world):
    client, in_db = world
    drill_is(in_db, DrillStatus.ACTIVE)
    client.post(f"{BASE}/rounds/1/start")
    start = datetime.now(UTC) - timedelta(minutes=30)

    async def pause_ten_minutes(db):
        row = (await db.execute(select(DrillRound).where(DrillRound.number == 1))).scalar_one()
        row.started_at = start
        for title, minute in (
            ("Drill paused", -9),  # an earlier pause, over before the round
            ("Drill resumed", -5),
            ("Drill paused", 10),
            ("Drill resumed", 20),
        ):
            at = start + timedelta(minutes=minute)
            db.add(DrillEvent(drill_id=1, kind="lifecycle", title=title, created_at=at))

    in_db(pause_ten_minutes)
    running, waiting = client.get(f"{BASE}/rounds").json()["rounds"]
    assert 20 * 60 <= running["played_seconds"] < 20 * 60 + 30
    assert running["clock_running"] is True and "played_seconds" not in waiting
    mine = client.get(f"{BASE}/my-team", headers=ana()).json()["round"]
    assert mine["played_seconds"] >= 20 * 60
    client.post(f"{BASE}/rounds/1/finish")

    async def later(db):
        at = start + timedelta(minutes=15)
        titles = (
            await db.execute(select(DrillEvent.title).where(DrillEvent.kind == "round"))
        ).all()
        return await seconds_between(db, 1, start, at), [t for (t,) in titles]

    assert in_db(later) == (600, ["Round 1 started", "Round 1 finished"])


def test_players_do_not_see_machine_errors(world):
    client, in_db = world
    env = {"flag_rotation": {"failed": [{"flag": "red-web"}]}, "range_reset": {"error": "RED01"}}
    drill_is(in_db, DrillStatus.ACTIVE, **env)
    seen = client.get(f"{BASE}/rounds", headers=ana()).json()
    assert seen["flag_rotation"] is None and seen["range_reset"] is None
    assert client.get(f"{BASE}/rounds").json()["flag_rotation"]["failed"]


# --- flags that could not be planted ------------------------------------------


@pytest.fixture
def flags(world, monkeypatch):
    """One flag on one machine, and a switch that makes the machine stop answering."""
    from app.db import models

    _, in_db = world
    adapter = MockProxmoxAdapter()
    broken = {"on": False, "tries": 0}

    async def write(vmid, node, seed):
        broken["tries"] += 1
        if broken["on"]:
            raise RuntimeError("guest agent timeout")

    monkeypatch.setattr(adapter, "apply_guest_seed", write)
    spec = {"spec": {"flags": [{"id": "red-web", "planted_on_role": "web"}]}}

    async def setup(db):
        scenario = models.Scenario(
            name="s", title="s", version=1, difficulty="beginner", duration_min=30, spec=spec
        )
        db.add(scenario)
        await db.flush()
        run_row = models.Run(scenario_id=scenario.id, status=models.RunStatus.RUNNING)
        db.add(run_row)
        await db.flush()
        db.add(
            models.Asset(run_id=run_row.id, role="web", template="tpl", pve_vmid=100, pve_node="n")
        )
        drill = await db.get(Drill, 1)
        drill.scenario_id = scenario.id
        drill.environment_config = {"provision_run_id": run_row.id}
        db.add(DrillFlag(drill_id=1, name="red-web", value="FLAG{scenario}"))

    in_db(setup)

    def plant(number, works=True, reset=False):
        async def go(db):
            drill = await db.get(Drill, 1)
            if reset:
                at = datetime.now(UTC).isoformat()
                drill.environment_config = {
                    **drill.environment_config,
                    "range_reset": {"status": "ready", "at": at},
                }
                await db.commit()
            return await flag_rotation.rotate_round_flags(db, drill, number, adapter)

        broken["on"] = not works
        return in_db(go)

    return plant, broken, in_db


def test_a_flag_that_nobody_can_score_is_named_until_it_is_planted(flags):
    plant, broken, _ = flags
    first = plant(1, works=False)
    assert broken["tries"] == 2  # a machine that just booted gets a second chance
    assert first["status"] == "failed" and first["lost"] == []  # the scenario's value still counts
    assert plant(1)["status"] == "rotated"
    assert plant(2, works=False)["lost"] == []  # the machine and the server both hold round 1's
    assert plant(2, works=False, reset=True)["lost"] == ["red-web"]  # the machine lost it
    assert plant(2, works=False)["lost"] == ["red-web"]  # trying again without luck changes nothing
    fixed = plant(2)
    assert fixed["status"] == "rotated" and fixed["lost"] == []


def test_with_separate_ranges_the_lost_flag_is_the_one_without_a_reset(flags):
    plant, _, in_db = flags
    drill_is(in_db, DrillStatus.ACTIVE, match_mode="separate")
    assert plant(1)["rotated"] == ["red-web (match 1)"]
    assert plant(2, works=False)["lost"] == ["red-web (match 1)"]  # still holds the other team's
    assert plant(2, works=False, reset=True)["lost"] == []  # back to the scenario's, which counts
    assert plant(2)["status"] == "rotated"

    async def owners(db):
        rows = await db.execute(
            select(DrillTeamFlag.round_number, DrillTeam.name)
            .join(DrillTeam, DrillTeam.id == DrillTeamFlag.team_id)
            .order_by(DrillTeamFlag.round_number)
        )
        return [tuple(r) for r in rows]

    assert in_db(owners) == [(1, "Alpha"), (2, "Charlie")]


def test_a_planting_that_breaks_off_is_reported(flags, monkeypatch):
    plant, _, in_db = flags

    def boom(*args):
        raise ValueError("bad scenario")

    monkeypatch.setattr(flag_rotation, "_targets", boom)
    assert plant(1)["status"] == "failed"

    async def saved(db):
        return (await db.get(Drill, 1)).environment_config["flag_rotation"]

    assert "bad scenario" in in_db(saved)["detail"]


def test_a_referee_can_ask_for_the_board_as_the_players_see_it(world):
    client, in_db = world
    drill_is(in_db, DrillStatus.ACTIVE)
    assert client.get(f"{BASE}/scoreboard").json()["clock"] is None  # never started

    async def started(db):
        (await db.get(Drill, 1)).actual_start_at = datetime.now(UTC) - timedelta(minutes=10)

    in_db(started)
    assert client.post(f"{BASE}/rounds/1/start").status_code == 200
    team = client.get(f"{BASE}/teams").json()["teams"][0]["id"]

    def award(points):
        body = {"team_id": team, "points": points, "reason": "report", "kind": "award"}
        assert client.post(f"{BASE}/score-events", json=body).status_code == 201

    def board(headers=None, **params):
        got = client.get(f"{BASE}/scoreboard", params=params, headers=headers).json()
        return got["frozen"], next(t["total"] for t in got["teams"] if t["team_id"] == team)

    award(40)
    freeze = {"freeze_at": datetime.now(UTC).isoformat()}
    assert client.put(f"{BASE}/rounds/1/freeze", json=freeze).status_code == 200
    award(100)
    assert board() == (False, 140)
    assert board(as_player=True) == (True, 40) == board(ana())
    assert board(ana(), as_player=False) == (True, 40)  # a player cannot ask for more
    clock = client.get(f"{BASE}/scoreboard").json()["clock"]
    assert clock["running"] is True and 600 <= clock["played_seconds"] < 660

    assert client.post(f"{BASE}/rounds/1/finish").status_code == 200
    assert board(as_player=True) == (False, 140)
