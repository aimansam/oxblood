"""The Blue incident report: one per Blue side, written on the mission page and marked by a referee.

The report has five fixed parts. The team writes two to five sentences in each; the times they
already answered correctly are offered back as a starting point for the timeline. One report per
Blue team and round (or per side without teams); in a team the captain, the incident lead, submits
it. Writing goes on for fifteen minutes after play stops, whatever happens to the range meanwhile.

This module builds and saves the report and records the submission. The marking and the points it
earns live in :mod:`app.services.blue_report_review`; nothing here scores.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.db.models_drill import (
    Drill,
    DrillParticipant,
    DrillQuestion,
    DrillQuestionAnswer,
    DrillReport,
    DrillRound,
    DrillStatus,
    DrillTeam,
)
from app.services import teams as team_service
from app.services.blue_answers import AnswerContext, answer_context
from app.services.competition_flags import CompetitionError

__all__ = [
    "AnswerContext",
    "answer_context",
    "report_context",
    "PARTS",
    "closes_at",
    "get_report",
    "report_enabled",
    "save_report",
    "set_enabled",
    "submit_report",
    "writing_is_over",
]

#: How long Blue may still write after play stops.
WRITING_TIME = timedelta(minutes=15)


async def report_context(
    db: AsyncSession, drill_id: int, user_id: int, *, fallback_side: str | None
) -> AnswerContext:
    """Whose report this is: the round the player's team defended in last, running or finished.

    Not :func:`answer_context`, which only knows the running round: the report is written after it.
    """
    team_id = (
        await db.execute(
            select(DrillParticipant.drill_team_id).where(
                DrillParticipant.drill_id == drill_id, DrillParticipant.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if team_id is None:
        return await answer_context(db, drill_id, user_id, fallback_side=fallback_side)
    played = [
        r
        for r in await team_service.list_rounds(db, drill_id)
        if r.status != "pending" and team_service.side_for_team(r, team_id) == "blue"
    ]
    if not played:
        raise CompetitionError(409, "Your team has not defended in a round yet.")
    return AnswerContext(drill_id, user_id, "blue", team_id, played[-1])


def closes_at(drill: Drill | None, round_: DrillRound | None) -> datetime | None:
    """When writing stops. None while play goes on."""
    ended = round_.ended_at if round_ is not None else (drill.actual_end_at if drill else None)
    if ended is None:
        return None
    return (ended if ended.tzinfo else ended.replace(tzinfo=UTC)) + WRITING_TIME


def writing_is_over(drill: Drill | None, round_: DrillRound | None) -> bool:
    end = closes_at(drill, round_)
    return end is not None and datetime.now(UTC) > end


#: The five parts, in order: key, title, and what full marks look like.
PARTS: list[tuple[str, str, str]] = [
    ("what_happened", "What happened", "A manager without technical knowledge can follow it."),
    ("timeline", "Timeline", "The main steps in order, each with the log line that proves it."),
    ("affected", "What was affected", "The right machines, accounts and data are named."),
    ("actions", "What we did", "The fixes, and how you know they work."),
    (
        "prevention",
        "What to change",
        "At least one step that would stop the same attack next time.",
    ),
]
PART_KEYS = [key for key, _title, _help in PARTS]
MAX_PART_LENGTH = 2000


def _eq(column: InstrumentedAttribute[int | None], value: int | None) -> ColumnElement[bool]:
    """A NULL-safe equality, so a team of ``None`` scopes correctly."""
    return column.is_(None) if value is None else column == value


def report_enabled(drill: Drill | None) -> bool:
    """Whether the incident report is switched on for this exercise."""
    cfg = (drill.environment_config or {}).get("blue_report") if drill else None
    return bool(cfg.get("enabled")) if isinstance(cfg, dict) else False


async def set_enabled(
    db: AsyncSession, drill_id: int, *, enabled: bool, commit: bool = True
) -> bool:
    """Switch the incident report on or off, until the exercise starts: the questions are worth more
    without it, so changing it during play would change points teams already have."""
    drill = await db.get(Drill, drill_id)
    if drill is None:
        raise CompetitionError(404, "Drill not found.")
    if drill.status != DrillStatus.SCHEDULED:
        raise CompetitionError(409, "The incident report can only be switched before the start.")
    env = dict(drill.environment_config or {})
    cfg = dict(env.get("blue_report") or {})
    cfg["enabled"] = bool(enabled)
    env["blue_report"] = cfg
    drill.environment_config = env
    if commit:
        await db.commit()
    return cfg["enabled"]


async def _prefill(db: AsyncSession, ctx: AnswerContext) -> list[dict[str, str]]:
    """The team's own correct time answers, offered back as a start for the timeline."""
    rows = await db.execute(
        select(DrillQuestion.prompt, DrillQuestionAnswer.answer_text)
        .join(DrillQuestionAnswer, DrillQuestionAnswer.question_id == DrillQuestion.id)
        .where(
            DrillQuestionAnswer.drill_id == ctx.drill_id,
            _eq(DrillQuestionAnswer.team_id, ctx.team_id),
            _eq(DrillQuestionAnswer.round_id, ctx.round.id if ctx.round else None),
            DrillQuestionAnswer.is_correct.is_(True),
            DrillQuestion.field == "time",
        )
        .order_by(DrillQuestion.sort_order, DrillQuestion.id)
    )
    return [{"prompt": prompt, "answer": answer} for prompt, answer in rows.all()]


async def _row(db: AsyncSession, ctx: AnswerContext) -> DrillReport | None:
    return (
        await db.execute(
            select(DrillReport).where(
                DrillReport.drill_id == ctx.drill_id,
                _eq(DrillReport.team_id, ctx.team_id),
                _eq(DrillReport.round_id, ctx.round.id if ctx.round else None),
            )
        )
    ).scalar_one_or_none()


async def _is_captain(db: AsyncSession, ctx: AnswerContext) -> bool:
    """True when there is no team (anyone may act), or the caller is the team's captain."""
    if ctx.team_id is None:
        return True
    team = await db.get(DrillTeam, ctx.team_id)
    captain = await team_service.team_captain(db, team) if team else None
    return captain is None or captain == ctx.user_id


async def get_report(db: AsyncSession, ctx: AnswerContext) -> dict[str, Any]:
    """The team's report with its parts, saved text, prefilled times and marks so far."""
    drill = await db.get(Drill, ctx.drill_id)
    enabled = report_enabled(drill)
    row = await _row(db, ctx)
    is_captain = await _is_captain(db, ctx)
    status = row.status if row else "draft"
    end = closes_at(drill, ctx.round)
    writable = enabled and status != "marked" and not writing_is_over(drill, ctx.round)
    return {
        "enabled": enabled,
        "round": ctx.round.name if ctx.round else None,
        "closes_at": end,
        "status": status,
        "parts": [{"key": key, "title": title, "help": help_} for key, title, help_ in PARTS],
        "answers": {key: (row.answers.get(key, "") if row else "") for key in PART_KEYS},
        "prefill": await _prefill(db, ctx),
        "marks": row.marks if row else {},
        "points": row.points if row else 0,
        "is_captain": is_captain,
        "can_edit": writable,
        "can_submit": writable and is_captain,
    }


def _clean(answers: dict[str, Any]) -> dict[str, str]:
    """Keep only the known parts, as trimmed strings within the length limit."""
    out: dict[str, str] = {}
    for key in PART_KEYS:
        value = answers.get(key)
        if isinstance(value, str) and value.strip():
            out[key] = value.strip()[:MAX_PART_LENGTH]
    return out


async def _ensure_open(db: AsyncSession, ctx: AnswerContext) -> tuple[Drill, DrillReport | None]:
    if ctx.side != "blue":
        raise CompetitionError(409, "Only the Blue side writes the incident report.")
    drill = await db.get(Drill, ctx.drill_id)
    if drill is None or not report_enabled(drill):
        raise CompetitionError(409, "The incident report is not switched on for this exercise.")
    row = await _row(db, ctx)
    if row is not None and row.status == "marked":
        raise CompetitionError(409, "The report has been marked and can no longer be changed.")
    if writing_is_over(drill, ctx.round):
        raise CompetitionError(409, "The time to write the report is over.")
    return drill, row


async def save_report(
    db: AsyncSession, ctx: AnswerContext, *, answers: dict[str, Any]
) -> dict[str, Any]:
    """Save the parts that were sent; the others stay, so teammates can write at the same time.
    Any Blue player may write; the captain submits."""
    _drill, row = await _ensure_open(db, ctx)
    cleaned = _clean({**(row.answers if row else {}), **answers})
    if row is None:
        row = DrillReport(
            drill_id=ctx.drill_id,
            team_id=ctx.team_id,
            round_id=ctx.round.id if ctx.round else None,
            side="blue",
            status="draft",
            answers=cleaned,
        )
        db.add(row)
    else:
        row.answers = cleaned
    await db.commit()
    return await get_report(db, ctx)


async def submit_report(
    db: AsyncSession, ctx: AnswerContext, *, answers: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Submit the report for marking. In a team only the captain may; any saved text is kept."""
    _drill, row = await _ensure_open(db, ctx)
    if not await _is_captain(db, ctx):
        raise CompetitionError(403, "Only your team captain submits the report for Blue.")
    merged = dict(row.answers) if row else {}
    if answers is not None:
        merged.update(answers)
    cleaned = _clean(merged)
    if not cleaned:
        raise CompetitionError(422, "Write at least one part before submitting.")
    now = datetime.now(UTC)
    if row is None:
        row = DrillReport(
            drill_id=ctx.drill_id,
            team_id=ctx.team_id,
            round_id=ctx.round.id if ctx.round else None,
            side="blue",
            answers=cleaned,
        )
        db.add(row)
    else:
        row.answers = cleaned
    row.status = "submitted"
    row.submitted_by = ctx.user_id
    row.submitted_at = now
    await db.commit()
    return await get_report(db, ctx)
