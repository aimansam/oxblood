"""Show, start and undo an update of OxBlood itself (see services/app_update.py)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role, TokenData, require_role
from app.core.config import settings
from app.db.session import get_session
from app.services import app_update as svc

router = APIRouter(dependencies=[Depends(require_role(Role.ADMIN))])


class UpdateProgress(BaseModel):
    """What the server says about the last or running update."""

    state: str = Field(
        description="requested, no_answer, running, done, refused, failed or rolled_back"
    )
    action: str = "update"
    step: str = ""
    target: str = ""
    message: str = ""
    updated_at: str = ""


class UpdateChanges(BaseModel):
    features: list[str] = Field(description="Newest first")
    fixes: list[str] = Field(description="Newest first")
    other: int = Field(description="Number of docs, test and internal changes")


class UpdateInfo(BaseModel):
    current: str = Field(
        description="Running version: v1.2.3, or sha-1a2b3c4 between releases; empty in a local build"
    )
    current_build: str = Field(description="Commit it was built from, e.g. 1a2b3c4")
    built_at: str
    latest: str = Field(description="Newest released version; empty when unknown")
    latest_build: str
    latest_built_at: str
    available: bool
    changes: UpdateChanges = Field(description="What changed between the two")
    lookup_error: str | None
    previous: str = Field(description="Version used before the last update; empty when none")
    ready: bool = Field(description="scripts/update.sh --setup was run on this server")
    blocked: str | None = Field(description="Why an update has to wait")
    progress: UpdateProgress | None


class UpdateRequest(BaseModel):
    action: Literal["update", "back"]
    version: str = Field(default="", pattern=r"^(v\d{1,6}\.\d{1,6}\.\d{1,6}|sha-[0-9a-f]{7})?$")


@router.get("/update", summary="Running and newest version, and the progress of an update")
async def get_update(
    db: Annotated[AsyncSession, Depends(get_session)], refresh: bool = False
) -> UpdateInfo:
    latest = await svc.latest_version(refresh=refresh)
    progress = svc.progress()
    return UpdateInfo(
        current=svc.current_name(),
        current_build=settings.build_sha[:7],
        built_at=settings.build_date,
        latest=latest.name,
        latest_build=latest.sha[:7],
        latest_built_at=latest.built_at,
        available=latest.newer,
        changes=UpdateChanges.model_validate(latest.changes, from_attributes=True),
        lookup_error=latest.error,
        previous=svc.previous_version(),
        ready=svc.service_ready(),
        blocked=await svc.blocked_reason(db),
        progress=UpdateProgress.model_validate(progress) if progress.get("state") else None,
    )


@router.post(
    "/update",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ask the server to update OxBlood, or to go back to the version before",
)
async def start_update(
    body: UpdateRequest,
    db: Annotated[AsyncSession, Depends(get_session)],
    token: Annotated[TokenData, Depends(require_role(Role.ADMIN))],
) -> dict[str, str]:
    try:
        await svc.request(body.action, body.version, token.sub, db)
    except svc.UpdateError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    return {"status": "requested"}
