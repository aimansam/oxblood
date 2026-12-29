"""Submission and scoring service for OxBlood v2.

Handles flag submissions, evidence uploads, scoring with time decay,
leaderboard generation, and first blood tracking.
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.db.models_drill import (
    Drill,
    DrillFlag,
    DrillFlagSubmission,
    DrillObjective,
    DrillParticipant,
    FirstBlood,
    Score,
    ScoreHistory,
    Submission,
    SubmissionStatus,
)
from app.services import skills
from app.services.account_cleanup import final_roster, score_reached_at

# ============================================================================
# Flag Submission & Validation
# ============================================================================


async def submit_flag(
    db: AsyncSession,
    user_id: int,
    drill_id: int | None,
    lab_id: int | None,
    lab_flag_id: int,
    flag_value: str,
    hints_used: int = 0,
    team_id: int | None = None,
    drill_flag=None,
    refusal: str | None = None,
) -> dict:
    """Submit a flag and calculate points (Drill-native drill_flags).

    ``refusal``: why this player may not score this flag. The attempt is recorded but earns nothing.
    """
    if drill_flag is None:
        flag_result = await db.execute(select(DrillFlag).where(DrillFlag.id == lab_flag_id))
        drill_flag = flag_result.scalar_one_or_none()
    if drill_flag is None:
        raise ValueError("Flag not found")
    flag_value_expected = drill_flag.value
    decay_window = drill_flag.decay_window_seconds

    # Get drill start time for time decay calculation
    elapsed_seconds = 0
    if drill_id:
        drill_result = await db.execute(select(Drill).where(Drill.id == drill_id))
        drill = drill_result.scalar_one_or_none()
        if drill and drill.actual_start_at:
            started = drill.actual_start_at
            if started.tzinfo is None:  # defensive: a naive datetime is taken to be UTC
                started = started.replace(tzinfo=UTC)
            elapsed_seconds = int((datetime.now(UTC) - started).total_seconds())

    # Validate flag
    matches = flag_value.strip() == flag_value_expected.strip()
    is_correct = matches and refusal is None

    # A flag scores once per player. Locking the flag row makes two simultaneous submissions of it
    # queue up, so the second one sees the first.
    already_captured = False
    if is_correct and drill_id:
        await db.execute(
            select(DrillFlag.id).where(DrillFlag.id == lab_flag_id).with_for_update(key_share=True)
        )
        captured = await db.execute(
            select(DrillFlagSubmission.id)
            .join(Submission, Submission.id == DrillFlagSubmission.submission_id)
            .where(
                Submission.user_id == user_id,
                Submission.drill_id == drill_id,
                DrillFlagSubmission.lab_flag_id == lab_flag_id,
                DrillFlagSubmission.is_correct.is_(True),
            )
            .limit(1)
        )
        already_captured = captured.scalar_one_or_none() is not None

    # Calculate points
    points_earned = 0
    time_decay_factor = 1.0
    if is_correct and not already_captured:
        time_decay_factor = calculate_time_decay(elapsed_seconds, decay_window)
        points_earned = calculate_flag_points(drill_flag, time_decay_factor, hints_used)

    # Create parent submission
    submission = Submission(
        user_id=user_id,
        drill_id=drill_id,
        lab_id=lab_id,
        team_id=team_id,
        submission_type="flag",
        status=SubmissionStatus.CORRECT if is_correct else SubmissionStatus.INCORRECT,
    )
    db.add(submission)
    await db.flush()  # Get submission.id

    # Get attempt number
    attempt_result = await db.execute(
        select(func.count(DrillFlagSubmission.id)).where(
            DrillFlagSubmission.lab_flag_id == lab_flag_id
        )
    )
    attempt_number = (attempt_result.scalar() or 0) + 1

    # Create flag submission record
    flag_submission = DrillFlagSubmission(
        submission_id=submission.id,
        lab_flag_id=lab_flag_id,
        flag_value=flag_value,
        is_correct=is_correct,
        points_earned=points_earned,
        time_decay_factor=time_decay_factor,
        attempt_number=attempt_number,
        hints_used=hints_used,
    )
    db.add(flag_submission)

    # Update score if correct
    first_blood = None
    objective_completed = False
    learned = None
    if is_correct and drill_id and not already_captured:
        learned = await skills.record_capture(db, drill_flag, user_id=user_id)
        await update_user_score(db, user_id, drill_id, points_earned, "flag_capture", team_id)

        if drill_flag.objective_id:
            objective = await db.get(DrillObjective, drill_flag.objective_id)
            if objective is not None and objective.status != "completed":
                objective.status = "completed"
                objective_completed = True
                await update_user_score(db, user_id, drill_id, 0, "objective_completion", team_id)

        # Check for first blood
        first_blood = await check_and_record_first_blood(
            db, drill_id, lab_flag_id, user_id, team_id
        )

    await db.commit()
    await db.refresh(submission)
    await db.refresh(flag_submission)

    return {
        "submission_id": submission.id,
        "is_correct": is_correct,
        "points_earned": points_earned,
        "time_decay_factor": float(time_decay_factor),
        "attempt_number": attempt_number,
        "first_blood": first_blood is not None,
        "already_captured": already_captured,
        "message": refusal
        if matches and refusal
        else "You already captured this flag."
        if already_captured
        else None,
        "objective_completed": objective_completed,
        "objective_id": drill_flag.objective_id,
        "learned": learned,
    }


def calculate_time_decay(elapsed_seconds: int, decay_window: int) -> float:
    """Calculate time decay factor.

    Formula: max(0.5, 1 - (elapsed / decay_window))
    Minimum factor is 0.5 (50% of base points).
    """
    if decay_window <= 0:
        return 1.0
    factor = max(0.5, 1 - (elapsed_seconds / decay_window))
    return round(factor, 2)


def calculate_flag_points(flag, time_decay_factor: float, hints_used: int) -> int:
    """Calculate final points for a flag capture.

    Formula: (base_points * time_decay) - (hints_used * hint_penalty)
    Minimum 0 points.
    """
    base_points = flag.points
    points_after_decay = base_points * time_decay_factor
    hint_penalty = hints_used * getattr(flag, "hint_penalty", 10)
    final_points = max(0, points_after_decay - hint_penalty)
    return int(final_points)


async def check_and_record_first_blood(
    db: AsyncSession,
    drill_id: int,
    lab_flag_id: int,
    user_id: int,
    team_id: int | None = None,
) -> FirstBlood | None:
    """Check if this is the first capture and record it."""
    # Check if first blood already exists
    existing = await db.execute(
        select(FirstBlood).where(
            FirstBlood.drill_id == drill_id,
            FirstBlood.lab_flag_id == lab_flag_id,
        )
    )
    if existing.scalar_one_or_none():
        return None  # Already claimed

    # Record first blood
    first_blood = FirstBlood(
        drill_id=drill_id,
        lab_flag_id=lab_flag_id,
        user_id=user_id,
        team_id=team_id,
    )
    db.add(first_blood)
    await db.flush()
    return first_blood


# ============================================================================
# Submission Queries
# ============================================================================


async def list_user_submissions(
    db: AsyncSession,
    user_id: int,
    drill_id: int | None = None,
    skip: int = 0,
    limit: int = 50,
) -> list[Submission]:
    """List user's submissions with optional drill filter."""
    query = select(Submission).where(Submission.user_id == user_id)
    if drill_id:
        query = query.where(Submission.drill_id == drill_id)
    query = query.order_by(Submission.submitted_at.desc()).offset(skip).limit(limit)
    result = await db.execute(query)
    return list(result.scalars().all())


async def get_submission(db: AsyncSession, submission_id: int) -> Submission | None:
    """Get a submission by ID."""
    result = await db.execute(select(Submission).where(Submission.id == submission_id))
    return result.scalar_one_or_none()


async def get_flag_submission(db: AsyncSession, submission_id: int) -> DrillFlagSubmission | None:
    """Get flag submission details."""
    result = await db.execute(
        select(DrillFlagSubmission).where(DrillFlagSubmission.submission_id == submission_id)
    )
    return result.scalar_one_or_none()


# ============================================================================
# Score Management
# ============================================================================


async def update_user_score(
    db: AsyncSession,
    user_id: int,
    drill_id: int,
    points_earned: int,
    action: str,
    team_id: int | None = None,
) -> Score:
    """Update user's score for a drill."""
    # Get or create score record
    result = await db.execute(
        select(Score).where(
            Score.user_id == user_id,
            Score.drill_id == drill_id,
        )
    )
    score = result.scalar_one_or_none()

    if score:
        previous_total = score.total_points
        score.total_points += points_earned
        if "flag" in action:
            score.flags_captured += 1
        if "objective" in action:
            score.objectives_completed += 1
        score.last_updated_at = datetime.now(UTC)
    else:
        previous_total = 0
        score = Score(
            user_id=user_id,
            drill_id=drill_id,
            team_id=team_id,
            total_points=points_earned,
            flags_captured=1 if "flag" in action else 0,
            objectives_completed=1 if "objective" in action else 0,
        )
        db.add(score)
        await db.flush()

    # Record score history
    history = ScoreHistory(
        user_id=user_id,
        drill_id=drill_id,
        team_id=team_id,
        action=action,
        points_change=points_earned,
        previous_total=previous_total,
        new_total=score.total_points,
        details={"points_earned": points_earned},
    )
    db.add(history)

    return score


def milestone_points(milestone: str, elapsed_seconds: int) -> int:
    """Return one-time blue-team response points for a milestone."""
    if milestone == "detection":
        if elapsed_seconds <= 300:
            return 25
        if elapsed_seconds <= 600:
            return 15
        return 5
    if milestone == "containment":
        if elapsed_seconds <= 600:
            return 40
        if elapsed_seconds <= 1200:
            return 25
        return 10
    return 0


async def record_milestone_score(
    db: AsyncSession,
    user_id: int,
    drill_id: int,
    milestone: str,
    elapsed_seconds: int,
    team_id: int | None = None,
) -> dict:
    """Award a response milestone once and retain its timing in score history."""
    action = "milestone_%s" % milestone
    existing = await db.execute(
        select(ScoreHistory.id)
        .where(
            ScoreHistory.user_id == user_id,
            ScoreHistory.drill_id == drill_id,
            ScoreHistory.action == action,
        )
        .limit(1)
    )
    if existing.scalar_one_or_none() is not None:
        return {"points_awarded": 0, "already_recorded": True}

    points = milestone_points(milestone, elapsed_seconds)
    score = await update_user_score(db, user_id, drill_id, points, action, team_id)
    score.time_bonus_points += points
    if milestone == "containment":
        score.completion_time_seconds = elapsed_seconds
    await db.commit()
    return {"points_awarded": points, "already_recorded": False}


async def get_drill_scores(db: AsyncSession, drill_id: int) -> list[Score]:
    """Get all scores for a drill, ordered by rank."""
    result = await db.execute(
        select(Score).where(Score.drill_id == drill_id).order_by(Score.total_points.desc())
    )
    return list(result.scalars().all())


async def get_user_scores(db: AsyncSession, user_id: int) -> list[Score]:
    """Get all scores for a user across drills."""
    result = await db.execute(
        select(Score).where(Score.user_id == user_id).order_by(Score.last_updated_at.desc())
    )
    return list(result.scalars().all())


async def get_drill_leaderboard(
    db: AsyncSession, drill_id: int, limit: int = 100, *, everyone: bool = False
) -> list[dict]:
    """The players of one exercise by points. Equal points: whoever reached them first is ahead.

    ``everyone`` is for referees: it names the players, says which side they are on and adds the
    enrolled ones without a result.
    """
    reached = await score_reached_at(db, drill_id)
    scores = (await db.execute(select(Score).where(Score.drill_id == drill_id))).scalars().all()
    rows: list[dict] = [
        {
            "user_id": score.user_id,
            "total_points": score.total_points,
            "flags_captured": score.flags_captured,
            "completion_time_seconds": score.completion_time_seconds,
        }
        for score in scores
    ]
    # Players whose accounts were destroyed after the exercise keep their place.
    for gone in final_roster(await db.get(Drill, drill_id)):
        if not (everyone or gone["score"] or gone["flags"]):
            continue
        if gone["reached_at"]:
            reached[gone["user_id"]] = gone["reached_at"]
        rows.append(
            {
                "user_id": gone["user_id"],
                "username": gone["username"],
                "total_points": gone["score"],
                "flags_captured": gone["flags"],
                **({"side": _side(gone["side"])} if everyone else {}),
            }
        )
    if everyone:
        enrolled = {
            user_id: (role, str(status or "").lower())
            for user_id, role, status in await db.execute(
                select(
                    DrillParticipant.user_id, DrillParticipant.role, DrillParticipant.status
                ).where(DrillParticipant.drill_id == drill_id)
            )
        }
        known = {row["user_id"] for row in rows}
        rows += [
            {"user_id": user_id, "total_points": 0, "flags_captured": 0}
            for user_id, (_, status) in enrolled.items()
            if user_id not in known and status not in {"removed", "left"}
        ]
        unnamed = [row for row in rows if "username" not in row]
        ids = {row["user_id"] for row in unnamed}
        names = {
            user_id: sub
            for user_id, sub in await db.execute(select(User.id, User.sub).where(User.id.in_(ids)))
        }
        for row in unnamed:
            row["username"] = names.get(row["user_id"])
            row["side"] = _side(enrolled.get(row["user_id"], (None, ""))[0])

    never = datetime.max.replace(tzinfo=UTC)

    def result(row: dict) -> tuple:
        return (-row["total_points"], reached.get(row["user_id"], never), -row["flags_captured"])

    rows.sort(key=lambda row: (*result(row), row.get("username") or ""))
    for place, row in enumerate(rows, 1):
        # The same result shares a place, such as everyone without points.
        before = rows[place - 2] if place > 1 else None
        row["rank"] = before["rank"] if before and result(before) == result(row) else place
    return rows[:limit]


def _side(role: str | None) -> str | None:
    side = str(role or "").lower()
    return side if side in {"red", "blue"} else None


async def get_global_leaderboard(db: AsyncSession, limit: int = 100) -> list[dict]:
    """Everyone's points over all exercises."""
    result = await db.execute(
        select(
            Score.user_id,
            func.sum(Score.total_points).label("total_points"),
            func.sum(Score.flags_captured).label("total_flags"),
        )
        .group_by(Score.user_id)
        .order_by(func.sum(Score.total_points).desc())
        .limit(limit)
    )
    return [
        {
            "rank": rank,
            "user_id": row.user_id,
            "total_points": int(row.total_points or 0),
            "flags_captured": int(row.total_flags or 0),
        }
        for rank, row in enumerate(result.all(), 1)
    ]


async def get_score_history(
    db: AsyncSession,
    user_id: int,
    drill_id: int | None = None,
) -> list[ScoreHistory]:
    """Get score change history."""
    query = select(ScoreHistory).where(ScoreHistory.user_id == user_id)
    if drill_id:
        query = query.where(ScoreHistory.drill_id == drill_id)
    query = query.order_by(ScoreHistory.recorded_at.desc())
    result = await db.execute(query)
    return list(result.scalars().all())


# ============================================================================
# First Blood
# ============================================================================


async def get_drill_first_bloods(db: AsyncSession, drill_id: int) -> list[FirstBlood]:
    """Get all first blood records for a drill."""
    result = await db.execute(
        select(FirstBlood).where(FirstBlood.drill_id == drill_id).order_by(FirstBlood.captured_at)
    )
    return list(result.scalars().all())


async def get_user_first_bloods(db: AsyncSession, user_id: int) -> list[FirstBlood]:
    """Get all first bloods achieved by a user."""
    result = await db.execute(
        select(FirstBlood)
        .where(FirstBlood.user_id == user_id)
        .order_by(FirstBlood.captured_at.desc())
    )
    return list(result.scalars().all())


# ============================================================================
# Statistics
# ============================================================================


async def get_drill_stats(db: AsyncSession, drill_id: int) -> dict:
    """Get statistics for a drill."""
    # Total participants
    participant_result = await db.execute(
        select(func.count(DrillParticipant.id)).where(DrillParticipant.drill_id == drill_id)
    )
    total_participants = participant_result.scalar() or 0

    # Total submissions
    submission_result = await db.execute(
        select(func.count(Submission.id)).where(Submission.drill_id == drill_id)
    )
    total_submissions = submission_result.scalar() or 0

    # Correct submissions
    correct_result = await db.execute(
        select(func.count(Submission.id)).where(
            Submission.drill_id == drill_id,
            Submission.status == SubmissionStatus.CORRECT,
        )
    )
    correct_submissions = correct_result.scalar() or 0

    # Total flags available: Drill-native drill_flags count.
    flag_result = await db.execute(
        select(func.count(DrillFlag.id)).where(DrillFlag.drill_id == drill_id)
    )
    total_flags = flag_result.scalar() or 0

    # First bloods claimed
    first_blood_result = await db.execute(
        select(func.count(FirstBlood.id)).where(FirstBlood.drill_id == drill_id)
    )
    first_bloods_claimed = first_blood_result.scalar() or 0

    return {
        "total_participants": total_participants,
        "total_submissions": total_submissions,
        "correct_submissions": correct_submissions,
        "total_flags": total_flags,
        "first_bloods_claimed": first_bloods_claimed,
        "success_rate": round((correct_submissions / total_submissions * 100), 2)
        if total_submissions > 0
        else 0,
    }


async def get_user_stats(db: AsyncSession, user_id: int) -> dict:
    """Get statistics for a user."""
    # Total score across all drills
    score_result = await db.execute(
        select(
            func.sum(Score.total_points).label("total_points"),
            func.sum(Score.flags_captured).label("total_flags"),
            func.count(Score.id).label("drills_participated"),
        ).where(Score.user_id == user_id)
    )
    score_row = score_result.one()

    # First bloods achieved
    first_blood_result = await db.execute(
        select(func.count(FirstBlood.id)).where(FirstBlood.user_id == user_id)
    )
    first_bloods = first_blood_result.scalar() or 0

    # Total submissions
    submission_result = await db.execute(
        select(func.count(Submission.id)).where(Submission.user_id == user_id)
    )
    total_submissions = submission_result.scalar() or 0

    return {
        "total_points": int(score_row.total_points or 0),
        "total_flags": int(score_row.total_flags or 0),
        "drills_participated": int(score_row.drills_participated or 0),
        "first_bloods": first_bloods,
        "total_submissions": total_submissions,
    }
