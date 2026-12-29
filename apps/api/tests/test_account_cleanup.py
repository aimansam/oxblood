"""Accounts created for an exercise are destroyed after its range is cleaned up."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from app.core.auth import sign_token
from app.db.models import User
from app.db.models_drill import (
    Drill,
    DrillEvent,
    DrillFlag,
    DrillFlagSubmission,
    DrillParticipant,
    DrillScoreEvent,
    DrillStatus,
    DrillTeam,
    FirstBlood,
    Score,
    ScoreHistory,
    Submission,
)
from app.db.session import get_session
from app.routers.drills_v2.participants import router
from app.services.account_cleanup import final_roster, purge_exercise_accounts
from app.services.drill_quality import build_quality_report
from app.services.submission_service import get_drill_leaderboard
from app.services.teams import scoreboard
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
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
            db.add_all(
                [Drill(title="One", max_participants=10), Drill(title="Two", max_participants=10)]
            )
            db.add(DrillTeam(drill_id=1, name="Alpha", position=1))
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


async def _add_user(db, sub, role="red", drill=None, enrolled_in=(), team=None):
    user = User(sub=sub, password_hash="x", role=role, created_for_drill_id=drill)
    db.add(user)
    await db.flush()
    for drill_id in enrolled_in:
        db.add(
            DrillParticipant(
                drill_id=drill_id,
                user_id=user.id,
                role=role,
                status="registered",
                drill_team_id=team,
            )
        )
    return user


def test_finished_exercise_destroys_only_its_own_accounts_and_keeps_a_final_roster(world):
    _, maker = world

    async def go():
        async with maker() as db:
            temp = await _add_user(db, "temp.red", drill=1, enrolled_in=[1], team=1)
            await _add_user(
                db, "real.red", drill=None, enrolled_in=[1]
            )  # picked from the list: not ours
            shared = await _add_user(
                db, "temp.shared", drill=1, enrolled_in=[1, 2]
            )  # also in a live exercise
            team = await db.get(DrillTeam, 1)
            team.captain_user_id = temp.id
            db.add(
                DrillScoreEvent(
                    drill_id=1, team_id=1, user_id=temp.id, kind="flag", points=120, reason="x"
                )
            )
            drill = await db.get(Drill, 1)
            drill.status = DrillStatus.COMPLETED
            await db.commit()
            destroyed = await purge_exercise_accounts(db, drill)
            subs = set((await db.execute(select(User.sub))).scalars())
            parts = (await db.execute(select(DrillParticipant.user_id))).scalars().all()
            event = (await db.execute(select(DrillScoreEvent))).scalar_one()
            team = await db.get(DrillTeam, 1)
            titles = [e.title for e in (await db.execute(select(DrillEvent))).scalars()]
            return (
                destroyed,
                subs,
                parts,
                event.user_id,
                event.points,
                team.captain_user_id,
                drill.environment_config,
                titles,
                shared.id,
            )

    destroyed, subs, parts, event_user, event_points, captain, env, titles, shared_id = run(go())
    assert destroyed == 1 and subs == {"real.red", "temp.shared"}
    assert shared_id in parts and len(parts) == 3  # 4 enrolments; the destroyed account's is gone
    assert event_user is None and event_points == 120  # the team's points survive the account
    assert captain is None
    assert env["final_roster"] == [
        {
            "user_id": 1,
            "username": "temp.red",
            "side": "red",
            "team": "Alpha",
            "reached_at": None,  # points a team earned have no moment of their own
            "points": 120,
            "score": 0,
            "flags": 1,
            "first_bloods": 0,
            "correct": 0,
            "wrong": 0,
        }
    ]
    assert "Temporary accounts destroyed" in titles


def test_keep_accounts_switch_and_manual_purge_rules(world):
    client, maker = world
    seed = world[1]

    async def mark():
        async with seed() as db:
            await _add_user(db, "temp.one", drill=1, enrolled_in=[1])
            await db.commit()

    run(mark())
    # Keeping is a per-exercise choice, off by default.
    on = client.put("/api/v2/drills/1/accounts", json={"keep": True}, headers=admin())
    assert on.json() == {"keep_accounts": True, "temporary_accounts": 1}

    async def finish():
        async with maker() as db:
            drill = await db.get(Drill, 1)
            drill.status = DrillStatus.COMPLETED
            await db.commit()

    run(finish())
    assert client.post("/api/v2/drills/1/accounts/purge", headers=admin()).json() == {
        "destroyed": 0
    }  # kept
    client.put("/api/v2/drills/1/accounts", json={"keep": False}, headers=admin())
    assert client.post("/api/v2/drills/1/accounts/purge", headers=admin()).json() == {
        "destroyed": 1
    }
    # A live exercise's accounts cannot be purged by hand.
    assert client.post("/api/v2/drills/2/accounts/purge", headers=admin()).status_code == 409


def test_test_players_are_two_marked_accounts_that_the_cleanup_removes(world):
    client, maker = world
    res = client.post("/api/v2/drills/1/participants/test", headers=admin())
    assert res.status_code == 201, res.text
    players = res.json()["players"]
    assert not any(
        p["must_change_password"] for p in players
    )  # throwaway accounts keep their handed-out password
    assert [p["role"] for p in players] == ["red", "blue"] and all(
        p["username"].startswith("test.") for p in players
    )

    async def marked():
        async with maker() as db:
            return sorted(
                u.created_for_drill_id for u in (await db.execute(select(User))).scalars()
            )

    assert run(marked()) == [1, 1]

    async def finish_and_purge():
        async with maker() as db:
            drill = await db.get(Drill, 1)
            drill.status = DrillStatus.CANCELLED
            await db.commit()
            return await purge_exercise_accounts(db, drill)

    assert run(finish_and_purge()) == 2
    assert run(marked()) == []


async def _results(db, drill):
    """What the report, the scoreboard and the leaderboard show, with accounts named by username."""
    subs = {u.id: u.sub for u in (await db.execute(select(User))).scalars()}
    quality = await build_quality_report(db, drill)
    board = await scoreboard(db, drill.id, privileged=False)
    return {
        "leaderboard": [
            (
                e["rank"],
                e.get("username") or subs[e["user_id"]],
                e["total_points"],
                e["flags_captured"],
            )
            for e in await get_drill_leaderboard(db, drill.id)
        ],
        "players": quality["players"],
        "teams": quality["team_scorecards"],
        "notes": quality["observations"],
        "moments": [m for m in quality["moments"] if m["kind"] != "roster"],
        "result": quality["result"],
        "board_teams": [(t["name"], t["total"], t["members"]) for t in board["teams"]],
        "board_players": [
            (p["user_id"], p["name"], p["team_id"], p["total"]) for p in board["players"]
        ],
    }


async def _attempt(db, user, flag, correct, team=None):
    sub = Submission(
        user_id=user.id,
        drill_id=1,
        team_id=team,
        submission_type="flag",
        status="correct" if correct else "incorrect",
    )
    db.add(sub)
    await db.flush()
    db.add(
        DrillFlagSubmission(
            submission_id=sub.id, lab_flag_id=flag.id, flag_value="x", is_correct=correct
        )
    )


@pytest.mark.parametrize("competition", [False, True])
def test_results_are_the_same_after_the_accounts_are_destroyed(world, competition):
    _, maker = world

    async def go():
        async with maker() as db:
            team = 1 if competition else None
            flag = DrillFlag(drill_id=1, name="web", value="a")
            db.add(flag)
            omar = await _add_user(db, "omar", drill=1, enrolled_in=[1], team=team)
            await _add_user(db, "quiet", role="blue", drill=1, enrolled_in=[1], team=team)
            real = await _add_user(db, "real", enrolled_in=[1], team=team)
            await _attempt(db, omar, flag, False, team)
            await _attempt(db, omar, flag, True, team)
            await _attempt(db, real, flag, True, team)
            db.add(FirstBlood(drill_id=1, lab_flag_id=flag.id, user_id=omar.id))
            db.add(Score(user_id=omar.id, drill_id=1, total_points=100, flags_captured=1))
            db.add(Score(user_id=real.id, drill_id=1, total_points=60, flags_captured=1))
            if competition:
                for user, kind, points in [
                    (omar, "flag", 100),
                    (omar, "first_blood", 10),
                    (real, "flag", 60),
                ]:
                    db.add(
                        DrillScoreEvent(
                            drill_id=1, team_id=1, user_id=user.id, kind=kind, points=points
                        )
                    )
            else:
                await db.execute(delete(DrillTeam).where(DrillTeam.drill_id == 1))
            drill = await db.get(Drill, 1)
            drill.status = DrillStatus.COMPLETED
            drill.actual_start_at = datetime.now(UTC)
            await db.commit()
            before = await _results(db, drill)
            assert await purge_exercise_accounts(db, drill) == 2
            db.expire_all()
            return before, await _results(db, await db.get(Drill, 1))

    before, after = run(go())
    assert before["leaderboard"] == [(1, "omar", 100, 1), (2, "real", 60, 1)]
    assert before["players"][0] == {
        "rank": None if competition else 1,
        "user": "omar",
        "team": "Alpha" if competition else None,
        "side": None if competition else "red",
        "points": 110 if competition else 100,
        "flags": 1,
        "first_bloods": 1,
        "wrong_attempts": 1,
        "accuracy": 0.5,
        "submitted_anything": True,
    }
    # Without a round there was nothing a team could have submitted.
    assert ("1 player never submitted anything: quiet." in before["notes"]) != competition
    if competition:
        assert {m["who"] for m in before["moments"]} == {"omar", "real"}
    assert after == before


def test_a_later_pass_adds_to_the_final_roster(world):
    _, maker = world

    async def go():
        async with maker() as db:
            await _add_user(db, "first", drill=1, enrolled_in=[1])
            await _add_user(db, "busy", drill=1, enrolled_in=[1, 2])
            drill = await db.get(Drill, 1)
            drill.status = DrillStatus.COMPLETED
            await db.commit()
            assert await purge_exercise_accounts(db, drill) == 1
            (await db.get(Drill, 2)).status = DrillStatus.COMPLETED
            await db.commit()
            assert await purge_exercise_accounts(db, drill) == 1
            return [r["username"] for r in final_roster(drill)]

    assert run(go()) == ["first", "busy"]


def test_a_destroyed_player_keeps_the_place_of_reaching_the_score_first(world):
    _, maker = world

    async def go():
        async with maker() as db:
            late = await _add_user(db, "late", role="blue", enrolled_in=[1])
            early = await _add_user(db, "early", drill=1, enrolled_in=[1])
            for user, minute in ((late, 30), (early, 5)):
                db.add(Score(user_id=user.id, drill_id=1, total_points=100, flags_captured=1))
                db.add(
                    ScoreHistory(
                        user_id=user.id,
                        drill_id=1,
                        action="flag_capture",
                        points_change=100,
                        previous_total=0,
                        new_total=100,
                        recorded_at=datetime(2026, 12, 1, 9, minute, tzinfo=UTC),
                    )
                )
            drill = await db.get(Drill, 1)
            drill.status = DrillStatus.COMPLETED
            await db.commit()

            async def board():
                rows = await get_drill_leaderboard(db, 1, everyone=True)
                return [(r["rank"], r["username"], r["side"]) for r in rows]

            before = await board()
            assert await purge_exercise_accounts(db, drill) == 1
            db.expire_all()
            return before, await board()

    before, after = run(go())
    assert before == [(1, "early", "red"), (2, "late", "blue")]
    assert after == before


def test_a_roster_saved_before_attempts_were_recorded_still_reads():
    old = Drill(
        title="Old",
        environment_config={
            "final_roster": [{"username": "a", "side": "red", "team": None, "points": 5}]
        },
    )
    row = final_roster(old)[0]
    assert (row["user_id"], row["points"], row["flags"], row["attempts_known"]) == (-1, 5, 0, False)
    assert final_roster(None) == []
