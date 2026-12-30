"""The Blue incident report: one per Blue side, written on the mission page and marked by a referee.

The report has five fixed parts. The team writes two to five sentences in each; the times they
already answered correctly are offered back as a starting point for the timeline. One report per
Blue team (or per side without teams); in a team the captain, the incident lead, submits it.

This module builds and saves the report and records the submission. The referee's marking and the
points it earns live in :mod:`app.services.blue_report_review` (built next); nothing here scores.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models_drill import Drill, DrillQuestion, DrillQuestionAnswer, DrillReport, DrillTeam
from app.services import teams as team_service
from app.services.blue_answers import AnswerContext, answer_context
from app.services.competition_flags import CompetitionError

__all__ = [
    "AnswerContext",
    "answer_context",
    "report_context",
    "PARTS",
    "get_report",
    "report_enabled",
    "save_report",
    "set_enabled",
    "submit_report",
]

#: The report uses the same context as answering: who, which side, which team and round.
report_context = answer_context

#: The five parts, in order: key, title, and what full marks look like.
PARTS: list[tuple[str, str, str]] = [
    ("what_happened", "What happened", "A manager without technical knowledge can follow it."),
    ("timeline", "Timeline", "The main steps in order, each with the log line that proves it."),
    ("affected", "What was affected", "The right machines, accounts and data are named."),
    ("actions", "What we did", "The fixes, and how you know they work."),
    ("prevention", "What to change", "At least one step that would stop the same attack next time."),
]
PART_KEYS = [key for key, _title, _help in PARTS]
MAX_PART_LENGTH = 2000


def _eq(column: ColumnElement, value: int | None) -> ColumnElement:
    """A NULL-safe equality, so a team of ``None`` scopes correctly."""
    return column.is_(None) if value is None else column == value


def report_enabled(drill: Drill | None) -> bool:
    """Whether the incident report is switched on for this exercise."""
    cfg = (drill.environment_config or {}).get("blue_report") if drill else None
    return bool(cfg.get("enabled")) if isinstance(cfg, dict) else False


async def set_enabled(db: AsyncSession, drill_id: int, *, enabled: bool, commit: bool = True) -> bool:
    """Referee action: switch the incident report on or off for this exercise."""
    drill = await db.get(Drill, drill_id)
    if drill is None:
        raise CompetitionError(404, "Drill not found.")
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
    return {
        "enabled": enabled,
        "status": status,
        "parts": [{"key": key, "title": title, "help": help_} for key, title, help_ in PARTS],
        "answers": {key: (row.answers.get(key, "") if row else "") for key in PART_KEYS},
        "prefill": await _prefill(db, ctx),
        "marks": row.marks if row else {},
        "points": row.points if row else 0,
        "is_captain": is_captain,
        "can_edit": enabled and status != "marked",
        "can_submit": enabled and is_captain and status != "marked",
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
    if not report_enabled(drill):
        raise CompetitionError(409, "The incident report is not switched on for this exercise.")
    row = await _row(db, ctx)
    if row is not None and row.status == "marked":
        raise CompetitionError(409, "The report has been marked and can no longer be changed.")
    return drill, row


async def save_report(db: AsyncSession, ctx: AnswerContext, *, answers: dict[str, Any]) -> dict[str, Any]:
    """Save the team's draft. Any Blue player may write; the captain submits."""
    _drill, row = await _ensure_open(db, ctx)
    cleaned = _clean(answers)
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


async def submit_report(db: AsyncSession, ctx: AnswerContext, *, answers: dict[str, Any] | None = None) -> dict[str, Any]:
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
