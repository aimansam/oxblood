"""The per-minute services monitor: watch the bank services and charge Blue for downtime.

Once a minute, for each running round, this runs every watched service's check
(:mod:`app.services.blue_services`) and records the reading in ``drill_service_samples``. The first
reading of a round is the baseline: services already down then are excluded for the rest of the
round, so Blue is never charged for something Red had not touched. Every later minute in which a
service that was up at the start is now down costs Blue a few points, capped per round — as much as
all the fixes are worth, so switching things off never pays. The loss rides on the existing ledger
with the kind ``service``; a referee can cancel a Red-caused loss with Undo.

One sample per ``(drill, round, minute)`` keeps the charge to once a minute even if the loop runs
twice in a minute or restarts. A check that cannot run counts the service as up, so a read failure
never costs points. Runs off the same timer as the reader, because a pause stops the whole loop.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.db.models_drill import (
    Drill,
    DrillRound,
    DrillScoreEvent,
    DrillService,
    DrillServiceSample,
    DrillStatus,
)
from app.modules.drills.lifecycle import provision_run_id
from app.runners.adapter import ProxmoxAdapter
from app.services import blue_services
from app.services import teams as team_service
from app.services.blue_format import blue_format

log = logging.getLogger("app.services.blue_service_monitor")

#: Each minute any watched service is down costs this, capped at the round total below.
DEFAULT_PENALTY_PER_MINUTE = 5
DEFAULT_ROUND_CAP = 200  # equal to all the fixes, so switching services off never pays


def _eq(column: InstrumentedAttribute[int | None], value: int | None) -> ColumnElement[bool]:
    """A NULL-safe equality, so a round or team of ``None`` scopes correctly."""
    return column.is_(None) if value is None else column == value


def _config(drill: Drill) -> tuple[int, int]:
    """(penalty per minute, round cap) from the drill's blue_scoring, with plan defaults."""
    cfg = (drill.environment_config or {}).get("blue_scoring")
    cfg = cfg if isinstance(cfg, dict) else {}
    try:
        penalty = int(cfg.get("service_penalty_per_minute", DEFAULT_PENALTY_PER_MINUTE))
    except (TypeError, ValueError):
        penalty = DEFAULT_PENALTY_PER_MINUTE
    try:
        cap = int(cfg.get("service_cap", DEFAULT_ROUND_CAP))
    except (TypeError, ValueError):
        cap = DEFAULT_ROUND_CAP
    return max(0, penalty), max(0, cap)


def _blue_team_ids(round_: DrillRound | None) -> list[int | None]:
    """The Blue teams of the round to charge; ``[None]`` for a roundless (no-team) drill."""
    if round_ is None:
        return [None]
    out: list[int | None] = []
    for team_id, entry in (round_.assignments or {}).items():
        if isinstance(entry, dict) and entry.get("side") == "blue":
            try:
                out.append(int(team_id))
            except (TypeError, ValueError):
                continue
    return out


async def _already_charged(
    db: AsyncSession, drill_id: int, round_id: int | None, team_id: int | None, cap: int
) -> int:
    """How much of the round cap is still chargeable to this team (0 when the cap is reached)."""
    total = (
        await db.execute(
            select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
                DrillScoreEvent.drill_id == drill_id,
                _eq(DrillScoreEvent.round_id, round_id),
                _eq(DrillScoreEvent.team_id, team_id),
                DrillScoreEvent.kind == "service",
            )
        )
    ).scalar_one()
    return max(0, cap + int(total))  # total is <= 0, so cap + total is the room left


async def check_round_services(
    db: AsyncSession,
    *,
    drill_id: int,
    round_id: int | None,
    run_id: int | None,
    adapter: ProxmoxAdapter,
    now: datetime | None = None,
    commit: bool = True,
) -> dict:
    """Read the services for one round this minute and charge Blue for any newly-down service.

    Returns a small summary. The first call of a round records the baseline and charges nothing.
    A minute already sampled is skipped. Does not raise on a down service; it scores it.
    """
    now = now or datetime.now(UTC)
    minute = int(now.timestamp()) // 60

    exists = (
        await db.execute(
            select(DrillServiceSample.id).where(
                DrillServiceSample.drill_id == drill_id,
                _eq(DrillServiceSample.round_id, round_id),
                DrillServiceSample.minute == minute,
            )
        )
    ).first()
    if exists is not None:
        return {"skipped": "minute-already-sampled"}

    services = list(
        (
            await db.execute(
                select(DrillService)
                .where(DrillService.drill_id == drill_id)
                .order_by(DrillService.sort_order, DrillService.id)
            )
        )
        .scalars()
        .all()
    )
    if not services:
        return {"skipped": "no-services"}

    baseline = (
        await db.execute(
            select(DrillServiceSample).where(
                DrillServiceSample.drill_id == drill_id,
                _eq(DrillServiceSample.round_id, round_id),
                DrillServiceSample.baseline.is_(True),
            )
        )
    ).scalar_one_or_none()

    down_now: list[str] = []
    for service in services:
        result = await blue_services.run_service_check(
            db, drill_id=drill_id, service=service, run_id=run_id, adapter=adapter
        )
        if result.ran and not result.up:
            down_now.append(service.service_key)

    if baseline is None:
        db.add(
            DrillServiceSample(
                drill_id=drill_id,
                round_id=round_id,
                minute=minute,
                baseline=True,
                down=down_now,
                any_down=False,
            )
        )
        if commit:
            await db.commit()
        return {"baseline": True, "down": down_now}

    excluded = set(baseline.down or [])
    counted = [key for key in down_now if key not in excluded]
    any_down = bool(counted)
    db.add(
        DrillServiceSample(
            drill_id=drill_id,
            round_id=round_id,
            minute=minute,
            baseline=False,
            down=down_now,
            any_down=any_down,
        )
    )

    charged: list[tuple[int | None, int]] = []
    if any_down:
        drill = await db.get(Drill, drill_id)
        penalty, cap = _config(drill) if drill else (DEFAULT_PENALTY_PER_MINUTE, DEFAULT_ROUND_CAP)
        for team_id in _blue_team_ids(await db.get(DrillRound, round_id) if round_id else None):
            room = await _already_charged(db, drill_id, round_id, team_id, cap)
            take = min(penalty, room)
            if take <= 0:
                continue
            await team_service.add_score_event(
                db,
                drill_id,
                kind="service",
                points=-take,
                reason=f"Services down: {', '.join(counted)}",
                team_id=team_id,
                round_id=round_id,
                created_by="system:service-monitor",
                commit=False,
            )
            charged.append((team_id, -take))
    if commit:
        await db.commit()
    return {"down": down_now, "counted": counted, "any_down": any_down, "charged": charged}


def _resetting(drill: Drill) -> bool:
    reset = (drill.environment_config or {}).get("range_reset")
    return isinstance(reset, dict) and reset.get("status") == "resetting"


async def monitor_running_rounds(db: AsyncSession, *, adapter: ProxmoxAdapter) -> list[int]:
    """One monitor tick: sample the services of every running round. Returns the drills sampled."""
    has_service = select(DrillService.id).where(DrillService.drill_id == Drill.id).exists()
    drills = list(
        (
            await db.execute(
                select(Drill).where(
                    Drill.status == DrillStatus.ACTIVE,
                    Drill.deleted_at.is_(None),
                    has_service,
                )
            )
        )
        .scalars()
        .all()
    )

    sampled: list[int] = []
    for drill in drills:
        run_id = provision_run_id(drill)
        if run_id is None or _resetting(drill):
            continue
        if not (await blue_format(db, drill.id)).fixes:
            continue  # several Blue teams on the same machines: nobody to charge
        rounds = (
            await db.execute(
                select(DrillRound.id, DrillRound.status).where(DrillRound.drill_id == drill.id)
            )
        ).all()
        round_id: int | None = None
        if rounds:
            active = next((rid for rid, status in rounds if status == "active"), None)
            if active is None:
                continue  # a team drill between rounds: nothing to watch
            round_id = active
        try:
            await check_round_services(
                db, drill_id=drill.id, round_id=round_id, run_id=run_id, adapter=adapter
            )
        except Exception as exc:  # noqa: BLE001 — one drill's failure must not stop the rest
            log.warning("blue_service_monitor.drill_failed drill=%s err=%s", drill.id, exc)
            await db.rollback()
            continue
        sampled.append(drill.id)
    return sampled
