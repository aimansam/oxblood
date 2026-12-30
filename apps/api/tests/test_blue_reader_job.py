"""The per-minute reader job: which drills it reads, which it leaves alone, and resilience."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.db.models import Scenario
from app.db.models_drill import Drill, DrillQuestion, DrillRound, DrillStatus
from app.runners.mock_adapter import MockProxmoxAdapter
from app.services import blue_reader_job as job
from sqlalchemy import update
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def maker():
    engine = isolated_engine()
    yield async_sessionmaker(engine, expire_on_commit=False)
    run(engine.dispose())


async def _drill(
    db,
    *,
    status=DrillStatus.ACTIVE,
    run_id: int | None = 7,
    questions: int = 1,
    reset: bool = False,
    scenario_spec: dict | None = None,
):
    env: dict = {}
    if run_id is not None:
        env["provision_run_id"] = run_id
    if reset:
        env["range_reset"] = {"status": "resetting"}
    scenario_id = None
    if scenario_spec is not None:
        sc = Scenario(
            name="s",
            title="S",
            version=1,
            difficulty="advanced",
            duration_min=30,
            tags=[],
            authors=[],
            spec=scenario_spec,
        )
        db.add(sc)
        await db.flush()
        scenario_id = sc.id
    drill = Drill(
        title="d",
        max_participants=20,
        status=status,
        environment_config=env,
        scenario_id=scenario_id,
    )
    db.add(drill)
    await db.flush()
    for i in range(questions):
        db.add(
            DrillQuestion(
                drill_id=drill.id,
                question_key=f"q{i}",
                prompt="?",
                source="dc01_security_log",
                event="first_internal_logon",
                field="time",
            )
        )
    await db.commit()
    return drill.id


async def _round(db, drill_id, *, number=1, status="active"):
    db.add(
        DrillRound(
            drill_id=drill_id, number=number, name=f"Round {number}", status=status, assignments={}
        )
    )
    await db.commit()


def _stub(monkeypatch):
    """Replace read_round with a recorder, so the job's own choices are what is under test."""
    calls: list[dict] = []

    async def fake_read_round(db, *, drill_id, run_id, round_id, adapter, ignore_sources, **more):
        if drill_id in getattr(fake_read_round, "fail_for", ()):
            raise RuntimeError("boom")
        calls.append(
            {
                "drill_id": drill_id,
                "run_id": run_id,
                "round_id": round_id,
                "ignore_sources": ignore_sources,
                **more,
            }
        )
        return {}

    monkeypatch.setattr(job.blue_reader, "read_round", fake_read_round)
    return calls, fake_read_round


def test_a_live_drill_with_a_running_round_is_read(maker, monkeypatch):
    calls, _ = _stub(monkeypatch)

    async def go():
        async with maker() as db:
            drill_id = await _drill(
                db,
                scenario_spec={
                    "spec": {"networks": [{"name": "internal_vlan", "cidr": "10.30.40.0/24"}]}
                },
            )
            await _round(db, drill_id)
            return drill_id, await job.read_running_rounds(db, adapter=MockProxmoxAdapter())

    drill_id, read = run(go())
    assert read == [drill_id]
    assert len(calls) == 1
    assert calls[0]["run_id"] == 7
    assert calls[0]["round_id"] is not None
    assert calls[0]["ignore_sources"] == ["10.30.40.5"]  # Blue's VPN address, dropped


def test_only_the_round_counts_and_blues_own_accounts_do_not(maker, monkeypatch):
    calls, _ = _stub(monkeypatch)
    start = datetime(2026, 12, 30, 10, 0, tzinfo=UTC)
    account = {"user": "look", "password": "Look!2026"}

    async def go():
        async with maker() as db:
            drill_id = await _drill(
                db, scenario_spec={"spec": {"blue": {"accounts": {"investigation": account}}}}
            )
            await _round(db, drill_id)
            await db.execute(update(DrillRound).values(started_at=start))
            await db.commit()
            await job.read_running_rounds(db, adapter=MockProxmoxAdapter())

    run(go())
    assert start - timedelta(minutes=1) < calls[0]["since"] <= start
    assert calls[0]["ignore_accounts"] == ["look"]


def test_a_drill_with_no_rounds_is_read_against_the_null_round(maker, monkeypatch):
    calls, _ = _stub(monkeypatch)

    async def go():
        async with maker() as db:
            drill_id = await _drill(db)  # no DrillRound rows
            return await job.read_running_rounds(db, adapter=MockProxmoxAdapter())

    read = run(go())
    assert len(read) == 1 and calls[0]["round_id"] is None


def test_paused_between_rounds_reset_and_unprovisioned_are_all_skipped(maker, monkeypatch):
    calls, _ = _stub(monkeypatch)

    async def go():
        async with maker() as db:
            paused = await _drill(db, status=DrillStatus.PAUSED)
            await _round(db, paused)
            between = await _drill(db)  # rounds exist but none active
            await _round(db, between, status="finished")
            resetting = await _drill(db, reset=True)
            await _round(db, resetting)
            unprovisioned = await _drill(db, run_id=None)
            await _round(db, unprovisioned)
            no_questions = await _drill(db, questions=0)
            await _round(db, no_questions)
            return await job.read_running_rounds(db, adapter=MockProxmoxAdapter())

    read = run(go())
    assert read == [] and calls == []


def test_one_drill_failing_does_not_stop_the_others(maker, monkeypatch):
    calls, fake = _stub(monkeypatch)

    async def go():
        async with maker() as db:
            bad = await _drill(db)
            await _round(db, bad)
            good = await _drill(db)
            await _round(db, good)
            fake.fail_for = (bad,)
            return good, await job.read_running_rounds(db, adapter=MockProxmoxAdapter())

    good, read = run(go())
    assert read == [good]
    assert [c["drill_id"] for c in calls] == [good]
