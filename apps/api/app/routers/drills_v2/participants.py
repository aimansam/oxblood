"""Participant roster and announcement endpoints."""

from __future__ import annotations

import logging
import secrets

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role, TokenData, current_token, require_role
from app.db.models import User
from app.db.models_drill import (
    DrillEvent,
    DrillParticipant,
    DrillStatus,
    DrillTeam,
)
from app.db.session import get_session
from app.services import teams as team_service
from app.services.account_cleanup import KEEP_KEY, exercise_accounts, purge_exercise_accounts
from app.services.drill_service import (
    add_participant,
    create_announcement,
    get_drill,
    list_drill_announcements,
    list_drill_participants,
    remove_participant,
)
from app.services.users import create_user, generate_password, username_base

from .access import _require_viewer
from .schemas import AnnouncementCreate, CandidateListOut, ParticipantAdd, ParticipantListOut

router = APIRouter()
log = logging.getLogger("app.routers.drills_v2")

# Operators can adjust the roster while a drill is being prepared or is running;
# it closes only once the exercise has ended.
ROSTER_EDITABLE_STATUSES = {
    DrillStatus.SCHEDULED,
    DrillStatus.ACTIVE,
    DrillStatus.PAUSED,
}


def _roster_locked(drill) -> bool:
    return drill.status not in ROSTER_EDITABLE_STATUSES


# ============================================================================
# Participants
# ============================================================================


@router.get(
    "/{drill_id}/participants", response_model=ParticipantListOut, response_model_exclude_unset=True
)
async def get_participants(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER)),
):
    """Get all participants in a drill."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    participants = await list_drill_participants(db, drill_id)
    user_ids = [p.user_id for p in participants]
    users_by_id = {}
    if user_ids:
        result = await db.execute(select(User).where(User.id.in_(user_ids)))
        users_by_id = {u.id: u for u in result.scalars().all()}
    return {
        "participants": [
            {
                "id": p.id,
                "user_id": p.user_id,
                "sub": users_by_id[p.user_id].sub if p.user_id in users_by_id else None,
                "username": users_by_id[p.user_id].sub if p.user_id in users_by_id else None,
                "team_id": p.team_id,
                "role": p.role,
                "status": p.status,
                "joined_at": p.joined_at.isoformat() if p.joined_at else None,
                "last_login_at": (
                    users_by_id[p.user_id].last_login_at.isoformat()  # type: ignore[union-attr]
                    if p.user_id in users_by_id and users_by_id[p.user_id].last_login_at
                    else None
                ),
            }
            for p in participants
        ]
    }


@router.get(
    "/{drill_id}/roster-candidates",
    response_model=CandidateListOut,
    response_model_exclude_unset=True,
)
async def get_roster_candidates(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER)),
):
    """Return eligible Red/Blue accounts for the operator roster."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    enrolled_ids = (
        (
            await db.execute(
                select(DrillParticipant.user_id).where(DrillParticipant.drill_id == drill_id)
            )
        )
        .scalars()
        .all()
    )
    users = (
        (
            await db.execute(
                select(User)
                .where(User.role.in_([Role.RED.value, Role.BLUE.value]), User.disabled.is_(False))
                .order_by(User.role, User.sub)
            )
        )
        .scalars()
        .all()
    )
    enrolled = {int(user_id) for user_id in enrolled_ids}
    return {
        "drill_id": drill.id,
        "drill_status": drill.status.value,
        "candidates": [
            {
                "id": user.id,
                "sub": user.sub,
                "role": user.role,
                "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
                "temporary": user.created_for_drill_id not in {None, drill_id},
            }
            for user in users
            if user.id not in enrolled
        ],
    }


@router.post("/{drill_id}/participants")
async def post_participant(
    drill_id: int,
    data: ParticipantAdd,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER)),
):
    """Add a participant to a drill."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    if _roster_locked(drill):
        raise HTTPException(status_code=409, detail="Roster is locked after the drill ends.")
    side = str(data.role or "").lower()
    if side not in {"red", "blue"}:
        raise HTTPException(status_code=422, detail="Participant side must be red or blue.")
    user = await db.get(User, data.user_id)
    if user is None or user.disabled:
        raise HTTPException(status_code=404, detail="Eligible participant account not found")
    if str(user.role or "").lower() != side:
        raise HTTPException(
            status_code=422,
            detail=f"Account {user.sub!r} has role {user.role!r}; enroll it on the matching side.",
        )
    team = None
    if data.team_id is not None:
        try:
            team = await team_service.get_team(db, drill_id, data.team_id)
        except team_service.TeamError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
    try:
        participant = await add_participant(
            db,
            drill_id,
            data.user_id,
            None,
            side,
            drill_team_id=team.id if team else None,
        )
        if team is not None and await team_service.team_captain(db, team) is None:
            await team_service.elect_captain(db, team)
        db.add(
            DrillEvent(
                drill_id=drill_id,
                kind="roster",
                title=f"{side.title()} participant enrolled",
                detail=user.sub,
                side=side,
                actor=token.sub,
            )
        )
        await db.commit()
        return {
            "message": "Participant added",
            "participant_id": participant.id,
            "team_id": team.id if team else None,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


class BulkPlayerRow(BaseModel):
    name: str
    side: str = Field(pattern="^(red|blue)$")
    team_id: int | None = None


class BulkPlayers(BaseModel):
    names: list[str] | None = None
    side: str = Field(default="red", pattern="^(red|blue)$")
    team_id: int | None = None
    rows: list[BulkPlayerRow] | None = None


def _username(name: str, taken: set[str]) -> str:
    base = username_base(name)
    candidate, n = base, 1
    while candidate in taken:
        n += 1
        candidate = f"{base}{n}"
    taken.add(candidate)
    return candidate


async def _taken_usernames(db: AsyncSession, names: list[str]) -> set[str]:
    """Existing usernames that start like the ones these names would get."""
    taken: set[str] = set()
    for base in {username_base(name) for name in names}:
        rows = await db.execute(select(User.sub).where(func.lower(User.sub).like(f"{base}%")))
        taken.update(sub.lower() for sub in rows.scalars())
    return taken


async def _enroll_new(
    db: AsyncSession,
    drill_id: int,
    name: str,
    side: str,
    team: DrillTeam | None,
    taken: set[str],
    actor: str,
    must_change_password: bool = True,
) -> dict:
    """Create one account for this exercise (marked, so it is destroyed after cleanup) and enroll it."""
    username = _username(name, taken)
    password = generate_password()
    user = await create_user(db, sub=username, password=password, role=side)
    user.created_for_drill_id = drill_id
    user.must_change_password = must_change_password
    db.add(
        DrillParticipant(
            drill_id=drill_id,
            user_id=user.id,
            role=side,
            status="registered",
            drill_team_id=team.id if team else None,
        )
    )
    db.add(
        DrillEvent(
            drill_id=drill_id,
            kind="roster",
            title=f"{side.title()} participant created and enrolled",
            detail=username,
            side=side,
            actor=actor,
        )
    )
    return {
        "name": name,
        "username": username,
        "password": password,
        "role": side,
        "team_id": team.id if team else None,
        "must_change_password": must_change_password,
    }


@router.post("/{drill_id}/participants/test", status_code=201)
async def post_test_players(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER)),
):
    """One Red and one Blue throwaway account for a dry run. They are destroyed after cleanup."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    if _roster_locked(drill):
        raise HTTPException(status_code=409, detail="Roster is locked after the drill ends.")
    enrolled = int(
        await db.scalar(
            select(func.count(DrillParticipant.id)).where(DrillParticipant.drill_id == drill_id)
        )
        or 0
    )
    if enrolled + 2 > (drill.max_participants or 10):
        raise HTTPException(
            status_code=409,
            detail=f"Two more players do not fit: {enrolled} of {drill.max_participants or 10} "
            "seats are taken.",
        )
    tag = secrets.token_hex(2)
    names = {side: f"test {side} {tag}" for side in ("red", "blue")}
    taken = await _taken_usernames(db, list(names.values()))
    # In a team competition only a player in a team can score for it.
    teams = await team_service.smallest_opponents(db, drill_id)
    created = [
        await _enroll_new(db, drill_id, name, side, teams.get(side), taken, token.sub, False)
        for side, name in names.items()
    ]
    await db.flush()
    for team in teams.values():
        if await team_service.team_captain(db, team) is None:
            await team_service.elect_captain(db, team)
    await db.commit()
    return {"players": created}


class KeepAccounts(BaseModel):
    keep: bool


@router.put("/{drill_id}/accounts")
async def put_keep_accounts(
    drill_id: int,
    data: KeepAccounts,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER)),
):
    """Keep (or destroy, the default) the accounts created for this exercise after its range is cleaned up."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    env = dict(drill.environment_config or {})
    if data.keep:
        env[KEEP_KEY] = True
    else:
        env.pop(KEEP_KEY, None)
    drill.environment_config = env
    await db.commit()
    return {
        "keep_accounts": bool(data.keep),
        "temporary_accounts": len(await exercise_accounts(db, drill_id)),
    }


@router.post("/{drill_id}/accounts/purge")
async def post_purge_accounts(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN)),
):
    """Destroy this exercise's temporary accounts now. Only once the exercise is over and cleaned up."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    env = drill.environment_config or {}
    if (
        drill.status not in {DrillStatus.COMPLETED, DrillStatus.CANCELLED}
        or env.get("cleanup_status") == "stopping"
    ):
        raise HTTPException(
            status_code=409,
            detail="The exercise must be finished before its accounts are destroyed.",
        )
    if env.get("provision_run_id") and env.get("cleanup_status") != "stopped":
        raise HTTPException(status_code=409, detail="Finish VM cleanup first.")
    return {"destroyed": await purge_exercise_accounts(db, drill)}


@router.post("/{drill_id}/participants/bulk", status_code=201)
async def post_participants_bulk(
    drill_id: int,
    data: BulkPlayers,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER)),
):
    """Create accounts from a pasted list of names and enroll them. Passwords are returned once."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    if _roster_locked(drill):
        raise HTTPException(status_code=409, detail="Roster is locked after the drill ends.")
    entries: list[tuple[str, str, int | None]] = []
    if data.rows is not None:
        entries = [
            (row.name.strip(), row.side, row.team_id)
            for row in data.rows
            if row.name and row.name.strip()
        ]
    elif data.names is not None:
        entries = [
            (name.strip(), data.side, data.team_id) for name in data.names if name and name.strip()
        ]
    if not entries:
        raise HTTPException(status_code=422, detail="Give at least one name.")
    if len(entries) > 40:
        raise HTTPException(status_code=422, detail="At most 40 players can be created at once.")
    team_ids = {team_id for _, _, team_id in entries if team_id is not None}
    teams: dict[int, DrillTeam] = {}
    if team_ids:
        team_rows = (
            await db.execute(
                select(DrillTeam).where(DrillTeam.drill_id == drill_id, DrillTeam.id.in_(team_ids))
            )
        ).scalars()
        teams = {team.id: team for team in team_rows}
        if len(teams) != len(team_ids):
            raise HTTPException(status_code=404, detail="Team not found in this drill.")
    enrolled = int(
        await db.scalar(
            select(func.count(DrillParticipant.id)).where(DrillParticipant.drill_id == drill_id)
        )
        or 0
    )
    limit = drill.max_participants or 10
    if enrolled + len(entries) > limit:
        raise HTTPException(
            status_code=409,
            detail=f"{len(entries)} players do not fit: {enrolled} of {limit} seats are taken.",
        )
    taken = await _taken_usernames(db, [name for name, _, _ in entries])
    created = [
        await _enroll_new(
            db,
            drill_id,
            name,
            side,
            teams.get(team_id) if team_id is not None else None,
            taken,
            token.sub,
        )
        for name, side, team_id in entries
    ]
    await db.flush()
    for team in teams.values():
        if await team_service.team_captain(db, team) is None:
            await team_service.elect_captain(db, team)
    await db.commit()
    return {"players": created}


@router.delete("/{drill_id}/participants/{user_id}")
async def delete_participant(
    drill_id: int,
    user_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER)),
):
    """Remove a participant from a drill."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    if _roster_locked(drill):
        raise HTTPException(status_code=409, detail="Roster is locked after the drill ends.")
    participant = (
        await db.execute(
            select(DrillParticipant).where(
                DrillParticipant.drill_id == drill_id,
                DrillParticipant.user_id == user_id,
            )
        )
    ).scalar_one_or_none()
    removed = await remove_participant(db, drill_id, user_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Participant not found")
    if participant is not None and participant.drill_team_id is not None:
        team = await db.get(DrillTeam, participant.drill_team_id)
        if team is not None and await team_service.team_captain(db, team) is None:
            await team_service.elect_captain(db, team)
    user = await db.get(User, user_id)
    db.add(
        DrillEvent(
            drill_id=drill_id,
            kind="roster",
            title="Participant removed from roster",
            detail=user.sub if user else str(user_id),
            side=participant.role if participant else None,
            actor=token.sub,
        )
    )
    await db.commit()
    return {"message": "Participant removed"}


# ============================================================================
# Announcements
# ============================================================================


@router.get("/{drill_id}/announcements")
async def get_announcements(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    """Get all announcements for a drill."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(db, drill_id, token)
    announcements = await list_drill_announcements(db, drill_id)
    return {
        "announcements": [
            {
                "id": a.id,
                "title": a.title,
                "content": a.content,
                "priority": a.priority,
                "published_by": a.published_by,
                "published_at": a.published_at.isoformat() if a.published_at else None,
            }
            for a in announcements
        ]
    }


@router.post(
    "/{drill_id}/announcements", dependencies=[Depends(require_role(Role.ADMIN, Role.LEADER))]
)
async def post_announcement(
    drill_id: int,
    data: AnnouncementCreate,
    db: AsyncSession = Depends(get_session),
):
    """Create a drill announcement."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    try:
        announcement = await create_announcement(
            db, drill_id, data.title, data.content, data.priority
        )
        return {"message": "Announcement created", "announcement_id": announcement.id}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
