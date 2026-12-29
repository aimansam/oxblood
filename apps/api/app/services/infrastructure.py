"""What the Infrastructure page shows: Proxmox, its machines, storage, templates and range networks.

Read-only. Every part says for itself when it could not be read, so a failed check never looks like
a missing machine, template or network.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import structlog
from proxmoxer.core import ResourceException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as catalog_models
from app.services import proxmox
from app.services.pve_bridges import BridgePlanError, bridge_status, plan_bridges_from_db
from app.services.range_machines import range_machines

log = structlog.get_logger()

LOW_STORAGE = 0.15  # the same share of free space the connection settings warn about

NOT_READ = "Proxmox could not be asked, so this is not known."


def _refused(exc: Exception) -> bool:
    return isinstance(exc.__cause__, ResourceException) and exc.__cause__.status_code in (401, 403)


def _ask() -> dict[str, Any]:
    """Everything from Proxmox in one go. Blocks, so call it in a thread.

    The first question decides: a silent host costs one timeout here, not one for every part.
    """
    out: dict[str, Any] = {"errors": {}}
    try:
        proxmox.clear_cache()
        out["machines"] = proxmox.list_virtual_machines()
    except proxmox.ProxmoxNotConfiguredError:
        return {"state": "not_set_up"}
    except proxmox.ProxmoxAPIError as exc:
        log.warning("infrastructure.proxmox_unavailable", error=str(exc))
        return {"state": "refused" if _refused(exc) else "unreachable"}

    def part(name: str, read: Callable[[], list[dict]]) -> None:
        try:
            out[name] = read()
        except proxmox.ProxmoxAPIError as exc:
            log.warning("infrastructure.part_failed", part=name, error=str(exc))
            out[name] = []
            out["errors"][name] = (
                "The Proxmox account OxBlood uses is not allowed to read this."
                if _refused(exc)
                else "Proxmox did not answer this check. Try again."
            )

    part("nodes", proxmox.list_nodes)
    part("storage", proxmox.list_storage)
    part("templates", proxmox.list_templates)
    out["state"] = "connected"
    return out


def _range_node(nodes: list[dict]) -> str | None:
    """Where ranges are built: the configured node, or the only one that is online. Never a guess."""
    configured = (proxmox.get_configured_node() or "").strip()
    online = [str(n["node"]) for n in nodes if n.get("node") and n.get("status") == "online"]
    return configured or (online[0] if len(online) == 1 else None)


async def _template_needs(db: AsyncSession) -> dict[str, list[str]]:
    """Template name -> titles of the installed scenarios that are built from it."""
    scenario = catalog_models.Scenario
    rows = await db.execute(
        select(scenario.title, scenario.spec)
        .where(scenario.archived_at.is_(None))
        .order_by(scenario.title)
    )
    needs: dict[str, list[str]] = {}
    for title, document in rows:
        body = document or {}
        inner = body.get("spec")
        for asset in (inner if isinstance(inner, dict) else body).get("assets") or []:
            name = asset.get("template") if isinstance(asset, dict) else None
            if name and title not in needs.setdefault(str(name), []):
                needs[str(name)].append(title)
    return needs


async def _networks(
    db: AsyncSession, node: str | None, nodes: list[dict], connected: bool
) -> dict[str, Any]:
    try:
        plan = await plan_bridges_from_db(db)
    except BridgePlanError as exc:
        return {"items": [], "conflicts": [str(exc)], "error": None}
    error: str | None = NOT_READ
    present: set[str] = set()
    if connected and plan.bridges:
        if node is None:
            error = "OxBlood does not know which Proxmox node to check. Set it under Settings."
        elif nodes and node not in {n["node"] for n in nodes}:
            error = f"Proxmox has no node called {node}. Correct the name under Settings."
        else:
            answer = await bridge_status(plan, node)
            present = set(answer["vnets_present"])
            error = answer["error"] and (
                "The Proxmox account OxBlood uses is not allowed to read the networks."
                if answer["required_role"]
                else "Proxmox did not answer the network check. Try again."
            )
    elif connected:
        error = None
    return {
        "items": [
            {
                "name": b.name,
                # One shared bridge carries every scenario when they are kept apart by VLAN.
                "used_by": None if b.network == "vlan-aware" else f"{b.scenario}, {b.network}",
                "present": None if error else b.name in present,
            }
            for b in plan.bridges
        ],
        "conflicts": plan.conflicts,
        "error": error,
    }


async def overview(db: AsyncSession, *, all_machines: bool) -> dict[str, Any]:
    """``all_machines`` adds the ones on the host that have nothing to do with OxBlood."""
    ours = await range_machines(db)
    needs = await _template_needs(db)
    answer = await asyncio.to_thread(_ask)
    connected = answer["state"] == "connected"
    errors = answer.get("errors", {})
    nodes = answer.get("nodes", [])
    node = _range_node(nodes)
    guests = {int(g["vmid"]): g for g in answer.get("machines", [])}

    machines = []
    for vmid in sorted(guests.keys() | ours.keys()) if connected else ():
        guest, owner = guests.get(vmid), ours.get(vmid)
        if owner is None and not all_machines:
            continue
        machines.append(
            {
                "vmid": vmid,
                "name": guest["name"] if guest else owner.role if owner else str(vmid),
                "node": guest["node"] if guest else None,
                "container": bool(guest and guest["type"] == "lxc"),
                "status": guest["status"] if guest else "missing",
                "cpu": guest["cpu_pct"] if guest else None,
                "cores": guest["cores"] if guest else None,
                "memory_used": guest["memory_bytes"] if guest else None,
                "memory_total": guest["max_memory_bytes"] if guest else None,
                "used_for": owner and {"title": owner.title, "drill_id": owner.drill_id},
            }
        )

    present = {str(t["name"]) for t in answer.get("templates", [])}
    unknown = not connected or "templates" in errors
    return {
        "proxmox": answer["state"],
        "node": node,
        "checked_at": datetime.now(UTC).isoformat(),
        "nodes": [
            {
                "name": str(n["node"]),
                "online": n["status"] == "online",
                "cpu": n["cpu_pct"],
                "cores": n["cores"],
                "memory_used": n["mem_used_bytes"],
                "memory_total": n["mem_total_bytes"],
            }
            for n in nodes
        ],
        "nodes_error": errors.get("nodes"),
        "machines": machines,
        "storage": {
            "items": [
                {
                    "name": str(s["storage"]),
                    "holds": s["content"],
                    "free": s["free_bytes"],
                    "total": s["total_bytes"],
                    "low": bool(s["total_bytes"])
                    and s["free_bytes"] / s["total_bytes"] < LOW_STORAGE,
                }
                for s in answer.get("storage", [])
            ],
            "error": errors.get("storage") or (None if connected else NOT_READ),
        },
        "templates": {
            "items": [
                {
                    "name": name,
                    "present": None if unknown else name in present,
                    "needed_by": needs.get(name, []),
                }
                for name in sorted(needs.keys() | present, key=lambda n: (n not in needs, n))
            ],
            "error": errors.get("templates") or (None if connected else NOT_READ),
        },
        "networks": await _networks(db, node, nodes, connected),
    }
