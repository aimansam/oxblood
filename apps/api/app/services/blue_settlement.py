"""Round-end settlement for Blue questions Red never reached.

From ``docs/blue-scoring-plan.md``: "If Red never got that far, Blue gets half the points for that
question when the round ends." A question the reader never saw an event for in a round cannot be
answered during play (:mod:`app.services.blue_answers` makes it a no-op), so at the end each Blue
team of the round is given half its points. A question Red *did* reach is not settled: a team that
missed it simply scored nothing.

This imports no other service that scores, so both finish paths can call it without an import cycle: the referee's
:func:`app.services.teams.finish_round` and the automatic end in
:func:`app.services.drill_service._finish_running_round`. It adds ledger rows but does not commit;
the caller's own commit persists them. It is idempotent: a second call on an already-settled round
does nothing.
"""

from __future__ import annotations

import logging

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models_drill import (
    DrillQuestion,
    DrillQuestionObservation,
    DrillRound,
    DrillScoreEvent,
)
from app.services.blue_format import blue_format

log = logging.getLogger("app.services.blue_settlement")

#: Marks a ledger row as the round-end settlement, so a second call can tell it is already done.
SETTLEMENT_ACTOR = "system:round-settlement"


def _blue_team_ids(round_: DrillRound) -> list[int]:
    out: list[int] = []
    for team_id, entry in (round_.assignments or {}).items():
        if isinstance(entry, dict) and entry.get("side") == "blue":
            try:
                out.append(int(team_id))
            except (TypeError, ValueError):
                continue
    return out


async def settle_round(
    db: AsyncSession, *, drill_id: int, round_id: int
) -> list[tuple[int, int, int]]:
    """Award each Blue team half points for every question Red never reached this round.

    Returns the ``(team_id, question_id, points)`` triples it awarded (empty if nothing to do or
    the round was already settled). Does not commit.
    """
    already = (
        await db.execute(
            select(DrillScoreEvent.id).where(
                DrillScoreEvent.drill_id == drill_id,
                DrillScoreEvent.round_id == round_id,
                DrillScoreEvent.created_by == SETTLEMENT_ACTOR,
            )
        )
    ).first()
    if already is not None:
        return []

    round_ = await db.get(DrillRound, round_id)
    if round_ is None:
        return []
    blue_team_ids = _blue_team_ids(round_)
    if not blue_team_ids:
        return []

    questions = list(
        (
            await db.execute(
                select(DrillQuestion).where(DrillQuestion.drill_id == drill_id)
            )
        )
        .scalars()
        .all()
    )

    fmt = await blue_format(db, drill_id)
    awarded: list[tuple[int, int, int]] = []
    for question in questions:
        reached = (
            await db.execute(
                select(
                    exists().where(
                        DrillQuestionObservation.drill_id == drill_id,
                        DrillQuestionObservation.question_id == question.id,
                        DrillQuestionObservation.round_id == round_id,
                    )
                )
            )
        ).scalar()
        if reached:
            continue  # Red got here; a team that missed the question earns nothing for it
        half = fmt.worth(question.points) // 2
        if half <= 0:
            continue
        for team_id in blue_team_ids:
            db.add(
                DrillScoreEvent(
                    drill_id=drill_id,
                    round_id=round_id,
                    team_id=team_id,
                    kind="answer",
                    points=half,
                    reason=f"Red never reached {question.question_key}; half points",
                    created_by=SETTLEMENT_ACTOR,
                )
            )
            awarded.append((team_id, question.id, half))
    if awarded:
        log.info("blue_settlement.settled drill=%s round=%s awards=%d", drill_id, round_id, len(awarded))
    return awarded
