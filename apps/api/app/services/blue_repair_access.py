"""Let Blue's repair account in while fixing is open, and keep it out the rest of the time.

Runs off the per-minute Blue job. What was last done is kept on the exercise, for one round and one
state of the range: a new round, or a reset that brought back the locked account, does it again.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Scenario
from app.db.models_drill import Drill, DrillFix, DrillStatus
from app.modules.drills.lifecycle import provision_run_id
from app.runners.adapter import ProxmoxAdapter
from app.runners.blue_accounts import REPAIR_ROLES, blue_account, repair_lock_script
from app.services import teams as team_service
from app.services.blue_fixes import fixing_is_open
from app.services.blue_format import blue_format
from app.services.blue_reader import assets_by_role

log = logging.getLogger("app.services.blue_repair_access")

_KEY = "blue_repair_access"


def scenario_runtime(scenario: Scenario | None) -> dict[str, Any]:
    """The part of a scenario document that describes the range."""
    document = scenario.spec if scenario and isinstance(scenario.spec, dict) else {}
    inner = document.get("spec")
    return inner if isinstance(inner, dict) else document


async def _sync(db: AsyncSession, drill: Drill, adapter: ProxmoxAdapter) -> bool:
    scenario = await db.get(Scenario, drill.scenario_id) if drill.scenario_id else None
    account = blue_account(scenario_runtime(scenario), "repair")
    run_id = provision_run_id(drill)
    env = drill.environment_config or {}
    reset = env.get("range_reset") or {}
    if account is None or run_id is None or reset.get("status") == "resetting":
        return False
    round_ = await team_service.active_round(db, drill.id)
    between = round_ is None and bool(await team_service.list_rounds(db, drill.id))
    unlocked = (
        not between
        and (await blue_format(db, drill.id)).fixes
        and fixing_is_open(drill, round_, now=datetime.now(UTC))
    )
    want = {
        "run": run_id,
        "round": round_.id if round_ else None,
        "reset": str(reset.get("at") or ""),
        "unlocked": unlocked,
    }
    if env.get(_KEY) == want:
        return False

    assets = await assets_by_role(db, run_id)
    for role in REPAIR_ROLES:
        asset = assets.get(role)
        if asset is None or asset.pve_vmid is None or not asset.pve_node:
            continue
        windows, script = repair_lock_script(role, account[0], unlocked=unlocked)
        result = await adapter.run_guest_command(
            asset.pve_vmid, asset.pve_node, script, windows=windows
        )
        if "REPAIR_OK" not in result.stdout:
            log.warning("blue_repair_access.refused drill=%s role=%s", drill.id, role)
            return False  # tried again next minute
    # Others write this column too, so take the row as it is now.
    await db.refresh(drill, with_for_update=True)
    drill.environment_config = {**(drill.environment_config or {}), _KEY: want}
    await db.commit()
    return True


async def sync_repair_access(db: AsyncSession, *, adapter: ProxmoxAdapter) -> list[int]:
    """One tick: every live exercise with fixes. Returns the ones where something changed."""
    ids = (
        await db.execute(
            select(Drill.id).where(
                Drill.status == DrillStatus.ACTIVE,
                Drill.deleted_at.is_(None),
                select(DrillFix.id).where(DrillFix.drill_id == Drill.id).exists(),
            )
        )
    ).scalars()
    changed = []
    for drill_id in list(ids):
        try:
            drill = await db.get(Drill, drill_id)
            if drill is not None and await _sync(db, drill, adapter):
                changed.append(drill_id)
        except Exception as exc:  # noqa: BLE001 — one exercise's failure must not stop the rest
            log.warning("blue_repair_access.failed drill=%s err=%s", drill_id, exc)
            await db.rollback()
    return changed
