"""Score a Blue team's fixes to the range.

A Blue fix is work on the range, not a log to read: the defender disables a stolen account or
closes a share, then presses "Check my fix". This module runs the fix's check
(:mod:`app.services.blue_fixer`) against the live range and, the first time it holds, puts the
points on the ledger (``drill_score_events`` with the new kind ``fix``) and writes the skill
credit, exactly as a right answer does.

Rules, from ``docs/blue-scoring-plan.md``:

* Only the Blue side fixes; any Blue player may run the check (the hands-on work is the
  Responder's, not a team vote like the questions).
* Fixing opens thirty minutes into the round; a referee can open it earlier.
* Only with one Blue team (:mod:`app.services.blue_format`): more would share the same machines.
* The first team to make a fix hold gets the same 25% bonus a first flag gets; with one Blue team
  that is every fix, as it is for Red's flags.
* A fix scores once. Pressing check again after it holds changes nothing, and a check that
  does not hold costs nothing. Every press is recorded in ``drill_fix_checks`` for the audit.
* A check the server could not run (machine unreachable) is not recorded and costs nothing.

The round-end re-check that reverses a fix undone before the round ends is built separately; it
re-runs these same checks with the referee's adapter and writes a final ``drill_fix_checks`` row.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.db.models_drill import Drill, DrillFix, DrillFixCheck, DrillScoreEvent
from app.runners.adapter import ProxmoxAdapter
from app.services import blue_fixer, skills, submission_service
from app.services import teams as team_service
from app.services.blue_answers import (
    FIRST_BLOOD_FRACTION,
    AnswerContext,
    answer_context,
    credit_player,
)
from app.services.blue_format import blue_format
from app.services.competition_flags import CompetitionError

__all__ = [
    "AnswerContext",
    "answer_context",
    "check_fix",
    "fixing_is_open",
    "fixing_opens_at",
    "open_fixing",
    "recheck_round",
    "team_fix_status",
]

#: Fixing opens this long after the round starts, unless a referee opens it earlier.
FIXING_OPENS_AFTER = timedelta(minutes=30)

#: Marks a ledger row and a final check as the round-end re-check, for idempotency and the audit.
SWEEP_ACTOR = "system:fix-sweep"


def _eq(column: InstrumentedAttribute[int | None], value: int | None) -> ColumnElement[bool]:
    """A NULL-safe equality, so a round or team of ``None`` scopes correctly."""
    return column.is_(None) if value is None else column == value


def _opens_after(drill: Drill | None) -> timedelta:
    """How long after the round start fixing opens, from blue_scoring config or the plan default."""
    cfg = (drill.environment_config or {}).get("blue_scoring") if drill else None
    minutes = cfg.get("fixing_opens_minutes") if isinstance(cfg, dict) else None
    try:
        return timedelta(minutes=int(minutes)) if minutes is not None else FIXING_OPENS_AFTER
    except (TypeError, ValueError):
        return FIXING_OPENS_AFTER


def _referee_opened(drill: Drill | None, round_) -> bool:
    """Whether a referee has opened fixing for this round (or the whole drill when roundless)."""
    cfg = (drill.environment_config or {}).get("blue_fixing") if drill else None
    cfg = cfg if isinstance(cfg, dict) else {}
    if round_ is not None:
        opened = set()
        for r in cfg.get("opened_rounds") or []:
            try:
                opened.add(int(r))
            except (TypeError, ValueError):
                continue
        return round_.id in opened
    return bool(cfg.get("opened_drill"))


def fixing_is_open(drill: Drill | None, round_, *, now: datetime) -> bool:
    """Whether Blue may run the fix checks: a referee opened it, or the round is far enough in."""
    if _referee_opened(drill, round_):
        return True
    at = fixing_opens_at(drill, round_)
    return at is not None and now >= at


def fixing_opens_at(drill: Drill | None, round_) -> datetime | None:
    """When fixing opens by itself; None before the start."""
    start = round_.started_at if round_ is not None else (drill.actual_start_at if drill else None)
    if start is None:
        return None
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    return start + _opens_after(drill)


async def open_fixing(
    db: AsyncSession, drill_id: int, *, round_id: int | None = None, commit: bool = True
) -> dict[str, Any]:
    """Referee action: open fixing now, for one round or (roundless) the whole drill."""
    drill = await db.get(Drill, drill_id)
    if drill is None:
        raise CompetitionError(404, "Drill not found.")
    env = dict(drill.environment_config or {})
    cfg = dict(env.get("blue_fixing") or {})
    if round_id is not None:
        opened = {int(r) for r in (cfg.get("opened_rounds") or []) if str(r).lstrip("-").isdigit()}
        opened.add(int(round_id))
        cfg["opened_rounds"] = sorted(opened)
    else:
        cfg["opened_drill"] = True
    env["blue_fixing"] = cfg
    drill.environment_config = env
    if commit:
        await db.commit()
    return cfg


async def _passed_before(
    db: AsyncSession, ctx: AnswerContext, fix_id: int, round_id: int | None
) -> bool:
    """Whether this team already made this fix hold in this round, so the points are already theirs."""
    row = (
        await db.execute(
            select(DrillFixCheck.id).where(
                DrillFixCheck.drill_id == ctx.drill_id,
                DrillFixCheck.fix_id == fix_id,
                _eq(DrillFixCheck.round_id, round_id),
                _eq(DrillFixCheck.team_id, ctx.team_id),
                DrillFixCheck.passed.is_(True),
            )
        )
    ).first()
    return row is not None


async def team_fix_status(db: AsyncSession, ctx: AnswerContext) -> dict[int, dict[str, Any]]:
    """Per fix for this team in this round: whether it has ever held, and the latest check's note."""
    round_id = ctx.round.id if ctx.round else None
    rows = (
        (
            await db.execute(
                select(DrillFixCheck)
                .where(
                    DrillFixCheck.drill_id == ctx.drill_id,
                    _eq(DrillFixCheck.round_id, round_id),
                    _eq(DrillFixCheck.team_id, ctx.team_id),
                )
                .order_by(DrillFixCheck.id)
            )
        )
        .scalars()
        .all()
    )
    out: dict[int, dict[str, Any]] = {}
    for row in rows:
        status = out.setdefault(row.fix_id, {"passed": False, "detail": None})
        status["detail"] = row.detail  # ordered by id, so the latest note wins
        if row.passed:
            status["passed"] = True
    return out


async def check_fix(
    db: AsyncSession,
    ctx: AnswerContext,
    *,
    fix_id: int,
    run_id: int | None,
    adapter: ProxmoxAdapter,
) -> dict[str, Any]:
    """Run one fix's check on the range and, the first time it holds, score it for the team."""
    now = datetime.now(UTC)
    fix = await db.get(DrillFix, fix_id)
    if fix is None or fix.drill_id != ctx.drill_id:
        raise CompetitionError(404, "Fix not found in this exercise.")
    if ctx.side != "blue":
        raise CompetitionError(409, "Only the Blue side runs the fixes.")
    if not (await blue_format(db, ctx.drill_id)).fixes:
        raise CompetitionError(409, "There are no fixes with more than two teams.")
    drill = await db.get(Drill, ctx.drill_id)
    if not fixing_is_open(drill, ctx.round, now=now):
        raise CompetitionError(
            409,
            "Fixing is not open yet. It opens thirty minutes into the round, or when the operator opens it.",
        )
    round_id = ctx.round.id if ctx.round else None

    result = await blue_fixer.run_fix_check(
        db, drill_id=ctx.drill_id, fix=fix, run_id=run_id, adapter=adapter
    )
    if not result.ran:
        # The check could not run: nothing recorded, nothing lost.
        return {
            "passed": False,
            "ran": False,
            "awarded": False,
            "already": False,
            "points_earned": 0,
            "first_blood_bonus": 0,
            "detail": result.detail,
            "learned": None,
        }

    already = await _passed_before(db, ctx, fix_id, round_id)
    awarded = result.passed and not already
    points = fix.points if awarded else 0

    db.add(
        DrillFixCheck(
            drill_id=ctx.drill_id,
            fix_id=fix_id,
            round_id=round_id,
            team_id=ctx.team_id,
            user_id=ctx.user_id,
            passed=result.passed,
            detail=result.detail[:1000] if result.detail else None,
            points_earned=points,
            final=False,
        )
    )

    learned = None
    bonus = max(1, points // FIRST_BLOOD_FRACTION) if awarded and points else 0
    if awarded:
        learned = await skills.record_fix(
            db, fix, user_id=ctx.user_id, side="blue", team_id=ctx.team_id, round_id=round_id
        )
        await team_service.add_score_event(
            db,
            ctx.drill_id,
            kind="fix",
            points=points,
            reason=f"Fixed {fix.fix_key}",
            team_id=ctx.team_id,
            user_id=ctx.user_id,
            round_id=round_id,
            commit=False,
        )
        if bonus:
            await team_service.add_score_event(
                db,
                ctx.drill_id,
                kind="first_blood",
                points=bonus,
                reason=_bonus_reason(fix),
                team_id=ctx.team_id,
                user_id=ctx.user_id,
                round_id=round_id,
                commit=False,
            )
        await credit_player(db, ctx, points + bonus, "fix")
    await db.commit()

    return {
        "passed": result.passed,
        "ran": True,
        "awarded": awarded,
        "already": already,
        "points_earned": points,
        "first_blood_bonus": bonus,
        "detail": result.detail,
        "learned": learned,
    }


def _bonus_reason(fix: DrillFix) -> str:
    return f"First to fix {fix.fix_key}"


async def _bonus_given(
    db: AsyncSession, drill_id: int, round_id: int | None, team_id: int | None, fix: DrillFix
) -> int:
    """The first-team bonus this fix earned, to take back with the fix."""
    total = await db.execute(
        select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
            DrillScoreEvent.drill_id == drill_id,
            _eq(DrillScoreEvent.round_id, round_id),
            _eq(DrillScoreEvent.team_id, team_id),
            DrillScoreEvent.kind == "first_blood",
            DrillScoreEvent.reason == _bonus_reason(fix),
        )
    )
    return int(total.scalar_one())


async def _fixed_by(db: AsyncSession, drill_id: int, fix_id: int) -> int | None:
    """Who earned a fix in an exercise without teams."""
    return (
        await db.execute(
            select(DrillFixCheck.user_id)
            .where(
                DrillFixCheck.drill_id == drill_id,
                DrillFixCheck.fix_id == fix_id,
                DrillFixCheck.team_id.is_(None),
                DrillFixCheck.passed.is_(True),
                DrillFixCheck.final.is_(False),
            )
            .order_by(DrillFixCheck.id)
            .limit(1)
        )
    ).scalar_one_or_none()


async def _awarded_pairs(
    db: AsyncSession, drill_id: int, round_id: int | None
) -> list[tuple[int | None, int]]:
    """The ``(team_id, fix_id)`` pairs that earned a fix this round (held at least once in play)."""
    rows = (
        await db.execute(
            select(DrillFixCheck.team_id, DrillFixCheck.fix_id)
            .where(
                DrillFixCheck.drill_id == drill_id,
                _eq(DrillFixCheck.round_id, round_id),
                DrillFixCheck.passed.is_(True),
                DrillFixCheck.final.is_(False),
            )
            .distinct()
        )
    ).all()
    return [(team_id, fix_id) for team_id, fix_id in rows]


async def _already_swept(db: AsyncSession, drill_id: int, round_id: int | None) -> bool:
    """Whether the round-end re-check already ran (it writes a ``final`` check row for each pair)."""
    row = (
        await db.execute(
            select(DrillFixCheck.id).where(
                DrillFixCheck.drill_id == drill_id,
                _eq(DrillFixCheck.round_id, round_id),
                DrillFixCheck.final.is_(True),
            )
        )
    ).first()
    return row is not None


async def recheck_round(
    db: AsyncSession,
    *,
    drill_id: int,
    round_id: int | None,
    run_id: int | None,
    adapter: ProxmoxAdapter,
    commit: bool = True,
) -> list[tuple[int | None, int, int]]:
    """Re-run every earned fix's check at round end and reverse the points for any now undone.

    Returns the ``(team_id, fix_id, points)`` triples it reversed (points negative). A fix that
    still holds keeps its points; one the check cannot now verify keeps them too (benefit of the
    doubt — a referee can adjust). Idempotent: a ``final`` check row per pair means a second call
    does nothing. The skill credit stays: the work was shown even if the fix was later undone.
    """
    if await _already_swept(db, drill_id, round_id):
        return []
    pairs = await _awarded_pairs(db, drill_id, round_id)
    if not pairs:
        return []

    reversed_: list[tuple[int | None, int, int]] = []
    for team_id, fix_id in pairs:
        fix = await db.get(DrillFix, fix_id)
        if fix is None:
            continue
        result = await blue_fixer.run_fix_check(
            db, drill_id=drill_id, fix=fix, run_id=run_id, adapter=adapter
        )
        undone = result.ran and not result.passed
        lost = (
            fix.points + await _bonus_given(db, drill_id, round_id, team_id, fix) if undone else 0
        )
        points = -lost
        db.add(
            DrillFixCheck(
                drill_id=drill_id,
                fix_id=fix_id,
                round_id=round_id,
                team_id=team_id,
                user_id=None,
                passed=result.passed,
                detail=result.detail[:1000] if result.detail else None,
                points_earned=points,
                final=True,
            )
        )
        if undone:
            await team_service.add_score_event(
                db,
                drill_id,
                kind="fix",
                points=points,
                reason=f"{fix.fix_key} undone before round end",
                team_id=team_id,
                round_id=round_id,
                created_by=SWEEP_ACTOR,
                commit=False,
            )
            earner = await _fixed_by(db, drill_id, fix_id) if team_id is None else None
            if earner is not None:
                await submission_service.update_user_score(
                    db, earner, drill_id, points, action="fix undone"
                )
            reversed_.append((team_id, fix_id, points))
    if commit:
        await db.commit()
    return reversed_
