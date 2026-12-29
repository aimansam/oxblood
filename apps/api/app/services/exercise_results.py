"""Who won an exercise, for one report and for the list of all of them."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Scenario
from app.db.models_drill import (
    Drill,
    DrillParticipant,
    DrillScoreEvent,
    DrillStatus,
    DrillTeam,
    Score,
)
from app.services.account_cleanup import final_roster
from app.services.submission_service import get_drill_leaderboard
from app.services.teams import scoreboard

SIDES = ("red", "blue")
Result = dict[str, Any]


def _result(kind: str, ranked: Sequence[tuple[str, int]], *, level: bool = False) -> Result | None:
    """``ranked`` is best first. ``level``: nothing decides between the first two."""
    if not ranked or ranked[0][1] <= 0:
        return None  # nobody scored
    second = ranked[1] if len(ranked) > 1 else None
    return {
        "kind": kind,
        "winner": None if level else ranked[0][0],
        "points": ranked[0][1],
        "second": second[0] if second else None,
        "second_points": second[1] if second else None,
    }


def team_outcome(teams: Sequence[Mapping[str, Any]]) -> Result | None:
    """From the teams of a scoreboard, where equal points go to whoever reached them first."""
    level = len(teams) > 1 and teams[0]["rank"] == teams[1]["rank"]
    return _result("team", [(t["name"], t["total"]) for t in teams], level=level)


def side_totals(players: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    rows = list(players)
    return [
        {
            "side": side,
            "players": sum(p["side"] == side for p in rows),
            "points": sum(p["points"] for p in rows if p["side"] == side),
        }
        for side in SIDES
    ]


def outcome(players: Sequence[Mapping[str, Any]]) -> Result | None:
    """Free play: Red against Blue when both took part, else the best player. Best player first."""
    sides = side_totals(players)
    if all(side["players"] for side in sides):
        ranked = sorted(((s["side"], s["points"]) for s in sides), key=lambda s: -s[1])
        return _result("side", ranked, level=ranked[0][1] == ranked[1][1])
    level = len(players) > 1 and players[0]["rank"] == players[1]["rank"]
    return _result("player", [(p["user"], p["points"]) for p in players], level=level)


async def organizations(db: AsyncSession, scenario_ids: Iterable[int | None]) -> dict[int, str]:
    """The organization each scenario plays in, by scenario id; also of removed scenarios."""
    rows = await db.execute(
        select(Scenario.id, Scenario.title, Scenario.spec).where(
            Scenario.id.in_({i for i in scenario_ids if i})
        )
    )
    found = {}
    for scenario_id, title, spec in rows:
        about = spec.get("metadata") if isinstance(spec, dict) else None
        found[scenario_id] = (about.get("organization") if isinstance(about, dict) else "") or title
    return found


async def list_reports(db: AsyncSession) -> list[dict[str, Any]]:
    """Every finished exercise that was played, the latest first, with its result."""
    drills = (
        (
            await db.execute(
                select(Drill)
                .where(
                    Drill.deleted_at.is_(None),
                    Drill.status.in_([DrillStatus.COMPLETED, DrillStatus.CANCELLED]),
                    Drill.actual_start_at.is_not(None),
                )
                .order_by(func.coalesce(Drill.actual_end_at, Drill.created_at).desc(), Drill.id)
            )
        )
        .scalars()
        .all()
    )
    ids = [d.id for d in drills]
    players: dict[int, list[dict[str, Any]]] = {i: [] for i in ids}
    for drill_id, side, status, points in await db.execute(
        select(
            DrillParticipant.drill_id,
            DrillParticipant.role,
            DrillParticipant.status,
            func.coalesce(Score.total_points, 0),
        )
        .outerjoin(
            Score,
            (Score.drill_id == DrillParticipant.drill_id)
            & (Score.user_id == DrillParticipant.user_id),
        )
        .where(DrillParticipant.drill_id.in_(ids))
    ):
        if points or str(status or "").lower() not in {"removed", "left"}:
            players[drill_id].append({"side": side, "points": int(points)})
    totals: dict[int, list[tuple[str, int]]] = {}
    for drill_id, name, points in await db.execute(
        select(
            DrillTeam.drill_id,
            DrillTeam.name,
            func.coalesce(func.sum(DrillScoreEvent.points), 0),
        )
        .outerjoin(DrillScoreEvent, DrillScoreEvent.team_id == DrillTeam.id)
        .where(DrillTeam.drill_id.in_(ids))
        .group_by(DrillTeam.id)
        .order_by(func.coalesce(func.sum(DrillScoreEvent.points), 0).desc(), DrillTeam.position)
    ):
        totals.setdefault(drill_id, []).append((name, int(points)))

    places = await organizations(db, {d.scenario_id for d in drills})
    out = []
    for drill in drills:
        took_part = players[drill.id] + [
            {"side": row["side"], "points": row["score"]} for row in final_roster(drill)
        ]
        teams = totals.get(drill.id, [])
        result: Result | None
        if teams:
            if len(teams) > 1 and teams[0][1] == teams[1][1] > 0:
                # Only the time of the last points decides, which the scoreboard knows.
                result = team_outcome((await scoreboard(db, drill.id, privileged=True))["teams"])
            else:
                result = _result("team", teams)
        elif all(side["players"] for side in side_totals(took_part)):
            result = outcome(took_part)
        else:
            board = await get_drill_leaderboard(db, drill.id, limit=2, everyone=True)
            result = outcome(
                [
                    {
                        "user": row["username"] or f"User {row['user_id']}",
                        "points": row["total_points"],
                        "rank": row["rank"],
                        "side": None,
                    }
                    for row in board
                ]
            )
        out.append(
            {
                "id": drill.id,
                "title": drill.title,
                "status": getattr(drill.status, "value", str(drill.status)),
                "type": drill.drill_type,
                "organization": places.get(drill.scenario_id or 0),
                "started_at": drill.actual_start_at,
                "ended_at": drill.actual_end_at,
                "players": len(took_part),
                "result": result,
            }
        )
    return out
