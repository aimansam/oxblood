"""The list of reports. One exercise's report is ``/api/v2/drills/{id}/quality``."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role, require_role
from app.db.session import get_session
from app.routers.drills_v2.schemas import ReportListOut
from app.services.exercise_results import list_reports

router = APIRouter()


@router.get(
    "",
    response_model=ReportListOut,
    dependencies=[Depends(require_role(Role.ADMIN, Role.LEADER))],
)
async def get_reports(db: AsyncSession = Depends(get_session)):
    """Every finished exercise that was played, the latest first, and who won it."""
    return {"reports": await list_reports(db)}
