"""Proxmox introspection endpoints.

All endpoints are READ-ONLY (Stage 2). They require PROXMOX_HOST +
PROXMOX_TOKEN_ID + PROXMOX_TOKEN_SECRET in the environment.

Status codes:
  - 200: data returned
  - 401 / 403: not signed in, or not an admin or leader
  - 502: PVE reachable but call failed (auth, parse, etc.)
  - 503: Proxmox not configured (env vars missing)

Every endpoint needs an admin or leader sign-in: the answers name the host, its storage, its
templates and what OxBlood's account may do there. The first admin is created before Proxmox is
connected, so first-time setup needs none of this without signing in.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.core.auth import Role, require_role
from app.core.config import settings
from app.services import proxmox as proxmox_svc
from app.services.proxmox import (
    ProxmoxAPIError,
    ProxmoxNotConfiguredError,
    get_version,
    list_acl,
    list_nodes,
    list_permissions,
    list_storage,
    list_templates,
)

# The Proxmox client blocks until it times out when the host is silent. These are plain ``def``
# endpoints on purpose: FastAPI runs those in worker threads, so nobody else has to wait.
router = APIRouter(dependencies=[Depends(require_role(Role.ADMIN, Role.LEADER))])


def _is_configured() -> bool:
    """True iff PVE creds are present in DB overlay OR env.

    The DB overlay takes precedence (see ``services/proxmox.py``); if
    the overlay is set, the env vars are dead. We check both anyway
    because a fresh ``POST /admin/pve-config`` might leave a partial
    env-var config that the overlay never replaced.
    """
    if proxmox_svc._DB_OVERLAY is not None:
        return bool(
            (proxmox_svc._DB_OVERLAY.get("host") or "").strip()
            and (proxmox_svc._DB_OVERLAY.get("token_id") or "").strip()
            and proxmox_svc._DB_OVERLAY.get("token_secret")
        )
    cfg = settings.proxmox
    return bool((cfg.host or "").strip() and (cfg.token_id or "").strip() and cfg.token_secret)


@router.get("/health", summary="Proxmox reachability + version")
def proxmox_health() -> dict[str, Any]:
    """Return PVE version/release/repoid. Verifies the token works."""
    if not _is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Proxmox not configured. Set PROXMOX_HOST, PROXMOX_TOKEN_ID, PROXMOX_TOKEN_SECRET.",
        )
    try:
        v = get_version()
    except ProxmoxNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ProxmoxAPIError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Proxmox unreachable: {exc}",
        ) from exc
    except Exception as exc:  # noqa: BLE001
        # proxmoxer raises ResourceException directly (not wrapped). Catch it
        # here too so we always return a structured error, never a 500.
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Proxmox error: {type(exc).__name__}: {exc}",
        ) from exc

    return {
        "status": "ok",
        "version": v.get("version"),
        "release": v.get("release"),
        "repoid": v.get("repoid"),
        "host": (
            proxmox_svc._DB_OVERLAY.get("host")
            if proxmox_svc._DB_OVERLAY is not None
            else settings.proxmox.host
        ),
    }


@router.get("/nodes", summary="List Proxmox cluster nodes")
def list_proxmox_nodes() -> dict[str, Any]:
    if not _is_configured():
        raise HTTPException(status_code=503, detail="Proxmox not configured")
    try:
        items = list_nodes()
    except ProxmoxNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ProxmoxAPIError as exc:
        raise HTTPException(status_code=502, detail=f"Proxmox unreachable: {exc}") from exc
    return {"items": items, "total": len(items)}


@router.get("/storage", summary="List Proxmox storage pools")
def list_proxmox_storage() -> dict[str, Any]:
    if not _is_configured():
        raise HTTPException(status_code=503, detail="Proxmox not configured")
    try:
        items = list_storage()
    except ProxmoxNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ProxmoxAPIError as exc:
        raise HTTPException(status_code=502, detail=f"Proxmox unreachable: {exc}") from exc
    return {"items": items, "total": len(items)}


@router.get("/templates", summary="List VM templates (optionally by node)")
def list_proxmox_templates(
    node: str | None = Query(
        default=None, description="Restrict to this node (default: all nodes)"
    ),
) -> dict[str, Any]:
    if not _is_configured():
        raise HTTPException(status_code=503, detail="Proxmox not configured")
    try:
        items = list_templates(node=node)
    except ProxmoxNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ProxmoxAPIError as exc:
        raise HTTPException(status_code=502, detail=f"Proxmox unreachable: {exc}") from exc
    return {"items": items, "total": len(items), "node": node}


@router.get("/acl", summary="List Proxmox ACL entries")
def list_proxmox_acl(
    user: str | None = Query(
        default=None,
        description="Filter by ugid (e.g. 'oxblood@pam'). Default: all entries.",
    ),
) -> dict[str, Any]:
    """Return the full ACL table. Each entry has path/ugid/roleid/type/propagate.

    Use this to verify write-permission grants before running a drill.
    The runner needs at least PVEVMAdmin on /v2/vm (or PVEAdmin on /
    with propagate=1) for the oxblood user.
    """
    if not _is_configured():
        raise HTTPException(status_code=503, detail="Proxmox not configured")
    try:
        items = list_acl()
    except ProxmoxNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ProxmoxAPIError as exc:
        raise HTTPException(status_code=502, detail=f"Proxmox unreachable: {exc}") from exc
    if user:
        items = [a for a in items if a.get("ugid") == user]
    return {"items": items, "total": len(items), "user_filter": user}


@router.get(
    "/permissions",
    summary="List privileges the current Proxmox token inherits, by path",
)
def get_proxmox_permissions() -> dict[str, Any]:
    """Return the privileges the current token has, grouped by path.

    Calls ``GET /access/permissions`` on PVE, which every authenticated
    principal can read (no special privilege required). The response
    shape is::

        {
            "items": {
                "/":        {"VM.Allocate": 1, "VM.Clone": 1, ...},
                "/vms":     {...},
                "/access":  {...},
                ...
            },
            "total_paths": N,
            "write_paths": ["/", "/vms", ...]   # paths with at least one VM.* perm
        }

    Use this to verify a token has the privileges needed for a drill
    (e.g. ``VM.Clone`` + ``VM.Allocate`` + ``VM.PowerMgmt`` on ``/``
    with propagate=1) without exposing the cluster-wide ACL table.
    """
    if not _is_configured():
        raise HTTPException(status_code=503, detail="Proxmox not configured")
    try:
        items = list_permissions()
    except ProxmoxNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ProxmoxAPIError as exc:
        raise HTTPException(status_code=502, detail=f"Proxmox unreachable: {exc}") from exc
    write_paths = sorted(
        path for path, privs in items.items() if any(p.startswith("VM.") for p in privs)
    )
    return {"items": items, "total_paths": len(items), "write_paths": write_paths}
