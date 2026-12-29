"""The post-exercise quality report."""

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
    DrillFlagSubmission,
    DrillParticipant,
    DrillRound,
    DrillScoreEvent,
    DrillTeam,
    Score,
    Submission,
)
from app.db.session import get_session
from app.routers.drills_v2.competition import router
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

START = datetime(2026, 1, 1, 9, 0, tzinfo=UTC)


client_maker: dict = {}


def change(*rows, edit=None):
    """Add rows to the exercise, and optionally change it."""

    async def go():
        async with client_maker["maker"]() as db:
            db.add_all(rows)
            await db.flush()
            if edit:
                await edit(db)
            await db.commit()

    run(go())


def at(minutes):
    return START + timedelta(minutes=minutes)


def report(client):
    res = client.get("/api/v2/drills/1/quality", headers=headers())
    assert res.status_code == 200, res.text
    return res.json()


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def client(tmp_path):
    engine = isolated_engine()
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def setup():
        async with maker() as db:
            db.add(
                Drill(
                    title="Pilot", actual_start_at=START, actual_end_at=START + timedelta(hours=1)
                )
            )
            db.add_all(
                [
                    DrillTeam(drill_id=1, name="Alpha", position=1),
                    DrillTeam(drill_id=1, name="Bravo", position=2),
                ]
            )
            db.add_all(
                [
                    DrillFlag(drill_id=1, name="web", value="a"),
                    DrillFlag(drill_id=1, name="backup", value="b"),
                ]
            )
            db.add(
                DrillRound(
                    drill_id=1,
                    number=1,
                    name="Round 1",
                    status="finished",
                    assignments={"1": {"side": "red"}, "2": {"side": "blue"}},
                    started_at=START,
                    ended_at=START + timedelta(minutes=60),
                )
            )
            await db.flush()

            def event(kind, points, minutes, team=1, flag=None):
                return DrillScoreEvent(
                    drill_id=1,
                    round_id=1,
                    team_id=team,
                    kind=kind,
                    points=points,
                    flag_id=flag,
                    created_at=START + timedelta(minutes=minutes),
                )

            db.add_all(
                [
                    event("flag", 100, 5, flag=1),
                    event("first_blood", 10, 5, flag=1),
                    event("detection", 20, 40, team=2),
                ]
            )
            db.add(User(sub="p", password_hash="x", role="red"))
            db.add(User(sub="quiet", password_hash="x", role="blue"))
            await db.flush()
            db.add(DrillParticipant(drill_id=1, user_id=1, drill_team_id=1))
            db.add(DrillParticipant(drill_id=1, user_id=2, drill_team_id=1))
            db.add(
                Submission(
                    user_id=1, team_id=1, drill_id=1, submission_type="flag", status="incorrect"
                )
            )
            await db.flush()
            db.add(
                DrillFlagSubmission(
                    submission_id=1, lab_flag_id=2, flag_value="x", is_correct=False
                )
            )
            await db.commit()

    run(setup())
    client_maker["maker"] = maker
    app = FastAPI()
    app.include_router(router, prefix="/api/v2/drills")

    async def test_session():
        async with maker() as db:
            yield db

    app.dependency_overrides[get_session] = test_session
    with TestClient(app) as test_client:
        yield test_client
    run(engine.dispose())


def headers(role="admin"):
    return {"X-Oxblood-Token": sign_token("someone", role, 3600)}


def test_report_reads_timings_difficulty_and_balance(client):
    body = report(client)
    assert (body["drill"]["duration_s"], body["drill"]["paused_s"]) == (3600, 0)
    assert [(t["name"], t["total"], t["rank"]) for t in body["board"]["teams"]] == [
        ("Alpha", 110, 1),
        ("Bravo", 20, 2),
    ]
    assert body["result"] == {
        "kind": "team",
        "winner": "Alpha",
        "points": 110,
        "second": "Bravo",
        "second_points": 20,
    }
    round_ = body["rounds"][0]
    assert round_["time_to_first_capture_s"] == round_["longest_quiet_s"] == 300
    assert round_["never_captured"] == ["backup"]
    web = next(f for f in round_["flags"] if f["name"] == "web")
    assert (web["captured_by"], web["first_s"]) == (1, 300)
    assert body["referee_actions"] == {"detection": 1}
    notes = " ".join(body["observations"])
    assert "Nobody captured backup." in notes and "lopsided" in notes
    alpha, bravo = body["team_scorecards"]
    assert (alpha["name"], alpha["red_points"], alpha["flags"], alpha["first_bloods"]) == (
        "Alpha",
        110,
        1,
        1,
    )
    assert (alpha["wrong_attempts"], alpha["accuracy"], alpha["median_capture_s"]) == (1, 0.0, 300)
    assert (bravo["blue_points"], bravo["detections"]) == (20, 1)
    assert [p["user"] for p in body["players"] if not p["submitted_anything"]] == ["quiet"]
    assert "1 player never submitted anything: quiet." in notes


def test_a_pause_is_not_playing_time(client):
    def step(title, minutes):
        return DrillEvent(drill_id=1, kind="lifecycle", title=title, created_at=at(minutes))

    change(step("Drill paused", 2), step("Drill resumed", 4), step("Drill paused", 50))
    body = report(client)
    # Two minutes before the capture at minute 5, and the ten that were left when it was stopped.
    assert (body["drill"]["duration_s"], body["drill"]["paused_s"]) == (48 * 60, 12 * 60)
    round_ = body["rounds"][0]
    assert (round_["duration_s"], round_["time_to_first_capture_s"]) == (48 * 60, 180)
    capture = next(m for m in body["moments"] if m["kind"] == "flag")
    assert capture["played_s"] == body["flags"][0]["captures"][0]["after_s"] == 180
    assert [m["text"] for m in body["moments"]][:2] == ["Exercise paused", "Exercise resumed"]


def test_key_moments_tell_who_did_what_without_undone_changes(client):
    def ledger(kind, points, minutes, reason, **more):
        return DrillScoreEvent(
            drill_id=1,
            round_id=1,
            team_id=2,
            kind=kind,
            points=points,
            reason=reason,
            created_by="nadia",
            created_at=at(minutes),
            **more,
        )

    async def undo(db):
        wrong = ledger("award", 500, 21, "Wrong team")
        db.add(wrong)
        await db.flush()
        db.add(ledger("undo", -500, 22, "Wrong team", undoes_id=wrong.id))
        # The account of whoever made the capture is gone, but the ledger kept the name.
        capture = await db.get(DrillScoreEvent, 1)
        capture.created_by = "omar"

    change(
        ledger("penalty", -5, 20, "Late"),
        ledger("report", 0, 23, "Possible flag sharing"),
        DrillEvent(
            drill_id=1, kind="round", title="Round 1 started", actor="nadia", created_at=START
        ),
        DrillEvent(drill_id=1, kind="lifecycle", title="Provisioning completed", created_at=START),
        edit=undo,
    )
    body = report(client)
    told = [(m["text"], m["who"], m["team"], m["side"], m["points"]) for m in body["moments"]]
    assert told == [
        ("Round 1 started", "nadia", None, None, None),
        ("Captured web", "omar", "Alpha", "red", 110),
        ("Penalty: Late", "nadia", "Bravo", "blue", -5),
        ("Possible flag sharing", "nadia", "Bravo", "blue", None),
        ("Detection: ", None, "Bravo", "blue", 20),
    ]
    assert body["moments"][1]["first"] is True
    assert body["referee_actions"] == {"penalty": 1, "detection": 1}
    assert body["flags"][0]["captures"] == [
        {"who": "omar", "team": "Alpha", "round": 1, "after_s": 300, "first": True}
    ]


def test_flags_nobody_captured_and_level_teams_are_one_line_each(client):
    change(
        *(DrillFlag(drill_id=1, name=f"extra-{i}", value=str(i)) for i in range(20)),
        DrillRound(drill_id=1, number=2, name="Round 2", assignments={}),
        DrillScoreEvent(
            drill_id=1, round_id=1, team_id=2, kind="award", points=90, created_at=at(41)
        ),
    )
    body = report(client)
    notes = body["observations"]
    assert "Nobody captured 21 of the 22 flags. They may be too hard or unreachable." in notes
    assert sum("obody captured" in n for n in notes) == 1
    assert "Round 1: Alpha and Bravo finished level." in notes
    assert "Round 2 was not played." in notes and body["rounds"][1]["duration_s"] is None
    # Equal points: Alpha was there first.
    assert (body["result"]["winner"], body["result"]["second_points"]) == ("Alpha", 110)


def test_free_play_reports_sides_captures_and_unfound_flags(client):
    def scored(kind, title, minutes, actor):
        return DrillEvent(drill_id=1, kind=kind, title=title, actor=actor, created_at=at(minutes))

    async def without_teams(db):
        await db.execute(update(DrillParticipant).values(drill_team_id=None, role="red"))
        await db.execute(
            update(DrillParticipant).where(DrillParticipant.user_id == 2).values(role="blue")
        )
        for table in (DrillScoreEvent, DrillRound, DrillTeam):
            await db.execute(delete(table))
        db.add(Score(user_id=1, drill_id=1, total_points=125, flags_captured=1))

    change(
        scored("first-blood", "First blood: web (+125 pts)", 20, "p"),
        DrillEvent(
            drill_id=1,
            kind="objective",
            title="Objective completed: web",
            detail="Completed automatically from a correct flag capture.",
            created_at=at(20),
        ),
        edit=without_teams,
    )
    body = report(client)
    assert body["board"] is None and body["team_scorecards"] == []
    assert body["sides"] == [
        {"side": "red", "players": 1, "points": 125},
        {"side": "blue", "players": 1, "points": 0},
    ]
    assert (body["result"]["kind"], body["result"]["winner"]) == ("side", "red")
    assert [(p["user"], p["side"], p["rank"]) for p in body["players"]] == [
        ("p", "red", 1),
        ("quiet", "blue", 2),
    ]
    assert [(m["text"], m["who"], m["points"]) for m in body["moments"]] == [
        ("Captured web", "p", 125)
    ]
    assert body["observations"][:2] == [
        "20 minutes passed without a capture. Players may have been stuck.",
        "Nobody captured backup. They may be too hard or unreachable.",
    ]


def test_a_blue_team_and_a_removed_player_are_not_called_silent(client):
    async def edit(db):
        await db.execute(
            update(DrillParticipant).where(DrillParticipant.user_id == 2).values(drill_team_id=2)
        )

    change(
        User(sub="gone", password_hash="x", role="red"),
        edit=edit,
    )
    change(DrillParticipant(drill_id=1, user_id=3, drill_team_id=1, status="removed"))
    body = report(client)
    assert [p["user"] for p in body["players"]] == ["p", "quiet"]
    assert "never submitted" not in " ".join(body["observations"])


def test_only_operators_may_read_it(client):
    assert client.get("/api/v2/drills/1/quality", headers=headers("red")).status_code == 403
    assert client.get("/api/v2/drills/9/quality", headers=headers("leader")).status_code == 404
