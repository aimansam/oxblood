"""A whole Blue round, end to end: seed the bank's six questions, read the logs, answer, score.

This is the plan's step-4 "done when": a trial round scores all six questions and Log analyst shows
the skills. It drives the real pieces — the scenario file's ``blue`` block, the seeding, the reader
job, the answer scoring and the skill record — against logs served by the mock adapter.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from app.db.models import Asset, Run, Scenario, User
from app.db.models_drill import (
    Drill,
    DrillParticipant,
    DrillQuestion,
    DrillQuestionObservation,
    DrillScoreEvent,
    DrillStatus,
)
from app.runners.adapter import GuestExecResult
from app.runners.mock_adapter import MockProxmoxAdapter
from app.services import blue_answers as ans
from app.services import blue_reader_job as job
from app.services import teams as svc
from app.services.drill_service import seed_drill_from_scenario
from app.services.skills import practised
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

SCENARIO = Path(__file__).resolve().parents[3] / "scenarios" / "bank-harimau.scenario.yaml"

# Vmids for the three machines whose logs answer the questions.
DC01, DMZ, BAK = 100, 111, 117


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def maker():
    engine = isolated_engine()
    yield async_sessionmaker(engine, expire_on_commit=False)
    run(engine.dispose())


def _logs(now: datetime) -> dict[int, str]:
    """Crafted logs where Red walked the whole chain, each step a few minutes ago (so points stay full)."""
    t_svc = now - timedelta(minutes=4)  # first internal logon, as svc_app from DMZ
    t_web = now - timedelta(minutes=3)  # the handover document is pulled
    t_bak = now - timedelta(minutes=2)  # a file is copied off the backup
    t_ws = now - timedelta(minutes=1)  # a second account, ws_user, is used
    dc01 = "\n".join(
        [
            f"{t_svc.isoformat()}|svc_app|10.30.40.40|3",
            f"{t_ws.isoformat()}|ws_user|10.30.40.40|3",
        ]
    )
    web = (
        f"{t_web.isoformat()} 10.30.10.5 - - [x] "
        '"GET /files/documents/it-handover.txt HTTP/1.1" 200 1234'
    )
    rsync = (
        f"{t_bak.strftime('%Y/%m/%d %H:%M:%S')} [1] rsync on archives/ from unknown (10.30.40.40)"
    )
    return {DC01: dc01, DMZ: web, BAK: rsync}


async def _trial(db):
    document = yaml.safe_load(SCENARIO.read_text())
    scenario = Scenario(
        name="bank-harimau",
        title="Bank Harimau",
        version=1,
        difficulty="advanced",
        duration_min=60,
        tags=[],
        authors=[],
        spec=document,
    )
    db.add(scenario)
    await db.flush()
    run_row = Run(scenario_id=scenario.id)
    db.add(run_row)
    await db.flush()
    for role, vmid in (("dc01", DC01), ("dmz_gateway", DMZ), ("backup_server", BAK)):
        db.add(Asset(run_id=run_row.id, role=role, template="t", pve_vmid=vmid, pve_node="pve"))

    drill = Drill(
        title="Bank trial",
        max_participants=20,
        status=DrillStatus.ACTIVE,
        scenario_id=scenario.id,
        actual_start_at=datetime.now(UTC),
    )
    db.add(drill)
    await db.flush()
    for sub in ("red1", "blue1"):
        u = User(sub=sub, password_hash="x", role="blue")
        db.add(u)
        await db.flush()
        db.add(DrillParticipant(drill_id=drill.id, user_id=u.id, role="blue", status="registered"))
    await db.commit()

    seeded = await seed_drill_from_scenario(db, drill, scenario)

    teams = await svc.ensure_teams(db, drill.id, 2)
    await svc.plan_rounds(db, drill.id, 1)
    await svc.start_round(db, drill.id, 1)
    round_ = await svc.active_round(db, drill.id)
    round_.started_at = datetime.now(UTC) - timedelta(hours=1)  # the logs below are from the round
    await db.commit()
    blue = next(t for t in teams if svc.side_for_team(round_, t.id) == "blue")
    red = next(t for t in teams if svc.side_for_team(round_, t.id) == "red")
    blue_user = (await db.execute(select(User.id).where(User.sub == "blue1"))).scalar_one()
    await svc.assign_member(db, drill.id, blue_user, blue.id)
    await svc.assign_member(
        db,
        drill.id,
        (await db.execute(select(User.id).where(User.sub == "red1"))).scalar_one(),
        red.id,
    )
    # Seeding rewrote environment_config; put the provisioned run back so the reader finds the assets.
    env = dict(drill.environment_config or {})
    env["provision_run_id"] = run_row.id
    drill.environment_config = env
    await db.commit()
    return drill.id, blue.id, blue_user, seeded


def test_a_trial_round_scores_all_six_and_shows_the_skills(maker):
    async def go():
        async with maker() as db:
            drill_id, blue_id, blue_user, seeded = await _trial(db)
            assert seeded["questions"] == 6

            now = datetime.now(UTC).replace(microsecond=0)
            adapter = MockProxmoxAdapter(templates={"a": DC01, "b": DMZ, "c": BAK})
            served = _logs(now)
            adapter.guest_responder = lambda vmid, script, windows: GuestExecResult(
                exit_code=0, stdout=served[vmid], stderr=""
            )
            read = await job.read_running_rounds(db, adapter=adapter)
            assert read == [drill_id]

            # One observation per question: Red reached every step.
            observations = {
                qid: at
                for qid, at in (
                    await db.execute(
                        select(
                            DrillQuestionObservation.question_id,
                            DrillQuestionObservation.observed_at,
                        ).where(DrillQuestionObservation.drill_id == drill_id)
                    )
                ).all()
            }
            questions = (
                (
                    await db.execute(
                        select(DrillQuestion)
                        .where(DrillQuestion.drill_id == drill_id)
                        .order_by(DrillQuestion.sort_order)
                    )
                )
                .scalars()
                .all()
            )
            assert len(observations) == 6

            # The captain answers each: the value for Q1/Q2, the log's clock time for Q3-Q6.
            text = {"q1-entry-host": "dmz01", "q2-first-account": "svc_app"}
            ctx = await ans.answer_context(db, drill_id, blue_user, fallback_side="blue")
            correct = 0
            for q in questions:
                reply = (
                    text[q.question_key]
                    if q.question_key in text
                    else observations[q.id].astimezone(UTC).strftime("%H:%M:%S")
                )
                result = await ans.submit_answer(db, ctx, question_id=q.id, answer_text=reply)
                correct += result["is_correct"]

            base = (
                await db.execute(
                    select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
                        DrillScoreEvent.drill_id == drill_id,
                        DrillScoreEvent.team_id == blue_id,
                        DrillScoreEvent.kind == "answer",
                    )
                )
            ).scalar()
            total = (
                await db.execute(
                    select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
                        DrillScoreEvent.drill_id == drill_id, DrillScoreEvent.team_id == blue_id
                    )
                )
            ).scalar()
            shown = await practised(db, drill_id, blue_user)
            return correct, base, total, shown

    correct, base, total, shown = run(go())
    assert correct == 6  # all six answered right
    assert base == 200  # the plan's 200 points for questions, all at full value
    assert total == 250  # plus the 25% first-answer bonus on each (200 + 50)
    assert shown  # Log analyst skills now show for the Blue player
