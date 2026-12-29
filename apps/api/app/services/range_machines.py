"""Which Proxmox machines belong to OxBlood's ranges, and what each one is for."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as catalog_models
from app.db.models_drill import Drill, DrillStatus
from app.services import matches

# Later wins: one saved machine can be planned for several exercises, but only one can run.
_ORDER = {DrillStatus.SCHEDULED: 0, DrillStatus.PAUSED: 1, DrillStatus.ACTIVE: 2}


@dataclass(frozen=True)
class RangeMachine:
    """``drill_id`` is set when an exercise uses it; otherwise it waits, saved for its scenario."""

    vmid: int
    title: str  # the exercise, or the scenario it is saved for
    role: str
    drill_id: int | None = None


async def range_machines(db: AsyncSession) -> dict[int, RangeMachine]:
    """The persistent snapshot machines, plus those built for exercises that are not over.

    Scenarios without snapshots build disposable machines, one set per match when matches are separate.
    """
    base, scenario = catalog_models.SnapshotBaseline, catalog_models.Scenario
    saved = await db.execute(
        select(base.pve_vmid, base.role, scenario.title).join(
            scenario, scenario.id == base.scenario_id
        )
    )
    machines = {int(v): RangeMachine(int(v), title, role) for v, role, title in saved}
    drills = (
        await db.execute(select(Drill).where(Drill.status.in_(_ORDER), Drill.deleted_at.is_(None)))
    ).scalars()
    by_run = {
        run_id: drill
        for drill in sorted(drills, key=lambda d: (_ORDER[d.status], d.id))
        for run_id in matches.run_ids(drill).values()
    }
    if by_run:
        asset = catalog_models.Asset
        built = (
            await db.execute(
                select(asset.run_id, asset.pve_vmid, asset.role).where(
                    asset.run_id.in_(by_run),
                    asset.cleaned_at.is_(None),
                )
            )
        ).all()
        place = {run_id: i for i, run_id in enumerate(by_run)}
        for run_id, vmid, role in sorted(built, key=lambda row: place[row[0]]):
            drill = by_run[run_id]
            if vmid is not None:
                machines[int(vmid)] = RangeMachine(int(vmid), drill.title, role, drill.id)
    return machines


async def registered_vmids(db: AsyncSession) -> set[int]:
    return set(await range_machines(db))
