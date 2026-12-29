"""How long an exercise has been played, and whether it takes points right now.

Pauses do not count. They are read from the timeline ("Drill paused" / "Drill resumed"), which is
written together with the status, so the clock on screen and the time limit can never disagree.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models_drill import Drill, DrillEvent, DrillStatus

PAUSED = "Drill paused"
RESUMED = "Drill resumed"

#: From and until; no end yet while the exercise is paused.
Pause = tuple[datetime, datetime | None]

_CLOSED = {
    DrillStatus.SCHEDULED: "The exercise has not started yet, so nothing scores.",
    DrillStatus.PAUSED: "The exercise is paused. Send it again once it resumes.",
}
_OVER = "The exercise is over, so nothing scores any more."


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


async def played_seconds(db: AsyncSession, drill: Drill, now: datetime | None = None) -> int | None:
    """Seconds played so far (or in total, once it ended), without the pauses. None: never started."""
    if drill.actual_start_at is None:
        return None
    end = drill.actual_end_at or now or datetime.now(UTC)
    return await seconds_between(db, drill.id, drill.actual_start_at, end)


async def seconds_between(db: AsyncSession, drill_id: int, start: datetime, end: datetime) -> int:
    """Seconds from ``start`` to ``end`` in which the exercise was not paused."""
    return playing_seconds(await pauses(db, drill_id), start, end)


async def pauses(db: AsyncSession, drill_id: int) -> list[Pause]:
    """When the exercise stood still, oldest first. The last pause may still be open."""
    rows = await db.execute(
        select(DrillEvent.title, DrillEvent.created_at)
        .where(
            DrillEvent.drill_id == drill_id,
            DrillEvent.kind == "lifecycle",
            DrillEvent.title.in_((PAUSED, RESUMED)),
        )
        .order_by(DrillEvent.created_at, DrillEvent.id)
    )
    found: list[Pause] = []
    since: datetime | None = None
    for title, at in rows.all():
        if title == PAUSED:
            since = since or _utc(at)
        elif since is not None:
            found.append((since, _utc(at)))
            since = None
    if since is not None:
        found.append((since, None))
    return found


def playing_seconds(paused: list[Pause], start: datetime, end: datetime) -> int:
    """Seconds from ``start`` to ``end`` without what falls in one of the pauses."""
    start, end = _utc(start), _utc(end)
    lost = sum(
        (max(timedelta(), min(end, till or end) - max(start, since)) for since, till in paused),
        timedelta(),
    )
    return max(0, int((end - start - lost).total_seconds()))


async def time_is_up(db: AsyncSession, drill: Drill, now: datetime | None = None) -> bool:
    """Whether a running exercise has used its time limit."""
    if drill.status != DrillStatus.ACTIVE or not drill.duration_limit_minutes:
        return False
    if drill.actual_start_at is None:
        return False
    limit = timedelta(minutes=drill.duration_limit_minutes)
    now = now or datetime.now(UTC)
    if now - _utc(drill.actual_start_at) < limit:
        return False  # not even with the pauses counted, so there is nothing to look up
    played = await played_seconds(db, drill, now)
    return played is not None and played >= limit.total_seconds()


async def exercise_clock(db: AsyncSession, drill: Drill) -> dict | None:
    """The clock as the live range shows it. ``running`` says whether it is ticking."""
    played = await played_seconds(db, drill)
    if played is None:
        return None
    limit = drill.duration_limit_minutes
    return {
        "played_seconds": played,
        "limit_seconds": limit * 60 if limit else None,
        "running": drill.status == DrillStatus.ACTIVE,
    }


async def require_live(db: AsyncSession, drill: Drill) -> None:
    """Points are only for a running exercise: refuse before the start, in a pause and after the end."""
    if drill.status != DrillStatus.ACTIVE:
        raise HTTPException(status_code=409, detail=_CLOSED.get(drill.status, _OVER))
    if await time_is_up(db, drill):
        raise HTTPException(status_code=409, detail=_OVER)
