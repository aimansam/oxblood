"""Round-end settlement: half points to Blue for questions Red never reached."""

from __future__ import annotations

import asyncio

import pytest
from app.db.models import User
from app.db.models_drill import (
    Drill,
    DrillParticipant,
    DrillQuestion,
    DrillQuestionObservation,
    DrillScoreEvent,
)
from app.services import blue_settlement as settle
from app.services import teams as svc
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def maker():
    engine = isolated_engine()
    yield async_sessionmaker(engine, expire_on_commit=False)
    run(engine.dispose())


async def _world(db):
    """A live drill with a running round, returning (drill_id, round number, round id, blue team id)."""
    drill = Drill(title="Bank", max_participants=20)
    db.add(drill)
    await db.flush()
    for sub in ("red1", "blue1"):
        u = User(sub=sub, password_hash="x", role="blue")
        db.add(u)
        await db.flush()
        db.add(DrillParticipant(drill_id=drill.id, user_id=u.id, role="blue", status="registered"))
    await db.commit()
    teams = await svc.ensure_teams(db, drill.id, 2)
    await svc.plan_rounds(db, drill.id, 1)
    await svc.start_round(db, drill.id, 1)
    round_ = await svc.active_round(db, drill.id)
    blue = next(t for t in teams if svc.side_for_team(round_, t.id) == "blue")
    return drill.id, 1, round_.id, blue.id


async def _question(db, drill_id, round_id, *, key, points=40, observed=False):
    q = DrillQuestion(
        drill_id=drill_id,
        question_key=key,
        prompt="?",
        source="dc01_security_log",
        event="first_internal_logon",
        field="time",
        points=points,
    )
    db.add(q)
    await db.flush()
    if observed:
        db.add(
            DrillQuestionObservation(
                drill_id=drill_id,
                question_id=q.id,
                round_id=round_id,
                evidence="seen",
            )
        )
    await db.commit()
    return q.id


def test_half_points_only_for_the_unreached_question(maker):
    async def go():
        async with maker() as db:
            drill_id, _num, round_id, blue_id = await _world(db)
            await _question(db, drill_id, round_id, key="q-reached", points=40, observed=True)
            unreached = await _question(db, drill_id, round_id, key="q-unreached", points=40)
            awarded = await settle.settle_round(db, drill_id=drill_id, round_id=round_id)
            await db.commit()
            total = (
                await db.execute(
                    select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
                        DrillScoreEvent.drill_id == drill_id, DrillScoreEvent.team_id == blue_id
                    )
                )
            ).scalar()
            marked = (
                (
                    await db.execute(
                        select(DrillScoreEvent.created_by).where(
                            DrillScoreEvent.drill_id == drill_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            return awarded, total, marked, blue_id, unreached

    awarded, total, marked, blue_id, unreached = run(go())
    assert awarded == [(blue_id, unreached, 20)]  # 40 // 2, only the unreached question
    assert total == 20
    assert marked == [settle.SETTLEMENT_ACTOR]


def test_settlement_is_idempotent(maker):
    async def go():
        async with maker() as db:
            drill_id, _num, round_id, blue_id = await _world(db)
            await _question(db, drill_id, round_id, key="q-unreached", points=40)
            first = await settle.settle_round(db, drill_id=drill_id, round_id=round_id)
            await db.commit()
            second = await settle.settle_round(db, drill_id=drill_id, round_id=round_id)
            await db.commit()
            total = (
                await db.execute(
                    select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
                        DrillScoreEvent.drill_id == drill_id, DrillScoreEvent.team_id == blue_id
                    )
                )
            ).scalar()
            return first, second, total

    first, second, total = run(go())
    assert len(first) == 1 and second == []  # the second pass adds nothing
    assert total == 20


def test_finishing_the_round_settles_it(maker):
    async def go():
        async with maker() as db:
            drill_id, num, round_id, blue_id = await _world(db)
            await _question(db, drill_id, round_id, key="q-unreached", points=40)
            await svc.finish_round(db, drill_id, num)
            total = (
                await db.execute(
                    select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
                        DrillScoreEvent.drill_id == drill_id, DrillScoreEvent.team_id == blue_id
                    )
                )
            ).scalar()
            return total

    assert run(go()) == 20


def test_a_reached_question_leaves_nothing_to_settle(maker):
    async def go():
        async with maker() as db:
            drill_id, _num, round_id, _blue = await _world(db)
            await _question(db, drill_id, round_id, key="q-reached", points=40, observed=True)
            return await settle.settle_round(db, drill_id=drill_id, round_id=round_id)

    assert run(go()) == []
