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
    start, end = _utc(start), _utc(end)
    rows = await db.execute(
        select(DrillEvent.title, DrillEvent.created_at)
        .where(
            DrillEvent.drill_id == drill_id,
            DrillEvent.created_at <= end,
            DrillEvent.kind == "lifecycle",
            DrillEvent.title.in_((PAUSED, RESUMED)),
        )
        .order_by(DrillEvent.created_at, DrillEvent.id)
    )
    paused = timedelta()
    since: datetime | None = None
    for title, at in rows.all():
        if title == PAUSED:
            since = since or max(start, _utc(at))
        elif since is not None:
            # A pause that was over before ``start`` does not count.
            paused += max(timedelta(), _utc(at) - since)
            since = None
    if since is not None:
        paused += max(timedelta(), end - since)
    return max(0, int((end - start - paused).total_seconds()))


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
