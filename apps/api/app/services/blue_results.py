"""What each Blue side did in each round, for the exercise report: every question, fix and mark.

The points come from the ledger, so an undone change counts as undone here too. Read-only.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models_drill import (
    Drill,
    DrillFix,
    DrillFixCheck,
    DrillQuestion,
    DrillQuestionAnswer,
    DrillQuestionObservation,
    DrillReport,
    DrillRound,
    DrillScoreEvent,
    DrillTeam,
)
from app.services.blue_format import blue_format
from app.services.blue_report import PARTS, report_enabled
from app.services.teams import side_for_team

#: Ledger kind -> where its points are shown.
_COLUMN = {
    "answer": "questions",
    "fix": "fixes",
    "first_blood": "bonus",
    "service": "services",
    "report": "report",
}


async def _all(db: AsyncSession, model: Any, drill_id: int) -> Sequence[Any]:
    rows = await db.execute(select(model).where(model.drill_id == drill_id).order_by(model.id))
    return rows.scalars().all()


def _points(events: Iterable[DrillScoreEvent], by_id: dict[int, DrillScoreEvent]) -> dict[str, int]:
    out = dict.fromkeys(_COLUMN.values(), 0)
    for event in events:
        source = by_id.get(event.undoes_id or 0, event)
        if source.kind in _COLUMN:
            out[_COLUMN[source.kind]] += int(event.points)
    return out


async def blue_results(
    db: AsyncSession,
    drill: Drill,
    ledger: Sequence[DrillScoreEvent],
    rounds: Sequence[DrillRound],
    teams: dict[int, DrillTeam],
) -> list[dict[str, Any]]:
    """One entry per round and Blue team that played; empty when the scenario asks Blue nothing."""
    questions = sorted(await _all(db, DrillQuestion, drill.id), key=lambda q: (q.sort_order, q.id))
    if not questions or drill.actual_start_at is None:
        return []
    fmt = await blue_format(db, drill.id)
    fixes = sorted(await _all(db, DrillFix, drill.id), key=lambda f: (f.sort_order, f.id))
    answers = await _all(db, DrillQuestionAnswer, drill.id)
    checks = await _all(db, DrillFixCheck, drill.id)
    reports = {(r.round_id, r.team_id): r for r in await _all(db, DrillReport, drill.id)}
    seen = {(o.round_id, o.question_id) for o in await _all(db, DrillQuestionObservation, drill.id)}
    by_id = {e.id: e for e in ledger}

    played: list[tuple[DrillRound | None, int | None]] = (
        [
            (r, tid)
            for r in rounds
            if r.status != "pending"
            for tid in teams
            if side_for_team(r, tid) == "blue"
        ]
        if teams
        else [(None, None)]
    )
    out = []
    for round_, team_id in played:
        where = (round_.id if round_ else None, team_id)

        def mine(rows: Iterable[Any], where: tuple[int | None, int | None] = where) -> list[Any]:
            return [r for r in rows if (r.round_id, r.team_id) == where]

        tries: dict[int, list[DrillQuestionAnswer]] = {}
        for answer in mine(answers):
            tries.setdefault(answer.question_id, []).append(answer)
        asked = []
        for q in questions:
            last = tries.get(q.id, [None])[-1]  # a right answer is always the last
            state = "right" if last and last.is_correct else "wrong" if last else "open"
            if (where[0], q.id) not in seen and state == "open":
                state = "not_reached"
            asked.append(
                {
                    "prompt": q.prompt,
                    "state": state,
                    "answer": last.answer_text if last else None,
                    "tries": len(tries.get(q.id, [])),
                    "worth": fmt.worth(q.points),
                }
            )
        fixed: dict[int, str] = {}
        for check in mine(checks):
            if check.passed and not check.final:
                fixed[check.fix_id] = "fixed"
            elif check.final and not check.passed and fixed.get(check.fix_id):
                fixed[check.fix_id] = "undone"
        report = reports.get(where)
        out.append(
            {
                "round": round_.name if round_ else None,
                "team": teams[team_id].name if team_id in teams else None,
                "points": _points(mine(ledger), by_id),
                "questions": asked,
                "fixes": [
                    {"prompt": f.prompt, "state": fixed.get(f.id, "open"), "worth": f.points}
                    for f in fixes
                ]
                if fmt.fixes
                else [],
                "report": {
                    "status": report.status if report else "missing",
                    "marks": [
                        {"part": title, **report.marks[key]}
                        for key, title, _ in PARTS
                        if report and key in (report.marks or {})
                    ],
                }
                if report_enabled(drill)
                else None,
            }
        )
    return out
