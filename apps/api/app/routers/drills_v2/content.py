"""Objective, flag and scenario endpoints."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role, TokenData, current_token, require_role
from app.db import models as catalog_models
from app.db.models_drill import DrillObjective
from app.db.session import get_session
from app.services.competition_flags import flag_side, objective_progress
from app.services.drill_service import (
    create_drill_flag,
    create_drill_objective,
    delete_drill_flag,
    get_drill,
    link_scenario,
    list_drill_flags,
    list_drill_objectives,
    list_drill_scenarios,
    record_drill_event,
    set_objective_status,
)

from .access import _player_side, _require_viewer
from .schemas import ObjectiveCreate, ScenarioLink

router = APIRouter()
_OPERATORS = (Role.ADMIN, Role.LEADER)
log = logging.getLogger("app.routers.drills_v2")


# ============================================================================
# Objectives
# ============================================================================


Progress = dict[int, tuple[int, int]]


async def player_objectives(
    db: AsyncSession, drill_id: int, side: str, sub: str
) -> tuple[list[DrillObjective], Progress]:
    """The objectives of a player's own side, and the flags captured of each."""
    objectives = await list_drill_objectives(db, drill_id)
    own = [o for o in objectives if not o.side or o.side.lower() == side]
    return own, await objective_progress(db, drill_id, sub)


def objective_done(objective: DrillObjective, progress: Progress) -> bool:
    """All its flags are captured. One without flags is done when a referee says so."""
    captured, total = progress.get(objective.id, (0, 0))
    return captured == total if total else objective.status == "completed"


@router.get("/{drill_id}/objectives")
async def get_objectives(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    """The objectives of a drill. Players get their own side's, with how far they are."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(db, drill_id, token)
    side = await _player_side(db, drill_id, token)
    if side is not None and token is not None:
        objectives, progress = await player_objectives(db, drill_id, side, token.sub)
    else:
        objectives, progress = await list_drill_objectives(db, drill_id), {}

    return {
        "side": side,
        "objectives": [
            {
                "id": o.id,
                "title": o.title,
                "description": o.description,
                "points": o.points,
                "side": o.side,
                "status": getattr(o, "status", "pending") or "pending",
                "sort_order": o.sort_order,
                "flags_captured": progress.get(o.id, (0, 0))[0],
                "flags_total": progress.get(o.id, (0, 0))[1],
                "done": objective_done(o, progress),
            }
            for o in objectives
        ],
    }


@router.post("/{drill_id}/objectives")
async def post_objective(
    drill_id: int,
    data: ObjectiveCreate,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """Create a drill objective."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    try:
        objective = await create_drill_objective(
            db, drill_id, data.title, data.description, data.points, data.side, data.sort_order
        )
        return {"message": "Objective created", "objective_id": objective.id}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# ============================================================================
# Flags (Drill-native; values never returned by list)
# ============================================================================


class FlagCreate(BaseModel):
    value: str
    name: str = "flag"
    points: int = 100
    objective_id: int | None = None
    decay_window_seconds: int = 1800
    sort_order: int = 0


@router.get("/{drill_id}/flags")
async def get_flags(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    """List flags for a drill (metadata only — values are secret)."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(db, drill_id, token)
    side = await _player_side(db, drill_id, token)
    flags = [
        f
        for f in await list_drill_flags(db, drill_id)
        if side is None or flag_side(f) in {None, side}
    ]
    return {
        "flags": [
            {
                "id": f.id,
                "name": f.name,
                "points": f.points,
                "objective_id": f.objective_id,
                "sort_order": f.sort_order,
            }
            for f in flags
        ]
    }


@router.post("/{drill_id}/flags")
async def post_flag(
    drill_id: int,
    data: FlagCreate,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """Create a Drill-native flag."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    try:
        flag = await create_drill_flag(
            db,
            drill_id,
            data.value,
            data.name,
            data.points,
            data.objective_id,
            data.decay_window_seconds,
            data.sort_order,
        )
        return {"message": "Flag created", "flag_id": flag.id}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.delete("/{drill_id}/flags/{flag_id}")
async def remove_flag(
    drill_id: int,
    flag_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """Delete a Drill flag."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    ok = await delete_drill_flag(db, drill_id, flag_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Flag not found")
    return {"message": "Flag deleted"}


# ============================================================================
# Scenarios
# ============================================================================


@router.get("/{drill_id}/scenarios")
async def get_scenarios(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """Get all scenarios linked to a drill."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    scenarios = await list_drill_scenarios(db, drill_id)
    scenario_ids = [s.scenario_id for s in scenarios if s.scenario_id is not None]
    catalog_by_id = {}
    if scenario_ids:
        catalog_rows = (
            (
                await db.execute(
                    select(catalog_models.Scenario).where(
                        catalog_models.Scenario.id.in_(scenario_ids)
                    )
                )
            )
            .scalars()
            .all()
        )
        catalog_by_id = {row.id: row for row in catalog_rows}
    return {
        "scenarios": [
            {
                "id": s.id,
                "lab_id": s.lab_id,
                "scenario_id": s.scenario_id,
                "name": catalog_by_id[s.scenario_id].name
                if s.scenario_id in catalog_by_id
                else None,
                "title": catalog_by_id[s.scenario_id].title
                if s.scenario_id in catalog_by_id
                else None,
                "scenario_config": s.scenario_config,
                "is_active": s.is_active,
                "created_at": s.created_at.isoformat() if s.created_at else None,
            }
            for s in scenarios
        ]
    }


@router.post("/{drill_id}/scenarios")
async def post_scenario(
    drill_id: int,
    data: ScenarioLink,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """Link a lab scenario to a drill."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    try:
        scenario = await link_scenario(
            db, drill_id, data.lab_id, data.scenario_id, data.scenario_config
        )
        return {
            "message": "Scenario linked",
            "link_id": scenario.id,
            "scenario_id": scenario.scenario_id,
            "lab_id": scenario.lab_id,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# ============================================================================
# Objective status (exercise flow: pending/in-progress/completed)
# ============================================================================


class ObjectiveStatusUpdate(BaseModel):
    status: str


@router.patch("/{drill_id}/objectives/{objective_id}")
async def patch_objective_status(
    drill_id: int,
    objective_id: int,
    data: ObjectiveStatusUpdate,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """A leader marks an objective pending / in-progress / completed."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    try:
        objective = await set_objective_status(db, drill_id, objective_id, data.status)
        try:
            await record_drill_event(
                db,
                drill_id,
                "objective",
                "Objective %s: %s" % (objective.status, objective.title),
            )
        except ValueError:
            pass
        return {
            "message": "Objective updated",
            "objective_id": objective.id,
            "status": objective.status,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
