"""The report of one exercise: who won, what each team and player did, and how well it played.

Nothing here writes. It reads the score ledger, the event feed, flags, objectives and flag attempts
and turns them into numbers an organiser can compare between exercises, plus plain-language
observations ("Nobody captured backup"). Times are playing time: pauses do not count.
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.db.models_drill import (
    Drill,
    DrillEvent,
    DrillFlag,
    DrillFlagSubmission,
    DrillObjective,
    DrillParticipant,
    DrillRound,
    DrillScoreEvent,
    DrillTeam,
    Submission,
)
from app.services.account_cleanup import NO_RESULT, final_roster, player_results
from app.services.activity import AUTOMATIC_OBJECTIVE, event_text
from app.services.blue_results import blue_results
from app.services.competition_flags import flag_side
from app.services.exercise_clock import PAUSED, RESUMED, pauses, playing_seconds
from app.services.exercise_results import organizations, outcome, side_totals, team_outcome
from app.services.skills import exercise_skills
from app.services.submission_service import get_drill_leaderboard
from app.services.teams import MANUAL_KINDS, scoreboard, side_for_team

# An observation is raised when an exercise or a round crosses one of these.
QUIET_SPELL_S = 15 * 60  # nothing captured for this long
LOPSIDED_RATIO = 3.0  # the top team scored this many times the bottom one
CLOSE_MARGIN = 0.05  # the winner led by less than this share of the winner's points
CARRIED_SHARE = 0.7  # one player earned this share of a team's points
MAX_NAMES = 8  # more than this in one observation is a wall of text

#: The steps of the exercise itself; building and removing its machines is not part of the story.
_LIFECYCLE = (
    "Drill started",
    PAUSED,
    RESUMED,
    "Drill completed",
    "Drill time limit reached",
    "Range reset completed",
    "Range reset failed",
)
_FEED_KINDS = (
    "flag",
    "first-blood",
    "objective",
    "milestone",
    "announcement",
    "round",
    "note",
)
#: Free play writes its captures to the timeline, where they outlive the player's account.
_CAPTURE = re.compile(r"(First blood|Flag captured): (.+) \(\+(-?\d+) pts\)")
_LEDGER_TEXT = {
    "award": "Award",
    "penalty": "Penalty",
    "report": "Report",
    "detection": "Detection",
    "objective": "Objective",
}

Played = Callable[[datetime | None, datetime | None], int | None]


@dataclass(frozen=True)
class Capture:
    flag_id: int | None
    flag: str
    who: str | None
    team_id: int | None
    round_id: int | None
    at: datetime | None
    #: Playing time since the round started, or the exercise in free play.
    after_s: int | None
    points: int  # with the bonus for being first
    first: bool


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _iso(value: datetime | None) -> str | None:
    at = _utc(value)
    return at.isoformat() if at else None


def _names(names: Sequence[str]) -> str:
    """ "a", "a and b", "a, b and 12 more"."""
    if len(names) > MAX_NAMES:
        return f"{', '.join(names[: MAX_NAMES - 1])} and {len(names) - MAX_NAMES + 1} more"
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def _person(actor: str | None) -> str | None:
    """Who made a change; the server's own jobs are nobody."""
    return None if actor and actor.startswith("system:") else actor


async def build_quality_report(db: AsyncSession, drill: Drill) -> dict[str, Any]:
    ledger = [
        (event, sub or _person(event.created_by))
        for event, sub in (
            await db.execute(
                select(DrillScoreEvent, User.sub)
                .outerjoin(User, User.id == DrillScoreEvent.user_id)
                .where(DrillScoreEvent.drill_id == drill.id)
                .order_by(DrillScoreEvent.created_at, DrillScoreEvent.id)
            )
        ).all()
    ]
    rounds = (
        (
            await db.execute(
                select(DrillRound)
                .where(DrillRound.drill_id == drill.id)
                .order_by(DrillRound.number)
            )
        )
        .scalars()
        .all()
    )
    teams = {
        t.id: t
        for t in (await db.execute(select(DrillTeam).where(DrillTeam.drill_id == drill.id)))
        .scalars()
        .all()
    }
    flags = (
        (
            await db.execute(
                select(DrillFlag)
                .where(DrillFlag.drill_id == drill.id)
                .order_by(DrillFlag.sort_order, DrillFlag.id)
            )
        )
        .scalars()
        .all()
    )
    feed = (
        (
            await db.execute(
                select(DrillEvent)
                .where(
                    DrillEvent.drill_id == drill.id,
                    or_(
                        DrillEvent.kind.in_(_FEED_KINDS),
                        and_(DrillEvent.kind == "lifecycle", DrillEvent.title.in_(_LIFECYCLE)),
                    ),
                    or_(DrillEvent.detail.is_(None), DrillEvent.detail != AUTOMATIC_OBJECTIVE),
                )
                .order_by(DrillEvent.created_at, DrillEvent.id)
            )
        )
        .scalars()
        .all()
    )
    objectives = (
        await db.execute(
            select(DrillObjective.side, DrillObjective.status, func.count(DrillObjective.id))
            .where(DrillObjective.drill_id == drill.id)
            .group_by(DrillObjective.side, DrillObjective.status)
        )
    ).all()
    paused = await pauses(db, drill.id)

    def played(start: datetime | None, end: datetime | None) -> int | None:
        return None if start is None or end is None else playing_seconds(paused, start, end)

    started, ended = _utc(drill.actual_start_at), _utc(drill.actual_end_at)
    captures = _captures(ledger, feed, flags, rounds, started, played)
    notes: list[str] = []
    round_reports = [
        _round_report(r, ledger, captures, teams, flags, started, played, notes) for r in rounds
    ]
    if not teams:
        _quiet(captures, "", notes)
    if started:
        _never_captured(flags, captures, notes)

    undone = {e.undoes_id for e, _ in ledger if e.undoes_id}
    referee: dict[str, int] = {}
    for event, _ in ledger:
        # No points: a warning the server wrote itself, about a flag that was passed on.
        if event.kind in MANUAL_KINDS and event.points and event.id not in undone:
            referee[event.kind] = referee.get(event.kind, 0) + 1
    objective_totals: dict[str, dict[str, int]] = {}
    for side, status, count in objectives:
        bucket = objective_totals.setdefault(side or "shared", {"done": 0, "total": 0})
        bucket["total"] += int(count)
        if str(status).lower() in {"done", "completed", "complete"}:
            bucket["done"] += int(count)

    board = await scoreboard(db, drill.id, privileged=True)
    players = await _players(db, drill, teams)
    scorecards = await _scorecards(db, drill, ledger, rounds, teams, captures, undone)
    places = {row["team_id"]: place for place, row in enumerate(board["teams"])}
    scorecards.sort(key=lambda row: places.get(row["team_id"], len(places)))
    if started:
        _silent_players(drill, players, rounds, teams, notes)
    _carried_teams(players, notes)

    organization = (await organizations(db, [drill.scenario_id])).get(drill.scenario_id or 0)
    return {
        "drill": {
            "id": drill.id,
            "title": drill.title,
            "status": getattr(drill.status, "value", str(drill.status)),
            "type": drill.drill_type,
            "organization": organization,
            "started_at": _iso(started),
            "ended_at": _iso(ended),
            "duration_s": played(started, ended),
            "paused_s": _paused(started, ended, played),
            "planned_minutes": drill.duration_limit_minutes,
        },
        "result": team_outcome(board["teams"]) if teams else outcome(players),
        "board": board if teams else None,
        "sides": None if teams else side_totals(players),
        "team_scorecards": scorecards,
        "players": players,
        "rounds": round_reports,
        "flags": _flag_table(flags, captures, teams, rounds),
        "blue": await blue_results(db, drill, [e for e, _ in ledger], rounds, teams),
        "moments": _moments(ledger, feed, captures, teams, rounds, undone, started, played),
        "referee_actions": referee,
        "range_resets": sum(e.title == "Range reset completed" for e in feed),
        "objectives": objective_totals,
        "observations": notes,
        "skills": await exercise_skills(db, drill, final_roster(drill)),
    }


def _paused(start: datetime | None, end: datetime | None, played: Played) -> int:
    return int((end - start).total_seconds()) - (played(start, end) or 0) if start and end else 0


def _captures(
    ledger: Sequence[tuple[DrillScoreEvent, str | None]],
    feed: Sequence[DrillEvent],
    flags: Sequence[DrillFlag],
    rounds: Sequence[DrillRound],
    started: datetime | None,
    played: Played,
) -> list[Capture]:
    """Every scored flag, oldest first: a team's from the ledger, a free player's from the feed."""
    names = {f.id: f.name for f in flags}
    ids = {f.name: f.id for f in flags}
    begun = {r.id: _utc(r.started_at) or started for r in rounds}
    bonus = {
        (e.round_id, e.team_id, e.flag_id): int(e.points)
        for e, _ in ledger
        if e.kind == "first_blood"
    }
    found: list[Capture] = []
    for event, who in ledger:
        if event.kind != "flag":
            continue
        extra = bonus.get((event.round_id, event.team_id, event.flag_id))
        at = _utc(event.created_at)
        found.append(
            Capture(
                flag_id=event.flag_id,
                flag=names.get(event.flag_id or 0) or event.reason.removeprefix("Captured "),
                who=who,
                team_id=event.team_id,
                round_id=event.round_id,
                at=at,
                after_s=played(begun.get(event.round_id or 0, started), at),
                points=int(event.points) + (extra or 0),
                first=extra is not None,
            )
        )
    for row in feed:
        scored = _CAPTURE.fullmatch(row.title) if row.kind in {"flag", "first-blood"} else None
        if scored is None:
            continue
        at = _utc(row.created_at)
        found.append(
            Capture(
                flag_id=ids.get(scored[2]),
                flag=scored[2],
                who=row.actor,
                team_id=None,
                round_id=None,
                at=at,
                after_s=played(started, at),
                points=int(scored[3]),
                first=row.kind == "first-blood",
            )
        )
    return sorted(found, key=lambda c: c.at or datetime.max.replace(tzinfo=UTC))


def _round_report(
    round_: DrillRound,
    ledger: Sequence[tuple[DrillScoreEvent, str | None]],
    captures: Sequence[Capture],
    teams: dict[int, DrillTeam],
    flags: Sequence[DrillFlag],
    drill_start: datetime | None,
    played: Played,
    notes: list[str],
) -> dict[str, Any]:
    started = _utc(round_.started_at) or (None if round_.status == "pending" else drill_start)
    mine = [c for c in captures if c.round_id == round_.id]
    points: dict[int, int] = {}
    for event, _ in ledger:
        if event.round_id == round_.id and event.team_id is not None:
            points[event.team_id] = points.get(event.team_id, 0) + int(event.points)
    team_rows: list[dict[str, Any]] = []
    for team_id, total in sorted(points.items(), key=lambda item: (-item[1], item[0])):
        own = [c for c in mine if c.team_id == team_id]
        team_rows.append(
            {
                "team_id": team_id,
                "name": teams[team_id].name if team_id in teams else f"Team {team_id}",
                "side": side_for_team(round_, team_id),
                "points": total,
                "flags": len(own),
                "first_capture_s": min(
                    (c.after_s for c in own if c.after_s is not None), default=None
                ),
            }
        )
    flag_rows = []
    for flag in flags:
        hits = [c for c in mine if c.flag_id == flag.id]
        elapsed = [c.after_s for c in hits if c.after_s is not None]
        flag_rows.append(
            {
                "flag_id": flag.id,
                "name": flag.name,
                "captured_by": len({c.team_id for c in hits}),
                "first_s": min(elapsed) if elapsed else None,
                "median_s": int(statistics.median(elapsed)) if elapsed else None,
            }
        )

    if started is None:
        notes.append(f"{round_.name} was not played.")
    longest_quiet = _quiet(mine, f"{round_.name}: ", notes)
    totals = [row["points"] for row in team_rows]
    margin = None
    if len(totals) >= 2 and totals[0] > 0:
        margin = round((totals[0] - totals[1]) / totals[0], 3)
        if totals[0] == totals[1]:
            level = [row["name"] for row in team_rows if row["points"] == totals[0]]
            notes.append(f"{round_.name}: {_names(level)} finished level.")
        elif margin < CLOSE_MARGIN:
            notes.append(f"{round_.name}: a close finish, the winner led by {margin:.0%}.")
    if len(totals) >= 2 and totals[-1] > 0 and totals[0] / totals[-1] >= LOPSIDED_RATIO:
        notes.append(
            f"{round_.name}: lopsided, the top team scored {totals[0] / totals[-1]:.1f} times as much as the bottom team."
        )
    return {
        "number": round_.number,
        "name": round_.name,
        "status": round_.status,
        "duration_s": played(started, _utc(round_.ended_at)),
        "time_to_first_capture_s": mine[0].after_s if mine else None,
        "longest_quiet_s": longest_quiet,
        "score_margin": margin,
        "teams": team_rows,
        "flags": flag_rows,
        "never_captured": [r["name"] for r in flag_rows if not r["captured_by"]] if points else [],
    }


def _quiet(captures: Sequence[Capture], where: str, notes: list[str]) -> int | None:
    """The longest playing time without a capture, up to the last one."""
    times = [0, *(c.after_s for c in captures if c.after_s is not None)]
    if len(times) < 2:
        return None
    longest = max(b - a for a, b in zip(times, times[1:], strict=False))
    if longest >= QUIET_SPELL_S:
        text = (
            f"{where}{longest // 60} minutes passed without a capture. Players may have been stuck."
        )
        notes.append(text)
    return longest


def _never_captured(
    flags: Sequence[DrillFlag], captures: Sequence[Capture], notes: list[str]
) -> None:
    taken = {c.flag for c in captures}
    never = [f.name for f in flags if f.name not in taken]
    if not never:
        return
    if len(never) == len(flags):
        notes.append("Nobody captured a flag.")
        return
    which = _names(never) if len(never) <= MAX_NAMES else f"{len(never)} of the {len(flags)} flags"
    notes.append(f"Nobody captured {which}. They may be too hard or unreachable.")


def _silent_players(
    drill: Drill,
    players: Sequence[dict[str, Any]],
    rounds: Sequence[DrillRound],
    teams: dict[int, DrillTeam],
    notes: list[str],
) -> None:
    """Players who never tried a flag, though they could have."""
    unknown = {row["username"] for row in final_roster(drill) if not row["attempts_known"]}
    # Only the captain submits for Blue, so silence says nothing about a team that never attacked.
    attacked = {
        team.name
        for tid, team in teams.items()
        if any(r.started_at and side_for_team(r, tid) == "red" for r in rounds)
    }
    silent = [
        p["user"]
        for p in players
        if not p["submitted_anything"]
        and not p["points"]
        and p["user"] not in unknown
        and (not teams or p["team"] in attacked)
    ]
    if silent:
        notes.append(
            f"{len(silent)} player{'' if len(silent) == 1 else 's'} never submitted anything: "
            f"{_names(silent)}."
        )


def _carried_teams(players: Sequence[dict[str, Any]], notes: list[str]) -> None:
    for team in sorted({p["team"] for p in players if p["team"]}):
        members = [p for p in players if p["team"] == team]
        total = sum(p["points"] for p in members)
        if len(members) > 1 and total > 0 and members[0]["points"] / total >= CARRIED_SHARE:
            notes.append(
                f"Team {team}: {members[0]['user']} earned {members[0]['points'] / total:.0%} of the points."
            )


def _flag_table(
    flags: Sequence[DrillFlag],
    captures: Sequence[Capture],
    teams: dict[int, DrillTeam],
    rounds: Sequence[DrillRound],
) -> list[dict[str, Any]]:
    numbers = {r.id: r.number for r in rounds}
    return [
        {
            "flag_id": flag.id,
            "name": flag.name,
            "side": flag_side(flag),
            "points": flag.points,
            "captures": [
                {
                    "who": c.who,
                    "team": teams[c.team_id].name if c.team_id in teams else None,
                    "round": numbers.get(c.round_id or 0),
                    "after_s": c.after_s,
                    "first": c.first,
                }
                for c in captures
                if c.flag == flag.name
            ],
        }
        for flag in flags
    ]


def _moments(
    ledger: Sequence[tuple[DrillScoreEvent, str | None]],
    feed: Sequence[DrillEvent],
    captures: Sequence[Capture],
    teams: dict[int, DrillTeam],
    rounds: Sequence[DrillRound],
    undone: set[int],
    started: datetime | None,
    played: Played,
) -> list[dict[str, Any]]:
    """What happened, oldest first: captures, referee changes, rounds, objectives and announcements."""
    by_id = {r.id: r for r in rounds}
    moments: list[tuple[datetime | None, dict[str, Any]]] = []

    def add(at: datetime | None, kind: str, text: str, **more: Any) -> None:
        moments.append(
            (
                at,
                {
                    "at": _iso(at),
                    "played_s": played(started, at) if at and started and at >= started else None,
                    "kind": kind,
                    "text": text,
                    "detail": None,
                    "who": None,
                    "team": None,
                    "side": None,
                    "points": None,
                    "first": False,
                    **more,
                },
            )
        )

    def place(team_id: int | None, round_id: int | None) -> dict[str, Any]:
        return {
            "team": teams[team_id].name if team_id in teams else None,
            "side": side_for_team(by_id.get(round_id or 0), team_id),
        }

    for c in captures:
        add(
            c.at,
            "flag",
            f"Captured {c.flag}",
            who=c.who,
            points=c.points,
            first=c.first,
            **place(c.team_id, c.round_id),
        )
    for event, who in ledger:
        if event.kind not in _LEDGER_TEXT or event.id in undone:
            continue
        text = f"{_LEDGER_TEXT[event.kind]}: {event.reason}" if event.points else event.reason
        where = place(event.team_id, event.round_id)
        points = event.points or None
        add(_utc(event.created_at), "referee", text, who=who, points=points, **where)
    for row in feed:
        if row.kind in {"flag", "first-blood"} and _CAPTURE.fullmatch(row.title):
            continue
        more = {"who": None if row.actor == "system" else row.actor, "side": row.side}
        add(_utc(row.created_at), row.kind, event_text(row), detail=row.detail, **more)
    moments.sort(key=lambda m: m[0] or datetime.max.replace(tzinfo=UTC))
    return [moment for _, moment in moments]


def _rate(correct: int, wrong: int) -> float | None:
    total = correct + wrong
    return round(correct / total, 2) if total else None


async def _scorecards(
    db: AsyncSession,
    drill: Drill,
    ledger: Sequence[tuple[DrillScoreEvent, str | None]],
    rounds: Sequence[DrillRound],
    teams: dict[int, DrillTeam],
    captures: Sequence[Capture],
    undone: set[int],
) -> list[dict[str, Any]]:
    """Per team: points by side, accuracy and speed to capture."""
    tries = {tid: {"correct": 0, "wrong": 0} for tid in teams}
    for team_id, is_correct, count in await db.execute(
        select(
            Submission.team_id,
            DrillFlagSubmission.is_correct,
            func.count(DrillFlagSubmission.id),
        )
        .join(Submission, Submission.id == DrillFlagSubmission.submission_id)
        .where(Submission.drill_id == drill.id)
        .group_by(Submission.team_id, DrillFlagSubmission.is_correct)
    ):
        if team_id in tries:
            tries[team_id]["correct" if is_correct else "wrong"] += int(count)
    ids = {team.name: tid for tid, team in teams.items()}
    for gone in final_roster(drill):  # accounts destroyed after the exercise, with their attempts
        if gone["team"] in ids:
            tries[ids[gone["team"]]]["correct"] += gone["correct"]
            tries[ids[gone["team"]]]["wrong"] += gone["wrong"]

    by_id = {r.id: r for r in rounds}
    rows = []
    for tid, team in teams.items():
        own = [e for e, _ in ledger if e.team_id == tid]
        by_side = {"red": 0, "blue": 0}
        for event in own:
            side = side_for_team(by_id.get(event.round_id or 0), tid)
            if side in by_side:
                by_side[side] += int(event.points)

        def times(*kinds: str, own: Iterable[DrillScoreEvent] = own) -> int:
            return sum(e.kind in kinds and e.id not in undone for e in own)

        speeds = [c.after_s for c in captures if c.team_id == tid and c.after_s is not None]
        rows.append(
            {
                "team_id": tid,
                "name": team.name,
                "red_points": by_side["red"],
                "blue_points": by_side["blue"],
                "flags": times("flag"),
                "first_bloods": times("first_blood"),
                "detections": times("detection"),
                "penalties": times("penalty"),
                "wrong_attempts": tries[tid]["wrong"],
                "accuracy": _rate(tries[tid]["correct"], tries[tid]["wrong"]),
                "median_capture_s": int(statistics.median(speeds)) if speeds else None,
            }
        )
    return rows


async def _players(
    db: AsyncSession, drill: Drill, teams: dict[int, DrillTeam]
) -> list[dict[str, Any]]:
    """Everyone who took part, best first, also players whose accounts are gone.

    Free play ranks them as the scoreboard does. In a competition teams are ranked; a player's side
    changes with the round there, so it is left out.
    """
    people = (
        await db.execute(
            select(
                DrillParticipant.user_id,
                DrillParticipant.drill_team_id,
                DrillParticipant.role,
                DrillParticipant.status,
                User.sub,
            )
            .join(User, User.id == DrillParticipant.user_id)
            .where(DrillParticipant.drill_id == drill.id)
        )
    ).all()
    results = await player_results(db, drill.id)
    entries = [
        (user_id, name, teams[team_id].name if team_id in teams else None, side, row)
        for user_id, team_id, side, status, name in people
        if (row := results.get(user_id, NO_RESULT))["points"]
        or row["flags"]
        or str(status or "").lower() not in {"removed", "left"}
    ]
    entries += [
        (row["user_id"], row["username"], row["team"], row["side"], row)
        for row in final_roster(drill)
    ]
    places: dict[int, tuple[int, int]] = {}
    if not teams:
        board = await get_drill_leaderboard(db, drill.id, limit=100_000, everyone=True)
        places = {row["user_id"]: (at, row["rank"]) for at, row in enumerate(board)}
    last = (len(places), len(places) + 1)
    entries.sort(key=lambda e: (places.get(e[0], last)[0], -e[4]["points"], e[1]))
    return [
        {
            "rank": None if teams else places.get(user_id, last)[1],
            "user": name,
            "team": team,
            "side": side if not teams and side in {"red", "blue"} else None,
            "points": r["points"],
            "flags": r["flags"],
            "first_bloods": r["first_bloods"],
            "wrong_attempts": r["wrong"],
            "accuracy": _rate(r["correct"], r["wrong"]),
            "submitted_anything": r["correct"] + r["wrong"] > 0,
        }
        for user_id, name, team, side, r in entries
    ]
