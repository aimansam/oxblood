"""The per-minute job: read every running round's logs and record each question's first event.

The lifespan starts one loop; each tick calls :func:`read_running_rounds`. A tick reads only drills
that are ACTIVE (so a pause stops it), that are not mid-reset, that have a provisioned range and at
least one Blue question. A team drill is read only while a round is running; between rounds there is
nothing to read. A drill without rounds is read against the null round. A machine that does not
answer is skipped inside :func:`app.services.blue_reader.read_round`, so nobody loses points over a
read failure, and one drill's failure never stops the others.

This only reads and records. Scoring happens when a team answers (:mod:`app.services.blue_answers`);
the round-end half-points settlement and the service checks are built separately.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Scenario
from app.db.models_drill import Drill, DrillQuestion, DrillRound, DrillStatus
from app.modules.drills.lifecycle import provision_run_id
from app.runners.adapter import ProxmoxAdapter
from app.services import blue_reader

log = logging.getLogger("app.services.blue_reader_job")


def _resetting(drill: Drill) -> bool:
    """True while the range is being reset, when the logs belong to no round yet."""
    reset = (drill.environment_config or {}).get("range_reset")
    return isinstance(reset, dict) and reset.get("status") == "resetting"


def _ignore_sources(scenario: Scenario | None) -> list[str]:
    """Blue's own VPN address, so a defender poking at the range cannot manufacture an event."""
    if scenario is None or not isinstance(scenario.spec, dict):
        return []
    runtime = scenario.spec.get("spec")
    runtime = runtime if isinstance(runtime, dict) else scenario.spec
    return blue_reader.internal_vpn_ignore(runtime)


async def read_running_rounds(db: AsyncSession, *, adapter: ProxmoxAdapter) -> list[int]:
    """One reader tick. Returns the drill ids that were read this pass."""
    has_question = (
        select(DrillQuestion.id).where(DrillQuestion.drill_id == Drill.id).exists()
    )
    drills = list(
        (
            await db.execute(
                select(Drill).where(
                    Drill.status == DrillStatus.ACTIVE,
                    Drill.deleted_at.is_(None),
                    has_question,
                )
            )
        )
        .scalars()
        .all()
    )

    read: list[int] = []
    for drill in drills:
        run_id = provision_run_id(drill)
        if run_id is None or _resetting(drill):
            continue
        rounds = (
            await db.execute(
                select(DrillRound.id, DrillRound.status).where(DrillRound.drill_id == drill.id)
            )
        ).all()
        round_id: int | None = None
        if rounds:
            active = next((rid for rid, status in rounds if status == "active"), None)
            if active is None:
                continue  # a team drill between rounds: nothing is being played
            round_id = active
        scenario = await db.get(Scenario, drill.scenario_id) if drill.scenario_id else None
        try:
            await blue_reader.read_round(
                db,
                drill_id=drill.id,
                run_id=run_id,
                round_id=round_id,
                adapter=adapter,
                ignore_sources=_ignore_sources(scenario),
            )
        except Exception as exc:  # noqa: BLE001 — one drill's failure must not stop the rest
            log.warning("blue_reader_job.drill_failed drill=%s err=%s", drill.id, exc)
            continue
        read.append(drill.id)
    return read
