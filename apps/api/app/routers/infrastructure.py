"""The Infrastructure page, for operators and admins. Nothing here changes Proxmox."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role, TokenData, require_role
from app.db.session import get_session
from app.services import infrastructure

router = APIRouter()


class NodeOut(BaseModel):
    name: str
    online: bool
    cpu: float | None  # share of all cores in use, 0 to 1
    cores: int | None
    memory_used: int | None
    memory_total: int | None


class UsedForOut(BaseModel):
    title: str
    drill_id: int | None  # None: saved for a scenario, no exercise uses it now


class MachineOut(BaseModel):
    vmid: int
    name: str
    node: str | None
    container: bool
    status: str  # what Proxmox says, or "missing" when it no longer has the machine
    cpu: float | None
    cores: int | None
    memory_used: int | None
    memory_total: int | None
    used_for: UsedForOut | None  # None: not one of OxBlood's


class StorageOut(BaseModel):
    name: str
    holds: list[str]
    free: int | None
    total: int | None
    low: bool


class StorageListOut(BaseModel):
    items: list[StorageOut]
    error: str | None


class TemplateOut(BaseModel):
    name: str
    present: bool | None  # None: Proxmox could not be asked
    needed_by: list[str]


class TemplateListOut(BaseModel):
    items: list[TemplateOut]
    error: str | None


class NetworkOut(BaseModel):
    name: str
    used_by: str | None  # None: shared by every scenario
    present: bool | None


class NetworkListOut(BaseModel):
    items: list[NetworkOut]
    conflicts: list[str]
    error: str | None


class InfrastructureOut(BaseModel):
    proxmox: Literal["connected", "not_set_up", "refused", "unreachable"]
    node: str | None  # where ranges are built, when that is known
    checked_at: str
    nodes: list[NodeOut]
    nodes_error: str | None
    machines: list[MachineOut]
    storage: StorageListOut
    templates: TemplateListOut
    networks: NetworkListOut


@router.get("", summary="Proxmox, machines, storage, templates and networks at a glance")
async def get_infrastructure(
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER)),
) -> InfrastructureOut:
    """Admins see every machine on the host; operators see the ones OxBlood uses."""
    data = await infrastructure.overview(db, all_machines=token.role == Role.ADMIN.value)
    return InfrastructureOut.model_validate(data)
