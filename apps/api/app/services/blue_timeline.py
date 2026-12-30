"""The attack timeline: the chain of events the reader saw, shown after the last round.

The reader recorded the first time of each question's event in ``drill_question_observations``. This
puts them in order, round by round (every round is a different attack), each step with the log line
that proves it and, for a team that defended in that round, what the team answered. It is held back
until play has finished, lest it hint at what to look for.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models_drill import (
    DrillParticipant,
    DrillQuestion,
    DrillQuestionAnswer,
    DrillQuestionObservation,
    DrillRound,
)


async def _own_answers(
    db: AsyncSession, drill_id: int, user_id: int
) -> dict[tuple[int | None, int], DrillQuestionAnswer]:
    """The last try of this player's team per (round, question). A right answer is always the last."""
    member = (
        await db.execute(
            select(DrillParticipant.drill_team_id, DrillParticipant.role).where(
                DrillParticipant.drill_id == drill_id, DrillParticipant.user_id == user_id
            )
        )
    ).first()
    if member is None or (member.drill_team_id is None and member.role != "blue"):
        return {}
    team = DrillQuestionAnswer.team_id
    rows = await db.execute(
        select(DrillQuestionAnswer)
        .where(
            DrillQuestionAnswer.drill_id == drill_id,
            team.is_(None) if member.drill_team_id is None else team == member.drill_team_id,
        )
        .order_by(DrillQuestionAnswer.id)
    )
    return {(row.round_id, row.question_id): row for row in rows.scalars()}


async def attack_timeline(
    db: AsyncSession, drill_id: int, user_id: int | None = None
) -> list[dict[str, Any]]:
    """The observed events of each round, oldest first. A question Red never reached is left out.

    ``user_id``: the player who asks; their team's answers are put next to the steps.
    """
    rows = await db.execute(
        select(DrillQuestion, DrillQuestionObservation, DrillRound.name)
        .join(DrillQuestionObservation, DrillQuestionObservation.question_id == DrillQuestion.id)
        .outerjoin(DrillRound, DrillRound.id == DrillQuestionObservation.round_id)
        .where(DrillQuestion.drill_id == drill_id)
        .order_by(DrillRound.number, DrillQuestion.sort_order, DrillQuestion.id)
    )
    answers = await _own_answers(db, drill_id, user_id) if user_id is not None else {}
    rounds: dict[int | None, dict[str, Any]] = {}
    for question, seen, round_name in rows.all():
        mine = answers.get((seen.round_id, question.id))
        rounds.setdefault(seen.round_id, {"round": round_name, "steps": []})["steps"].append(
            {
                "step": question.prompt,
                "at": seen.observed_at,
                "value": seen.observed_value,
                "evidence": seen.evidence,
                "your_answer": mine.answer_text if mine else None,
                "correct": mine.is_correct if mine else None,
            }
        )
    far = datetime.max.replace(tzinfo=UTC)
    for entry in rounds.values():
        entry["steps"].sort(key=lambda step: step["at"] or far)  # stable: ties keep scenario order
    return list(rounds.values())
