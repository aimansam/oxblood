"""Drill CRUD, status, access and console endpoints."""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role, TokenData, current_token, require_role
from app.db import models as catalog_models
from app.db.models import User
from app.db.models_drill import (
    DrillParticipant,
    DrillStatus,
)
from app.db.session import get_session
from app.modules.drills.lifecycle import (
    drill_to_dict,
    is_building,
    public_environment,
)
from app.modules.drills.lifecycle import (
    lifecycle_snapshot as _drill_lifecycle,
)
from app.modules.drills.lifecycle import (
    needs_provision_cleanup as _drill_needs_provision_cleanup,
)
from app.modules.drills.lifecycle import (
    provision_phase as _provision_phase,
)
from app.modules.drills.lifecycle import (
    provision_run_id as _drill_provision_run_id,
)
from app.modules.drills.lock import (
    assert_environment_owner,
    environment_lock_status,
)
from app.services.account_cleanup import purge_exercise_accounts
from app.services.activity import recent_activity
from app.services.drill_service import (
    cancel_drill,
    create_drill,
    duplicate_drill,
    get_drill,
    list_drills,
    timeout_drill,
    timeout_overdue_drills,
    update_drill,
)
from app.services.exercise_clock import exercise_clock
from app.services.matches import run_id_for_viewer, run_ids
from app.services.proxmox import (
    ProxmoxAPIError,
    ProxmoxNotConfiguredError,
    list_virtual_machines,
)
from app.services.range_machines import registered_vmids

from .access import (
    _asset_credentials,
    _asset_side,
    _can_view_asset,
    _can_view_credentials,
    _competitor_token,
    _get_runner,
    _is_operator,
    _participant_can_access,
    _require_participant_workspace_access,
    _require_viewer,
)
from .health import _range_health, _refresh_drill_provision_state
from .provisioning import _stop_drill_provision_run
from .schemas import (
    ActivityOut,
    ConsoleRequest,
    DrillCreate,
    DrillListOut,
    DrillOut,
    DrillStatusOut,
    DrillUpdate,
    EnvironmentLockOut,
    RangeHealthOut,
    RangeStatusOut,
)

router = APIRouter()
log = logging.getLogger("app.routers.drills_v2")


# ============================================================================
# Drill CRUD
# ============================================================================


@router.get("", response_model=DrillListOut)
async def get_drills(
    status: DrillStatus | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER, Role.RED, Role.BLUE)),
):
    """List drills with optional status filter; players get only the ones they are enrolled in."""
    if status in (None, DrillStatus.ACTIVE):
        timed_out = await timeout_overdue_drills(db)
        for drill in timed_out:
            await _stop_drill_provision_run(db, drill)
    drills = await list_drills(db, status=status, skip=skip, limit=limit)
    if not _is_operator(token):
        user = (await db.execute(select(User).where(User.sub == token.sub))).scalar_one_or_none()
        if user is None:
            drills = []
        else:
            enrolled = (
                (
                    await db.execute(
                        select(DrillParticipant.drill_id).where(
                            DrillParticipant.user_id == user.id,
                            DrillParticipant.status.notin_(["removed", "left"]),
                        )
                    )
                )
                .scalars()
                .all()
            )
            enrolled_ids = {int(drill_id) for drill_id in enrolled}
            drills = [
                drill
                for drill in drills
                if drill.id in enrolled_ids
                and drill.status
                in {
                    DrillStatus.SCHEDULED,
                    DrillStatus.ACTIVE,
                    DrillStatus.PAUSED,
                }
            ]
    return {"drills": [drill_to_dict(drill) for drill in drills]}


@router.get(
    "/environment-lock", response_model=EnvironmentLockOut, response_model_exclude_unset=True
)
async def get_environment_lock(
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER)),
):
    """Return the owner of the single shared drill environment."""
    return await environment_lock_status(db)


@router.get("/range-status", response_model=RangeStatusOut)
async def get_range_status(
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER)),
):
    """Proxmox and the range machines at a glance, for operators as well as admins."""
    try:
        # The Proxmox client blocks, and an unreachable host blocks until it times out.
        guests = await asyncio.to_thread(list_virtual_machines)
    except ProxmoxNotConfiguredError:
        return {"proxmox": "not_set_up"}
    except ProxmoxAPIError:
        return {"proxmox": "unreachable"}
    ours = await registered_vmids(db)
    running = sum(1 for g in guests if g["vmid"] in ours and g["status"] == "running")
    return {"proxmox": "connected", "machines_running": running, "machines_total": len(ours)}


@router.get("/activity", response_model=ActivityOut)
async def get_activity(
    limit: int = Query(8, ge=1, le=50),
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN, Role.LEADER)),
):
    """What happened lately, across all exercises."""
    return {"items": await recent_activity(db, limit)}


@router.post("")
async def post_drill(
    data: DrillCreate,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN)),
):
    """Create a scheduled drill for Admin-managed scheduling workflows."""
    try:
        actor = (await db.execute(select(User).where(User.sub == token.sub))).scalar_one_or_none()
        drill = await create_drill(
            db,
            **data.model_dump(),
            created_by=actor.id if actor else None,
        )
        return {"message": "Drill created", "drill_id": drill.id}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.delete(
    "/{drill_id}/announcements/{announcement_id}",
    dependencies=[Depends(require_role(Role.ADMIN, Role.LEADER))],
)
async def remove_announcement(
    drill_id: int,
    announcement_id: int,
    db: AsyncSession = Depends(get_session),
):
    """Delete a drill announcement."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    from app.services.drill_service import delete_announcement as svc_delete_announcement

    deleted = await svc_delete_announcement(db, announcement_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Announcement not found")
    return {"message": "Announcement deleted"}


@router.get("/{drill_id}", response_model=DrillOut)
async def get_drill_endpoint(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    """Get drill details."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(db, drill.id, token)
    if drill.status == DrillStatus.ACTIVE:
        timed = await timeout_drill(db, drill.id)
        if timed and timed.status != DrillStatus.ACTIVE:
            await _stop_drill_provision_run(db, timed)
            drill = timed
    elif (
        drill.status == DrillStatus.COMPLETED
        and (drill.environment_config or {}).get("timeout_status") == "reached"
        and _drill_needs_provision_cleanup(drill)
    ):
        await _stop_drill_provision_run(db, drill)
    await _require_participant_workspace_access(db, drill, token)
    await db.refresh(drill)
    return drill_to_dict(drill)


@router.get("/{drill_id}/status", response_model=DrillStatusOut, response_model_exclude_unset=True)
async def get_drill_status(
    drill_id: int,
    refresh: bool = Query(True),
    db: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    """Return drill lifecycle status and optionally refresh VM states from PVE."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(db, drill.id, token)
    if refresh:
        provision = await _refresh_drill_provision_state(db, drill)
    else:
        provision = {
            "run_id": _drill_provision_run_id(drill),
            "provision_phase": _provision_phase(drill.environment_config or {}),
            "lifecycle": _drill_lifecycle(drill),
            "assets": [],
            "errors": [],
        }
    return {
        "drill_id": drill.id,
        "status": drill.status.value if hasattr(drill.status, "value") else str(drill.status),
        "lifecycle": _drill_lifecycle(drill),
        "environment_config": public_environment(drill.environment_config) or {},
        "provision": provision,
    }


@router.get(
    "/{drill_id}/range-health", response_model=RangeHealthOut, response_model_exclude_unset=True
)
async def get_drill_range_health(
    drill_id: int,
    refresh: bool = Query(True),
    db: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    """Human-facing readiness checks for the drill's cyber range."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(db, drill.id, token)
    if refresh:
        try:
            await _refresh_drill_provision_state(db, drill)
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "oxblood.range_health_refresh_failed drill_id=%s err=%s",
                drill_id,
                exc,
            )
            drill = await get_drill(db, drill_id)
            if not drill:
                raise HTTPException(status_code=404, detail="Drill not found")
    return await _range_health(db, drill, token)


@router.get("/{drill_id}/access")
async def get_drill_access(
    drill_id: int,
    match: int | None = Query(None, description="Operators: which match's range copy to list"),
    db: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    """Role-aware VM access inventory for the active drill UI."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(db, drill.id, token)
    env = drill.environment_config or {}
    run_id = await run_id_for_viewer(db, drill, token, match)
    if run_id is None:
        return {
            "run_id": None,
            "role": token.role if token else "anonymous",
            "assets": [],
            "message": "No provision run has been recorded for this drill yet.",
        }

    run = (
        await db.execute(select(catalog_models.Run).where(catalog_models.Run.id == run_id))
    ).scalar_one_or_none()
    if run is None:
        return {
            "run_id": run_id,
            "role": token.role if token else "anonymous",
            "assets": [],
            "message": f"Provision run {run_id} was not found.",
        }

    scenario = None
    if drill.scenario_id:
        scenario = (
            await db.execute(
                select(catalog_models.Scenario).where(
                    catalog_models.Scenario.id == drill.scenario_id
                )
            )
        ).scalar_one_or_none()
    scenario_spec = ((scenario.spec if scenario else None) or {}).get("spec") or (
        (scenario.spec if scenario else None) or {}
    )
    scenario_access = scenario_spec.get("access") or {}
    viewer = await _competitor_token(db, drill_id, token)
    assets_spec = scenario_spec.get("assets") or []
    specs_by_role = {
        str(spec.get("role")): spec
        for spec in assets_spec
        if isinstance(spec, dict) and spec.get("role")
    }

    assets = (
        (
            await db.execute(
                select(catalog_models.Asset)
                .where(catalog_models.Asset.run_id == run_id)
                .order_by(catalog_models.Asset.role, catalog_models.Asset.id)
            )
        )
        .scalars()
        .all()
    )

    rows = []
    for asset in assets:
        role_text = str(asset.role or "")
        role_parts = role_text.rsplit("_", 1)
        base_role = role_parts[0] if len(role_parts) == 2 and role_parts[1].isdigit() else role_text
        asset_spec = specs_by_role.get(asset.role) or specs_by_role.get(base_role) or {}
        side = _asset_side(asset.role, scenario_access)
        if not _can_view_asset(side, viewer):
            continue
        if not await _participant_can_access(db, drill_id, token, side):
            continue
        credentials = _asset_credentials(asset.role, asset_spec)
        status_value = asset.status.value if hasattr(asset.status, "value") else str(asset.status)
        rows.append(
            {
                "id": asset.id,
                "run_id": asset.run_id,
                "role": asset.role,
                "side": side,
                "kind": asset.kind,
                "template": asset.template,
                "networks": asset_spec.get("networks") or [],
                "status": status_value,
                "pve_vmid": asset.pve_vmid,
                "pve_node": asset.pve_node,
                "ip": asset.pve_ip,
                "error": asset.error,
                "seeded": env.get("provision_status") == "started",
                "seed_status": "Seeded"
                if env.get("provision_status") == "started"
                else "Pending seed",
                "credentials": credentials if _can_view_credentials(side, viewer) else None,
                "console_available": bool(
                    asset.pve_vmid
                    and asset.pve_node
                    and status_value == "running"
                    and (
                        str(getattr(viewer, "role", "") or "").lower() in {"admin", "leader"}
                        or side in {"red", "blue"}
                    )
                ),
                "console_message": (
                    "Open the assigned workstation console."
                    if status_value == "running"
                    else "Console opens when this workstation is running."
                ),
            }
        )

    return {
        "run_id": run_id,
        "provision_status": env.get("provision_status"),
        "cleanup_status": env.get("cleanup_status"),
        "role": token.role if token else "anonymous",
        "assets": rows,
    }


@router.get("/{drill_id}/threat-map")
async def get_drill_threat_map(
    drill_id: int,
    match: int | None = Query(None, description="Operators: which match's range copy to show"),
    db: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    """Return the live, role-filtered graph used by the active drill map."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(db, drill.id, token)
    await _require_participant_workspace_access(db, drill, token)

    access = await get_drill_access(drill_id, match, db, token)
    scenario = None
    if drill.scenario_id:
        scenario = (
            await db.execute(
                select(catalog_models.Scenario).where(
                    catalog_models.Scenario.id == drill.scenario_id
                )
            )
        ).scalar_one_or_none()
    scenario_payload = None
    some_hidden = False
    attack_path: list[str] = []
    runtime = ((scenario.spec if scenario else None) or {}).get("spec") or (
        (scenario.spec if scenario else None) or {}
    )
    networks = runtime.get("networks") or []
    scenario_assets = runtime.get("assets") or []
    assets = access.get("assets") or []
    if scenario:
        role = str(token.role or "").lower() if token else ""
        if role in {"red", "blue"}:
            visible_roles = {str(asset.get("role") or "") for asset in assets}
            scenario_assets = [
                asset for asset in scenario_assets if str(asset.get("role") or "") in visible_roles
            ]
            visible_networks = {
                str(network) for asset in assets for network in (asset.get("networks") or [])
            }
            networks = [
                network
                for network in networks
                if str(network.get("name") or "") in visible_networks
            ]
            some_hidden = len(scenario_assets) < len(runtime.get("assets") or [])
        else:
            # The way in, step by step: an answer, so only for operators.
            attack_path = [
                str(step["asset"])
                for step in runtime.get("attack_path") or []
                if isinstance(step, dict) and step.get("asset")
            ]
        scenario_assets = [
            {
                key: asset.get(key)
                for key in ("role", "kind", "template", "networks")
                if key in asset
            }
            for asset in scenario_assets
        ]
        scenario_payload = {
            "id": scenario.id,
            "name": scenario.name,
            "title": scenario.title,
            "difficulty": scenario.difficulty,
            "spec": {"spec": {"assets": scenario_assets, "networks": networks}},
        }
    return {
        "drill_id": drill.id,
        "status": drill.status.value if hasattr(drill.status, "value") else str(drill.status),
        "scenario": scenario_payload,
        "networks": networks,
        "assets": assets,
        "role": access.get("role"),
        "provision_status": access.get("provision_status"),
        "attack_path": attack_path,
        "some_hidden": some_hidden,
        "clock": await exercise_clock(db, drill),
    }


@router.post("/{drill_id}/access/{asset_id}/console")
async def create_drill_console(
    drill_id: int,
    asset_id: int,
    _data: ConsoleRequest | None = None,
    db: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    """Create a short-lived Proxmox console ticket for an allowed VM."""
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    run_id = await run_id_for_viewer(db, drill, token)
    if run_id is None:
        raise HTTPException(status_code=409, detail="Drill has no provision run")

    # Operators may open a machine in any match; players only in their own team's range copy.
    is_operator = token is not None and str(token.role or "").lower() in {
        "admin",
        "leader",
    }
    allowed_runs = list(run_ids(drill).values()) if is_operator else [run_id]
    asset = (
        await db.execute(
            select(catalog_models.Asset).where(
                catalog_models.Asset.id == asset_id,
                catalog_models.Asset.run_id.in_(allowed_runs),
            )
        )
    ).scalar_one_or_none()
    if asset is None:
        raise HTTPException(status_code=404, detail="Asset not found for this drill")
    if token is None:
        raise HTTPException(status_code=401, detail="Console access requires login")

    scenario = None
    if drill.scenario_id:
        scenario = (
            await db.execute(
                select(catalog_models.Scenario).where(
                    catalog_models.Scenario.id == drill.scenario_id
                )
            )
        ).scalar_one_or_none()
    scenario_spec = ((scenario.spec if scenario else None) or {}).get("spec") or (
        (scenario.spec if scenario else None) or {}
    )
    side = _asset_side(asset.role, scenario_spec.get("access") or {})
    viewer = await _competitor_token(db, drill_id, token)
    if not _can_view_asset(side, viewer):
        raise HTTPException(status_code=403, detail="Asset is not visible to your role")
    if not await _participant_can_access(db, drill_id, token, side):
        raise HTTPException(status_code=403, detail="You are not assigned to this drill")
    if (
        viewer is not None
        and str(viewer.role or "").lower() in {"red", "blue"}
        and side == "shared"
    ):
        raise HTTPException(
            status_code=403,
            detail="Shared range machines do not provide player console access.",
        )
    drill_status = drill.status.value if hasattr(drill.status, "value") else str(drill.status)
    operator_preparing = (
        token.role in {Role.ADMIN, Role.LEADER}
        and drill_status == "scheduled"
        and (drill.environment_config or {}).get("provision_status")
        in {"starting", "waiting", "validating", "validation_failed", "started"}
    )
    if operator_preparing:
        await assert_environment_owner(
            db, drill=drill, owner_sub=token.sub, is_admin=token.role == Role.ADMIN
        )
    if drill_status not in {"active", "paused"} and not operator_preparing:
        raise HTTPException(status_code=409, detail="Console access is closed for this drill")
    status_value = asset.status.value if hasattr(asset.status, "value") else str(asset.status)
    if status_value != "running":
        raise HTTPException(
            status_code=409,
            detail=f"Asset is {status_value}; console is available only when running",
        )
    if not asset.pve_vmid or not asset.pve_node:
        raise HTTPException(status_code=409, detail="Asset has no PVE VM binding")

    try:
        ticket = await _get_runner()._adapter.create_console_ticket(  # noqa: SLF001
            int(asset.pve_vmid),
            asset.pve_node,
        )
    except ProxmoxAPIError as exc:
        raise HTTPException(status_code=502, detail=f"PVE console unavailable: {exc}") from exc

    return {
        "asset_id": asset.id,
        "role": asset.role,
        "side": side,
        "vmid": ticket.vmid,
        "node": ticket.node,
        "ticket": ticket.ticket,
        "port": ticket.port,
        "cert": ticket.cert,
        "user": ticket.user,
        "launch_url": ticket.launch_url,
        "viewer": "novnc",
        "message": "Console ticket created. Opening the Proxmox noVNC console.",
    }


@router.put("/{drill_id}")
async def put_drill(
    drill_id: int,
    data: DrillUpdate,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN)),
):
    """Update a drill."""
    try:
        drill = await update_drill(db, drill_id, **data.model_dump(exclude_unset=True))
        if not drill:
            raise HTTPException(status_code=404, detail="Drill not found")
        return {"message": "Drill updated"}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/{drill_id}/duplicate")
async def duplicate_drill_endpoint(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN)),
):
    """Copy an exercise's setup (details, format, teams, rounds) into a new scheduled one."""
    actor = (await db.execute(select(User).where(User.sub == token.sub))).scalar_one_or_none()
    try:
        copy = await duplicate_drill(db, drill_id, created_by=actor.id if actor else None)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    if copy is None:
        raise HTTPException(status_code=404, detail="Drill not found")
    return {"message": "Drill duplicated", "drill_id": copy.id}


@router.delete("/{drill_id}")
async def delete_drill(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(Role.ADMIN)),
):
    """Cancel a drill (soft delete)."""
    current = await get_drill(db, drill_id)
    if current and current.status in {DrillStatus.ACTIVE, DrillStatus.PAUSED}:
        raise HTTPException(
            status_code=409,
            detail="Stop the active drill and complete VM cleanup before deleting it.",
        )
    if current and is_building(current):
        # Deleting would not stop the build: its machines would run on with no exercise to stop them.
        raise HTTPException(
            status_code=409,
            detail="Its range is still being built. Cancel the exercise before deleting it.",
        )
    if current and (current.environment_config or {}).get("cleanup_status") == "stopping":
        raise HTTPException(
            status_code=409,
            detail="Its machines are still being removed. Delete it once that is done.",
        )
    if current and _drill_needs_provision_cleanup(current):
        raise HTTPException(
            status_code=409,
            detail="Its machines have to be cleaned up before it can be deleted.",
        )
    drill = await cancel_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    await purge_exercise_accounts(db, drill)  # nothing is left to run: its accounts go with it
    return {"message": "Drill cancelled"}
