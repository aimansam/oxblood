"""Competition teams, rounds and the scoreboard.

A drill can have several named teams. Which side (red or blue) a team plays is decided per
round, so a two-round "swap" competition lets every team attack once and defend once. Points
are an append-only ledger (``drill_score_events``); team and player scores are sums over it.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.db.models_drill import (
    Drill,
    DrillParticipant,
    DrillRound,
    DrillScoreEvent,
    DrillStatus,
    DrillTeam,
)
from app.services.account_cleanup import final_roster

# Default team names and colors; enough for the largest drill we expect.
TEAM_PALETTE = [
    ("Alpha", "#e5484d"),
    ("Bravo", "#3e63dd"),
    ("Charlie", "#30a46c"),
    ("Delta", "#f5a524"),
    ("Echo", "#8e4ec6"),
    ("Foxtrot", "#12a594"),
]
MAX_TEAMS = len(TEAM_PALETTE)
MAX_TEAM_NAME = 40
SIDES = ("red", "blue")
# What a referee records by hand, and may undo. Other points come from the submission flow.
MANUAL_KINDS = {"award", "penalty", "report", "detection"}
#: What can be taken back: those, and a service loss the server got wrong.
UNDOABLE_KINDS = MANUAL_KINDS | {"service"}
KINDS = {"flag", "answer", "fix", "service", "first_blood", "objective", "undo"} | MANUAL_KINDS
#: More than any exercise needs, and far from what a total can hold.
MAX_POINTS = 10_000


class TeamError(ValueError):
    """A request that cannot be honored (wrong state, unknown team, ...)."""


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


# --- teams ------------------------------------------------------------------


async def list_teams(db: AsyncSession, drill_id: int) -> list[DrillTeam]:
    rows = await db.execute(
        select(DrillTeam).where(DrillTeam.drill_id == drill_id).order_by(DrillTeam.position)
    )
    return list(rows.scalars().all())


async def ensure_teams(db: AsyncSession, drill_id: int, count: int = 4) -> list[DrillTeam]:
    """Create teams up to ``count`` (idempotent: existing teams are kept)."""
    if not 2 <= count <= MAX_TEAMS:
        raise TeamError(f"A drill needs between 2 and {MAX_TEAMS} teams.")
    teams = await list_teams(db, drill_id)
    taken = {t.position for t in teams}
    for position in range(1, count + 1):
        if position in taken:
            continue
        name, color = TEAM_PALETTE[position - 1]
        db.add(DrillTeam(drill_id=drill_id, name=name, color=color, position=position))
    await db.flush()
    teams = await list_teams(db, drill_id)
    from app.services.matches import pair_matches  # local: matches imports the drill models too

    pair_matches(teams)
    await db.commit()
    return teams


async def get_team(db: AsyncSession, drill_id: int, team_id: int) -> DrillTeam:
    team = await db.get(DrillTeam, team_id)
    if team is None or team.drill_id != drill_id:
        raise TeamError("Team not found in this drill.")
    return team


async def remove_teams(db: AsyncSession, drill_id: int) -> None:
    """Undo a team competition before it starts: players stay enrolled, on the side they had."""
    if any(r.status != "pending" for r in await list_rounds(db, drill_id)):
        raise TeamError("Teams cannot be removed once a round has started.")
    await db.execute(
        update(DrillParticipant)
        .where(DrillParticipant.drill_id == drill_id)
        .values(drill_team_id=None, positions=[])
    )
    await db.execute(delete(DrillRound).where(DrillRound.drill_id == drill_id))
    await db.execute(delete(DrillTeam).where(DrillTeam.drill_id == drill_id))


async def update_team(
    db: AsyncSession, drill_id: int, team_id: int, *, name: str | None, color: str | None
) -> DrillTeam:
    team = await get_team(db, drill_id, team_id)
    if name is not None:
        cleaned = " ".join(name.split())
        if not cleaned:
            raise TeamError("A team needs a name.")
        if len(cleaned) > MAX_TEAM_NAME:
            raise TeamError(f"A team name can have at most {MAX_TEAM_NAME} characters.")
        # Pasted names find their team whatever the capitals, so two such names would be mixed up.
        others = [t.name for t in await list_teams(db, drill_id) if t.id != team_id]
        if cleaned.casefold() in {other.casefold() for other in others}:
            raise TeamError("Another team already has that name.")
        team.name = cleaned
    if color is not None:
        team.color = color.strip() or None
    await db.commit()
    return team


async def assign_member(
    db: AsyncSession, drill_id: int, user_id: int, team_id: int | None
) -> DrillParticipant:
    """Put an enrolled player in a team (or take them out with ``team_id=None``)."""
    if team_id is not None:
        await get_team(db, drill_id, team_id)
    row = await db.execute(
        select(DrillParticipant).where(
            DrillParticipant.drill_id == drill_id, DrillParticipant.user_id == user_id
        )
    )
    participant = row.scalar_one_or_none()
    if participant is None or participant.status in {"removed", "left"}:
        raise TeamError("That player is not enrolled in this drill.")
    previous = participant.drill_team_id
    participant.drill_team_id = team_id
    await db.flush()
    for tid in {previous, team_id} - {None}:
        team = await db.get(DrillTeam, tid)
        if team is not None and await team_captain(db, team) is None:
            await elect_captain(db, team)
    await db.commit()
    return participant


async def _active_member_ids(db: AsyncSession, team: DrillTeam) -> list[int]:
    rows = await db.execute(
        select(DrillParticipant.user_id)
        .where(
            DrillParticipant.drill_id == team.drill_id,
            DrillParticipant.drill_team_id == team.id,
            DrillParticipant.status.notin_(["removed", "left"]),
        )
        .order_by(DrillParticipant.user_id)
    )
    return list(rows.scalars().all())


async def team_captain(db: AsyncSession, team: DrillTeam) -> int | None:
    """The captain, only while they are still an active member (a stale one counts as none)."""
    if team.captain_user_id is None:
        return None
    return (
        team.captain_user_id if team.captain_user_id in await _active_member_ids(db, team) else None
    )


async def elect_captain(db: AsyncSession, team: DrillTeam) -> int | None:
    """Make the lowest-numbered active member captain, or clear it when the team is empty."""
    members = await _active_member_ids(db, team)
    team.captain_user_id = members[0] if members else None
    return team.captain_user_id


async def set_captain(db: AsyncSession, drill_id: int, team_id: int, user_id: int) -> DrillTeam:
    team = await get_team(db, drill_id, team_id)
    if user_id not in await _active_member_ids(db, team):
        raise TeamError("The captain must be a member of the team.")
    team.captain_user_id = user_id
    await db.commit()
    return team


async def members_by_team(db: AsyncSession, drill_id: int) -> dict[int, list[dict[str, Any]]]:
    rows = await db.execute(
        select(DrillParticipant, User.sub)
        .join(User, User.id == DrillParticipant.user_id)
        .where(
            DrillParticipant.drill_id == drill_id,
            DrillParticipant.drill_team_id.is_not(None),
            DrillParticipant.status.notin_(["removed", "left"]),
        )
        .order_by(User.sub)
    )
    out: dict[int, list[dict[str, Any]]] = {}
    for participant, sub in rows.all():
        if participant.drill_team_id is None:
            continue
        out.setdefault(participant.drill_team_id, []).append(
            {
                "user_id": participant.user_id,
                "sub": sub,
                "positions": participant.positions or [],
            }
        )
    return out


# --- rounds -----------------------------------------------------------------


def plan_assignments(team_ids: list[int], round_number: int) -> dict[str, dict[str, str]]:
    """Which side each team plays. The first half of the teams is red in odd rounds."""
    if len(team_ids) < 2 or len(team_ids) % 2:
        raise TeamError("A swap competition needs an even number of teams (2, 4 or 6).")
    half = len(team_ids) // 2
    first, second = ("red", "blue") if round_number % 2 else ("blue", "red")
    return {str(tid): {"side": first if i < half else second} for i, tid in enumerate(team_ids)}


async def list_rounds(db: AsyncSession, drill_id: int) -> list[DrillRound]:
    rows = await db.execute(
        select(DrillRound).where(DrillRound.drill_id == drill_id).order_by(DrillRound.number)
    )
    return list(rows.scalars().all())


async def plan_rounds(db: AsyncSession, drill_id: int, rounds: int = 2) -> list[DrillRound]:
    """(Re)create the schedule. Refused once any round has started."""
    if not 1 <= rounds <= 6:
        raise TeamError("Plan between 1 and 6 rounds.")
    existing = await list_rounds(db, drill_id)
    if any(r.status != "pending" for r in existing):
        raise TeamError("Rounds cannot be re-planned after one has started.")
    teams = await list_teams(db, drill_id)
    team_ids = [t.id for t in teams]
    for old in existing:
        await db.delete(old)
    await db.flush()
    for number in range(1, rounds + 1):
        db.add(
            DrillRound(
                drill_id=drill_id,
                number=number,
                name=f"Round {number}",
                status="pending",
                assignments=plan_assignments(team_ids, number),
            )
        )
    await db.commit()
    return await list_rounds(db, drill_id)


async def ensure_rounds(db: AsyncSession, drill_id: int) -> None:
    """Give a new set of teams its schedule (two rounds, a swap), so they can score once it starts."""
    teams = await list_teams(db, drill_id)
    rounds = await list_rounds(db, drill_id)
    if len(teams) % 2 or any(r.status != "pending" for r in rounds):
        return
    playing = {str(t.id) for t in teams}
    if not rounds or any(set(r.assignments or {}) != playing for r in rounds):
        await plan_rounds(db, drill_id, len(rounds) or 2)


async def sides_now(db: AsyncSession, drill_id: int) -> dict[int, str]:
    """The side each team plays in the running round, else in the next one."""
    teams = await list_teams(db, drill_id)
    rounds = await list_rounds(db, drill_id)
    reference = next(
        (r for status in ("active", "pending") for r in rounds if r.status == status),
        rounds[-1] if rounds else None,
    )
    return {
        t.id: side_for_team(reference, t.id) or ("red" if i < len(teams) / 2 else "blue")
        for i, t in enumerate(teams)
    }


async def smallest_opponents(db: AsyncSession, drill_id: int) -> dict[str, DrillTeam]:
    """The Red team with the fewest players and the Blue team it plays, or nothing without teams."""
    teams = await list_teams(db, drill_id)
    sides = await sides_now(db, drill_id)
    members = await members_by_team(db, drill_id)

    def fewest(side: str, match: int | None = None) -> DrillTeam | None:
        pool = [t for t in teams if sides[t.id] == side]
        pool = [t for t in pool if t.match_number == match] or pool
        return min(pool, key=lambda t: len(members.get(t.id, [])), default=None)

    red = fewest("red")
    blue = fewest("blue", red.match_number if red else None)
    return {side: team for side, team in (("red", red), ("blue", blue)) if team is not None}


async def active_round(db: AsyncSession, drill_id: int) -> DrillRound | None:
    row = await db.execute(
        select(DrillRound).where(DrillRound.drill_id == drill_id, DrillRound.status == "active")
    )
    return row.scalar_one_or_none()


async def _round(db: AsyncSession, drill_id: int, number: int) -> DrillRound:
    row = await db.execute(
        select(DrillRound).where(DrillRound.drill_id == drill_id, DrillRound.number == number)
    )
    found = row.scalar_one_or_none()
    if found is None:
        raise TeamError(f"Round {number} not found.")
    return found


async def start_round(db: AsyncSession, drill_id: int, number: int) -> DrillRound:
    target = await _round(db, drill_id, number)
    if target.status != "pending":
        raise TeamError(f"Round {number} is already {target.status}.")
    if await active_round(db, drill_id) is not None:
        raise TeamError("Another round is still running. Finish it first.")
    earlier = [r for r in await list_rounds(db, drill_id) if r.number < number]
    if any(r.status != "finished" for r in earlier):
        raise TeamError("Finish the earlier rounds first.")
    now = datetime.now(UTC)
    freeze = _utc(target.freeze_at)
    if freeze is not None and freeze <= now:
        target.freeze_at = None  # planned for a moment that passed: the round would start frozen
    target.status = "active"
    target.started_at = now
    await db.commit()
    return target


async def finish_round(db: AsyncSession, drill_id: int, number: int) -> DrillRound:
    from app.services import blue_settlement

    target = await _round(db, drill_id, number)
    if target.status != "active":
        raise TeamError(f"Round {number} is not running.")
    target.status = "finished"
    target.ended_at = datetime.now(UTC)
    # Blue gets half the points for any question Red never reached this round.
    await blue_settlement.settle_round(db, drill_id=drill_id, round_id=target.id)
    await db.commit()
    return target


async def set_freeze(
    db: AsyncSession, drill_id: int, number: int, freeze_at: datetime | None
) -> DrillRound:
    target = await _round(db, drill_id, number)
    if target.status == "finished":
        raise TeamError(f"Round {number} is finished, so there is nothing to freeze.")
    target.freeze_at = _utc(freeze_at)
    await db.commit()
    return target


def side_for_team(round_: DrillRound | None, team_id: int | None) -> str | None:
    if round_ is None or team_id is None:
        return None
    entry = (round_.assignments or {}).get(str(team_id))
    return entry.get("side") if isinstance(entry, dict) else None


async def effective_side(db: AsyncSession, drill_id: int, user_id: int) -> str | None:
    """The side a player plays right now: their team's side in the running round, else None.

    ``None`` means "no competition in progress" and callers fall back to the player's
    enrolled side (``drill_participants.role``), which is how non-team drills work.
    """
    current = await active_round(db, drill_id)
    if current is None:
        return None
    row = await db.execute(
        select(DrillParticipant.drill_team_id).where(
            DrillParticipant.drill_id == drill_id, DrillParticipant.user_id == user_id
        )
    )
    return side_for_team(current, row.scalar_one_or_none())


# --- score ledger -----------------------------------------------------------


async def add_score_event(
    db: AsyncSession,
    drill_id: int,
    *,
    kind: str,
    points: int,
    reason: str = "",
    team_id: int | None = None,
    user_id: int | None = None,
    round_id: int | None = None,
    flag_id: int | None = None,
    created_by: str | None = None,
    undoes_id: int | None = None,
    commit: bool = True,
) -> DrillScoreEvent:
    if kind not in KINDS:
        raise TeamError(f"Unknown score kind {kind!r}.")
    if kind == "penalty" and points > 0:
        points = -points  # penalties always subtract, whatever sign the caller used
    event = DrillScoreEvent(
        drill_id=drill_id,
        round_id=round_id,
        team_id=team_id,
        user_id=user_id,
        kind=kind,
        points=points,
        reason=reason,
        flag_id=flag_id,
        created_by=created_by,
        undoes_id=undoes_id,
    )
    db.add(event)
    if commit:
        await db.commit()
    else:
        await db.flush()
    return event


async def undo_score_event(
    db: AsyncSession, drill_id: int, event_id: int, actor: str | None = None
) -> DrillScoreEvent:
    """Cancel a change a referee made by hand. Both rows stay in the ledger."""
    event = await db.get(DrillScoreEvent, event_id)
    if event is None or event.drill_id != drill_id:
        raise TeamError("Score change not found in this exercise.")
    # A referee may undo their own hand-made changes, and a service uptime loss Red caused.
    if event.kind not in UNDOABLE_KINDS or event.points == 0:
        raise TeamError(
            "Only points an operator gave or took by hand, or a service loss, can be undone."
        )
    try:
        return await add_score_event(
            db,
            drill_id,
            kind="undo",
            points=-event.points,
            reason=event.reason,
            team_id=event.team_id,
            round_id=event.round_id,  # so the round it was counted in is right again
            created_by=actor,
            undoes_id=event.id,
        )
    except IntegrityError as exc:
        await db.rollback()
        raise TeamError("That change was already undone.") from exc


async def count_score_events(db: AsyncSession, drill_id: int) -> int:
    count = select(func.count(DrillScoreEvent.id)).where(DrillScoreEvent.drill_id == drill_id)
    return int((await db.execute(count)).scalar() or 0)


async def list_score_events(db: AsyncSession, drill_id: int, limit: int = 200) -> list[dict]:
    """The latest changes, newest first."""
    rows = (
        await db.execute(
            select(DrillScoreEvent, User.sub)
            .outerjoin(User, User.id == DrillScoreEvent.user_id)
            .where(DrillScoreEvent.drill_id == drill_id)
            .order_by(DrillScoreEvent.id.desc())
            .limit(limit)
        )
    ).all()
    undone = {
        e.undoes_id for e, _ in rows if e.undoes_id
    }  # an undo is always newer than its change
    return [
        {
            "id": e.id,
            "round_id": e.round_id,
            "team_id": e.team_id,
            "user_id": e.user_id,
            "player": player,
            "kind": e.kind,
            "points": e.points,
            "reason": e.reason,
            "flag_id": e.flag_id,
            "created_by": e.created_by,
            "undoes_id": e.undoes_id,
            "created_at": e.created_at.isoformat() if e.created_at else None,
            "undone": e.id in undone,
            "can_undo": e.kind in UNDOABLE_KINDS and e.points != 0 and e.id not in undone,
        }
        for e, player in rows
    ]


def _visible(event: DrillScoreEvent, rounds: dict[int, DrillRound], privileged: bool) -> bool:
    """A frozen round hides events after its freeze time from the public until it finishes."""
    # ``privileged`` is also set once the exercise is over: the final points are for everybody.
    if privileged or event.round_id is None:
        return True
    round_ = rounds.get(event.round_id)
    freeze = _utc(round_.freeze_at) if round_ else None
    if round_ is None or freeze is None or round_.status == "finished":
        return True
    created = _utc(event.created_at)
    return created is None or created <= freeze


async def scoreboard(
    db: AsyncSession, drill_id: int, *, privileged: bool, now: datetime | None = None
) -> dict[str, Any]:
    """Team and player standings. ``privileged`` viewers (referees) see through any freeze."""
    now = now or datetime.now(UTC)
    drill = await db.get(Drill, drill_id)
    if drill is not None and drill.status in {DrillStatus.COMPLETED, DrillStatus.CANCELLED}:
        privileged = True
    teams = await list_teams(db, drill_id)
    rounds = await list_rounds(db, drill_id)
    rounds_by_id = {r.id: r for r in rounds}
    events = (
        (await db.execute(select(DrillScoreEvent).where(DrillScoreEvent.drill_id == drill_id)))
        .scalars()
        .all()
    )
    shown = [e for e in events if _visible(e, rounds_by_id, privileged)]
    frozen = not privileged and any(
        (freeze := _utc(r.freeze_at)) is not None and freeze <= now and r.status == "active"
        for r in rounds
    )

    members = await members_by_team(db, drill_id)
    names = {
        u.id: u.sub
        for u in (
            await db.execute(
                select(User).where(User.id.in_({e.user_id for e in shown if e.user_id}))
            )
        )
        .scalars()
        .all()
    }

    team_rows: dict[int, dict[str, Any]] = {
        t.id: {
            "team_id": t.id,
            "name": t.name,
            "color": t.color,
            "position": t.position,
            "members": len(members.get(t.id, [])),
            "total": 0,
            "by_round": {},
            "last_scored_at": None,
        }
        for t in teams
    }
    players: dict[int, dict[str, Any]] = {}
    undone = {e.undoes_id for e in shown if e.undoes_id}
    for event in shown:
        if event.team_id in team_rows:
            row = team_rows[event.team_id]
            row["total"] += event.points
            key = str(event.round_id) if event.round_id is not None else "none"
            row["by_round"][key] = row["by_round"].get(key, 0) + event.points
            if event.points > 0 and event.kind != "undo" and event.id not in undone:
                stamp = _utc(event.created_at)
                if stamp and (row["last_scored_at"] is None or stamp > row["last_scored_at"]):
                    row["last_scored_at"] = stamp
        if event.user_id:
            p = players.setdefault(
                event.user_id,
                {
                    "user_id": event.user_id,
                    "name": names.get(event.user_id),
                    "team_id": None,
                    "total": 0,
                },
            )
            p["total"] += event.points
            if event.team_id:
                p["team_id"] = event.team_id

    # Accounts destroyed after the exercise: their team keeps its size and they keep their points.
    team_ids = {t.name: t.id for t in teams}
    for row in final_roster(drill):
        team_id = team_ids.get(row["team"])
        if team_id is None:
            continue
        team_rows[team_id]["members"] += 1
        if row["points"] and not frozen:
            players[row["user_id"]] = {
                "user_id": row["user_id"],
                "name": row["username"],
                "team_id": team_id,
                "total": row["points"],
            }

    # Ties go to the team that reached its score first; teams that never scored share a place.
    ordered = sorted(
        team_rows.values(),
        key=lambda r: (-r["total"], r["last_scored_at"] or datetime.max.replace(tzinfo=UTC)),
    )
    previous: tuple[int, datetime | None] | None = None
    for place, row in enumerate(ordered, start=1):
        result = (row["total"], row["last_scored_at"])
        row["rank"] = ordered[place - 2]["rank"] if result == previous else place
        previous = result
    for row in ordered:
        row["last_scored_at"] = row["last_scored_at"].isoformat() if row["last_scored_at"] else None

    return {
        "frozen": frozen,
        "rounds": [
            {
                "id": r.id,
                "number": r.number,
                "name": r.name,
                "status": r.status,
                "freeze_at": freeze.isoformat() if (freeze := _utc(r.freeze_at)) else None,
                "assignments": r.assignments,
            }
            for r in rounds
        ],
        "teams": ordered,
        "players": sorted(players.values(), key=lambda p: -p["total"]),
    }
