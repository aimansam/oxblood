"""Timeline endpoints."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role, TokenData, current_token, require_role
from app.db.session import get_session
from app.services.activity import event_text
from app.services.drill_service import (
    get_drill,
    list_drill_events,
    record_drill_event,
)

from .access import _player_side, _require_viewer

router = APIRouter()
log = logging.getLogger("app.routers.drills_v2")


# ============================================================================
# Exercise timeline (unified per-drill event feed)
# ============================================================================


class TimelineNote(BaseModel):
    title: str
    detail: str | None = None
    side: str | None = None


@router.get("/{drill_id}/timeline")
async def get_timeline(
    drill_id: int,
    limit: int = 100,
    db: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    """The latest events of one drill, oldest first. Players do not see the other side's."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(db, drill_id, token)
    side = await _player_side(db, drill_id, token)
    events = await list_drill_events(db, drill_id, limit, side)
    return {
        "events": [
            {
                "id": e.id,
                "kind": e.kind,
                "title": e.title,
                "text": event_text(e),
                # Players: not which operator did it, nor what Proxmox answered.
                "detail": None if side and e.kind == "lifecycle" else e.detail,
                "side": e.side,
                "actor": None if side and (e.side != side or e.kind == "roster") else e.actor,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in events
        ]
    }


@router.post("/{drill_id}/timeline", dependencies=[Depends(require_role(Role.ADMIN, Role.LEADER))])
async def post_timeline_note(
    drill_id: int,
    data: TimelineNote,
    db: AsyncSession = Depends(get_session),
):
    """A leader appends an exercise note to the drill timeline."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    try:
        event = await record_drill_event(
            db,
            drill_id,
            "note",
            data.title,
            data.detail,
            data.side,
        )
        return {"message": "Note recorded", "event_id": event.id}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
