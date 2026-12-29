"""Work skills: the catalogue behind them, and each player's own practice record."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role, TokenData, require_role
from app.db.models import User
from app.db.session import get_session
from app.services.nice import nice
from app.services.skills import player_skills

router = APIRouter()


class PositionOut(BaseModel):
    id: str
    side: Literal["red", "blue"]
    name: str
    about: str
    #: The skills it leads to, in plain words. Empty: not measured yet.
    skills: list[str]
    #: Held by the captain, so it cannot be chosen.
    captain: bool


class PositionListOut(BaseModel):
    positions: list[PositionOut]


class ProofOut(BaseModel):
    exercise: str
    step: str
    round: int | None = None
    at: datetime | None = None
    state: Literal["shown", "team"]


class StatementOut(BaseModel):
    code: str
    label: str
    kind: Literal["skill", "task"]
    state: Literal["shown", "team", "open"]
    proofs: list[ProofOut]


class JobOut(BaseModel):
    code: str
    name: str
    side: Literal["red", "blue"]
    #: False: no scenario step shows its skills yet.
    measured: bool
    played: bool
    #: How many the job has in NICE.
    tasks: int
    skills: int
    statements: list[StatementOut]


class PositionHeldOut(BaseModel):
    name: str
    times: int


class PlayerSkillsOut(BaseModel):
    user: str
    #: The version of the NICE Framework.
    version: str
    #: Exercises that recorded skills.
    exercises: int
    positions: list[PositionHeldOut]
    jobs: list[JobOut]


@router.get("/positions", response_model=PositionListOut)
async def list_positions(_token: TokenData = Depends(require_role(*Role))) -> Any:
    """The positions a player can have in a team."""
    return {
        "positions": [
            {
                "id": p.id,
                "side": p.side,
                "name": p.name,
                "about": p.about,
                "skills": nice().labels(p.skills),
                "captain": p.captain,
            }
            for p in nice().positions.values()
        ]
    }


@router.get("/mine", response_model=PlayerSkillsOut)
async def my_skills(
    db: AsyncSession = Depends(get_session), token: TokenData = Depends(require_role(*Role))
) -> Any:
    """The caller's own practice record."""
    user = (await db.execute(select(User).where(User.sub == token.sub))).scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=404, detail="This sign-in has no account.")
    return await player_skills(db, user)


@router.get("/players/{user_id}", response_model=PlayerSkillsOut)
async def skills_of(
    user_id: int,
    db: AsyncSession = Depends(get_session),
    _token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER)),
) -> Any:
    """One player's practice record, for the teacher."""
    user = await db.get(User, user_id)
    if user is None or user.role not in {Role.RED.value, Role.BLUE.value}:
        raise HTTPException(status_code=404, detail="Player not found")
    return await player_skills(db, user)
