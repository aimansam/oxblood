"""Positions in a team: who leads which steps. A guide for the players; points never depend on it.

Every player has one for Red and one for Blue, because teams swap sides. The incident lead is always
the team's captain, so that one is read from the captain and not stored.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.db.models_drill import DrillParticipant
from app.services.blue_format import fixes_apply
from app.services.nice import Position, nice
from app.services.teams import SIDES, TeamError, list_teams, team_captain


def held(stored: Iterable[str] | None, *, captain: bool) -> list[Position]:
    """The positions of one player, Red first."""
    ids = set(stored or [])
    return [p for p in nice().positions.values() if (captain if p.captain else p.id in ids)]


async def set_positions(
    db: AsyncSession, drill_id: int, team_id: int, user_id: int, positions: Sequence[str]
) -> list[str]:
    catalog = nice().positions
    wrong = [p for p in positions if p not in catalog or catalog[p].captain]
    if wrong:
        raise TeamError(f"{wrong[0]!r} is not a position that can be chosen.")
    row = (
        await db.execute(
            select(DrillParticipant).where(
                DrillParticipant.drill_id == drill_id,
                DrillParticipant.user_id == user_id,
                DrillParticipant.drill_team_id == team_id,
                DrillParticipant.status.notin_(["removed", "left"]),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise TeamError("Player not found in this team.")
    row.positions = [p for p in catalog if p in positions]
    await db.commit()
    return row.positions


def _wanted(side: str, players: int, fixing: bool) -> dict[str, int]:
    """How many players of a team of this size take each position."""
    if side == "red":
        return {"external_tester": (players + 1) // 2, "internal_tester": players // 2}
    if not fixing:
        return {"log_analyst": players}
    # From three players on the captain only leads.
    return {"log_analyst": 1 if players < 3 else players - 2, "responder": 1}


def plan(
    side: str,
    members: Sequence[int],
    captain: int | None,
    chosen: Mapping[int, Sequence[str]],
    prefer: Mapping[int, str],
    *,
    fixing: bool = True,
) -> dict[int, list[str]]:
    """Positions for the members that have none on this side yet. What was chosen stays.

    ``prefer``: what a player should try next, from the exercises they played before.
    ``fixing``: False when Blue has nothing to fix, so there is no work for a responder.
    """
    if not members:
        return {}
    wanted = _wanted(side, len(members), fixing)
    order = [p.id for p in nice().positions_of(side) if not p.captain and p.id in wanted]
    if len(members) == 1:
        return {} if chosen.get(members[0]) else {members[0]: order}
    left = wanted
    for taken in chosen.values():
        for position in taken:
            left[position] = left.get(position, 0) - 1
    open_members = [m for m in members if not chosen.get(m)]
    if side == "blue":
        if len(members) > 2:
            open_members = [m for m in open_members if m != captain]
        elif captain is not None and fixing:
            prefer = {**prefer, captain: "responder"}
    given: dict[int, list[str]] = {}
    for member in sorted(open_members, key=lambda m: m != captain):
        wish = prefer.get(member)
        if wish in order and left[wish] > 0:
            given[member] = [wish]
            left[wish] -= 1
    for member in open_members:
        if member not in given:
            position = max(order, key=lambda p: left[p])  # the first of equals
            given[member] = [position]
            left[position] -= 1
    return given


async def fill_positions(
    db: AsyncSession, drill_id: int, prefer: Mapping[str, Mapping[int, str]]
) -> int:
    """Give everyone in a team who has no position one. Returns how many players got something."""
    side_of = {p.id: p.side for p in nice().positions.values()}
    changed: set[int] = set()
    teams = await list_teams(db, drill_id)
    fixing = fixes_apply(len(teams))
    for team in teams:
        rows = {
            row.user_id: row
            for row in (
                await db.execute(
                    select(DrillParticipant)
                    .join(User, User.id == DrillParticipant.user_id)
                    .where(
                        DrillParticipant.drill_id == drill_id,
                        DrillParticipant.drill_team_id == team.id,
                        DrillParticipant.status.notin_(["removed", "left"]),
                    )
                    .order_by(User.sub)
                )
            ).scalars()
        }
        captain = await team_captain(db, team)
        for side in SIDES:
            chosen = {
                uid: [p for p in row.positions or [] if side_of.get(p) == side]
                for uid, row in rows.items()
            }
            given = plan(side, list(rows), captain, chosen, prefer.get(side, {}), fixing=fixing)
            for uid, new in given.items():
                rows[uid].positions = [*(rows[uid].positions or []), *new]
                changed.add(uid)
    await db.commit()
    return len(changed)
