"""Which work skills a player showed. The proof is a flag their team, or they alone, captured.

A capture writes one credit per player of the team at that moment: the ones who worked on it and the
ones who were only in the team. There are no levels or grades, because NICE has none here: a skill is
shown by the player, shown by the team, or still open.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.db.models_drill import (
    Drill,
    DrillFix,
    DrillFlag,
    DrillObjective,
    DrillParticipant,
    DrillQuestion,
    DrillReport,
    DrillRound,
    DrillScoreEvent,
    DrillSkillCredit,
    DrillStatus,
    DrillTeam,
)
from app.services import positions as position_service
from app.services.nice import Position, nice
from app.services.teams import SIDES, _active_member_ids, side_for_team, team_captain

# Every incident report trains the same work, so its skills are fixed rather than scenario-authored.
REPORT_NICE = ["T1316", "T1332", "S0863"]
REPORT_POSITION = "incident_lead"
REPORT_STEP = "Incident report"

SHOWN, TEAM, OPEN = "shown", "team", "open"
_RANK = {SHOWN: 0, TEAM: 1, OPEN: 2}
_ENDED = {DrillStatus.COMPLETED, DrillStatus.CANCELLED}


class SkillError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


# --- writing ----------------------------------------------------------------


async def record_capture(
    db: AsyncSession,
    flag: DrillFlag,
    *,
    user_id: int,
    side: str | None = None,
    team_id: int | None = None,
    round_id: int | None = None,
) -> dict[str, Any] | None:
    """Write who has this capture to show. The caller commits.

    Returns the skills in plain words, and for a team also the question who worked on it: its members,
    with the submitter (only for Red: Blue's captain often just passes the answer on) and the players
    whose position leads this step ticked. The ticks count once somebody saves them.
    """
    if not nice().known(flag.nice):
        return None
    out: dict[str, Any] = {"skills": nice().labels(flag.nice)}
    members, worked = [user_id], {user_id}
    if team_id is not None:
        team = await db.get(DrillTeam, team_id)
        if team is None:
            return None
        members = await _active_member_ids(db, team)
        worked = {user_id} if side == "red" else set()
        if len(members) > 1:
            captain = await team_captain(db, team)
            rows = await db.execute(
                select(DrillParticipant.user_id, DrillParticipant.positions, User.sub)
                .join(User, User.id == DrillParticipant.user_id)
                .where(
                    DrillParticipant.drill_id == flag.drill_id,
                    DrillParticipant.user_id.in_(members),
                )
                .order_by(User.sub)
            )
            out["ask"] = {
                "flag_id": flag.id,
                "round_id": round_id,
                "team_id": team_id,
                "members": [
                    {
                        "user_id": uid,
                        "name": name,
                        "ticked": uid in worked
                        or any(
                            p.id == flag.position
                            for p in position_service.held(stored, captain=uid == captain)
                        ),
                    }
                    for uid, stored, name in rows
                ],
            }
    await db.execute(
        insert(DrillSkillCredit)
        .values(
            [
                {
                    "drill_id": flag.drill_id,
                    "flag_id": flag.id,
                    "round_id": round_id,
                    "team_id": team_id,
                    "user_id": uid,
                    "worked": uid in worked,
                }
                for uid in members
            ]
        )
        .on_conflict_do_nothing()
    )
    return out


async def record_question(
    db: AsyncSession,
    question: DrillQuestion,
    *,
    user_id: int,
    side: str | None = None,
    team_id: int | None = None,
    round_id: int | None = None,
) -> dict[str, Any] | None:
    """Write who has a right answer to show, the way :func:`record_capture` does for a flag.

    The proof is a question the team answered rather than a flag they took; the credit rows carry
    ``question_id`` instead of ``flag_id``. The caller commits.
    """
    if not nice().known(question.nice):
        return None
    out: dict[str, Any] = {"skills": nice().labels(question.nice)}
    members, worked = [user_id], {user_id}
    if team_id is not None:
        team = await db.get(DrillTeam, team_id)
        if team is None:
            return None
        members = await _active_member_ids(db, team)
        # Blue's captain often just passes the answer on, so nobody is ticked until somebody says so.
        worked = {user_id} if side == "red" else set()
        if len(members) > 1:
            captain = await team_captain(db, team)
            rows = await db.execute(
                select(DrillParticipant.user_id, DrillParticipant.positions, User.sub)
                .join(User, User.id == DrillParticipant.user_id)
                .where(
                    DrillParticipant.drill_id == question.drill_id,
                    DrillParticipant.user_id.in_(members),
                )
                .order_by(User.sub)
            )
            out["ask"] = {
                "question_id": question.id,
                "round_id": round_id,
                "team_id": team_id,
                "members": [
                    {
                        "user_id": uid,
                        "name": name,
                        "ticked": uid in worked
                        or any(
                            p.id == question.position
                            for p in position_service.held(stored, captain=uid == captain)
                        ),
                    }
                    for uid, stored, name in rows
                ],
            }
    await db.execute(
        insert(DrillSkillCredit)
        .values(
            [
                {
                    "drill_id": question.drill_id,
                    "question_id": question.id,
                    "round_id": round_id,
                    "team_id": team_id,
                    "user_id": uid,
                    "worked": uid in worked,
                }
                for uid in members
            ]
        )
        .on_conflict_do_nothing()
    )
    return out


async def record_fix(
    db: AsyncSession,
    fix: DrillFix,
    *,
    user_id: int,
    side: str | None = None,
    team_id: int | None = None,
    round_id: int | None = None,
) -> dict[str, Any] | None:
    """Write who has a held fix to show, the way :func:`record_question` does for an answer.

    The proof is a fix the team made hold rather than a question they answered; the credit rows
    carry ``fix_id``. The player who ran the passing check is ticked as having worked on it (the
    responder does the hands-on fixing). The caller commits.
    """
    if not nice().known(fix.nice):
        return None
    out: dict[str, Any] = {"skills": nice().labels(fix.nice)}
    members, worked = [user_id], {user_id}
    if team_id is not None:
        team = await db.get(DrillTeam, team_id)
        if team is None:
            return None
        members = await _active_member_ids(db, team)
        # The one who confirmed the fix worked it; teammates are credited to the team.
        worked = {user_id}
        if len(members) > 1:
            captain = await team_captain(db, team)
            rows = await db.execute(
                select(DrillParticipant.user_id, DrillParticipant.positions, User.sub)
                .join(User, User.id == DrillParticipant.user_id)
                .where(
                    DrillParticipant.drill_id == fix.drill_id,
                    DrillParticipant.user_id.in_(members),
                )
                .order_by(User.sub)
            )
            out["ask"] = {
                "fix_id": fix.id,
                "round_id": round_id,
                "team_id": team_id,
                "members": [
                    {
                        "user_id": uid,
                        "name": name,
                        "ticked": uid in worked
                        or any(
                            p.id == fix.position
                            for p in position_service.held(stored, captain=uid == captain)
                        ),
                    }
                    for uid, stored, name in rows
                ],
            }
    await db.execute(
        insert(DrillSkillCredit)
        .values(
            [
                {
                    "drill_id": fix.drill_id,
                    "fix_id": fix.id,
                    "round_id": round_id,
                    "team_id": team_id,
                    "user_id": uid,
                    "worked": uid in worked,
                }
                for uid in members
            ]
        )
        .on_conflict_do_nothing()
    )
    return out


async def record_report(
    db: AsyncSession,
    report: DrillReport,
    *,
    user_id: int,
    team_id: int | None = None,
    round_id: int | None = None,
) -> dict[str, Any] | None:
    """Write who has a marked incident report to show, the way a passed fix does.

    Every report trains the same skills (:data:`REPORT_NICE`), led by the incident lead. The player
    who submitted it is ticked as having worked it; teammates are credited to the team. Caller commits.
    """
    out: dict[str, Any] = {"skills": nice().labels(REPORT_NICE)}
    members, worked = [user_id], {user_id}
    if team_id is not None:
        team = await db.get(DrillTeam, team_id)
        if team is None:
            return None
        members = await _active_member_ids(db, team)
        worked = {user_id}
        if len(members) > 1:
            captain = await team_captain(db, team)
            rows = await db.execute(
                select(DrillParticipant.user_id, DrillParticipant.positions, User.sub)
                .join(User, User.id == DrillParticipant.user_id)
                .where(
                    DrillParticipant.drill_id == report.drill_id,
                    DrillParticipant.user_id.in_(members),
                )
                .order_by(User.sub)
            )
            out["ask"] = {
                "report_id": report.id,
                "round_id": round_id,
                "team_id": team_id,
                "members": [
                    {
                        "user_id": uid,
                        "name": name,
                        "ticked": uid in worked
                        or any(
                            p.id == REPORT_POSITION
                            for p in position_service.held(stored, captain=uid == captain)
                        ),
                    }
                    for uid, stored, name in rows
                ],
            }
    await db.execute(
        insert(DrillSkillCredit)
        .values(
            [
                {
                    "drill_id": report.drill_id,
                    "report_id": report.id,
                    "round_id": round_id,
                    "team_id": team_id,
                    "user_id": uid,
                    "worked": uid in worked,
                }
                for uid in members
            ]
        )
        .on_conflict_do_nothing()
    )
    return out


async def set_workers(
    db: AsyncSession,
    drill_id: int,
    *,
    flag_id: int,
    team_id: int,
    round_id: int,
    user_ids: Iterable[int],
    by: str,
    referee: bool,
) -> None:
    """Say who worked on a capture: its submitter until the round ends, a referee at any time."""
    rows = list(
        (
            await db.execute(
                select(DrillSkillCredit)
                .where(
                    DrillSkillCredit.drill_id == drill_id,
                    DrillSkillCredit.flag_id == flag_id,
                    DrillSkillCredit.team_id == team_id,
                    DrillSkillCredit.round_id == round_id,
                )
                .order_by(DrillSkillCredit.id)
                .with_for_update()
            )
        ).scalars()
    )
    if not referee:
        submitter = await db.execute(
            select(User.sub)
            .join(DrillScoreEvent, DrillScoreEvent.user_id == User.id)
            .where(
                DrillScoreEvent.drill_id == drill_id,
                DrillScoreEvent.flag_id == flag_id,
                DrillScoreEvent.team_id == team_id,
                DrillScoreEvent.round_id == round_id,
                DrillScoreEvent.kind == "flag",
            )
        )
        # The same answer for "not yours" and "not there", so nothing leaks about other teams.
        if by not in set(submitter.scalars()):
            raise SkillError(403, "Only the player who sent this flag can say who worked on it.")
        round_ = await db.get(DrillRound, round_id)
        if round_ is None or round_.status != "active":
            raise SkillError(409, "The round is over. Ask the operator to change this.")
    if not rows:
        raise SkillError(404, "Capture not found.")
    chosen = set(user_ids)
    if not chosen <= {row.user_id for row in rows}:
        raise SkillError(422, "Choose only players who were in the team at that moment.")
    now = datetime.now(UTC)
    for row in rows:
        row.worked, row.set_by, row.set_at = row.user_id in chosen, by, now
    await db.commit()


# --- reading ----------------------------------------------------------------


@dataclass
class Proof:
    step: str
    at: datetime | None
    worked: bool
    codes: list[str]
    round: int | None = None


@dataclass
class Record:
    """One player in one exercise."""

    user_id: int
    name: str
    drill: Drill
    team: str | None
    #: The sides they really played.
    sides: set[str]
    positions: list[Position]
    #: What the exercise trains, on the sides they played.
    offered: list[str]
    proofs: list[Proof] = field(default_factory=list)

    @property
    def ended(self) -> bool:
        return self.drill.status in _ENDED

    def states(self) -> dict[str, str]:
        """Skill code -> state. Open ones only once the exercise is over: before that they still can."""
        found = dict.fromkeys(self.offered, OPEN) if self.ended else {}
        for proof in self.proofs:
            state = SHOWN if proof.worked else TEAM
            for code in proof.codes:
                found[code] = _best(found.get(code), state)
        return found


def _best(a: str | None, b: str) -> str:
    return b if a is None or _RANK[b] < _RANK[a] else a


def _side_of_nice(nice_codes: list) -> str | None:
    """The side a task trains, from the job of its first known NICE code."""
    codes = nice().known(nice_codes)
    job = nice().statements[codes[0]].job if codes else None
    return next((j.side for j in nice().jobs if j.code == job), None)


def _flag_side(flag: DrillFlag) -> str | None:
    return _side_of_nice(flag.nice)


async def records(
    db: AsyncSession, *, drill_id: int | None = None, user_ids: Sequence[int] | None = None
) -> list[Record]:
    """Players with what they showed: of one exercise, or of some players in all they played."""
    query = (
        select(DrillParticipant, User.sub, Drill, DrillTeam)
        .join(User, User.id == DrillParticipant.user_id)
        .join(Drill, Drill.id == DrillParticipant.drill_id)
        .outerjoin(DrillTeam, DrillTeam.id == DrillParticipant.drill_team_id)
        .where(Drill.actual_start_at.is_not(None), Drill.deleted_at.is_(None))
        .order_by(Drill.actual_start_at, Drill.id, User.sub)
    )
    if drill_id is not None:
        query = query.where(Drill.id == drill_id)
    if user_ids is not None:
        query = query.where(DrillParticipant.user_id.in_(user_ids))
    people = (await db.execute(query)).all()
    drills = {drill.id for _, _, drill, _ in people}
    if not drills:
        return []

    flags: dict[int, DrillFlag] = {}
    steps: dict[int, str] = {}
    for flag, title in await db.execute(
        select(DrillFlag, DrillObjective.title)
        .outerjoin(DrillObjective, DrillObjective.id == DrillFlag.objective_id)
        .where(DrillFlag.drill_id.in_(drills))
        .order_by(DrillFlag.sort_order, DrillFlag.id)
    ):
        if nice().known(flag.nice):
            flags[flag.id] = flag
            steps[flag.id] = title or flag.name
    # Blue questions carry skills too: a right answer is proof like a captured flag.
    questions: dict[int, DrillQuestion] = {}
    for question in (
        await db.execute(
            select(DrillQuestion)
            .where(DrillQuestion.drill_id.in_(drills))
            .order_by(DrillQuestion.sort_order, DrillQuestion.id)
        )
    ).scalars():
        if nice().known(question.nice):
            questions[question.id] = question
    # Blue fixes carry skills too: a held fix is proof like a captured flag or a right answer.
    fixes: dict[int, DrillFix] = {}
    for fix in (
        await db.execute(
            select(DrillFix)
            .where(DrillFix.drill_id.in_(drills))
            .order_by(DrillFix.sort_order, DrillFix.id)
        )
    ).scalars():
        if nice().known(fix.nice):
            fixes[fix.id] = fix
    # A marked incident report is proof too, with the report's fixed skills.
    reports: dict[int, DrillReport] = {
        rep.id: rep
        for rep in (
            await db.execute(
                select(DrillReport).where(
                    DrillReport.drill_id.in_(drills), DrillReport.status == "marked"
                )
            )
        ).scalars()
    }
    report_side = _side_of_nice(REPORT_NICE)
    rounds = {
        r.id: r
        for r in (
            await db.execute(select(DrillRound).where(DrillRound.drill_id.in_(drills)))
        ).scalars()
    }
    credits: dict[tuple[int, int], list[DrillSkillCredit]] = {}
    wanted = select(DrillSkillCredit).where(DrillSkillCredit.drill_id.in_(drills))
    if user_ids is not None:
        wanted = wanted.where(DrillSkillCredit.user_id.in_(user_ids))
    for credit in (await db.execute(wanted.order_by(DrillSkillCredit.id))).scalars():
        if (
            credit.flag_id in flags
            or credit.question_id in questions
            or credit.fix_id in fixes
            or credit.report_id in reports
        ):
            credits.setdefault((credit.drill_id, credit.user_id), []).append(credit)

    out = []
    for person, name, drill, team in people:
        own = credits.get((drill.id, person.user_id), [])
        if person.status in {"removed", "left"} and not own:
            continue
        sides: set[str] = set()
        for c in own:
            if c.flag_id in flags:
                s = _flag_side(flags[c.flag_id])
            elif c.question_id in questions:
                s = _side_of_nice(questions[c.question_id].nice)
            elif c.fix_id in fixes:
                s = _side_of_nice(fixes[c.fix_id].nice)
            elif c.report_id in reports:
                s = report_side
            else:
                s = None
            if s:
                sides.add(s)
        if team is not None:
            for r in rounds.values():
                side = side_for_team(r, team.id) if r.drill_id == drill.id else None
                if side and r.status != "pending":
                    sides.add(side)
        elif person.role in SIDES:
            sides.add(person.role)
        mine = [f for f in flags.values() if f.drill_id == drill.id and _flag_side(f) in sides]
        mine_questions = [
            q
            for q in questions.values()
            if q.drill_id == drill.id and _side_of_nice(q.nice) in sides
        ]
        mine_fixes = [
            f for f in fixes.values() if f.drill_id == drill.id and _side_of_nice(f.nice) in sides
        ]
        mine_reports = [
            r for r in reports.values() if r.drill_id == drill.id and report_side in sides
        ]
        tasks: list[Any] = [*mine, *mine_questions, *mine_fixes]
        proofs: list[Proof] = []
        for c in own:
            round_number = rounds[c.round_id].number if c.round_id in rounds else None
            if (fid := c.flag_id) in flags:
                proofs.append(
                    Proof(
                        steps[fid],
                        c.created_at,
                        c.worked,
                        nice().known(flags[fid].nice),
                        round_number,
                    )
                )
            elif (qid := c.question_id) in questions:
                q = questions[qid]
                proofs.append(
                    Proof(q.prompt, c.created_at, c.worked, nice().known(q.nice), round_number)
                )
            elif (fxid := c.fix_id) in fixes:
                fx = fixes[fxid]
                proofs.append(
                    Proof(fx.prompt, c.created_at, c.worked, nice().known(fx.nice), round_number)
                )
            elif c.report_id in reports:
                proofs.append(
                    Proof(
                        REPORT_STEP, c.created_at, c.worked, nice().known(REPORT_NICE), round_number
                    )
                )
        out.append(
            Record(
                user_id=person.user_id,
                name=name,
                drill=drill,
                team=team.name if team else None,
                sides=sides,
                positions=position_service.held(
                    person.positions, captain=team.captain_user_id == person.user_id
                )
                if team
                else [],
                offered=_ordered(
                    [code for task in tasks for code in nice().known(task.nice)]
                    + (nice().known(REPORT_NICE) if mine_reports else [])
                ),
                proofs=proofs,
            )
        )
    return out


def _ordered(codes: Iterable[str]) -> list[str]:
    """Skills before tasks, in the catalogue's order."""
    found = set(codes)
    known = [s for s in nice().statements.values() if s.code in found]
    return [s.code for s in sorted(known, key=lambda s: s.kind != "skill")]


def next_position(history: Sequence[Record], side: str) -> tuple[Position, str] | None:
    """What a player could try next on this side, with the reason. None before their first exercise.

    First one they never had, then the one with the most skills to show, then the one longest ago.
    """
    over = [r for r in history if r.ended]
    if not over:
        return None
    states: dict[str, str] = {}
    for record in over:
        for code, state in record.states().items():
            states[code] = _best(states.get(code), state)

    def last(position: Position) -> datetime | None:
        times = [
            r.drill.actual_end_at or r.drill.actual_start_at
            for r in over
            if position in r.positions and side in r.sides
        ]
        return max((t for t in times if t), default=None)

    def to_show(position: Position) -> int:
        return sum(states.get(code) != SHOWN for code in position.skills)

    choices = nice().positions_of(side)
    begin = datetime.min.replace(tzinfo=UTC)
    best = min(choices, key=lambda p: (last(p) is not None, -to_show(p), last(p) or begin))
    if last(best) is None:
        return best, "Not tried yet."
    if missing := to_show(best):
        return best, f"{missing} skill{'' if missing == 1 else 's'} still to show."
    return best, "The longest ago."


async def suggestions(db: AsyncSession, user_ids: Sequence[int]) -> dict[str, dict[int, str]]:
    """Side -> player -> position id, for the players who had a position on that side before."""
    history: dict[int, list[Record]] = {}
    for record in await records(db, user_ids=user_ids):
        if record.team:
            history.setdefault(record.user_id, []).append(record)
    out: dict[str, dict[int, str]] = {side: {} for side in SIDES}
    for user_id, mine in history.items():
        for side in SIDES:
            had = any(p.side == side for r in mine if r.ended for p in r.positions)
            if had and (found := next_position(mine, side)):
                out[side][user_id] = found[0].id
    return out


async def player_skills(db: AsyncSession, user: User) -> dict[str, Any]:
    """The practice record of one player over all exercises, per NICE job."""
    mine = await records(db, user_ids=[user.id])
    states: dict[str, str] = {}
    proofs: dict[str, list[dict[str, Any]]] = {}
    for record in mine:
        for code, state in record.states().items():
            states[code] = _best(states.get(code), state)
        for proof in record.proofs:
            for code in proof.codes:
                proofs.setdefault(code, []).append(
                    {
                        "exercise": record.drill.title,
                        "step": proof.step,
                        "round": proof.round,
                        "at": proof.at,
                        "state": SHOWN if proof.worked else TEAM,
                    }
                )
    catalog = nice()
    measured = {s.job for s in catalog.statements.values()}
    played = {side for r in mine for side in r.sides}
    held: dict[str, int] = {}
    for record in mine:
        for position in record.positions:
            if position.side in record.sides:
                held[position.name] = held.get(position.name, 0) + 1
    return {
        "user": user.sub,
        "version": catalog.version,
        "exercises": sum(bool(r.offered or r.proofs) for r in mine),
        "positions": [{"name": name, "times": times} for name, times in held.items()],
        "jobs": [
            {
                "code": job.code,
                "name": job.name,
                "side": job.side,
                "measured": job.code in measured,
                "played": job.side in played,
                "tasks": job.tasks,
                "skills": job.skills,
                "statements": [
                    {
                        "code": code,
                        "label": catalog.statements[code].label,
                        "kind": catalog.statements[code].kind,
                        "state": states[code],
                        "proofs": proofs.get(code, []),
                    }
                    for code in _ordered(states)
                    if catalog.statements[code].job == job.code
                ],
            }
            for job in catalog.jobs
        ],
    }


async def practised(db: AsyncSession, drill_id: int, user_id: int) -> list[dict[str, str]]:
    """The skills a player has from one exercise so far, for their mission screen."""
    mine = await records(db, drill_id=drill_id, user_ids=[user_id])
    if not mine:
        return []
    states = mine[0].states()
    return [
        {"label": nice().statements[code].label, "state": states[code]}
        for code in _ordered(c for c, state in states.items() if state != OPEN)
        if nice().statements[code].kind == "skill"
    ]


async def saved_skills(db: AsyncSession, drill_id: int, user_ids: Sequence[int]) -> dict[int, Any]:
    """What the final roster keeps of players whose accounts are about to be deleted."""
    return {
        r.user_id: {"positions": [p.name for p in r.positions], "skills": r.states()}
        for r in await records(db, drill_id=drill_id, user_ids=user_ids)
    }


async def exercise_skills(
    db: AsyncSession, drill: Drill, gone: Sequence[dict[str, Any]]
) -> dict[str, Any] | None:
    """The skills part of an exercise's report. ``gone``: its final roster. None: it has no labels."""
    catalog = nice()
    labelled = [
        flag
        for flag in (
            await db.execute(
                select(DrillFlag)
                .where(DrillFlag.drill_id == drill.id)
                .order_by(DrillFlag.sort_order, DrillFlag.id)
            )
        ).scalars()
        if catalog.known(flag.nice)
    ]
    if not labelled:
        return None
    trained = _ordered(code for flag in labelled for code in flag.nice)
    here = await records(db, drill_id=drill.id)
    history: dict[int, list[Record]] = {}
    if here and any(r.team for r in here):
        for record in await records(db, user_ids=[r.user_id for r in here]):
            if record.team:
                history.setdefault(record.user_id, []).append(record)

    players: list[dict[str, Any]] = []
    for record in here:
        upcoming = []
        for side in SIDES:
            if record.team and (found := next_position(history.get(record.user_id, []), side)):
                upcoming.append({"side": side, "position": found[0].name, "reason": found[1]})
        players.append(
            {
                "user_id": record.user_id,
                "user": record.name,
                "team": record.team,
                "positions": [p.name for p in record.positions],
                "skills": record.states(),
                "next": upcoming,
            }
        )
    players += [
        {
            "user_id": None,
            "user": row["username"],
            "team": row["team"],
            "positions": row["positions"],
            "skills": {c: s for c, s in row["skills"].items() if c in catalog.statements},
            "next": [],
        }
        for row in gone
    ]
    players.sort(key=lambda p: (p["team"] or "", p["user"]))
    return {
        "version": catalog.version,
        "trained": [
            {
                "code": code,
                "label": catalog.statements[code].label,
                "kind": catalog.statements[code].kind,
            }
            for code in trained
        ],
        "players": players,
        "missing": [
            catalog.statements[code].label
            for code in trained
            if catalog.statements[code].kind == "skill"
            and not any(p["skills"].get(code) == SHOWN for p in players)
        ],
        "captures": await _captures(db, drill.id, {f.id: f.name for f in labelled}),
    }


async def _captures(db: AsyncSession, drill_id: int, names: dict[int, str]) -> list[dict[str, Any]]:
    """The team captures with who worked on them, so a referee can correct it."""
    found: dict[tuple[int | None, int | None, int], dict[str, Any]] = {}
    for credit, sub, team, number in await db.execute(
        select(DrillSkillCredit, User.sub, DrillTeam.name, DrillRound.number)
        .join(User, User.id == DrillSkillCredit.user_id)
        .join(DrillTeam, DrillTeam.id == DrillSkillCredit.team_id)
        .join(DrillRound, DrillRound.id == DrillSkillCredit.round_id)
        .where(DrillSkillCredit.drill_id == drill_id)
        .order_by(DrillRound.number, DrillTeam.position, DrillSkillCredit.id)
    ):
        if credit.flag_id is None or credit.flag_id not in names:
            continue
        row = found.setdefault(
            (credit.round_id, credit.team_id, credit.flag_id),
            {
                "flag_id": credit.flag_id,
                "flag": names[credit.flag_id],
                "round_id": credit.round_id,
                "round": number,
                "team_id": credit.team_id,
                "team": team,
                "set_by": credit.set_by,
                "members": [],
            },
        )
        row["members"].append({"user_id": credit.user_id, "name": sub, "ticked": credit.worked})
    return list(found.values())
