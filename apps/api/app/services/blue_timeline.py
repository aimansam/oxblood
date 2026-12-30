"""The attack timeline: the chain of events the reader saw, shown after the last round.

The reader recorded the first time of each question's event in ``drill_question_observations``. This
builds those into one ordered story of the attack — each step the question it answers and the log
line that proves it — for the exercise report and the live map once the last round is over. It is
Blue's own findings, so it is held back until play has finished, lest it hint at what to look for.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models_drill import DrillQuestion, DrillQuestionObservation


async def attack_timeline(db: AsyncSession, drill_id: int) -> list[dict[str, Any]]:
    """The earliest event per question across the exercise, oldest first, with its proof line.

    A question with no observed event (Red never reached it) is left out. A question seen in more
    than one round keeps its earliest sighting, so the story reads as one chain.
    """
    rows = await db.execute(
        select(
            DrillQuestion.id,
            DrillQuestion.prompt,
            DrillQuestion.sort_order,
            DrillQuestionObservation.observed_at,
            DrillQuestionObservation.observed_value,
            DrillQuestionObservation.evidence,
        )
        .join(DrillQuestionObservation, DrillQuestionObservation.question_id == DrillQuestion.id)
        .where(DrillQuestion.drill_id == drill_id)
        .order_by(DrillQuestion.id, DrillQuestionObservation.observed_at)
    )
    earliest: dict[int, dict[str, Any]] = {}
    for qid, prompt, sort_order, at, value, evidence in rows.all():
        step = earliest.get(qid)
        if step is None or (at is not None and (step["at"] is None or at < step["at"])):
            earliest[qid] = {
                "step": prompt,
                "at": at,
                "value": value,
                "evidence": evidence,
                "sort_order": sort_order,
            }
    # Oldest first; questions whose event has no time fall to the end, in scenario order.
    far = datetime.max.replace(tzinfo=UTC)
    ordered = sorted(earliest.values(), key=lambda s: (s["at"] or far, s["sort_order"]))
    return [{k: s[k] for k in ("step", "at", "value", "evidence")} for s in ordered]
