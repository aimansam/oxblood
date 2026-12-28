"""Every player account, for operators: which exercises each one is in and who has signed in.

``GET /api/v1/auth/users`` lists all accounts (operators and admins too) and stays admin only.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role, TokenData, require_role
from app.db.models import User
from app.db.models_drill import Drill, DrillParticipant, DrillTeam
from app.db.session import get_session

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
