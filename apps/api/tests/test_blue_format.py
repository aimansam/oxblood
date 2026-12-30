"""Blue can earn 500 a round however the exercise is played, and its points reach the scoreboard."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from app.db.models import Scenario, User
from app.db.models_drill import (
    Drill,
    DrillFix,
    DrillParticipant,
    DrillQuestion,
    DrillQuestionObservation,
    DrillStatus,
    DrillTeam,
)
from app.runners.mock_adapter import MockProxmoxAdapter
from app.services import blue_answers, blue_fixes
from app.services import teams as svc
from app.services.blue_format import REPORT_POINTS, blue_format
from app.services.competition_flags import CompetitionError
from app.services.drill_service import seed_drill_from_scenario
from app.services.positions import plan
from app.services.submission_service import get_drill_leaderboard
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

BANK = Path(__file__).resolve().parents[3] / "scenarios" / "bank-harimau.scenario.yaml"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def maker():
    engine = isolated_engine()
    yield async_sessionmaker(engine, expire_on_commit=False)
    run(engine.dispose())


async def _bank(db, *, teams: int = 0, report: bool = True) -> Drill:
    scenario = Scenario(
        name="bank-harimau",
        title="Bank",
        version=1,
        difficulty="advanced",
        duration_min=60,
        tags=[],
        authors=[],
        spec=yaml.safe_load(BANK.read_text()),
    )
    db.add(scenario)
    await db.flush()
    drill = Drill(
        title="Format",
        max_participants=20,
        status=DrillStatus.ACTIVE,
        scenario_id=scenario.id,
        actual_start_at=datetime.now(UTC),
        environment_config={"blue_report": {"enabled": report}},
    )
    db.add(drill)
    await db.flush()
    await seed_drill_from_scenario(db, drill, scenario)
    if teams:
        await svc.ensure_teams(db, drill.id, teams)
    return drill


@pytest.mark.parametrize(
    ("teams", "report", "questions"),
    [
        (0, True, 200),
        (2, True, 200),
        (2, False, 300),
        (4, True, 400),
        (4, False, 500),
        (6, True, 400),
    ],
)
def test_what_is_left_out_goes_to_the_questions(maker, teams, report, questions):
    async def go():
        async with maker() as db:
            drill = await _bank(db, teams=teams, report=report)
            fmt = await blue_format(db, drill.id)
            points = (
                (
                    await db.execute(
                        select(DrillQuestion.points).where(DrillQuestion.drill_id == drill.id)
                    )
                )
                .scalars()
                .all()
            )
            fixes = (
                (await db.execute(select(DrillFix.points).where(DrillFix.drill_id == drill.id)))
                .scalars()
                .all()
            )
            asked = sum(fmt.worth(p) for p in points)
            assert asked == questions
            assert fmt.fixes is (teams <= 2)
            assert (
                asked + (sum(fixes) if fmt.fixes else 0) + (REPORT_POINTS if report else 0) == 500
            )

    run(go())


def test_there_is_nothing_to_fix_with_four_teams(maker):
    async def go():
        async with maker() as db:
            drill = await _bank(db, teams=4)
            team = (
                (await db.execute(select(DrillTeam.id).where(DrillTeam.drill_id == drill.id)))
                .scalars()
                .first()
            )
            fix = (await db.execute(select(DrillFix.id))).scalars().first()
            ctx = blue_answers.AnswerContext(drill.id, 1, "blue", team, None)
            with pytest.raises(CompetitionError) as refused:
                await blue_fixes.check_fix(
                    db, ctx, fix_id=fix, run_id=1, adapter=MockProxmoxAdapter()
                )
            assert refused.value.status == 409

    run(go())
    # So nobody is made a responder either.
    given = plan("blue", [1, 2, 3], 1, {}, {}, fixing=False)
    assert given == {2: ["log_analyst"], 3: ["log_analyst"]}
    assert plan("blue", [1], 1, {}, {}, fixing=False) == {1: ["log_analyst"]}


def test_without_teams_an_answer_reaches_the_scoreboard(maker):
    async def go():
        async with maker() as db:
            drill = await _bank(db)
            ana = User(sub="ana", password_hash="x", role="blue")
            db.add(ana)
            await db.flush()
            db.add(
                DrillParticipant(
                    drill_id=drill.id, user_id=ana.id, role="blue", status="registered"
                )
            )
            question = (
                await db.execute(
                    select(DrillQuestion).where(DrillQuestion.question_key == "q2-first-account")
                )
            ).scalar_one()
            db.add(
                DrillQuestionObservation(
                    drill_id=drill.id,
                    question_id=question.id,
                    observed_value="svc_app",
                    observed_at=datetime.now(UTC),
                )
            )
            await db.commit()
            ctx = await blue_answers.answer_context(db, drill.id, ana.id, fallback_side="blue")
            out = await blue_answers.submit_answer(
                db, ctx, question_id=question.id, answer_text="svc_app"
            )
            board = await get_drill_leaderboard(db, drill.id, everyone=True)
            assert (
                [(r["username"], r["total_points"]) for r in board]
                == [("ana", out["points_earned"] + out["first_blood_bonus"])]
                == [("ana", 25)]
            )
            assert board[0]["flags_captured"] == 0

    run(go())
