"""The services monitor: baseline exclusion, the per-minute penalty, the cap, and referee Undo."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from app.db.models import Asset, Run, Scenario, User
from app.db.models_drill import (
    Drill,
    DrillParticipant,
    DrillScoreEvent,
    DrillService,
    DrillServiceSample,
    DrillStatus,
)
from app.runners.adapter import GuestExecResult
from app.runners.mock_adapter import MockProxmoxAdapter
from app.services import blue_service_monitor as mon
from app.services import teams as svc
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

WWW, BACKUP = 111, 117  # the two machines the two watched services live on
VMID_SVC = {WWW: "www", BACKUP: "backup"}
MARK = {"www": ("HTTP=200", "HTTP=503"), "backup": ("RSYNC=0", "RSYNC=23")}


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def maker():
    engine = isolated_engine()
    yield async_sessionmaker(engine, expire_on_commit=False)
    run(engine.dispose())


def _responder(state: dict[str, bool], blank: set[str] = frozenset()):
    """A guest responder: each service answers up/down from ``state``; a ``blank`` one is unparseable."""

    def f(vmid, script, windows):
        key = VMID_SVC[vmid]
        if key in blank:
            return GuestExecResult(exit_code=0, stdout="", stderr="")
        up, down = MARK[key]
        return GuestExecResult(exit_code=0, stdout=up if state[key] else down, stderr="")

    return f


async def _world(db, *, env=None):
    """A live drill with two watched services, one Blue team, and a running round."""
    scenario = Scenario(
        name="bank-mon",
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
    db.add(Asset(run_id=run_row.id, role="dmz_gateway", template="t", pve_vmid=WWW, pve_node="pve"))
    db.add(
        Asset(
            run_id=run_row.id, role="backup_server", template="t", pve_vmid=BACKUP, pve_node="pve"
        )
    )
    drill = Drill(
        title="Monitor trial",
        max_participants=20,
        status=DrillStatus.ACTIVE,
        scenario_id=scenario.id,
        actual_start_at=datetime.now(UTC),
        environment_config={
            "provision_run_id": run_row.id,
            **({"blue_scoring": env} if env else {}),
        },
    )
    db.add(drill)
    await db.flush()
    u = User(sub="blue1", password_hash="x", role="blue")
    db.add(u)
    await db.flush()
    db.add(DrillParticipant(drill_id=drill.id, user_id=u.id, role="blue", status="registered"))
    db.add(
        DrillService(
            drill_id=drill.id,
            service_key="www",
            name="Website",
            check_kind="http_ok",
            check_params={"target": "dmz_gateway", "url": "http://localhost/"},
            sort_order=0,
        )
    )
    db.add(
        DrillService(
            drill_id=drill.id,
            service_key="backup",
            name="Backup",
            check_kind="backup_pull",
            check_params={
                "target": "backup_server",
                "module": "archives",
                "account": "bak_svc",
                "secret": "BakSvc!2026",
            },
            sort_order=1,
        )
    )
    await db.commit()

    teams = await svc.ensure_teams(db, drill.id, 2)
    await svc.plan_rounds(db, drill.id, 1)
    round_ = await svc.start_round(db, drill.id, 1)
    blue = next(t for t in teams if svc.side_for_team(round_, t.id) == "blue")
    return drill, run_row.id, round_, blue


def _adapter(state, blank=frozenset()):
    a = MockProxmoxAdapter(templates={"w": WWW, "b": BACKUP})
    a.guest_responder = _responder(state, blank)
    return a


def _service_total(db, drill_id):
    return db.execute(
        select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
            DrillScoreEvent.drill_id == drill_id, DrillScoreEvent.kind == "service"
        )
    )


def test_baseline_excludes_services_already_down_and_charges_nothing(maker):
    async def go():
        async with maker() as db:
            drill, run_id, round_, blue = await _world(db)
            base = int(datetime.now(UTC).timestamp()) // 60 * 60
            at = lambda k: datetime.fromtimestamp(base + k * 60, UTC)  # noqa: E731

            # Baseline: backup already down (excluded), website up.
            state = {"www": True, "backup": False}
            res0 = await mon.check_round_services(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=run_id,
                adapter=_adapter(state),
                now=at(0),
            )
            assert res0["baseline"] is True and res0["down"] == ["backup"]

            # Next minute: backup still down but excluded; website still up -> nothing counts.
            res1 = await mon.check_round_services(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=run_id,
                adapter=_adapter(state),
                now=at(1),
            )
            assert res1["any_down"] is False and res1["charged"] == []

            # Website goes down: that one counts (it was up at the start).
            state["www"] = False
            res2 = await mon.check_round_services(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=run_id,
                adapter=_adapter(state),
                now=at(2),
            )
            assert res2["counted"] == ["www"] and res2["charged"] == [(blue.id, -5)]
            assert (await _service_total(db, drill.id)).scalar_one() == -5

    run(go())


def test_the_penalty_stops_at_the_round_cap(maker):
    async def go():
        async with maker() as db:
            drill, run_id, round_, blue = await _world(db, env={"service_cap": 12})
            base = int(datetime.now(UTC).timestamp()) // 60 * 60
            at = lambda k: datetime.fromtimestamp(base + k * 60, UTC)  # noqa: E731
            state = {"www": True, "backup": True}

            await mon.check_round_services(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=run_id,
                adapter=_adapter(state),
                now=at(0),
            )  # baseline, all up
            state["www"] = False  # website down for the rest
            for k in range(1, 6):
                await mon.check_round_services(
                    db,
                    drill_id=drill.id,
                    round_id=round_.id,
                    run_id=run_id,
                    adapter=_adapter(state),
                    now=at(k),
                )
            # 5 + 5 + 2, then the cap of 12 is reached and no more is taken.
            assert (await _service_total(db, drill.id)).scalar_one() == -12

    run(go())


def test_a_minute_is_sampled_once(maker):
    async def go():
        async with maker() as db:
            drill, run_id, round_, blue = await _world(db)
            base = int(datetime.now(UTC).timestamp()) // 60 * 60
            at = lambda k: datetime.fromtimestamp(base + k * 60, UTC)  # noqa: E731
            state = {"www": True, "backup": True}
            await mon.check_round_services(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=run_id,
                adapter=_adapter(state),
                now=at(0),
            )  # baseline
            state["www"] = False
            first = await mon.check_round_services(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=run_id,
                adapter=_adapter(state),
                now=at(1),
            )
            again = await mon.check_round_services(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=run_id,
                adapter=_adapter(state),
                now=at(1),
            )  # same minute
            assert first["any_down"] is True
            assert again == {"skipped": "minute-already-sampled"}
            assert (await _service_total(db, drill.id)).scalar_one() == -5  # charged once
            samples = (
                await db.execute(
                    select(func.count())
                    .select_from(DrillServiceSample)
                    .where(DrillServiceSample.drill_id == drill.id)
                )
            ).scalar_one()
            assert samples == 2  # the baseline and the one charged minute

    run(go())


def test_a_check_that_cannot_run_counts_as_up(maker):
    async def go():
        async with maker() as db:
            drill, run_id, round_, blue = await _world(db)
            base = int(datetime.now(UTC).timestamp()) // 60 * 60
            at = lambda k: datetime.fromtimestamp(base + k * 60, UTC)  # noqa: E731
            state = {"www": True, "backup": True}
            await mon.check_round_services(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=run_id,
                adapter=_adapter(state),
                now=at(0),
            )  # baseline
            # The website's check returns nothing parseable: it is not counted as down.
            res = await mon.check_round_services(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=run_id,
                adapter=_adapter(state, blank={"www"}),
                now=at(1),
            )
            assert res["any_down"] is False
            assert (await _service_total(db, drill.id)).scalar_one() == 0

    run(go())


def test_a_referee_can_undo_a_service_loss(maker):
    async def go():
        async with maker() as db:
            drill, run_id, round_, blue = await _world(db)
            base = int(datetime.now(UTC).timestamp()) // 60 * 60
            at = lambda k: datetime.fromtimestamp(base + k * 60, UTC)  # noqa: E731
            state = {"www": True, "backup": True}
            await mon.check_round_services(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=run_id,
                adapter=_adapter(state),
                now=at(0),
            )
            state["www"] = False
            await mon.check_round_services(
                db,
                drill_id=drill.id,
                round_id=round_.id,
                run_id=run_id,
                adapter=_adapter(state),
                now=at(1),
            )
            loss = (
                await db.execute(
                    select(DrillScoreEvent).where(
                        DrillScoreEvent.drill_id == drill.id, DrillScoreEvent.kind == "service"
                    )
                )
            ).scalar_one()
            [listed] = [e for e in await svc.list_score_events(db, drill.id) if e["id"] == loss.id]
            assert listed["can_undo"]
            await svc.undo_score_event(db, drill.id, loss.id, actor="ref1")
            assert (await _service_total(db, drill.id)).scalar_one() == -5  # the loss itself stands
            # ...but the undo row cancels it, so the team's net is zero.
            net = (
                await db.execute(
                    select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
                        DrillScoreEvent.drill_id == drill.id,
                        DrillScoreEvent.kind.in_(("service", "undo")),
                    )
                )
            ).scalar_one()
            assert net == 0

    run(go())


def test_monitor_running_rounds_samples_a_running_round(maker):
    async def go():
        async with maker() as db:
            drill, run_id, round_, blue = await _world(db)
            state = {"www": True, "backup": True}
            sampled = await mon.monitor_running_rounds(db, adapter=_adapter(state))
            assert sampled == [drill.id]
            assert (
                await db.execute(
                    select(func.count())
                    .select_from(DrillServiceSample)
                    .where(DrillServiceSample.drill_id == drill.id)
                )
            ).scalar_one() == 1  # the baseline sample

            # Finish the round: between rounds there is nothing to watch.
            await svc.finish_round(db, drill.id, 1)
            assert await mon.monitor_running_rounds(db, adapter=_adapter(state)) == []

    run(go())


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-q"])
