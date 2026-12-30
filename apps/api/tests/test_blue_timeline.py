"""The attack timeline: each round's events in order, and the address it is served from."""

from __future__ import annotations

import asyncio
import warnings
from datetime import UTC, datetime, timedelta

import pytest
from app.core.auth import sign_token
from app.db.models import User
from app.db.models_drill import (
    Drill,
    DrillParticipant,
    DrillQuestion,
    DrillQuestionAnswer,
    DrillQuestionObservation,
    DrillRound,
    DrillStatus,
    DrillTeam,
)
from app.db.session import get_sessionmaker

BASE = datetime(2026, 12, 31, 10, 0, tzinfo=UTC)


def auth(sub: str, role: str) -> dict[str, str]:
    return {"X-Oxblood-Token": sign_token(sub, role, 3600)}


@pytest.fixture
def world(client):
    """Two rounds; ana's team is Blue in round 1, ben's in round 2. Red reached q1 and q2, never q3."""

    async def setup() -> int:
        async with get_sessionmaker()() as db:
            drill = Drill(title="Timeline", max_participants=20, status=DrillStatus.ACTIVE)
            db.add(drill)
            await db.flush()
            teams, rounds, questions = [], [], []
            for n, sub in enumerate(("ana", "ben"), start=1):
                user = User(sub=sub, password_hash="x", role="blue")
                team = DrillTeam(drill_id=drill.id, name=f"Team {n}", position=n)
                db.add_all([user, team])
                await db.flush()
                db.add(
                    DrillParticipant(
                        drill_id=drill.id,
                        user_id=user.id,
                        role="blue",
                        status="registered",
                        drill_team_id=team.id,
                    )
                )
                teams.append((team.id, user.id))
            for n in (1, 2):
                row = DrillRound(
                    drill_id=drill.id,
                    number=n,
                    name=f"Round {n}",
                    status="finished" if n == 1 else "active",
                    assignments={
                        str(teams[n - 1][0]): {"side": "blue"},
                        str(teams[2 - n][0]): {"side": "red"},
                    },
                )
                db.add(row)
                await db.flush()
                rounds.append(row.id)
            for sort, key in enumerate(("q1", "q2", "q3")):
                q = DrillQuestion(
                    drill_id=drill.id,
                    question_key=key,
                    prompt=f"Step {key}?",
                    source="dc01_security_log",
                    event="first_internal_logon",
                    field="time",
                    points=20,
                    sort_order=sort,
                )
                db.add(q)
                await db.flush()
                questions.append(q.id)

            def seen(q: int, r: int, minutes: int) -> DrillQuestionObservation:
                return DrillQuestionObservation(
                    drill_id=drill.id,
                    question_id=questions[q],
                    round_id=rounds[r],
                    observed_at=BASE + timedelta(minutes=minutes),
                    evidence=f"line {q} {r}",
                )

            # Round 1: q2 happened before q1. Round 2 is another attack, in the scenario's order.
            db.add_all([seen(0, 0, 5), seen(1, 0, 2), seen(0, 1, 60), seen(1, 1, 70)])
            for text, right in (("09:00", False), ("10:05", True)):
                db.add(
                    DrillQuestionAnswer(
                        drill_id=drill.id,
                        question_id=questions[0],
                        round_id=rounds[0],
                        team_id=teams[0][0],
                        user_id=teams[0][1],
                        answer_text=text,
                        is_correct=right,
                        points_earned=0,
                        attempt_number=1,
                    )
                )
            await db.commit()
            return drill.id

    return asyncio.run(setup())


def finish(drill_id: int) -> None:
    async def go():
        async with get_sessionmaker()() as db:
            drill = await db.get(Drill, drill_id)
            drill.status = DrillStatus.COMPLETED
            await db.commit()

    asyncio.run(go())


def read(client, drill_id: int, sub: str, role: str = "blue") -> dict:
    response = client.get(f"/api/v2/drills/{drill_id}/attack-timeline", headers=auth(sub, role))
    assert response.status_code == 200, response.text
    return response.json()


def test_players_wait_for_the_end_and_operators_do_not(client, world):
    assert read(client, world, "ana") == {"available": False, "rounds": []}
    assert read(client, world, "the.operator", "leader")["available"] is True
    finish(world)
    assert read(client, world, "ana")["available"] is True


def test_each_round_is_its_own_attack_with_the_teams_own_answers(client, world):
    finish(world)
    first, second = read(client, world, "ana")["rounds"]
    assert (first["round"], second["round"]) == ("Round 1", "Round 2")
    # By time, not by question; q3 was never reached and is left out.
    assert [s["step"] for s in first["steps"]] == ["Step q2?", "Step q1?"]
    assert [s["step"] for s in second["steps"]] == ["Step q1?", "Step q2?"]
    assert first["steps"][1]["evidence"] == "line 0 0"
    assert first["steps"][1]["at"].startswith("2026-12-31T10:05")
    # Ana's team defended in round 1: their last try is shown. Ben's team sees no answer of theirs.
    assert (first["steps"][1]["your_answer"], first["steps"][1]["correct"]) == ("10:05", True)
    assert first["steps"][0]["your_answer"] is None
    bens = read(client, world, "ben")["rounds"]
    assert all(s["your_answer"] is None for r in bens for s in r["steps"])


def test_the_activity_feed_keeps_its_own_address(client, world):
    response = client.get(
        f"/api/v2/drills/{world}/timeline", headers=auth("the.operator", "leader")
    )
    assert "events" in response.json()


def test_no_two_endpoints_share_an_address():
    """The second of two routes on one method and path is never reached, and nothing else says so."""
    from app.main import app

    kept, app.openapi_schema = app.openapi_schema, None
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            app.openapi()
    finally:
        app.openapi_schema = kept
    assert [str(w.message) for w in caught if "Duplicate Operation ID" in str(w.message)] == []
