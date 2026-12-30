"""Marking the Blue incident report, and the points it earns.

An operator marks each of the five parts 0, 10 or 20 with a sentence on why. The total (up to 100)
rides on the existing ledger as kind ``report``; re-marking adjusts by the difference, so the ledger
always nets to the latest total. A report the captain never sent in can be marked once its writing
time is over. The incident lead gets the skills (:mod:`app.services.skills`).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.db.models_drill import Drill, DrillReport, DrillRound, DrillScoreEvent, DrillTeam
from app.services import skills, submission_service
from app.services import teams as team_service
from app.services.blue_report import PART_KEYS, PARTS, writing_is_over
from app.services.competition_flags import CompetitionError

#: Marks a ledger row as a report-marking award, kept apart from hand-made ``report`` points.
MARK_ACTOR = "system:report-marking"
ALLOWED_SCORES = {0, 10, 20}


def _eq(column: InstrumentedAttribute[int | None], value: int | None) -> ColumnElement[bool]:
    return column.is_(None) if value is None else column == value


async def list_reports(db: AsyncSession, drill_id: int) -> list[dict[str, Any]]:
    """Every Blue report in the exercise, with its team, round, status, text and marks."""
    drill = await db.get(Drill, drill_id)
    rows = await db.execute(
        select(DrillReport, DrillTeam.name, DrillRound)
        .outerjoin(DrillTeam, DrillTeam.id == DrillReport.team_id)
        .outerjoin(DrillRound, DrillRound.id == DrillReport.round_id)
        .where(DrillReport.drill_id == drill_id)
        .order_by(DrillRound.number, DrillTeam.position, DrillReport.id)
    )
    out: list[dict[str, Any]] = []
    for report, team_name, round_ in rows.all():
        out.append(
            {
                "id": report.id,
                "team_id": report.team_id,
                "team": team_name,
                "round": round_.name if round_ else None,
                "status": report.status,
                "can_mark": report.status != "draft" or writing_is_over(drill, round_),
                "parts": [
                    {"key": key, "title": title, "help": help_} for key, title, help_ in PARTS
                ],
                "answers": {key: report.answers.get(key, "") for key in PART_KEYS},
                "marks": report.marks,
                "points": report.points,
                "submitted_at": report.submitted_at,
                "marked_by": report.marked_by,
            }
        )
    return out


def _clean_marks(marks: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Validate: each part marked 0/10/20 with an optional reason. Raises on a bad or missing score."""
    cleaned: dict[str, dict[str, Any]] = {}
    for key in PART_KEYS:
        entry = marks.get(key)
        if not isinstance(entry, dict) or entry.get("score") is None:
            raise CompetitionError(422, f"Mark every part. Missing: {key}.")
        try:
            score = int(entry["score"])
        except (TypeError, ValueError) as exc:
            raise CompetitionError(422, f"The mark for {key} must be a number.") from exc
        if score not in ALLOWED_SCORES:
            raise CompetitionError(422, "Each part is marked 0, 10 or 20.")
        reason = entry.get("reason")
        cleaned[key] = {"score": score, "reason": str(reason).strip()[:500] if reason else ""}
    return cleaned


async def _prior_marking_points(db: AsyncSession, report: DrillReport) -> int:
    """What earlier marking of this report left on the ledger, counting what was undone by hand."""
    marking = (
        select(DrillScoreEvent.id)
        .where(
            DrillScoreEvent.drill_id == report.drill_id,
            _eq(DrillScoreEvent.team_id, report.team_id),
            _eq(DrillScoreEvent.round_id, report.round_id),
            DrillScoreEvent.kind == "report",
            DrillScoreEvent.created_by == MARK_ACTOR,
        )
        .scalar_subquery()
    )
    total = await db.execute(
        select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
            or_(DrillScoreEvent.id.in_(marking), DrillScoreEvent.undoes_id.in_(marking))
        )
    )
    return int(total.scalar_one())


async def mark_report(
    db: AsyncSession, drill_id: int, *, report_id: int, marks: dict[str, Any], referee: str | None
) -> dict[str, Any]:
    """Mark a submitted report: record the marks and put the total on the ledger (adjusting a re-mark)."""
    report = await db.get(DrillReport, report_id)
    if report is None or report.drill_id != drill_id:
        raise CompetitionError(404, "Report not found in this exercise.")
    round_ = await db.get(DrillRound, report.round_id) if report.round_id else None
    if report.status == "draft" and not writing_is_over(await db.get(Drill, drill_id), round_):
        raise CompetitionError(409, "The team is still writing this report.")
    cleaned = _clean_marks(marks)
    total = sum(entry["score"] for entry in cleaned.values())

    prior = await _prior_marking_points(db, report)
    delta = total - prior

    report.marks = cleaned
    report.points = total
    report.status = "marked"
    report.marked_by = referee
    report.marked_at = datetime.now(UTC)

    if delta != 0:
        await team_service.add_score_event(
            db,
            drill_id,
            kind="report",
            points=delta,
            reason="Incident report marked",
            team_id=report.team_id,
            round_id=report.round_id,
            created_by=MARK_ACTOR,
            commit=False,
        )
        if report.team_id is None and report.submitted_by is not None:
            await submission_service.update_user_score(
                db, report.submitted_by, drill_id, delta, action="report"
            )
    # A marked report shows the incident lead's skills, like a passed fix or a right answer.
    lead = report.submitted_by
    if lead is None and report.team_id is not None:
        team = await db.get(DrillTeam, report.team_id)
        lead = await team_service.team_captain(db, team) if team else None
    if lead is not None:
        await skills.record_report(
            db,
            report,
            user_id=lead,
            team_id=report.team_id,
            round_id=report.round_id,
        )
    await db.commit()
    return {
        "id": report.id,
        "team_id": report.team_id,
        "status": report.status,
        "marks": report.marks,
        "points": report.points,
        "marked_by": report.marked_by,
    }
