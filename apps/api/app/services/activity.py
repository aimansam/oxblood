"""What happened lately across all exercises, in words an operator uses."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models_drill import Drill, DrillEvent

#: Steps in between: the line before or after them already says it.
HIDDEN = (
    "Provisioning queued",
    "Provisioning retry started",
    "Range validation started",
    "Provisioned VMs cleanup started",
    "Range reset started",
)
#: Written next to the flag capture that completed the objective.
AUTOMATIC_OBJECTIVE = "Completed automatically from a correct flag capture."

TEXT = {
    "Drill started": "Exercise started",
    "Drill paused": "Exercise paused",
    "Drill resumed": "Exercise resumed",
    "Drill completed": "Exercise finished",
    "Drill time limit reached": "Time limit reached, exercise finished",
    "Range preparation cancelled": "Exercise cancelled before it started",
    "Provisioning started": "Range preparation started",
    "Provisioning completed": "Range is ready",
    "Provisioning failed": "Range could not be built",
    "Range validation needs attention": "Some range checks failed",
    "Provisioned VMs cleaned up": "Range machines removed",
    "Provisioned VMs cleanup failed": "Range machines could not be removed",
    "Range reset completed": "Range reset",
    "Range reset failed": "Range could not be reset",
    "Participant removed from roster": "Player removed",
    "Temporary accounts destroyed": "Temporary player accounts removed",
}
#: What went wrong is worth a second line; other details are for the live range's own feed.
FAILURES = {
    "Provisioning failed",
    "Range validation needs attention",
    "Provisioned VMs cleanup failed",
    "Range reset failed",
}
_ENROLLED = re.compile(r"(Red|Blue) participant (created and )?enrolled")
#: Far more than are shown, so a roster of hundreds still folds into one line with older news below it.
_SCAN = 1000


async def recent_activity(db: AsyncSession, limit: int) -> list[dict[str, Any]]:
    """Newest first. Players added one after another, and repeats of the same step, become one line."""
    rows = await db.execute(
        select(
            DrillEvent.id,
            DrillEvent.kind,
            DrillEvent.title,
            DrillEvent.detail,
            DrillEvent.actor,
            DrillEvent.created_at,
            Drill.id.label("drill_id"),
            Drill.title.label("drill_title"),
        )
        .join(Drill, Drill.id == DrillEvent.drill_id)
        .where(
            Drill.deleted_at.is_(None),
            DrillEvent.title.not_in(HIDDEN),
            or_(DrillEvent.detail.is_(None), DrillEvent.detail != AUTOMATIC_OBJECTIVE),
        )
        .order_by(DrillEvent.id.desc())
        .limit(_SCAN)
    )
    lines: list[dict[str, Any]] = []
    previous: tuple[int, str, str | None] | None = None
    players = 0
    for row in rows:
        enrolled = row.kind == "roster" and _ENROLLED.fullmatch(row.title) is not None
        actor = None if row.actor == "system" else row.actor
        same = (row.drill_id, "enrolled" if enrolled else row.title, actor)
        if same == previous and (enrolled or row.kind == "lifecycle"):
            if enrolled:
                players += 1
                lines[-1]["text"] = f"{players} players added"
            continue
        if len(lines) == limit:
            break
        previous, players = same, 1
        lines.append(_line(row, "1 player added" if enrolled else event_text(row), actor))
    return lines


def event_text(row: Any) -> str:
    """One timeline event in words an operator uses."""
    if row.kind == "note":
        return f"Note: {row.title}"
    return TEXT.get(row.title, row.title)


def _line(row: Any, text: str, actor: str | None) -> dict[str, Any]:
    at: datetime | None = row.created_at
    return {
        "id": row.id,
        "at": at.isoformat() if at else None,
        "drill_id": row.drill_id,
        "drill_title": row.drill_title,
        "text": text,
        "problem": row.detail if row.title in FAILURES else None,
        "actor": actor,
    }
