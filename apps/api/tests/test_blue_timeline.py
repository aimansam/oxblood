"""The attack timeline: the earliest event per question, oldest first, with its proof line."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.db.models import Scenario
from app.db.models_drill import DrillQuestion, DrillQuestionObservation, DrillRound
from app.services.blue_timeline import attack_timeline
from app.services.drill_service import create_drill
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine


def run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@pytest.fixture
def maker():
    engine = isolated_engine()
    try:
        yield async_sessionmaker(bind=engine, expire_on_commit=False)
    finally:
        run(engine.dispose())


async def _drill_with_questions(db):
    scenario = Scenario(
        name="bank-tl", title="t", version=1, difficulty="advanced",
        duration_min=30, tags=[], authors=[], spec={"spec": {}},
    )
    db.add(scenario)
    await db.flush()
    drill = await create_drill(db, title="Timeline Drill")
    rounds = {}
    for number in (1, 2):
        r = DrillRound(drill_id=drill.id, number=number, name=f"Round {number}", status="finished")
        db.add(r)
        await db.flush()
        rounds[number] = r.id
    qs = {}
    for sort, key in enumerate(("q1", "q2", "q3")):
        q = DrillQuestion(
            drill_id=drill.id, question_key=key, prompt=f"Step {key}?",
            source="dc01_security_log", event="first_internal_logon", field="time",
            points=20, sort_order=sort,
        )
        db.add(q)
        await db.flush()
        qs[key] = q.id
    await db.commit()
    return drill, qs, rounds


def test_timeline_is_earliest_per_question_oldest_first(maker):
    async def go():
        async with maker() as db:
            drill, qs, rounds = await _drill_with_questions(db)
            base = datetime(2026, 12, 31, 10, 0, tzinfo=UTC)
            # q2 happened first, then q1; q1 also seen later in another round (ignored, earliest kept).
            db.add_all([
                DrillQuestionObservation(drill_id=drill.id, question_id=qs["q1"], round_id=rounds[1],
                                         observed_value="10:05", observed_at=base + timedelta(minutes=5), evidence="line-q1"),
                DrillQuestionObservation(drill_id=drill.id, question_id=qs["q1"], round_id=rounds[2],
                                         observed_value="10:40", observed_at=base + timedelta(minutes=40), evidence="line-q1-late"),
                DrillQuestionObservation(drill_id=drill.id, question_id=qs["q2"], round_id=rounds[1],
                                         observed_value="10:02", observed_at=base + timedelta(minutes=2), evidence="line-q2"),
            ])
            # q3 has no observation: Red never reached it, so it is left out.
            await db.commit()

            steps = await attack_timeline(db, drill.id)
            assert [s["step"] for s in steps] == ["Step q2?", "Step q1?"]
            assert steps[0]["evidence"] == "line-q2"
            assert steps[1]["evidence"] == "line-q1"  # the earliest sighting, not the later one
            assert steps[1]["at"] == base + timedelta(minutes=5)

    run(go())


def test_timeline_is_empty_without_observations(maker):
    async def go():
        async with maker() as db:
            drill, _qs, _rounds = await _drill_with_questions(db)
            assert await attack_timeline(db, drill.id) == []

    run(go())


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-q"])
