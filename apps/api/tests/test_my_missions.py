"""What a player's mission screen gets, and what it must not get."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.core.auth import sign_token
from app.core.config import get_settings
from app.db.models import Scenario, User
from app.db.models_drill import (
    Drill,
    DrillEvent,
    DrillFix,
    DrillFlag,
    DrillObjective,
    DrillParticipant,
    DrillRound,
    DrillStatus,
    DrillTeam,
)
from app.db.session import get_sessionmaker
from app.services.drill_service import list_drills
from sqlalchemy import select

ERROR = "clone of 9011 on 192.0.2.10 failed"
ENV = {
    "provision_status": "started",
    "provision_run_id": 7,
    "provision_error": ERROR,
    "run_owner_sub": "the.admin",
    "flag_seed": "seed",
}
SPEC = {
    "spec": {
        "assets": [{"role": "vpn_gateway"}],
        "play_guide": {"red": ["Red step"], "blue": ["Blue step"]},
        "blue": {
            "accounts": {
                "investigation": {"user": "look", "password": "Look!2026"},
                "repair": {"user": "mend", "password": "Mend!2026"},
            }
        },
    }
}


def run(coro):
    return asyncio.run(coro)


def mine(client, sub="ana", role="red"):
    response = client.get("/api/v2/drills/mine", headers=auth(sub, role))
    assert response.status_code == 200, response.text
    return response.json()


def auth(sub, role):
    return {"X-Oxblood-Token": sign_token(sub, role, 3600)}


@pytest.fixture
def add(client):
    """``add(title, status, ...)`` stores an exercise ana (red) and ben (blue) play in."""

    async def setup():
        async with get_sessionmaker()() as db:
            db.add(
                Scenario(
                    name="bank",
                    title="Bank",
                    version=1,
                    difficulty="beginner",
                    duration_min=60,
                    tags=[],
                    authors=[],
                    spec=SPEC,
                )
            )
            db.add_all(
                User(sub=s, password_hash="x", role=r)
                for s, r in (("ana", "red"), ("ben", "blue"), ("eve", "red"))
            )
            await db.commit()

    run(setup())

    def store(title, status, *, member="registered", teams=False, **fields):
        async def go():
            async with get_sessionmaker()() as db:
                scenario = (await db.execute(select(Scenario.id))).scalar_one()
                fields.setdefault("environment_config", dict(ENV))
                fields.setdefault("max_participants", 10)
                if status in (DrillStatus.ACTIVE, DrillStatus.PAUSED):
                    fields.setdefault("actual_start_at", datetime.now(UTC))
                drill = Drill(title=title, status=status, scenario_id=scenario, **fields)
                db.add(drill)
                await db.flush()
                team_ids = {}
                if teams:
                    for i, name in enumerate(("Alpha", "Bravo"), 1):
                        team = DrillTeam(drill_id=drill.id, name=name, position=i)
                        db.add(team)
                        await db.flush()
                        team_ids[name] = team.id
                    for number, (a, b) in enumerate((("red", "blue"), ("blue", "red")), 1):
                        db.add(
                            DrillRound(
                                drill_id=drill.id,
                                number=number,
                                name=f"Round {number}",
                                status="pending",
                                assignments={
                                    str(team_ids["Alpha"]): {"side": a},
                                    str(team_ids["Bravo"]): {"side": b},
                                },
                            )
                        )
                users = {u.sub: u for u in (await db.execute(select(User))).scalars()}
                for sub, team in (("ana", "Alpha"), ("ben", "Bravo")):
                    db.add(
                        DrillParticipant(
                            drill_id=drill.id,
                            user_id=users[sub].id,
                            role=users[sub].role,
                            status=member,
                            drill_team_id=team_ids.get(team),
                        )
                    )
                for side in ("red", "blue"):
                    objective = DrillObjective(
                        drill_id=drill.id, title=f"{side} goal", side=side, points=10
                    )
                    db.add(objective)
                    await db.flush()
                    db.add(
                        DrillFlag(
                            drill_id=drill.id,
                            name=f"{side}-one",
                            value=f"FLAG{{{side}}}",
                            points=100,
                            objective_id=objective.id,
                        )
                    )
                db.add(
                    DrillEvent(
                        drill_id=drill.id,
                        kind="lifecycle",
                        title="Provisioning failed",
                        detail=ERROR,
                        actor="the.admin",
                    )
                )
                await db.commit()
                return drill.id

        return run(go())

    return store


def test_the_running_exercise_comes_first_then_by_planned_start(client, add):
    soon = datetime.now(UTC) + timedelta(days=1)
    add("No date", DrillStatus.SCHEDULED)
    add("Tomorrow", DrillStatus.SCHEDULED, scheduled_start_at=soon)
    add("Next month", DrillStatus.SCHEDULED, scheduled_start_at=soon + timedelta(days=30))
    assert [m["title"] for m in mine(client)["open"]] == ["Tomorrow", "Next month", "No date"]
    add("Now", DrillStatus.PAUSED)
    assert mine(client)["open"][0]["title"] == "Now"
    assert mine(client, "eve") == {"open": [], "ended": []}
    assert client.get("/api/v2/drills/mine").status_code == 401


@pytest.mark.parametrize(
    ("status", "provision", "state"),
    [
        (DrillStatus.SCHEDULED, None, "scheduled"),
        (DrillStatus.SCHEDULED, "waiting", "preparing"),
        (DrillStatus.SCHEDULED, "starting", "preparing"),
        (DrillStatus.SCHEDULED, "validating", "preparing"),
        (DrillStatus.SCHEDULED, "started", "ready"),
        (DrillStatus.SCHEDULED, "failed", "scheduled"),
        (DrillStatus.ACTIVE, "started", "live"),
        (DrillStatus.PAUSED, "started", "paused"),
    ],
)
def test_the_state_says_where_the_exercise_is(client, add, status, provision, state):
    add("One", status, environment_config={**ENV, "provision_status": provision})
    mission = mine(client)["open"][0]
    assert mission["state"] == state
    assert (mission["clock"] is not None) == (state in {"live", "paused"})
    # The steps and the VPN are for a running exercise, not for the days before it.
    assert bool(mission["guide"]) == bool(mission["vpn"]) == (state in {"live", "paused"})


def test_a_finished_exercise_keeps_the_players_result(client, add):
    drill = add("Live", DrillStatus.ACTIVE)
    sent = client.post(
        "/api/v2/submissions?user_id=0",
        headers=auth("ana", "red"),
        json={"drill_id": drill, "lab_flag_id": 0, "flag_value": "FLAG{red}"},
    ).json()
    live = mine(client)["open"][0]
    assert sent["is_correct"] and live["points"] >= sent["points_earned"] > 0
    assert (live["objectives_done"], live["objectives_total"]) == (1, 1)
    assert mine(client, "ben", "blue")["open"][0]["points"] == 0

    async def end():
        async with get_sessionmaker()() as db:
            row = await db.get(Drill, drill)
            row.status, row.actual_end_at = DrillStatus.COMPLETED, datetime.now(UTC)
            await db.commit()

    run(end())
    seen = mine(client)
    assert seen["open"] == []
    (over,) = seen["ended"]
    assert over["state"] == "ended" and over["ended_at"]
    assert (over["points"], over["objectives_done"]) == (live["points"], 1)
    assert over["guide"] == [] and over["vpn"] is None


def test_cancelled_exercises_and_ones_the_player_left_are_not_shown(client, add):
    add("Cancelled", DrillStatus.CANCELLED)
    add("Left", DrillStatus.ACTIVE, member="left")
    add("Removed", DrillStatus.COMPLETED, member="removed")
    assert mine(client) == {"open": [], "ended": []}


def test_the_side_guide_and_vpn_follow_the_round_not_the_account(client, add):
    drill = add("Cup", DrillStatus.ACTIVE, teams=True)

    async def play(number):
        async with get_sessionmaker()() as db:
            for r in (await db.execute(select(DrillRound))).scalars():
                r.status = (
                    "active"
                    if r.number == number
                    else "finished"
                    if r.number < number
                    else "pending"
                )
                r.started_at = datetime.now(UTC) if r.number <= number else None
            await db.commit()

    before = mine(client)["open"][0]
    assert before["team_play"] and before["side"] is None and before["points"] is None
    assert before["next_round"] == {"name": "Round 1", "side": "red"}
    assert before["guide"] == [] and before["vpn"] is None and before["objectives_total"] is None

    run(play(1))
    first = mine(client)["open"][0]
    assert (first["side"], first["guide"], first["vpn"]["key"]) == ("red", ["Red step"], "7-red")
    assert first["next_round"] == {"name": "Round 2", "side": "blue"}

    run(play(2))
    second = mine(client)["open"][0]
    assert (second["side"], second["guide"]) == ("blue", ["Blue step"])
    assert second["vpn"]["key"] == "7-blue" and second["next_round"] is None
    assert mine(client, "ben", "blue")["open"][0]["guide"] == ["Red step"]
    assert drill == second["id"]


def test_only_blue_gets_sign_ins_and_the_repair_account_comes_with_fixing(client, add):
    drill = add("Cup", DrillStatus.ACTIVE)
    look = {"user": "look", "password": "Look!2026", "use": "investigation"}
    mend = {"user": "mend", "password": "Mend!2026", "use": "repair"}

    async def change(**values):
        async with get_sessionmaker()() as db:
            for key, value in values.items():
                setattr(await db.get(Drill, drill), key, value)
            await db.commit()

    async def with_fix():
        async with get_sessionmaker()() as db:
            db.add(
                DrillFix(
                    drill_id=drill,
                    fix_key="f",
                    prompt="p",
                    check_kind="credential_rejected",
                    check_params={},
                    points=40,
                )
            )
            await db.commit()

    def accounts(*who):
        return mine(client, *who)["open"][0]["accounts"]

    run(with_fix())
    assert accounts("ben", "blue") == [look] and accounts() == []
    run(change(actual_start_at=datetime.now(UTC) - timedelta(hours=1)))
    assert accounts("ben", "blue") == [look, mend] and accounts() == []
    run(change(status=DrillStatus.COMPLETED))
    assert mine(client, "ben", "blue")["ended"][0]["accounts"] == []


def test_without_a_vpn_address_the_player_is_told_and_gets_no_useless_file(
    client, add, monkeypatch
):
    drill = add("Live", DrillStatus.ACTIVE)
    monkeypatch.setattr(get_settings(), "openvpn_endpoint", "")
    problem = mine(client)["open"][0]["vpn"]["problem"]
    assert "VPN address is not set" in problem
    refused = client.get(f"/api/v2/drills/{drill}/openvpn-config", headers=auth("ana", "red"))
    assert (refused.status_code, refused.json()["detail"]) == (409, problem)
    monkeypatch.setattr(get_settings(), "openvpn_endpoint", "vpn.example.org:1194")
    assert mine(client)["open"][0]["vpn"]["problem"] is None


def test_players_do_not_read_server_details(client, add):
    drill = add("Live", DrillStatus.ACTIVE)
    paths = ("", f"/{drill}", f"/{drill}/status?refresh=false", f"/{drill}/timeline", "/mine")
    for path in paths:
        text = client.get(f"/api/v2/drills{path}", headers=auth("ana", "red")).text
        assert "Live" in text or str(drill) in text or "Provisioning" in text
        for secret in (ERROR, "the.admin", "run_owner_role", "flag_seed"):
            assert secret not in text, (path, secret)
    for path in paths[:4]:
        assert (
            "the.admin" in client.get(f"/api/v2/drills{path}", headers=auth("lead", "leader")).text
        )
    # The live map still learns that the exercise has machines.
    env = client.get(f"/api/v2/drills/{drill}", headers=auth("ana", "red")).json()
    assert env["environment_config"] == {"provision_status": "started", "provision_run_id": 7}


def test_a_players_page_is_not_cut_short_by_other_peoples_exercises(client, add):
    old = add("Ours", DrillStatus.SCHEDULED)

    async def go():
        async with get_sessionmaker()() as db:
            db.add_all(
                Drill(title=f"Other {i}", status=DrillStatus.SCHEDULED, max_participants=1)
                for i in range(5)
            )
            await db.commit()
            return [d.id for d in await list_drills(db, limit=3, player="ana")]

    assert run(go()) == [old]
    listed = client.get("/api/v2/drills?limit=3", headers=auth("ana", "red")).json()["drills"]
    assert [d["id"] for d in listed] == [old]
