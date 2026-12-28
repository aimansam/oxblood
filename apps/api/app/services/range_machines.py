"""Which Proxmox machines belong to OxBlood's ranges."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as catalog_models
from app.db.models_drill import Drill, DrillStatus
from app.services import matches


async def registered_vmids(db: AsyncSession) -> set[int]:
    """The persistent snapshot machines, plus those built for exercises that are not over.

    Scenarios without snapshots build disposable machines, one set per match when matches are separate.
    """
    vmids = {
        int(vmid)
        for vmid in (await db.execute(select(catalog_models.SnapshotBaseline.pve_vmid))).scalars()
    }
    drills = (
        await db.execute(
            select(Drill).where(
                Drill.status.in_((DrillStatus.SCHEDULED, DrillStatus.ACTIVE, DrillStatus.PAUSED)),
                Drill.deleted_at.is_(None),
            )
        )
    ).scalars()
    run_ids = {run_id for drill in drills for run_id in matches.run_ids(drill).values()}
    if run_ids:
        built = await db.execute(
            select(catalog_models.Asset.pve_vmid).where(
                catalog_models.Asset.run_id.in_(run_ids),
                catalog_models.Asset.pve_vmid.is_not(None),
                catalog_models.Asset.cleaned_at.is_(None),
            )
        )
        vmids.update(int(vmid) for vmid in built.scalars() if vmid is not None)
    return vmids
