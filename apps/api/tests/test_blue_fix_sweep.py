"""The round-end re-check: a fix undone before the round ends loses its points; one that holds keeps them."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.db.models import Asset, Run, Scenario, User
from app.db.models_drill import (
    Drill,
    DrillFix,
    DrillFixCheck,
    DrillParticipant,
    DrillScoreEvent,
    DrillStatus,
)
from app.runners.adapter import GuestExecResult
from app.runners.mock_adapter import MockProxmoxAdapter
from app.services import blue_fixes as fixes
from app.services import blue_reader_job as job
from app.services import teams as svc
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

DC01 = 100
RESPONDER_NICE = ["T1260", "S0806"]


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def maker():
    engine = isolated_engine()
    yield async_sessionmaker(engine, expire_on_commit=False)
    run(engine.dispose())


def _adapter(output):
    a = MockProxmoxAdapter(templates={"dc": DC01})
    a.guest_responder = lambda vmid, script, windows: GuestExecResult(
        exit_code=0, stdout=output, stderr=""
    )
    return a


async def _awarded_round(db):
    """Set up a drill where Blue has earned f1 (svc_app stopped) in a running round. Returns ids."""
    scenario = Scenario(
        name="bank-sweep",
        title="t",
        version=1,
        difficulty="advanced",
        duration_min=60,
        tags=[],
        authors=[],
        spec={"spec": {}},
    )
    db.add(scenario)
    await db.flush()
    run_row = Run(scenario_id=scenario.id)
    db.add(run_row)
    await db.flush()
    db.add(Asset(run_id=run_row.id, role="dc01", template="t", pve_vmid=DC01, pve_node="pve"))
    drill = Drill(
        title="Sweep trial",
        max_participants=20,
        status=DrillStatus.ACTIVE,
        scenario_id=scenario.id,
        actual_start_at=datetime.now(UTC),
        environment_config={"provision_run_id": run_row.id},
    )
    db.add(drill)
    await db.flush()
    u = User(sub="blue1", password_hash="x", role="blue")
    db.add(u)
    await db.flush()
    db.add(DrillParticipant(drill_id=drill.id, user_id=u.id, role="blue", status="registered"))
    db.add(
        DrillFix(
            drill_id=drill.id,
            fix_key="f1-stop-svc-app",
            prompt="Stop svc_app.",
            check_kind="credential_rejected",
            check_params={
                "target": "dc01",
                "account": "oxblood\\svc_app",
                "secret": "AppSvc@2024!",
            },
            points=60,
            position="responder",
            nice=RESPONDER_NICE,
            sort_order=0,
        )
    )
    await db.commit()

    teams = await svc.ensure_teams(db, drill.id, 2)
    await svc.plan_rounds(db, drill.id, 1)
    round_ = await svc.start_round(db, drill.id, 1)
    blue = next(t for t in teams if svc.side_for_team(round_, t.id) == "blue")
    await svc.assign_member(db, drill.id, u.id, blue.id)
    round_.started_at = datetime.now(UTC) - timedelta(minutes=40)  # fixing open
    await db.commit()

    f1 = (await db.execute(select(DrillFix).where(DrillFix.drill_id == drill.id))).scalar_one()
    ctx = await fixes.answer_context(db, drill.id, u.id, fallback_side="blue")
    awarded = await fixes.check_fix(
        db, ctx, fix_id=f1.id, run_id=run_row.id, adapter=_adapter("CRED_REJECTED")
    )
    assert awarded["awarded"] is True
    return drill, run_row.id, round_, f1


def _fix_points(db, drill_id):
    return db.execute(
        select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
            DrillScoreEvent.drill_id == drill_id, DrillScoreEvent.kind.in_(["fix", "first_blood"])
        )
    )


def test_a_fix_undone_before_round_end_loses_its_points(maker):
    async def go():
        async with maker() as db:
            drill, run_id, round_, f1 = await _awarded_round(db)
            await svc.finish_round(db, drill.id, 1)

            # At round end svc_app is back (the password works again): the fix no longer holds.
            reversed_ = await fixes.recheck_round(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=run_id,
                adapter=_adapter("CRED_VALID"),
            )
            assert len(reversed_) == 1 and reversed_[0][1] == f1.id and reversed_[0][2] == -75
            assert (
                await _fix_points(db, drill.id)
            ).scalar_one() == 0  # net zero: given then taken back

            final = (
                (
                    await db.execute(
                        select(DrillFixCheck).where(
                            DrillFixCheck.fix_id == f1.id, DrillFixCheck.final.is_(True)
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(final) == 1 and final[0].passed is False and final[0].points_earned == -75

            # Idempotent: a second sweep does nothing.
            again = await fixes.recheck_round(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=run_id,
                adapter=_adapter("CRED_VALID"),
            )
            assert again == []
            assert (await _fix_points(db, drill.id)).scalar_one() == 0

    run(go())


def test_a_fix_that_still_holds_at_round_end_keeps_its_points(maker):
    async def go():
        async with maker() as db:
            drill, run_id, round_, f1 = await _awarded_round(db)
            await svc.finish_round(db, drill.id, 1)

            reversed_ = await fixes.recheck_round(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=run_id,
                adapter=_adapter("CRED_REJECTED"),
            )
            assert reversed_ == []
            assert (await _fix_points(db, drill.id)).scalar_one() == 75  # kept
            final = (
                (
                    await db.execute(
                        select(DrillFixCheck).where(
                            DrillFixCheck.fix_id == f1.id, DrillFixCheck.final.is_(True)
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(final) == 1 and final[0].passed is True and final[0].points_earned == 0

    run(go())


def test_a_check_that_cannot_run_at_round_end_keeps_the_points(maker):
    async def go():
        async with maker() as db:
            drill, run_id, round_, f1 = await _awarded_round(db)
            await svc.finish_round(db, drill.id, 1)
            # run_id None: no assets found, the check cannot run, so the benefit of the doubt stands.
            reversed_ = await fixes.recheck_round(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=None,
                adapter=_adapter("CRED_VALID"),
            )
            assert reversed_ == []
            assert (await _fix_points(db, drill.id)).scalar_one() == 75

    run(go())


def test_the_job_sweeps_finished_rounds_but_not_running_ones(maker):
    async def go():
        async with maker() as db:
            drill, run_id, round_, f1 = await _awarded_round(db)
            adapter = _adapter("CRED_VALID")

            # The round is still running: the job does not sweep it, so the points stand.
            assert await job.sweep_finished_rounds(db, adapter=adapter) == []
            assert (await _fix_points(db, drill.id)).scalar_one() == 75

            # Once the round is finished, the next tick sweeps it and reverses the undone fix.
            await svc.finish_round(db, drill.id, 1)
            swept = await job.sweep_finished_rounds(db, adapter=adapter)
            assert (drill.id, round_.id) in swept
            assert (await _fix_points(db, drill.id)).scalar_one() == 0

            # A further tick finds nothing left to sweep.
            assert await job.sweep_finished_rounds(db, adapter=adapter) == []

    run(go())


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-q"])
