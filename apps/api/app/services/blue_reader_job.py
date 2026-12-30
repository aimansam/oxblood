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
from datetime import UTC, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Scenario
from app.db.models_drill import Drill, DrillFixCheck, DrillQuestion, DrillRound, DrillStatus
from app.modules.drills.lifecycle import provision_run_id
from app.runners.adapter import ProxmoxAdapter
from app.runners.blue_accounts import blue_account
from app.services import blue_fixes, blue_reader
from app.services.blue_repair_access import scenario_runtime

log = logging.getLogger("app.services.blue_reader_job")

#: A drill is settled (fixes may be re-checked a last time) once it is in one of these states.
_ENDED = {DrillStatus.COMPLETED, DrillStatus.CANCELLED}
#: How far a machine's clock may be behind the server's when a round starts.
_CLOCK_SLACK = timedelta(seconds=30)


def _resetting(drill: Drill) -> bool:
    """True while the range is being reset, when the logs belong to no round yet."""
    reset = (drill.environment_config or {}).get("range_reset")
    return isinstance(reset, dict) and reset.get("status") == "resetting"


def _own_accounts(runtime: dict[str, Any]) -> list[str]:
    """Blue's own sign-ins: never the attacker's."""
    accounts = (blue_account(runtime, name) for name in ("investigation", "repair"))
    return [account[0] for account in accounts if account]


async def read_running_rounds(db: AsyncSession, *, adapter: ProxmoxAdapter) -> list[int]:
    """One reader tick. Returns the drill ids that were read this pass."""
    has_question = select(DrillQuestion.id).where(DrillQuestion.drill_id == Drill.id).exists()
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
                select(DrillRound.id, DrillRound.status, DrillRound.started_at).where(
                    DrillRound.drill_id == drill.id
                )
            )
        ).all()
        round_id: int | None = None
        since = drill.actual_start_at
        if rounds:
            active = next((r for r in rounds if r.status == "active"), None)
            if active is None:
                continue  # a team drill between rounds: nothing is being played
            round_id, since = active.id, active.started_at
        if since is not None:
            since = (since if since.tzinfo else since.replace(tzinfo=UTC)) - _CLOCK_SLACK
        scenario = await db.get(Scenario, drill.scenario_id) if drill.scenario_id else None
        runtime = scenario_runtime(scenario)
        try:
            await blue_reader.read_round(
                db,
                drill_id=drill.id,
                run_id=run_id,
                round_id=round_id,
                adapter=adapter,
                ignore_sources=blue_reader.internal_vpn_ignore(runtime),
                since=since,
                ignore_accounts=_own_accounts(runtime),
            )
        except Exception as exc:  # noqa: BLE001 — one drill's failure must not stop the rest
            log.warning("blue_reader_job.drill_failed drill=%s err=%s", drill.id, exc)
            continue
        read.append(drill.id)
    return read


async def sweep_finished_rounds(
    db: AsyncSession, *, adapter: ProxmoxAdapter
) -> list[tuple[int, int | None]]:
    """Re-check the fixes of rounds that have ended, reversing points for any fix undone in time.

    Runs the plan's round-end re-check off the same timer as the reader, because the finish paths
    (referee or clock) hold no range adapter. A round is swept once, shortly after it finishes; a
    roundless drill is swept once it has ended. One drill's failure never stops the rest. Returns
    the ``(drill_id, round_id)`` pairs swept this pass.
    """
    awarded = {
        (drill_id, round_id)
        for drill_id, round_id in (
            await db.execute(
                select(DrillFixCheck.drill_id, DrillFixCheck.round_id)
                .where(DrillFixCheck.passed.is_(True), DrillFixCheck.final.is_(False))
                .distinct()
            )
        ).all()
    }
    if not awarded:
        return []
    swept = {
        (drill_id, round_id)
        for drill_id, round_id in (
            await db.execute(
                select(DrillFixCheck.drill_id, DrillFixCheck.round_id)
                .where(DrillFixCheck.final.is_(True))
                .distinct()
            )
        ).all()
    }

    done: list[tuple[int, int | None]] = []
    for drill_id, round_id in awarded - swept:
        drill = await db.get(Drill, drill_id)
        if drill is None:
            continue
        if round_id is not None:
            rnd = await db.get(DrillRound, round_id)
            if rnd is None or rnd.status != "finished":
                continue  # the round is still being played; re-check only at its end
        elif drill.status not in _ENDED:
            continue  # a roundless drill is re-checked only once it has ended
        try:
            await blue_fixes.recheck_round(
                db,
                drill_id=drill_id,
                round_id=round_id,
                run_id=provision_run_id(drill),
                adapter=adapter,
            )
        except Exception as exc:  # noqa: BLE001 — one drill's failure must not stop the rest
            log.warning(
                "blue_fix_sweep.drill_failed drill=%s round=%s err=%s", drill_id, round_id, exc
            )
            await db.rollback()
            continue
        done.append((drill_id, round_id))
    return done
