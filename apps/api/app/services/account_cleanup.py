"""Destroy the accounts that were created for one exercise, once its range is cleaned up.

A pasted list of names or a test-player button creates an account *for* an
exercise and marks it (``users.created_for_drill_id``). When the exercise ends and its VMs are gone,
those accounts have no further use, so they are deleted. Accounts that existed before (picked from the
list) are never touched. An account made for one exercise and also playing in another live one waits:
it goes with that other exercise, and its results are saved on every exercise it played in.

Deleting a user cascades to their submissions and per-player scores. The team ledger survives (its
player link is set to null), and a final roster (who, side, team, points, flags, attempts) is saved on
the exercise first. The leaderboard, the scoreboard and the report read it, so results outlive the logins.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.db.models_drill import (
    Drill,
    DrillEvent,
    DrillFlagSubmission,
    DrillParticipant,
    DrillScoreEvent,
    DrillStatus,
    DrillTeam,
    FirstBlood,
    Score,
    ScoreHistory,
    Submission,
)

log = logging.getLogger("app.services.account_cleanup")

# Set on the exercise (environment_config) to keep its accounts after cleanup.
KEEP_KEY = "keep_accounts"
NO_RESULT = {"points": 0, "score": 0, "flags": 0, "first_bloods": 0, "correct": 0, "wrong": 0}
_LIVE = {DrillStatus.SCHEDULED, DrillStatus.ACTIVE, DrillStatus.PAUSED}


def exercise_accounts_are_kept(drill: Drill) -> bool:
    return bool((drill.environment_config or {}).get(KEEP_KEY))


def final_roster(drill: Drill | None) -> list[dict[str, Any]]:
    """The results of players whose accounts are gone, with every field filled in.

    ``user_id`` is the id the account had; rosters saved before it was recorded get a negative one.
    """
    saved = ((drill.environment_config if drill else None) or {}).get("final_roster") or []
    return [
        {
            "user_id": row.get("user_id", -number),
            "username": row["username"],
            "side": row.get("side"),
            "team": row.get("team"),
            "points": int(row.get("points") or 0),
            "score": int(row.get("score", row.get("points")) or 0),
            "flags": int(row.get("flags") or 0),
            "first_bloods": int(row.get("first_bloods") or 0),
            "correct": int(row.get("correct") or 0),
            "wrong": int(row.get("wrong") or 0),
            # Older rosters did not record attempts, so silence cannot be told from them.
            "attempts_known": "correct" in row,
            "positions": row.get("positions") or [],
            "skills": row.get("skills") or {},
            "reached_at": datetime.fromisoformat(at) if (at := row.get("reached_at")) else None,
        }
        for number, row in enumerate(saved, start=1)
    ]


async def score_reached_at(db: AsyncSession, drill_id: int) -> dict[int, datetime]:
    """When each player last gained points of their own, which decides between equal scores."""
    rows = await db.execute(
        select(ScoreHistory.user_id, func.max(ScoreHistory.recorded_at))
        .where(ScoreHistory.drill_id == drill_id, ScoreHistory.points_change > 0)
        .group_by(ScoreHistory.user_id)
    )
    return {user_id: at for user_id, at in rows}


async def player_results(db: AsyncSession, drill_id: int) -> dict[int, dict[str, int]]:
    """Points, flags, first bloods and attempts per player.

    A team competition keeps points in the score ledger; everyone else's are on their own score.
    ``score`` is always the player's own score, which the leaderboard ranks by.
    """
    results: dict[int, dict[str, int]] = {}

    def of(user_id: int) -> dict[str, int]:
        return results.setdefault(user_id, dict(NO_RESULT))

    for user_id, points, flags in await db.execute(
        select(Score.user_id, Score.total_points, Score.flags_captured).where(
            Score.drill_id == drill_id
        )
    ):
        of(user_id).update(points=int(points or 0), score=int(points or 0), flags=int(flags or 0))
    for user_id, count in await db.execute(
        select(FirstBlood.user_id, func.count())
        .where(FirstBlood.drill_id == drill_id)
        .group_by(FirstBlood.user_id)
    ):
        of(user_id)["first_bloods"] = int(count)

    ledger: dict[int, dict[str, int]] = {}
    for scorer, kind, points, count in await db.execute(
        select(
            DrillScoreEvent.user_id,
            DrillScoreEvent.kind,
            func.sum(DrillScoreEvent.points),
            func.count(),
        )
        .where(DrillScoreEvent.drill_id == drill_id)
        .group_by(DrillScoreEvent.user_id, DrillScoreEvent.kind)
    ):
        if scorer is None:
            continue
        row = ledger.setdefault(scorer, {"points": 0, "flags": 0, "first_bloods": 0})
        row["points"] += int(points or 0)
        row["flags"] += int(count) if kind == "flag" else 0
        row["first_bloods"] += int(count) if kind == "first_blood" else 0
    for user_id, row in ledger.items():
        of(user_id).update(row)

    for user_id, is_correct, count in await db.execute(
        select(Submission.user_id, DrillFlagSubmission.is_correct, func.count())
        .join(Submission, Submission.id == DrillFlagSubmission.submission_id)
        .where(Submission.drill_id == drill_id)
        .group_by(Submission.user_id, DrillFlagSubmission.is_correct)
    ):
        of(user_id)["correct" if is_correct else "wrong"] = int(count)
    return results


async def exercise_accounts(db: AsyncSession, drill_id: int) -> list[User]:
    rows = await db.execute(
        select(User).where(User.created_for_drill_id == drill_id, User.role.in_(["red", "blue"]))
    )
    return list(rows.scalars().all())


def _is_over(drill: Drill) -> bool:
    """Ended with no machines left, so its own cleanup has already passed over its accounts."""
    env = drill.environment_config or {}
    cleaned = not env.get("provision_run_id") or env.get("cleanup_status") == "stopped"
    return drill.status not in _LIVE and cleaned


async def _accounts_left_behind(db: AsyncSession, drill: Drill) -> list[User]:
    """Players here whose own exercise ended earlier and spared them because this one still ran."""
    rows = await db.execute(
        select(User, Drill)
        .join(DrillParticipant, DrillParticipant.user_id == User.id)
        .join(Drill, Drill.id == User.created_for_drill_id)
        .where(
            DrillParticipant.drill_id == drill.id,
            Drill.id != drill.id,
            User.role.in_(["red", "blue"]),
        )
    )
    return [
        user
        for user, origin in rows.all()
        if _is_over(origin) and not exercise_accounts_are_kept(origin)
    ]


async def _save_results(db: AsyncSession, drill: Drill, users: list[User]) -> None:
    """Write what these players did into the exercise's final roster, before their rows go."""
    places = {
        user_id: (side, team)
        for user_id, side, team in (
            await db.execute(
                select(DrillParticipant.user_id, DrillParticipant.role, DrillTeam.name)
                .outerjoin(DrillTeam, DrillTeam.id == DrillParticipant.drill_team_id)
                .where(
                    DrillParticipant.drill_id == drill.id,
                    DrillParticipant.user_id.in_([u.id for u in users]),
                )
            )
        ).all()
    }
    from app.services.skills import saved_skills  # local: skills builds on teams, and teams on this

    results = await player_results(db, drill.id)
    reached = await score_reached_at(db, drill.id)
    learned = await saved_skills(db, drill.id, [u.id for u in users])
    env = dict(drill.environment_config or {})
    # Added to what is there: an account that was busy elsewhere is destroyed in a later pass.
    env["final_roster"] = [
        *(env.get("final_roster") or []),
        *(
            {
                "user_id": u.id,
                "username": u.sub,
                "side": places[u.id][0] if u.id in places else u.role,
                "team": places[u.id][1] if u.id in places else None,
                "reached_at": reached[u.id].isoformat() if u.id in reached else None,
                **results.get(u.id, NO_RESULT),
                **learned.get(u.id, {}),
            }
            for u in users
        ),
    ]
    drill.environment_config = env


async def _other_exercises(
    db: AsyncSession, drill_id: int, user_ids: list[int]
) -> dict[int, set[int]]:
    """Every other exercise these players took part in or scored in: exercise id -> player ids."""
    found: dict[int, set[int]] = {}
    for table in (DrillParticipant, Score, DrillScoreEvent, Submission):
        for other, user_id in await db.execute(
            select(table.drill_id, table.user_id)
            .where(
                table.user_id.in_(user_ids),
                table.drill_id != drill_id,
            )
            .distinct()
        ):
            if other is not None and user_id is not None:
                found.setdefault(other, set()).add(user_id)
    return found


async def purge_exercise_accounts(db: AsyncSession, drill: Drill) -> int:
    """Delete this exercise's temporary accounts. Returns how many were destroyed."""
    if exercise_accounts_are_kept(drill):
        return 0
    users = [*await exercise_accounts(db, drill.id), *await _accounts_left_behind(db, drill)]
    if not users:
        return 0
    ids = [u.id for u in users]
    # Never remove an account that another live exercise still uses.
    busy = set(
        (
            await db.execute(
                select(DrillParticipant.user_id)
                .join(Drill, Drill.id == DrillParticipant.drill_id)
                .where(
                    DrillParticipant.user_id.in_(ids),
                    DrillParticipant.drill_id != drill.id,
                    Drill.deleted_at.is_(None),
                    Drill.status.in_(_LIVE),
                )
            )
        )
        .scalars()
        .all()
    )
    doomed = [u for u in users if u.id not in busy]
    if not doomed:
        return 0
    doomed_ids = [u.id for u in doomed]

    await _save_results(db, drill, doomed)
    for other_id, players in (await _other_exercises(db, drill.id, doomed_ids)).items():
        other = await db.get(Drill, other_id)
        if other is not None:
            await _save_results(db, other, [u for u in doomed if u.id in players])

    await _remove_accounts(db, doomed)
    db.add(
        DrillEvent(
            drill_id=drill.id,
            kind="roster",
            title="Temporary accounts destroyed",
            detail=f"{len(doomed)} account(s) removed after the range was cleaned up",
            actor="system",
        )
    )
    await db.commit()
    log.info("account_cleanup.purged drill=%s accounts=%s", drill.id, len(doomed))
    return len(doomed)


async def delete_account(db: AsyncSession, user: User) -> None:
    """Delete one account. What it did stays in every exercise it played. The caller commits."""
    for drill_id in await _other_exercises(db, 0, [user.id]):
        drill = await db.get(Drill, drill_id)
        # Nothing to keep from an exercise that never started: the player just leaves its roster.
        if drill is not None and drill.actual_start_at is not None:
            await _save_results(db, drill, [user])
    await _remove_accounts(db, [user])


async def _remove_accounts(db: AsyncSession, doomed: list[User]) -> None:
    """Delete the accounts and what hangs off them. Their results must be saved before."""
    doomed_ids = [u.id for u in doomed]
    # The ledger keeps the name, so the report can still say who captured what.
    await db.execute(
        update(DrillScoreEvent)
        .where(DrillScoreEvent.user_id.in_(doomed_ids), DrillScoreEvent.created_by.is_(None))
        .values(
            created_by=select(User.sub).where(User.id == DrillScoreEvent.user_id).scalar_subquery()
        )
        .execution_options(synchronize_session=False)
    )
    # Be explicit about what hangs off the account, so it does not depend on the database cascading.
    await db.execute(
        update(DrillScoreEvent).where(DrillScoreEvent.user_id.in_(doomed_ids)).values(user_id=None)
    )
    await db.execute(
        update(DrillTeam)
        .where(DrillTeam.captain_user_id.in_(doomed_ids))
        .values(captain_user_id=None)
    )
    await db.execute(delete(DrillParticipant).where(DrillParticipant.user_id.in_(doomed_ids)))
    for user in doomed:
        await db.delete(user)
