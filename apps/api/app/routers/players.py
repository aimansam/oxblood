"""Every player account, for operators: which exercises each one is in and who has signed in.

``GET /api/v1/auth/users`` lists all accounts (operators and admins too) and stays admin only.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role, TokenData, require_role
from app.db.models import AuditAction, AuditLog, User
from app.db.models_drill import Drill, DrillParticipant, DrillTeam
from app.db.session import get_session
from app.routers.auth import forget_failed_logins
from app.services.users import generate_password, set_password

router = APIRouter()


class PlayerExerciseOut(BaseModel):
    drill_id: int
    title: str
    status: str
    side: str
    team: str | None = None


class PlayerOut(BaseModel):
    id: int
    sub: str
    role: str
    disabled: bool
    last_login_at: str | None = None
    # Newest exercise first. Deleted exercises and ones the player was taken out of are left out.
    exercises: list[PlayerExerciseOut]


class PlayerListOut(BaseModel):
    players: list[PlayerOut]


@router.get("", summary="Every Red and Blue account with its exercises (operators and admins)")
async def list_players(
    db: AsyncSession = Depends(get_session),
    _token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER)),
) -> PlayerListOut:
    users = (
        await db.execute(
            select(User)
            .where(User.role.in_([Role.RED.value, Role.BLUE.value]))
            .order_by(User.sub, User.id)
        )
    ).scalars()
    rows = await db.execute(
        select(
            DrillParticipant.user_id,
            DrillParticipant.role,
            Drill.id,
            Drill.title,
            Drill.status,
            DrillTeam.name,
        )
        .join(Drill, Drill.id == DrillParticipant.drill_id)
        .outerjoin(DrillTeam, DrillTeam.id == DrillParticipant.drill_team_id)
        .where(
            Drill.deleted_at.is_(None),
            DrillParticipant.status.not_in(["removed", "left"]),
        )
        .order_by(Drill.id.desc())
    )
    exercises: dict[int, list[PlayerExerciseOut]] = {}
    for user_id, side, drill_id, title, status, team in rows:
        exercises.setdefault(user_id, []).append(
            PlayerExerciseOut(
                drill_id=drill_id, title=title, status=status.value, side=side, team=team
            )
        )
    return PlayerListOut(
        players=[
            PlayerOut(
                id=u.id,
                sub=u.sub,
                role=u.role,
                disabled=u.disabled,
                last_login_at=u.last_login_at.isoformat() if u.last_login_at else None,
                exercises=exercises.get(u.id, []),
            )
            for u in users
        ]
    )


class NewPasswordOut(BaseModel):
    username: str
    password: str


@router.post("/{user_id}/password", summary="Give an account a new password, shown once")
async def new_password(
    user_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER)),
) -> NewPasswordOut:
    """For someone who forgot theirs. Leaders can do this for Red and Blue, admins for every account.

    The person has to choose their own password at the next sign-in, and is signed out until then.
    """
    user = await db.get(User, user_id)
    is_player = user is not None and user.role in {Role.RED.value, Role.BLUE.value}
    if user is None or not (is_player or token.role == Role.ADMIN.value):
        raise HTTPException(status_code=404, detail="Player not found")
    if user.sub == token.sub:
        raise HTTPException(
            status_code=409, detail="Change your own password under Settings, Account."
        )
    if user.disabled:
        raise HTTPException(
            status_code=409, detail="This account is disabled. An admin can enable it in Settings."
        )
    password = generate_password()
    await set_password(db, user=user, new_password=password)
    user.must_change_password = True
    db.add(
        AuditLog(
            action=AuditAction.PASSWORD_RESET_ISSUED,
            actor=token.sub,
            details={"target_sub": user.sub},
        )
    )
    await db.commit()
    forget_failed_logins(user.sub)
    return NewPasswordOut(username=user.sub, password=password)
