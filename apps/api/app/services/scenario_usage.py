"""Who uses a scenario, and what an admin last did with it.

"Uninstalled" is read from the audit log rather than from a column of its own: ``archived_at`` alone
cannot tell an uninstall from a scenario file that was missing at the last start.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models
from app.db.models import AuditAction
from app.db.models_drill import Drill, DrillStatus

_SCENARIO_ACTIONS = (
    AuditAction.SCENARIO_CREATED,
    AuditAction.SCENARIO_UPDATED,
    AuditAction.SCENARIO_DELETED,
)
_LIVE = {DrillStatus.ACTIVE, DrillStatus.PAUSED}


class ScenarioInUseError(RuntimeError):
    """The scenario cannot be changed or removed now; the message says why."""


def record_change(
    session: AsyncSession, action: AuditAction, scenario: models.Scenario, actor: str | None
) -> None:
    """Add an audit row for an install, update or uninstall. The caller commits."""
    session.add(
        models.AuditLog(
            action=action,
            actor=actor,
            scenario_id=scenario.id,
            details={"name": scenario.name, "version": scenario.version},
        )
    )


async def was_uninstalled(session: AsyncSession, scenario_id: int) -> bool:
    """True when the last thing an admin did with this scenario was to uninstall it."""
    last = (
        await session.execute(
            select(models.AuditLog.action)
            .where(
                models.AuditLog.scenario_id == scenario_id,
                models.AuditLog.action.in_(_SCENARIO_ACTIONS),
            )
            .order_by(models.AuditLog.id.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return last == AuditAction.SCENARIO_DELETED


async def exercises_using(
    session: AsyncSession, scenario_id: int | None = None
) -> dict[int, list[dict[str, Any]]]:
    """Exercises that are live or still to come, by scenario."""
    query = (
        select(Drill.scenario_id, Drill.id, Drill.title, Drill.status)
        .where(
            Drill.scenario_id.is_not(None),
            Drill.status.in_([*_LIVE, DrillStatus.SCHEDULED]),
            Drill.deleted_at.is_(None),
        )
        .order_by(Drill.id)
    )
    if scenario_id is not None:
        query = query.where(Drill.scenario_id == scenario_id)
    found: dict[int, list[dict[str, Any]]] = {}
    for used, drill_id, title, status in (await session.execute(query)).all():
        found.setdefault(used or 0, []).append(
            {"id": drill_id, "title": title, "status": status.value}
        )
    return found


def _names(exercises: list[dict[str, Any]]) -> str:
    return ", ".join(f"“{e['title']}”" for e in exercises)


async def require_not_running(session: AsyncSession, scenario: models.Scenario) -> None:
    """Refuse while a live exercise or running machines depend on the scenario."""
    exercises = (await exercises_using(session, scenario.id)).get(scenario.id, [])
    live = [e for e in exercises if e["status"] != DrillStatus.SCHEDULED.value]
    if live:
        raise ScenarioInUseError(f"{scenario.title} is in use by {_names(live)}. Stop it first.")
    running = (
        await session.execute(
            select(models.Run.id)
            .where(
                models.Run.scenario_id == scenario.id,
                models.Run.status.in_([models.RunStatus.PENDING, models.RunStatus.RUNNING]),
            )
            .limit(1)
        )
    ).first()
    if running:
        raise ScenarioInUseError(
            f"Machines of {scenario.title} are still running. "
            "Stop the exercise they belong to, or clean up its range, first."
        )


async def require_unused(session: AsyncSession, scenario: models.Scenario) -> None:
    """Refuse to uninstall while any exercise, live or scheduled, depends on the scenario."""
    await require_not_running(session, scenario)
    scheduled = (await exercises_using(session, scenario.id)).get(scenario.id, [])
    if scheduled:
        raise ScenarioInUseError(
            f"{scenario.title} is needed by {_names(scheduled)}. "
            "Cancel or delete what is scheduled first."
        )
