"""Score a Blue team's answers to the investigation questions.

The reader (:mod:`app.services.blue_reader`) records the first time of each question's event in
``drill_question_observations``. This module compares a team's submitted answer against that
observation and, when it is right, puts the points on the ledger (``drill_score_events`` with the
new kind ``answer``) and writes the skill credit, exactly as a captured flag does.

Rules, from ``docs/blue-scoring-plan.md``:

* Only the Blue side answers; in a team the captain does.
* Three tries a question. A wrong try costs nothing but the try.
* A "when" answer counts within the tolerance either way, by the machine's own clock.
* Points fall from full to half between the full and half marks after the event.
* The first team to answer a question gets the same 25% bonus a first flag gets.

A question the server has not yet seen an event for cannot be answered: the try is not spent, so a
team is never punished for Red being slow. If Red never reaches that step, the round-end settlement
(built next) gives half the points instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from app.db.models_drill import (
    Drill,
    DrillQuestion,
    DrillQuestionAnswer,
    DrillQuestionObservation,
    DrillRound,
    DrillTeam,
)
from app.services import competition_flags as comp_flags
from app.services import skills, submission_service
from app.services import teams as team_service
from app.services.blue_format import blue_format
from app.services.competition_flags import CompetitionError

MAX_TRIES = 3
FIRST_BLOOD_FRACTION = 4  # bonus = points // 4 (25%), as for flags

DEFAULT_TOLERANCE_SECONDS = 60
DEFAULT_FULL_SECONDS = 600  # full points within ten minutes of the event
DEFAULT_HALF_SECONDS = 2400  # half points by forty minutes


@dataclass(frozen=True)
class AnswerContext:
    """Who is answering, on which side, in which round."""

    drill_id: int
    user_id: int
    side: str
    team_id: int | None
    round: DrillRound | None


async def answer_context(
    db: AsyncSession, drill_id: int, user_id: int, *, fallback_side: str | None
) -> AnswerContext:
    """The player's answering context.

    On a team this reuses the flag path's :func:`team_context`, so the same 409s apply (no round
    running, or the team is not in it). Without teams the side is the caller's own and the round is
    whatever is active (possibly none).
    """
    ctx = await comp_flags.team_context(db, drill_id, user_id)
    if ctx is not None:
        return AnswerContext(drill_id, user_id, ctx.side, ctx.team_id, ctx.round)
    return AnswerContext(
        drill_id,
        user_id,
        fallback_side or "",
        None,
        await team_service.active_round(db, drill_id),
    )


# --- pure matching and decay ---------------------------------------------------------------


def _norm(text: str) -> str:
    return text.strip().lower()


def _accepted(question: DrillQuestion, observation: DrillQuestionObservation) -> set[str]:
    """Every value that counts for a non-time question: what the log showed, plus the scenario's
    accepted forms (so Q1 takes the machine name or its address, Q2 the bare or qualified account).
    """
    values = {_norm(a) for a in (question.accept or []) if str(a).strip()}
    if observation.observed_value:
        values.add(_norm(observation.observed_value))
    return values


def parse_player_time(text: str, *, reference: datetime | None) -> datetime | None:
    """Read a time a player typed: a full ISO stamp, or a clock time taken on the event's own date.

    A bare ``HH:MM`` or ``HH:MM:SS`` is read in UTC against ``reference``'s date, because the logs
    and the answers are both in the machine's UTC clock.
    """
    s = text.strip()
    if not s:
        return None
    iso = s.replace("Z", "+00:00").replace(" ", "T", 1) if "T" not in s and ":" in s else s
    iso = iso.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        dt = None
    if dt is not None:
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    if reference is not None:
        for fmt in ("%H:%M:%S", "%H:%M"):
            try:
                clock = datetime.strptime(s, fmt).time()
            except ValueError:
                continue
            return datetime.combine(reference.astimezone(UTC).date(), clock, tzinfo=UTC)
    return None


def answer_matches(
    question: DrillQuestion,
    observation: DrillQuestionObservation,
    submitted: str,
    *,
    tolerance_seconds: int,
) -> bool:
    """Whether the submitted answer is the one the log recorded, within tolerance for a time."""
    if question.field == "time":
        want = observation.observed_at
        got = parse_player_time(submitted, reference=want)
        if want is None or got is None:
            return False
        return abs((got - want).total_seconds()) <= tolerance_seconds
    return _norm(submitted) in _accepted(question, observation)


def decay_factor(
    event_at: datetime | None, answer_at: datetime, *, full_seconds: int, half_seconds: int
) -> float:
    """1.0 up to the full mark after the event, falling in a line to 0.5 by the half mark."""
    if event_at is None or half_seconds <= full_seconds:
        return 1.0
    elapsed = (answer_at - event_at).total_seconds()
    if elapsed <= full_seconds:
        return 1.0
    if elapsed >= half_seconds:
        return 0.5
    return round(1.0 - 0.5 * (elapsed - full_seconds) / (half_seconds - full_seconds), 2)


def _scoring_config(drill: Drill | None) -> tuple[int, int, int]:
    """(tolerance, full, half) seconds from the drill's stored blue_scoring, with plan defaults."""
    stored = (drill.environment_config or {}).get("blue_scoring") if drill else None
    cfg: dict[str, Any] = stored if isinstance(stored, dict) else {}
    stored = cfg.get("decay")
    decay: dict[str, Any] = stored if isinstance(stored, dict) else {}
    return (
        int(cfg.get("time_tolerance_seconds", DEFAULT_TOLERANCE_SECONDS)),
        int(decay.get("full_seconds", DEFAULT_FULL_SECONDS)),
        int(decay.get("half_seconds", DEFAULT_HALF_SECONDS)),
    )


async def credit_player(db: AsyncSession, ctx: AnswerContext, points: int, action: str) -> None:
    """Without teams the scoreboard adds up the players, so the points go to who did the work."""
    if ctx.team_id is None and points:
        await submission_service.update_user_score(
            db, ctx.user_id, ctx.drill_id, points, action=action
        )


# --- the answer flow -----------------------------------------------------------------------


def _eq(column: InstrumentedAttribute[int | None], value: int | None) -> ColumnElement[bool]:
    """A NULL-safe equality, so a round or team of ``None`` scopes correctly."""
    return column.is_(None) if value is None else column == value


async def _attempts(
    db: AsyncSession, ctx: AnswerContext, question_id: int
) -> list[DrillQuestionAnswer]:
    round_id = ctx.round.id if ctx.round else None
    rows = await db.execute(
        select(DrillQuestionAnswer)
        .where(
            DrillQuestionAnswer.drill_id == ctx.drill_id,
            DrillQuestionAnswer.question_id == question_id,
            _eq(DrillQuestionAnswer.round_id, round_id),
            _eq(DrillQuestionAnswer.team_id, ctx.team_id),
        )
        .order_by(DrillQuestionAnswer.id)
    )
    return list(rows.scalars().all())


async def submit_answer(
    db: AsyncSession, ctx: AnswerContext, *, question_id: int, answer_text: str
) -> dict[str, Any]:
    now = datetime.now(UTC)
    question = await db.get(DrillQuestion, question_id)
    if question is None or question.drill_id != ctx.drill_id:
        raise CompetitionError(404, "Question not found in this exercise.")
    if ctx.side != "blue":
        raise CompetitionError(409, "Only the Blue side answers the investigation questions.")
    if ctx.team_id is not None:
        team = await db.get(DrillTeam, ctx.team_id)
        captain = await team_service.team_captain(db, team) if team else None
        if captain is not None and captain != ctx.user_id:
            raise CompetitionError(403, "Only your team captain answers for Blue.")

    round_id = ctx.round.id if ctx.round else None
    prior = await _attempts(db, ctx, question_id)
    if any(a.is_correct for a in prior):
        raise CompetitionError(409, "Your team already answered this question.")
    tries_used = len(prior)
    if tries_used >= MAX_TRIES:
        raise CompetitionError(409, "No tries left for this question.")

    observation = (
        await db.execute(
            select(DrillQuestionObservation).where(
                DrillQuestionObservation.drill_id == ctx.drill_id,
                DrillQuestionObservation.question_id == question_id,
                _eq(DrillQuestionObservation.round_id, round_id),
            )
        )
    ).scalar_one_or_none()
    if observation is None:
        # Nothing to check against yet. The try is not spent; if Red never gets here the
        # round-end settlement awards half the points instead.
        return {
            "is_correct": False,
            "points_earned": 0,
            "attempt_number": tries_used,
            "tries_left": MAX_TRIES - tries_used,
            "first_blood": False,
            "first_blood_bonus": 0,
            "message": "The server has not recorded that event yet. Keep investigating.",
            "learned": None,
        }

    drill = await db.get(Drill, ctx.drill_id)
    tolerance, full_seconds, half_seconds = _scoring_config(drill)
    is_correct = answer_matches(question, observation, answer_text, tolerance_seconds=tolerance)
    points = 0
    factor = 1.0
    if is_correct:
        factor = decay_factor(
            observation.observed_at, now, full_seconds=full_seconds, half_seconds=half_seconds
        )
        worth = (await blue_format(db, ctx.drill_id)).worth(question.points)
        points = max(0, round(worth * factor))

    answer = DrillQuestionAnswer(
        drill_id=ctx.drill_id,
        question_id=question_id,
        round_id=round_id,
        team_id=ctx.team_id,
        user_id=ctx.user_id,
        answer_text=answer_text[:255],
        is_correct=is_correct,
        points_earned=points,
        attempt_number=tries_used + 1,
    )
    db.add(answer)
    await db.flush()

    first_blood = False
    bonus = 0
    learned = None
    if is_correct:
        learned = await skills.record_question(
            db,
            question,
            user_id=ctx.user_id,
            side="blue",
            team_id=ctx.team_id,
            round_id=round_id,
        )
        await team_service.add_score_event(
            db,
            ctx.drill_id,
            kind="answer",
            points=points,
            reason=f"Answered {question.question_key}",
            team_id=ctx.team_id,
            user_id=ctx.user_id,
            round_id=round_id,
            commit=False,
        )
        earlier = (
            await db.execute(
                select(DrillQuestionAnswer.id).where(
                    DrillQuestionAnswer.drill_id == ctx.drill_id,
                    DrillQuestionAnswer.question_id == question_id,
                    _eq(DrillQuestionAnswer.round_id, round_id),
                    DrillQuestionAnswer.is_correct.is_(True),
                    DrillQuestionAnswer.id != answer.id,
                )
            )
        ).first()
        if earlier is None:
            first_blood = True
            bonus = max(1, points // FIRST_BLOOD_FRACTION)
            await team_service.add_score_event(
                db,
                ctx.drill_id,
                kind="first_blood",
                points=bonus,
                reason=f"First to answer {question.question_key}",
                team_id=ctx.team_id,
                user_id=ctx.user_id,
                round_id=round_id,
                commit=False,
            )
        await credit_player(db, ctx, points + bonus, "answer")
    await db.commit()

    return {
        "is_correct": is_correct,
        "points_earned": points,
        "attempt_number": answer.attempt_number,
        "tries_left": MAX_TRIES - answer.attempt_number,
        "first_blood": first_blood,
        "first_blood_bonus": bonus,
        "message": None
        if is_correct
        else f"Not the time in the log. {MAX_TRIES - answer.attempt_number} tries left."
        if question.field == "time"
        else f"Not what the log shows. {MAX_TRIES - answer.attempt_number} tries left.",
        "learned": learned,
    }
