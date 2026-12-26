"""PVE setup readiness checks, template manifest, bake and verify helpers.

The workflow is intentionally idempotent and API-only for Linux templates:

    check   -> read-only PASS / WARN / FAIL report
    bake    -> bake missing auto-bake templates from templates/manifest.yaml
    verify  -> re-check templates and spot-check their PVE configs
    sync    -> upsert scenario YAML files into the DB
    ensure  -> check -> bake -> verify -> sync -> final check

Windows and appliance templates are never auto-baked here: they need an ISO
install and are reported as manual unless the caller explicitly opts in.
"""

from __future__ import annotations

import asyncio
import os
import shlex
import shutil
import subprocess
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db import models
from app.runners.real_adapter_core import _is_missing_vm_error
from app.services import admin as admin_svc
from app.services import proxmox as proxmox_svc
from app.services.dev_scenarios import is_blocked
from app.services.scenario_sync import sync_files
from app.services.vm_owner import load_mark, refuse_protected_vm

DEFAULT_TEMPLATE_RAM_MB = 2048
DEFAULT_TEMPLATE_DISK_GB = 20
DEFAULT_BAKE_BRIDGE = "vmbr0"
DEFAULT_BAKE_DISK_STORAGE = "local-lvm"
DEFAULT_UPLOAD_STORAGE = "local"
BAKE_VM_PREFIX = "oxblood-bake-"
BAKE_MARKER = "/var/lib/oxblood-bake-done"

STATUS_ORDER = {"pass": 0, "warn": 1, "fail": 2}


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


@dataclass
class CheckResult:
    name: str
    category: str
    status: str  # "pass" | "warn" | "fail"
    detail: str
    hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "category": self.category,
            "status": self.status,
            "detail": self.detail,
            "hint": self.hint,
        }


@dataclass
class SetupReport:
    checks: list[CheckResult] = field(default_factory=list)
    required_templates: list[str] = field(default_factory=list)
    present_templates: list[str] = field(default_factory=list)
    missing_templates: list[str] = field(default_factory=list)
    unused_templates: list[str] = field(default_factory=list)
    bake_plan: list[dict[str, Any]] = field(default_factory=list)
    generated_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())

    @property
    def ok(self) -> bool:
        return not any(check.status == "fail" for check in self.checks)

    def add(
        self,
        name: str,
        category: str,
        status: str,
        detail: str,
        hint: str = "",
    ) -> None:
        self.checks.append(CheckResult(name, category, status, detail, hint))

    def failures(self) -> list[CheckResult]:
        return [check for check in self.checks if check.status == "fail"]

    def blocking_failures(self) -> list[CheckResult]:
        """Failures that must stop `ensure` before it attempts a bake."""
        blocking = {"api", "db", "pve", "privileges", "bake"}
        return [
            check for check in self.checks if check.status == "fail" and check.category in blocking
        ]

    def to_dict(self) -> dict[str, Any]:
        counts = {"pass": 0, "warn": 0, "fail": 0}
        for check in self.checks:
            counts[check.status] = counts.get(check.status, 0) + 1
        return {
            "ok": self.ok,
            "generated_at": self.generated_at,
            "summary": counts,
            "checks": [check.to_dict() for check in self.checks],
            "required_templates": self.required_templates,
            "present_templates": self.present_templates,
            "missing_templates": self.missing_templates,
            "unused_templates": self.unused_templates,
            "bake_plan": self.bake_plan,
        }


@dataclass
class ScenarioInfo:
    name: str
    version: int | None
    path: Path
    spec: dict[str, Any]
    title: str = ""
    duration_min: int | None = None


# ---------------------------------------------------------------------------
# Paths and manifest
# ---------------------------------------------------------------------------


def repo_root() -> Path:
    env = os.environ.get("OXBLOOD_REPO_ROOT")
    if env:
        p = Path(env)
        if p.is_dir():
            return p
    here = Path(__file__).resolve()
    try:
        candidate = here.parents[4]
        if (candidate / "scenarios").is_dir():
            return candidate
    except IndexError:
        pass
    for candidate in (Path("/workdir"), Path("/app")):
        if candidate.is_dir():
            return candidate
    return here.parent


def manifest_path(path: str | Path | None = None) -> Path:
    if path is not None:
        return Path(path)
    env = os.environ.get("OXBLOOD_SETUP_MANIFEST")
    if env:
        return Path(env)
    candidates = [
        # The list that ships with the scenarios in use, so the two cannot come from different versions.
        default_scenarios_dir().parent / "templates" / "manifest.yaml",
        repo_root() / "templates" / "manifest.yaml",
        Path("/workdir/templates/manifest.yaml"),
        Path("/app/templates/manifest.yaml"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return candidates[0]


def default_scenarios_dir() -> Path:
    env = os.environ.get("OXBLOOD_SCENARIOS_DIR")
    if env:
        p = Path(env)
        if p.is_dir():
            return p
    configured = settings.scenarios_dir
    if configured:
        p = Path(configured)
        if p.is_dir():
            return p
    candidate = repo_root() / "scenarios"
    if candidate.is_dir():
        return candidate
    return Path(configured or "/app/scenarios")


def load_manifest(path: str | Path | None = None) -> dict[str, Any]:
    target = manifest_path(path)
    with target.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    if not isinstance(data, dict) or not isinstance(data.get("templates"), list):
        raise ValueError(f"{target}: expected a mapping with a 'templates' list")
    return data


def manifest_index(manifest: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for entry in manifest.get("templates") or []:
        if not isinstance(entry, dict) or not entry.get("name"):
            continue
        name = str(entry["name"])
        normalized = dict(entry)
        normalized.setdefault("kind", "manual")
        normalized.setdefault("auto_bake", normalized["kind"] == "debian-cloud")
        normalized.setdefault("roles", [])
        out[name] = normalized
    return out


# ---------------------------------------------------------------------------
# Scenario catalog
# ---------------------------------------------------------------------------


def load_scenarios(directory: str | Path | None = None) -> tuple[list[ScenarioInfo], list[str]]:
    base = Path(directory) if directory is not None else default_scenarios_dir()
    if not base.is_dir():
        return [], [f"scenario directory not found: {base}"]
    files = sorted(base.rglob("*.scenario.yaml")) + sorted(base.rglob("*.scenario.yml"))
    scenarios: list[ScenarioInfo] = []
    errors: list[str] = []
    for path in files:
        try:
            with path.open(encoding="utf-8") as fh:
                data = yaml.safe_load(fh)
        except (OSError, yaml.YAMLError) as exc:
            errors.append(f"{path}: {exc}")
            continue
        if not isinstance(data, dict):
            errors.append(f"{path}: expected a YAML mapping")
            continue
        if is_blocked(data):
            continue
        metadata = data.get("metadata") or {}
        name = metadata.get("name")
        if not name:
            errors.append(f"{path}: metadata.name missing")
            continue
        version = metadata.get("version")
        try:
            parsed_version = int(version) if version is not None else None
        except (TypeError, ValueError):
            parsed_version = None
        spec = data.get("spec") or {}
        duration = metadata.get("duration_min")
        try:
            parsed_duration = int(duration) if duration is not None else None
        except (TypeError, ValueError):
            parsed_duration = None
        scenarios.append(
            ScenarioInfo(
                name=str(name),
                version=parsed_version,
                path=path,
                spec=spec if isinstance(spec, dict) else {},
                title=str(metadata.get("title") or ""),
                duration_min=parsed_duration,
            )
        )
    return scenarios, errors


def parse_scenario_selection(raw: str | None, catalog: list[ScenarioInfo]) -> list[str] | None:
    """Parse a prompt answer (numbers, names, comma-separated, all/empty)."""
    names = [scenario.name for scenario in catalog]
    if not names:
        return None
    if raw is None or not raw.strip() or raw.strip().lower() in {"all", "*", "a"}:
        return sorted(names)
    by_index = {str(index + 1): name for index, name in enumerate(names)}
    by_name = {name.lower(): name for name in names}
    tokens = [token.strip().lower() for token in raw.replace(";", ",").split(",")]
    selected: list[str] = []
    for token in tokens:
        if not token:
            continue
        if token in by_index:
            name = by_index[token]
        elif token in by_name:
            name = by_name[token]
        else:
            return None
        if name not in selected:
            selected.append(name)
    return sorted(selected) if selected else None


def derive_template_requirements(catalog: list[ScenarioInfo]) -> dict[str, list[str]]:
    """Map template name -> ['scenario:role', ...] for every scenario asset."""
    requirements: dict[str, list[str]] = {}
    for scenario in catalog:
        for asset in scenario.spec.get("assets") or []:
            if not isinstance(asset, dict):
                continue
            template = asset.get("template")
            if not template:
                continue
            role = str(asset.get("role") or "?")
            requirements.setdefault(str(template), []).append(f"{scenario.name}:{role}")
    return {name: requirements[name] for name in sorted(requirements)}


def scenario_capacity(
    scenario: ScenarioInfo, manifest_by_name: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    provisioning = scenario.spec.get("provisioning") or {}
    linked_clone = str(provisioning.get("mode") or "") == "linked_clone"
    linked_clone_reserve_mb = max(128, int(provisioning.get("linked_clone_reserve_mb") or 1024))
    memory_mb = 0
    full_disk_gb = 0
    linked_delta_mb = 0
    vm_count = 0
    for asset in scenario.spec.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        count = max(1, min(int(asset.get("count") or 1), 64))
        entry = manifest_by_name.get(str(asset.get("template") or ""), {})
        resources = asset.get("resources") or {}
        ram_mb = int(resources.get("ram_mb") or entry.get("memory_mb") or DEFAULT_TEMPLATE_RAM_MB)
        disk_gb = int(resources.get("disk_gb") or entry.get("disk_gb") or DEFAULT_TEMPLATE_DISK_GB)
        memory_mb += count * ram_mb
        vm_count += count
        if linked_clone:
            linked_delta_mb += count * linked_clone_reserve_mb
        else:
            full_disk_gb += count * disk_gb
    return {
        "scenario": scenario.name,
        "vm_count": vm_count,
        "memory_mb": memory_mb,
        "memory_bytes": memory_mb * 1024**2,
        "storage_bytes": (linked_delta_mb * 1024**2 if linked_clone else full_disk_gb * 1024**3),
        "linked_clone": linked_clone,
    }


# ---------------------------------------------------------------------------
# Bake planning
# ---------------------------------------------------------------------------


@dataclass
class BakePlanItem:
    name: str
    action: str  # "bake" | "skip" | "manual"
    kind: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "action": self.action,
            "kind": self.kind,
            "reason": self.reason,
        }


def build_bake_plan(
    manifest_by_name: dict[str, dict[str, Any]],
    required_templates: list[str],
    present_templates: list[str],
    *,
    force: bool = False,
) -> list[BakePlanItem]:
    present = set(present_templates)
    plan: list[BakePlanItem] = []
    for name in sorted(required_templates):
        entry = manifest_by_name.get(name)
        kind = str(entry.get("kind") or "manual") if entry is not None else "unknown"
        if name in present and not force:
            action = "skip"
            reason = "template already present"
        elif entry is None:
            action = "manual"
            reason = "not listed in templates/manifest.yaml"
        else:
            auto_bake = bool(entry.get("auto_bake"))
            if not auto_bake:
                action = "manual"
                reason = f"{kind} template cannot be auto-baked"
            elif name in present and force:
                action = "bake"
                reason = "rebuild requested (--force)"
            else:
                action = "bake"
                reason = "missing on PVE"
        plan.append(BakePlanItem(name=name, action=action, kind=kind, reason=reason))
    return plan


# ---------------------------------------------------------------------------
# Cloud image / prerequisites
# ---------------------------------------------------------------------------


def cloud_image_cache_dir() -> Path:
    return Path(os.environ.get("OXBLOOD_CLOUD_IMAGE_CACHE", "/tmp/oxblood-cloud-images"))


def resolve_cloud_image(entry: dict[str, Any]) -> Path | None:
    rel = entry.get("base_image")
    if not rel:
        return None
    raw = Path(str(rel))
    candidates: list[Path] = []
    if raw.is_absolute():
        candidates.append(raw)
    else:
        candidates.append(repo_root() / raw)
        candidates.append(Path("/workdir") / raw)
        candidates.append(cloud_image_cache_dir() / raw.name)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


async def ensure_cloud_image(entry: dict[str, Any]) -> Path | None:
    found = resolve_cloud_image(entry)
    if found is not None:
        return found
    url = str(entry.get("base_image_url") or "").strip()
    rel = entry.get("base_image")
    if not url or not rel:
        return None
    target = cloud_image_cache_dir() / Path(str(rel)).name
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    try:
        async with httpx.AsyncClient(
            follow_redirects=True, timeout=httpx.Timeout(300.0, connect=15.0)
        ) as client:
            async with client.stream("GET", url) as response:
                response.raise_for_status()
                with partial.open("wb") as fh:
                    async for chunk in response.aiter_bytes(1024 * 256):
                        fh.write(chunk)
        os.replace(partial, target)
    finally:
        if partial.exists():
            partial.unlink(missing_ok=True)
    return target


def _parse_iso_volid(volid: str) -> tuple[str, str]:
    storage, _, _path = volid.partition(":")
    if not storage:
        raise ValueError(f"bad iso volid: {volid!r}")
    return storage, volid


# ---------------------------------------------------------------------------
# Readiness checks
# ---------------------------------------------------------------------------


def _probe_pve() -> admin_svc.PveProbeResult:
    return admin_svc.probe_pve()


def _list_pve_templates(node: str) -> list[dict[str, Any]]:
    proxmox_svc.clear_cache()
    return proxmox_svc.list_templates(node)


def _get_node_status(client: Any, node: str) -> dict[str, Any]:
    return client.nodes(node).status.get() or {}


def _get_storage_status(client: Any, node: str, storage: str) -> dict[str, Any]:
    return client.nodes(node).storage(storage).status.get() or {}


def _get_storage_content(client: Any, node: str, storage: str) -> list[dict[str, Any]]:
    return client.nodes(node).storage(storage).content.get() or []


def _configured_clone_storage() -> str:
    overlay = proxmox_svc._DB_OVERLAY
    if isinstance(overlay, dict) and overlay.get("clone_storage"):
        return str(overlay["clone_storage"])
    return str(settings.proxmox.clone_storage or "local-lvm")


def _scenario_sync_mismatches(catalog: list[ScenarioInfo], db_rows: list[Any]) -> list[str]:
    local_by_name = {scenario.name: scenario for scenario in catalog}
    db_by_name = {str(row.name): row for row in db_rows}
    mismatches: list[str] = []
    for name, scenario in sorted(local_by_name.items()):
        row = db_by_name.get(name)
        if row is None:
            mismatches.append(f"{name}: not in DB")
        elif getattr(row, "archived_at", None) is not None:
            mismatches.append(f"{name}: archived in DB")
        elif scenario.version is not None and getattr(row, "version", None) != scenario.version:
            mismatches.append(
                f"{name}: local v{scenario.version} != DB v{getattr(row, 'version', '?')}"
            )
    for name, row in sorted(db_by_name.items()):
        if getattr(row, "archived_at", None) is None and name not in local_by_name:
            mismatches.append(f"{name}: in DB but not on disk")
    return mismatches


async def _add_sync_check(
    report: SetupReport, session: AsyncSession, catalog: list[ScenarioInfo]
) -> None:
    rows = (await session.execute(select(models.Scenario))).scalars().all()
    mismatches = _scenario_sync_mismatches(catalog, list(rows))
    if mismatches:
        report.add(
            "scenarios-sync",
            "sync",
            "fail",
            "; ".join(mismatches[:8]) + (" ..." if len(mismatches) > 8 else ""),
            "Run POST /api/v1/admin/sync-scenarios or scripts/pve_setup.sh sync",
        )
    else:
        report.add(
            "scenarios-sync",
            "sync",
            "pass",
            f"{len(catalog)} scenario(s) in sync with the DB",
        )


def _json_ok(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "enabled", "enabled=1"}
    return bool(value)


def _snapshot_present_templates(templates: list[dict[str, Any]]) -> list[str]:
    return sorted({str(t.get("name")) for t in templates if t.get("name")})


async def collect_readiness(
    session: AsyncSession,
    *,
    manifest_file: str | Path | None = None,
    scenarios_dir: str | Path | None = None,
    api_base: str | None = None,
    skip_api_check: bool = False,
) -> SetupReport:
    report = SetupReport()

    # --- manifest ---------------------------------------------------------
    manifest_by_name: dict[str, dict[str, Any]] = {}
    try:
        manifest = load_manifest(manifest_file)
        manifest_by_name = manifest_index(manifest)
        report.add(
            "manifest",
            "bake",
            "pass",
            f"loaded {len(manifest_by_name)} template(s) from {manifest_path(manifest_file)}",
        )
    except Exception as exc:  # noqa: BLE001
        report.add(
            "manifest",
            "bake",
            "fail",
            f"{type(exc).__name__}: {exc}",
            "Add templates/manifest.yaml with the template bake definitions",
        )

    # --- scenarios --------------------------------------------------------
    catalog, scenario_errors = load_scenarios(scenarios_dir)
    if scenario_errors:
        report.add(
            "scenarios",
            "sync",
            "fail",
            "; ".join(scenario_errors[:8]),
            "Fix the scenario YAML files under scenarios/",
        )
    else:
        base_dir = Path(scenarios_dir) if scenarios_dir is not None else default_scenarios_dir()
        report.add(
            "scenarios",
            "sync",
            "pass",
            f"loaded {len(catalog)} scenario(s) from {base_dir}",
        )

    requirements = derive_template_requirements(catalog)
    required = sorted(requirements)
    report.required_templates = required

    # --- API --------------------------------------------------------------
    if skip_api_check:
        report.add("api", "api", "pass", "served by this API process")
    else:
        base = (api_base or os.environ.get("OXBLOOD_API_BASE") or "http://127.0.0.1:8000").rstrip(
            "/"
        )
        try:
            async with httpx.AsyncClient(timeout=5.0) as http_client:
                response = await http_client.get(f"{base}/readyz")
            if response.status_code == 200:
                body = response.json()
                status = str(body.get("status") or "?")
                if status == "ok":
                    report.add("api", "api", "pass", f"GET {base}/readyz = {status}")
                else:
                    report.add(
                        "api",
                        "api",
                        "warn",
                        f"GET {base}/readyz = {status} ({body.get('checks')})",
                        "Check the degraded dependency reported by /readyz",
                    )
            else:
                report.add(
                    "api",
                    "api",
                    "fail",
                    f"GET {base}/readyz returned HTTP {response.status_code}",
                    "Check the oxblood-api container",
                )
        except Exception as exc:  # noqa: BLE001
            report.add(
                "api",
                "api",
                "fail",
                f"API health check failed at {base}: {type(exc).__name__}: {exc}",
                "Run pve_setup.py via docker exec inside the oxblood-api container",
            )

    # --- PostgreSQL -------------------------------------------------------
    try:
        from app.services.db import ping_db

        await ping_db()
        report.add("postgres", "db", "pass", "PostgreSQL reachable")
    except Exception as exc:  # noqa: BLE001
        report.add(
            "postgres",
            "db",
            "fail",
            f"{type(exc).__name__}: {exc}",
            "Check OXBLOOD_DB_URL and the postgres container",
        )

    # --- PVE probe / node / privileges -----------------------------------
    probe = _probe_pve()
    if probe.reachable:
        report.add(
            "pve",
            "pve",
            "pass",
            f"PVE {probe.version} reachable as {probe.pve_user}",
        )
    else:
        report.add(
            "pve",
            "pve",
            "fail",
            probe.error or "PVE unreachable",
            "Check PROXMOX_* settings or /api/v1/admin/probe",
        )

    client: Any = None
    if probe.reachable:
        try:
            client = proxmox_svc.get_proxmox_client()
        except Exception:  # noqa: BLE001
            client = None

    node: str | None = proxmox_svc.get_configured_node()
    if node is None and probe.nodes:
        node = probe.nodes[0] if len(probe.nodes) == 1 else None
    online_nodes: list[str] = []
    if client is not None:
        try:
            raw_nodes = client.nodes.get() or []
            online_nodes = sorted(
                str(item.get("node"))
                for item in raw_nodes
                if str(item.get("status") or "") == "online" and item.get("node")
            )
        except Exception as exc:  # noqa: BLE001
            report.add(
                "pve-node",
                "pve",
                "fail",
                f"node probe failed: {type(exc).__name__}: {exc}",
            )
        else:
            if node is None and len(online_nodes) == 1:
                node = online_nodes[0]
            if node and node in online_nodes:
                report.add("pve-node", "pve", "pass", f"node {node} online")
            elif node:
                report.add(
                    "pve-node",
                    "pve",
                    "fail",
                    f"configured node {node!r} is not online (online: {online_nodes})",
                    "Set OXBLOOD_PVE_NODE/PROXMOX node to an online node",
                )
            else:
                report.add(
                    "pve-node",
                    "pve",
                    "fail",
                    f"cannot determine target node (online: {online_nodes})",
                    "Set OXBLOOD_PVE_NODE to the Proxmox node name",
                )
    elif not probe.reachable:
        report.add(
            "pve-node",
            "pve",
            "fail",
            "cannot probe nodes: PVE unreachable",
        )

    missing_privs = sorted(set(probe.drill_privs_missing) | set(probe.setup_privs_missing))
    if probe.has_drill_privs and probe.has_setup_privs:
        report.add("privileges", "privileges", "pass", "drill and setup privileges present")
    else:
        report.add(
            "privileges",
            "privileges",
            "fail",
            f"missing privileges: {', '.join(missing_privs) or 'unknown'}",
            "Grant PVEVMAdmin + PVEDatastoreAdmin (or PVEAdmin) to the API token",
        )

    # --- templates --------------------------------------------------------
    present_templates: list[str] = []
    if client is not None and node:
        try:
            template_records = _list_pve_templates(node)
            present_templates = _snapshot_present_templates(template_records)
        except Exception as exc:  # noqa: BLE001
            report.add(
                "templates",
                "templates",
                "fail",
                f"cannot list PVE templates: {type(exc).__name__}: {exc}",
            )
        else:
            report.present_templates = present_templates
            missing = sorted(set(required) - set(present_templates))
            report.missing_templates = missing
            report.unused_templates = sorted(set(present_templates) - set(required))
            if missing:
                auto = [m for m in missing if manifest_by_name.get(m, {}).get("auto_bake")]
                manual = [m for m in missing if m not in auto]
                parts = [f"missing: {', '.join(missing)}"]
                if auto:
                    parts.append(f"auto-bakeable: {', '.join(auto)}")
                if manual:
                    parts.append(f"manual: {', '.join(manual)}")
                report.add(
                    "templates",
                    "templates",
                    "fail",
                    "; ".join(parts),
                    "Run scripts/pve_setup.sh ensure (or bake)",
                )
            else:
                report.add(
                    "templates",
                    "templates",
                    "pass",
                    f"all {len(required)} required templates present "
                    f"({len(present_templates)} total, {len(report.unused_templates)} unused)",
                )
    else:
        report.missing_templates = list(required)
        report.add(
            "templates",
            "templates",
            "fail",
            f"cannot list templates for {len(required)} required template(s): PVE unavailable",
        )

    report.bake_plan = [
        item.to_dict() for item in build_bake_plan(manifest_by_name, required, present_templates)
    ]

    # --- capacities -------------------------------------------------------
    scenario_caps = [scenario_capacity(scenario, manifest_by_name) for scenario in catalog]
    if client is not None and node:
        clone_storage = _configured_clone_storage()
        max_storage = max(scenario_caps, key=lambda item: item["storage_bytes"], default=None)
        try:
            storage_status = _get_storage_status(client, node, clone_storage)
        except Exception as exc:  # noqa: BLE001
            report.add(
                "storage-clone",
                "storage",
                "fail",
                f"cannot read storage {clone_storage}: {type(exc).__name__}: {exc}",
            )
            storage_status = {}
        else:
            free = int(storage_status.get("avail") or 0)
            active = bool(storage_status.get("active", True))
            if max_storage is None:
                report.add(
                    "storage-clone",
                    "storage",
                    "pass",
                    f"no scenarios found; {clone_storage} untouched",
                )
            else:
                needed = int(max_storage["storage_bytes"])
                required_gib = needed / 1024**3
                free_gib = free / 1024**3
                detail = (
                    f"{max_storage['scenario']} needs {required_gib:.1f} GiB "
                    f"{'linked-clone delta' if max_storage['linked_clone'] else 'disk'} "
                    f"on {clone_storage}; {free_gib:.1f} GiB free"
                )
                if not active or free < needed:
                    report.add(
                        "storage-clone",
                        "storage",
                        "fail",
                        detail,
                        f"Free space on {clone_storage} (or repoint PROXMOX_CLONE_STORAGE)",
                    )
                elif free < needed * 1.25:
                    report.add(
                        "storage-clone",
                        "storage",
                        "warn",
                        detail,
                        "Storage headroom is under 25%",
                    )
                else:
                    report.add("storage-clone", "storage", "pass", detail)

        # Bake storage (only required when an auto-bake template is missing).
        bake_missing = [
            name
            for name in report.missing_templates
            if manifest_by_name.get(name, {}).get("auto_bake")
        ]
        if not bake_missing:
            report.add(
                "storage-bake",
                "bake",
                "pass",
                "no auto-bake templates missing",
            )
        else:
            needs_by_storage: dict[str, int] = {}
            for name in bake_missing:
                entry = manifest_by_name[name]
                storage_name = str(entry.get("disk_storage") or DEFAULT_BAKE_DISK_STORAGE)
                disk_gb = int(entry.get("disk_gb") or DEFAULT_TEMPLATE_DISK_GB)
                needs_by_storage[storage_name] = needs_by_storage.get(storage_name, 0) + (
                    disk_gb * 1024**3
                )
            all_ok = True
            details = []
            for storage_name, needed in sorted(needs_by_storage.items()):
                try:
                    storage_status = _get_storage_status(client, node, storage_name)
                except Exception as exc:  # noqa: BLE001
                    all_ok = False
                    details.append(f"cannot read {storage_name}: {exc}")
                    continue
                free = int(storage_status.get("avail") or 0)
                detail = (
                    f"bake needs {needed / 1024**3:.1f} GiB on {storage_name}; "
                    f"{free / 1024**3:.1f} GiB free"
                )
                details.append(detail)
                if free < needed:
                    all_ok = False
            report.add(
                "storage-bake",
                "bake",
                "pass" if all_ok else "fail",
                "; ".join(details),
                "Free space on the bake disk storage before baking",
            )

        # Node memory.
        try:
            node_status = _get_node_status(client, node)
            resources = client.cluster.resources.get(type="vm") or []
        except Exception as exc:  # noqa: BLE001
            report.add(
                "memory",
                "capacity",
                "fail",
                f"cannot read node resources: {type(exc).__name__}: {exc}",
            )
        else:
            max_memory = max(scenario_caps, key=lambda item: item["memory_bytes"], default=None)
            mem = node_status.get("memory") or {}
            total = int(mem.get("total") or 0)
            used = int(mem.get("used") or 0)
            allocated = sum(
                int(item.get("maxmem") or 0)
                for item in resources
                if str(item.get("node") or "") == node
                and not item.get("template")
                and str(item.get("status") or "") == "running"
                and str(item.get("type") or "qemu") == "qemu"
            )
            reserve = max(0, int(settings.range_host_reserve_mb)) * 1024**2
            available = max(0, total - max(allocated, used) - reserve)
            if max_memory is None:
                report.add("memory", "capacity", "pass", "no scenarios found; memory untouched")
            elif total <= 0:
                report.add(
                    "memory",
                    "capacity",
                    "warn",
                    "node memory capacity could not be read",
                    "Check the PVE token has Sys.Audit on the node",
                )
            else:
                needed = int(max_memory["memory_bytes"])
                detail = (
                    f"{max_memory['scenario']} needs {needed / 1024**3:.1f} GiB RAM; "
                    f"{available / 1024**3:.1f} GiB available after host reserve "
                    f"({(max(allocated, used)) / 1024**3:.1f} GiB already used)"
                )
                if available < needed:
                    report.add(
                        "memory",
                        "capacity",
                        "fail",
                        detail,
                        "Stop idle VMs or lower asset resources before starting this range",
                    )
                elif available < needed * 1.25:
                    report.add(
                        "memory",
                        "capacity",
                        "warn",
                        detail,
                        "Memory headroom is under 25%",
                    )
                else:
                    report.add("memory", "capacity", "pass", detail)

        # Cloud image prerequisite.
        bake_missing = [
            name
            for name in report.missing_templates
            if manifest_by_name.get(name, {}).get("auto_bake")
        ]
        if not bake_missing:
            report.add("prereq-cloud-image", "bake", "pass", "no auto-bake templates missing")
        else:
            image_details = []
            image_ok = True
            for name in bake_missing:
                entry = manifest_by_name[name]
                if str(entry.get("kind") or "") != "debian-cloud":
                    continue
                found = resolve_cloud_image(entry)
                if found is not None:
                    image_details.append(f"{name}: {found}")
                elif entry.get("base_image_url"):
                    image_details.append(
                        f"{name}: will download {entry['base_image_url']} to {cloud_image_cache_dir()}"
                    )
                else:
                    image_ok = False
                    image_details.append(f"{name}: base image missing and no base_image_url")
            report.add(
                "prereq-cloud-image",
                "bake",
                "pass" if image_ok else "fail",
                "; ".join(image_details) or "no Debian cloud image needed",
                "Run scripts/download_cloud_images.sh or set base_image_url in templates/manifest.yaml",
            )

        # ISO prerequisite for missing Windows / appliance templates.
        iso_missing = [
            name for name in report.missing_templates if manifest_by_name.get(name, {}).get("iso")
        ]
        if not iso_missing:
            report.add("prereq-iso", "templates", "pass", "no missing templates require an ISO")
        else:
            details = []
            iso_ok = True
            content_cache: dict[str, list[dict[str, Any]] | None] = {}
            for name in iso_missing:
                iso_volid = str(manifest_by_name[name].get("iso") or "")
                try:
                    storage_name, _ = _parse_iso_volid(iso_volid)
                except ValueError as exc:
                    iso_ok = False
                    details.append(f"{name}: {exc}")
                    continue
                if storage_name not in content_cache:
                    try:
                        content_cache[storage_name] = _get_storage_content(
                            client, node, storage_name
                        )
                    except Exception:  # noqa: BLE001
                        content_cache[storage_name] = None
                items = content_cache[storage_name]
                if items is None:
                    iso_ok = False
                    details.append(f"{name}: cannot read ISO storage {storage_name}")
                elif any(str(item.get("volid")) == iso_volid for item in items):
                    details.append(f"{name}: ISO {iso_volid} present")
                else:
                    iso_ok = False
                    details.append(f"{name}: ISO {iso_volid} missing")
            report.add(
                "prereq-iso",
                "templates",
                "pass" if iso_ok else "fail",
                "; ".join(details),
                "Upload the required Windows / OPNsense ISO to PVE ISO storage",
            )
    else:
        report.missing_templates = (
            list(required) if not report.missing_templates else report.missing_templates
        )
        report.add("storage-clone", "storage", "fail", "PVE unavailable")
        report.add("storage-bake", "bake", "fail", "PVE unavailable")
        report.add("memory", "capacity", "fail", "PVE unavailable")
        report.add("prereq-cloud-image", "bake", "fail", "PVE unavailable")
        report.add("prereq-iso", "templates", "fail", "PVE unavailable")

    # --- VPN endpoint -----------------------------------------------------
    endpoint = str(settings.openvpn_endpoint or "").strip()
    if endpoint:
        report.add("vpn-endpoint", "vpn", "pass", f"OXBLOOD_OPENVPN_ENDPOINT={endpoint}")
    else:
        report.add(
            "vpn-endpoint",
            "vpn",
            "fail",
            "OXBLOOD_OPENVPN_ENDPOINT is empty; issued OpenVPN profiles omit the remote endpoint",
            "Set OXBLOOD_OPENVPN_ENDPOINT=<reachable-host>:1194 in deploy/.env",
        )

    # --- scenario sync ----------------------------------------------------
    try:
        await _add_sync_check(report, session, catalog)
    except Exception as exc:  # noqa: BLE001
        report.add(
            "scenarios-sync",
            "sync",
            "fail",
            f"could not compare scenarios with the DB: {type(exc).__name__}: {exc}",
        )

    # --- snapshot baselines ----------------------------------------------
    try:
        await _add_baselines_check(report, session, catalog, manifest_by_name)
    except Exception as exc:  # noqa: BLE001
        report.add(
            "baselines",
            "baselines",
            "warn",
            f"could not inspect snapshot baselines: {type(exc).__name__}: {exc}",
        )

    return report


# ---------------------------------------------------------------------------
# Web scenario installer
# ---------------------------------------------------------------------------


def _configured_or_online_node(client: Any | None = None) -> str | None:
    node = proxmox_svc.get_configured_node()
    if node:
        return node
    try:
        client = client or proxmox_svc.get_proxmox_client()
        online = [
            str(item.get("node"))
            for item in (client.nodes.get() or [])
            if str(item.get("status") or "") == "online" and item.get("node")
        ]
    except Exception:  # noqa: BLE001
        return None
    return online[0] if len(online) == 1 else None


def build_scenario_install_states(
    catalog: list[ScenarioInfo],
    db_scenarios: dict[str, Any],
    baseline_rows: list[Any],
    manifest_by_name: dict[str, dict[str, Any]],
    present_templates: list[str] | None,
    *,
    templates_error: str | None = None,
    instance: int = 1,
) -> list[dict[str, Any]]:
    """Build the per-scenario install status shown on the web install page."""
    present = set(present_templates or [])
    states: list[dict[str, Any]] = []
    for scenario in sorted(catalog, key=lambda item: item.name):
        db_row = db_scenarios.get(scenario.name)
        installed = db_row is not None and getattr(db_row, "archived_at", None) is None
        db_version = getattr(db_row, "version", None) if installed else None
        update_available = bool(
            installed
            and scenario.version is not None
            and db_version is not None
            and db_version != scenario.version
        )
        required = sorted(derive_template_requirements([scenario]))
        if templates_error is not None or present_templates is None:
            missing = []
            templates_ready = False
        else:
            missing = [name for name in required if name not in present]
            templates_ready = not missing
        bakeable = [name for name in missing if manifest_by_name.get(name, {}).get("auto_bake")]
        manual = [name for name in missing if name not in bakeable]

        auto_baseline = scenario_auto_baseline(scenario)
        if not auto_baseline:
            baseline_state = "not_required"
            baseline_detail = ""
        elif not installed or db_row is None:
            baseline_state = "missing"
            baseline_detail = "scenario is not installed yet"
        else:
            related = [
                row
                for row in baseline_rows
                if getattr(row, "scenario_id", None) == getattr(db_row, "id", None)
                and getattr(row, "instance", 1) == instance
            ]
            expected = expected_role_names(scenario.spec)
            if not related:
                baseline_state = "missing"
                baseline_detail = f"{len(expected)} VM(s) not built yet"
            elif any(getattr(row, "scenario_version", None) != scenario.version for row in related):
                baseline_state = "stale"
                baseline_detail = "built for v" + ", v".join(
                    sorted({str(getattr(row, "scenario_version", "?")) for row in related})
                )
            else:
                ready_roles = {
                    str(getattr(row, "role", ""))
                    for row in related
                    if getattr(row, "status", "ready") == "ready"
                }
                missing_roles = sorted(expected - ready_roles)
                if missing_roles:
                    baseline_state = "partial"
                    baseline_detail = "missing roles: " + ", ".join(missing_roles)
                else:
                    baseline_state = "ready"
                    baseline_detail = f"{len(ready_roles)} VM(s) ready"

        if not installed:
            status_value = "available"
        elif update_available:
            status_value = "update_available"
        elif templates_error is not None or not templates_ready:
            status_value = "needs_templates"
        elif auto_baseline and baseline_state != "ready":
            status_value = "needs_baselines"
        else:
            status_value = "ready"
        ready = status_value == "ready"
        capacity = scenario_capacity(scenario, manifest_by_name)
        states.append(
            {
                "name": scenario.name,
                "title": scenario.title,
                "version": scenario.version,
                "duration_min": scenario.duration_min,
                "source_path": str(scenario.path),
                "installed": installed,
                "db_version": db_version,
                "update_available": update_available,
                "auto_baseline": auto_baseline,
                "templates": {
                    "required": required,
                    "missing": missing,
                    "bakeable": bakeable,
                    "manual": manual,
                    "ready": templates_ready,
                    "error": templates_error,
                },
                "baselines": {"state": baseline_state, "detail": baseline_detail},
                "ready": ready,
                "status": status_value,
                "vm_count": capacity["vm_count"],
                "storage_estimate_gb": round(capacity["storage_bytes"] / 1024**3, 1),
            }
        )
    return states


async def list_installable_scenarios(
    session: AsyncSession,
    *,
    manifest_file: str | Path | None = None,
    scenarios_dir: str | Path | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    try:
        manifest_by_name = manifest_index(load_manifest(manifest_file))
    except Exception as exc:  # noqa: BLE001
        manifest_by_name = {}
        errors.append(f"manifest: {type(exc).__name__}: {exc}")
    catalog, scenario_errors = load_scenarios(scenarios_dir)
    errors.extend(scenario_errors)
    scenario_rows = (await session.execute(select(models.Scenario))).scalars().all()
    db_scenarios = {str(row.name): row for row in scenario_rows}
    baseline_rows = (await session.execute(select(models.SnapshotBaseline))).scalars().all()

    present: list[str] | None = None
    templates_error: str | None = None
    try:
        client = proxmox_svc.get_proxmox_client()
        node = _configured_or_online_node(client)
        if not node:
            raise RuntimeError("no online PVE node determined")
        proxmox_svc.clear_cache()
        records = proxmox_svc.list_templates(node)
        present = sorted({str(item.get("name")) for item in records if item.get("name")})
    except Exception as exc:  # noqa: BLE001
        templates_error = f"{type(exc).__name__}: {exc}"

    states = build_scenario_install_states(
        catalog,
        db_scenarios,
        list(baseline_rows),
        manifest_by_name,
        present,
        templates_error=templates_error,
    )
    return {
        "scenarios": states,
        "templates_error": templates_error,
        "errors": errors,
    }


async def install_scenario(
    session: AsyncSession,
    scenario_name: str,
    *,
    progress: Callable[[str, str], Any] | None = None,
    actor: str = "admin",
    snapshot_name: str = "clean-baseline",
    instance: int = 1,
    manifest_file: str | Path | None = None,
    scenarios_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Install one scenario from disk: sync, bake/verify templates, build baselines."""

    async def _emit(step: str, message: str) -> None:
        if progress is not None:
            await progress(step, message)

    try:
        manifest_by_name = manifest_index(load_manifest(manifest_file))
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"cannot load template manifest: {exc}") from exc
    catalog, scenario_errors = load_scenarios(scenarios_dir)
    if scenario_errors:
        raise RuntimeError("invalid scenario files: " + "; ".join(scenario_errors))
    scenario = next((item for item in catalog if item.name == scenario_name), None)
    if scenario is None:
        raise ValueError(f"scenario {scenario_name!r} not found under scenarios/")

    await _emit("sync", f"Syncing {scenario.path.name} into the scenario catalog...")
    sync_report = await sync_files(session, [scenario.path], archive_missing=False)
    if sync_report.skipped:
        reason = sync_report.skipped[0].error or "validation failed"
        raise RuntimeError(f"scenario sync failed: {reason}")
    row = (
        await session.execute(select(models.Scenario).where(models.Scenario.name == scenario.name))
    ).scalar_one_or_none()
    if row is None or row.archived_at is not None:
        raise RuntimeError(f"scenario {scenario.name!r} could not be activated in the DB")

    await _emit("templates", "Checking required templates...")
    client = proxmox_svc.get_proxmox_client()
    node = _configured_or_online_node(client)
    if not node:
        raise RuntimeError("no online PVE node determined")
    proxmox_svc.clear_cache()
    records = proxmox_svc.list_templates(node)
    present = {str(item.get("name")) for item in records if item.get("name")}
    required = sorted(derive_template_requirements([scenario]))
    missing = [name for name in required if name not in present]
    auto_missing = [name for name in missing if manifest_by_name.get(name, {}).get("auto_bake")]
    manual_missing = [name for name in missing if name not in auto_missing]
    if manual_missing:
        raise RuntimeError(
            "manual templates required before this scenario can run: " + ", ".join(manual_missing)
        )

    baked: list[dict[str, Any]] = []
    pending: list[asyncio.Task[Any]] = []

    def _bake_log(message: str) -> None:
        pending.append(asyncio.create_task(_emit("bake", message)))

    try:
        for name in auto_missing:
            await _emit("bake", f"Baking missing template {name}...")
            result = await bake_template(
                manifest_by_name[name],
                node=node,
                force=False,
                log=_bake_log,
            )
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
                pending.clear()
            baked.append(
                {
                    "name": name,
                    "status": result.get("status"),
                    "vmid": result.get("vmid"),
                }
            )
    finally:
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
            pending.clear()

    await _emit("verify", "Verifying required templates...")
    verification = await verify_templates(
        manifest_file=manifest_file,
        scenarios_dir=scenarios_dir,
        scenario_names={scenario.name},
    )
    bad = [item for item in verification if not item.get("ok")]
    if bad:
        raise RuntimeError(
            "template verification failed: "
            + "; ".join(f"{item.get('name')}: {item.get('detail')}" for item in bad)
        )

    warnings: list[str] = []
    baseline_result: dict[str, Any] = {"state": "not_required", "built": False}
    if scenario_auto_baseline(scenario):
        await _emit("baselines", "Checking snapshot baselines...")
        existing = list(
            (
                await session.execute(
                    select(models.SnapshotBaseline).where(
                        models.SnapshotBaseline.scenario_id == row.id,
                        models.SnapshotBaseline.instance == instance,
                    )
                )
            )
            .scalars()
            .all()
        )
        expected = expected_role_names(scenario.spec)
        ready_roles = {
            item.role
            for item in existing
            if item.scenario_version == row.version and item.status == "ready"
        }
        if existing and expected <= ready_roles:
            baseline_result = {"state": "ready", "built": False}
            await _emit("baselines", "Snapshot baselines are already ready.")
        elif existing:
            baseline_result = {"state": "stale", "built": False}
            message = (
                "existing snapshot baselines are stale or incomplete; retire/rebuild "
                "them with scripts/pve_setup.sh baselines --retire-stale"
            )
            warnings.append(message)
            await _emit("baselines", message)
        else:
            capacity = baseline_capacity_check(scenario, manifest_by_name)
            if not capacity.get("ok"):
                baseline_result = {
                    "state": "blocked",
                    "built": False,
                    "detail": capacity.get("detail"),
                }
                message = f"baseline build skipped: {capacity.get('detail')}"
                warnings.append(message)
                await _emit("baselines", message)
            else:
                await _emit(
                    "baselines",
                    f"Cloning, seeding and snapshotting {len(expected)} VM(s)...",
                )
                from app.runners.runner import build_runner

                runner = build_runner()
                started_at = time.monotonic()
                task = asyncio.create_task(
                    runner.build_snapshot_baselines(
                        int(row.id),
                        session,
                        actor=actor,
                        snapshot_name=snapshot_name,
                        instance=instance,
                    )
                )
                while not task.done():
                    done, _pending = await asyncio.wait({task}, timeout=20)
                    if not done:
                        await _emit(
                            "baselines",
                            "Building snapshot baselines "
                            f"({int(time.monotonic() - started_at)}s elapsed)...",
                        )
                try:
                    built = task.result()
                except Exception as exc:  # noqa: BLE001
                    message = f"baseline build failed: {type(exc).__name__}: {exc}"
                    warnings.append(message)
                    baseline_result = {
                        "state": "error",
                        "built": False,
                        "error": str(exc),
                    }
                    await _emit("baselines", message)
                else:
                    baseline_result = {
                        "state": "ready",
                        "built": True,
                        "snapshots": [
                            {
                                "role": item.role,
                                "vmid": item.pve_vmid,
                                "snapshot": item.snapshot_name,
                            }
                            for item in built
                        ],
                    }
                    await _emit(
                        "baselines",
                        f"Snapshot baselines built ({len(built)} VM(s)).",
                    )

    return {
        "name": scenario.name,
        "title": scenario.title,
        "version": scenario.version,
        "db_version": row.version,
        "installed": True,
        "templates_baked": baked,
        "template_verification": verification,
        "baselines": baseline_result,
        "warnings": warnings,
    }


def templates_from_spec(spec_doc: dict[str, Any] | None) -> set[str]:
    """Extract template names from a scenario document/spec mapping."""
    if not isinstance(spec_doc, dict):
        return set()
    exercise = spec_doc.get("spec")
    if not isinstance(exercise, dict):
        exercise = spec_doc
    templates: set[str] = set()
    for asset in exercise.get("assets") or []:
        if isinstance(asset, dict) and asset.get("template"):
            templates.add(str(asset["template"]))
    return templates


def _delete_pve_vm(client: Any, node: str, vmid: int) -> str:
    try:
        current = client.nodes(node).qemu(vmid).status.current.get() or {}
        if str(current.get("status") or "") == "running":
            client.nodes(node).qemu(vmid).status.stop.post()
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                current = client.nodes(node).qemu(vmid).status.current.get() or {}
                if str(current.get("status") or "") == "stopped":
                    break
                time.sleep(1)
        _wait_task(client, node, client.nodes(node).qemu(vmid).delete())
        return "deleted"
    except Exception as exc:  # noqa: BLE001
        message = str(exc).lower()
        if "does not exist" in message or "not found" in message or "no such" in message:
            return "missing"
        raise


async def uninstall_scenario(
    session: AsyncSession,
    scenario_name: str,
    *,
    progress: Callable[[str, str], Any] | None = None,
    remove_templates: bool = False,
    instance: int | None = None,
    manifest_file: str | Path | None = None,
) -> dict[str, Any]:
    """Uninstall a scenario: retire baselines, archive it, optionally drop templates."""

    async def _emit(step: str, message: str) -> None:
        if progress is not None:
            await progress(step, message)

    row = (
        await session.execute(select(models.Scenario).where(models.Scenario.name == scenario_name))
    ).scalar_one_or_none()
    if row is None:
        raise ValueError(f"scenario {scenario_name!r} is not installed")

    active_runs = (
        (
            await session.execute(
                select(models.Run.id).where(
                    models.Run.scenario_id == row.id,
                    models.Run.status.in_([models.RunStatus.PENDING, models.RunStatus.RUNNING]),
                )
            )
        )
        .scalars()
        .all()
    )
    if active_runs:
        raise RuntimeError(
            f"cannot uninstall {scenario_name!r}: {len(active_runs)} active run(s) use it"
        )
    from app.db.models_drill import Drill, DrillStatus

    active_drills = (
        (
            await session.execute(
                select(Drill.id).where(
                    Drill.scenario_id == row.id,
                    Drill.status.in_([DrillStatus.ACTIVE, DrillStatus.PAUSED]),
                    Drill.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    if active_drills:
        raise RuntimeError(
            f"cannot uninstall {scenario_name!r}: {len(active_drills)} active exercise(s) use it"
        )

    row_spec = row.spec
    await _emit("baselines", "Stopping and removing snapshot baselines...")
    retired = await retire_baselines(
        session,
        scenario_names={scenario_name},
        only_stale=False,
        instance=instance,
    )

    await _emit("archive", "Removing scenario from the active catalog...")
    row.archived_at = datetime.now(UTC)
    await session.commit()

    warnings: list[str] = []
    removed_templates: list[dict[str, Any]] = []
    if remove_templates:
        await _emit("templates", "Removing templates only used by this scenario...")
        try:
            manifest_by_name = manifest_index(load_manifest(manifest_file))
        except Exception as exc:  # noqa: BLE001
            manifest_by_name = {}
            warnings.append(f"could not load template manifest: {exc}")
        other_rows = (
            (
                await session.execute(
                    select(models.Scenario).where(
                        models.Scenario.archived_at.is_(None),
                        models.Scenario.id != row.id,
                    )
                )
            )
            .scalars()
            .all()
        )
        other_templates: set[str] = set()
        for other in other_rows:
            other_templates |= templates_from_spec(other.spec)
        own_templates = templates_from_spec(row_spec)
        candidates = sorted(
            name
            for name in own_templates - other_templates
            if manifest_by_name.get(name, {}).get("auto_bake")
        )
        if candidates:
            try:
                client = proxmox_svc.get_proxmox_client()
                node = _configured_or_online_node(client)
                if not node:
                    raise RuntimeError("no online PVE node determined")
                proxmox_svc.clear_cache()
                records = proxmox_svc.list_templates(node)
                by_name = {
                    str(record.get("name")): record
                    for record in records
                    if record.get("template") and record.get("name")
                }
                for name in candidates:
                    record = by_name.get(name)
                    if record is None:
                        continue
                    vmid = int(record["vmid"])
                    try:
                        state = _delete_pve_vm(client, node, vmid)
                        removed_templates.append({"name": name, "vmid": vmid, "state": state})
                    except Exception as exc:  # noqa: BLE001
                        warnings.append(f"could not remove template {name}: {exc}")
            except Exception as exc:  # noqa: BLE001
                warnings.append(f"could not remove templates: {exc}")
        await _emit(
            "templates",
            f"Removed {len(removed_templates)} template(s)."
            if removed_templates
            else "No exclusive templates to remove.",
        )

    return {
        "name": scenario_name,
        "installed": False,
        "archived": True,
        "baselines_removed": retired,
        "templates_removed": removed_templates,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Snapshot baselines
# ---------------------------------------------------------------------------


def scenario_auto_baseline(scenario: ScenarioInfo) -> bool:
    provisioning = scenario.spec.get("provisioning") or {}
    return bool(provisioning.get("auto_baseline"))


def expected_role_names(spec: dict[str, Any]) -> set[str]:
    roles: set[str] = set()
    for asset in spec.get("assets") or []:
        if not isinstance(asset, dict) or not asset.get("role"):
            continue
        count = max(1, min(int(asset.get("count") or 1), 64))
        base_role = str(asset["role"])
        roles.update(
            f"{base_role}_{index + 1}" if count > 1 else base_role for index in range(count)
        )
    return roles


def baseline_coverage(
    catalog: list[ScenarioInfo],
    db_scenarios: dict[str, Any],
    baseline_rows: list[Any],
    *,
    instance: int = 1,
) -> dict[str, list[str]]:
    state: dict[str, list[str]] = {"ready": [], "missing": [], "stale": [], "partial": []}
    for scenario in catalog:
        if not scenario_auto_baseline(scenario):
            continue
        db_scenario = db_scenarios.get(scenario.name)
        if (
            db_scenario is None
            or getattr(db_scenario, "archived_at", None) is not None
            or getattr(db_scenario, "version", None) != scenario.version
        ):
            continue
        scenario_id = getattr(db_scenario, "id", None)
        expected = expected_role_names(scenario.spec)
        related = [
            row
            for row in baseline_rows
            if getattr(row, "scenario_id", None) == scenario_id
            and getattr(row, "instance", 1) == instance
        ]
        if not related:
            state["missing"].append(f"{scenario.name} ({len(expected)} VMs)")
            continue
        stale_versions = sorted(
            {
                int(version)
                for row in related
                if (version := getattr(row, "scenario_version", None)) is not None
                and version != scenario.version
            }
        )
        if stale_versions:
            state["stale"].append(
                f"{scenario.name}: baselines v{', v'.join(str(v) for v in stale_versions)} "
                f"!= scenario v{scenario.version}"
            )
            continue
        ready_roles = {
            str(getattr(row, "role", ""))
            for row in related
            if getattr(row, "status", "ready") == "ready"
        }
        if expected and not expected <= ready_roles:
            state["partial"].append(
                f"{scenario.name}: missing roles {', '.join(sorted(expected - ready_roles))}"
            )
        else:
            state["ready"].append(scenario.name)
    return state


async def _add_baselines_check(
    report: SetupReport,
    session: AsyncSession,
    catalog: list[ScenarioInfo],
    manifest_by_name: dict[str, dict[str, Any]],
) -> None:
    auto = [scenario for scenario in catalog if scenario_auto_baseline(scenario)]
    if not auto:
        report.add("baselines", "baselines", "pass", "no scenario has auto_baseline enabled")
        return
    scenario_rows = (await session.execute(select(models.Scenario))).scalars().all()
    db_scenarios = {str(row.name): row for row in scenario_rows}
    baseline_rows = (await session.execute(select(models.SnapshotBaseline))).scalars().all()
    coverage = baseline_coverage(catalog, db_scenarios, list(baseline_rows))
    if coverage["stale"] or coverage["partial"]:
        detail = "; ".join([*coverage["stale"], *coverage["partial"]])
        report.add(
            "baselines",
            "baselines",
            "fail",
            detail,
            "Run scripts/pve_setup.sh baselines --retire-stale (or --rebuild) after syncing",
        )
    elif coverage["missing"]:
        estimates = []
        for scenario in auto:
            if any(item.startswith(scenario.name + " ") for item in coverage["missing"]):
                cap = scenario_capacity(scenario, manifest_by_name)
                estimates.append(
                    f"{scenario.name}: ~{cap['storage_bytes'] / 1024**3:.1f} GiB delta / "
                    f"{cap['vm_count']} VMs"
                )
        detail = "not built: " + "; ".join([*coverage["missing"], *estimates])
        report.add(
            "baselines",
            "baselines",
            "warn",
            detail + " (drills fall back to clone+seed until built)",
            "Run scripts/pve_setup.sh baselines (ensure --baselines runs it after sync)",
        )
    else:
        report.add(
            "baselines",
            "baselines",
            "pass",
            f"ready for {len(coverage['ready'])} auto-baseline scenario(s): "
            + ", ".join(coverage["ready"]),
        )


def baseline_capacity_check(
    scenario: ScenarioInfo, manifest_by_name: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """Check node memory and clone-storage headroom before building baselines."""
    client = proxmox_svc.get_proxmox_client()
    node = proxmox_svc.get_configured_node()
    if node is None:
        online = [
            str(item.get("node"))
            for item in (client.nodes.get() or [])
            if str(item.get("status") or "") == "online" and item.get("node")
        ]
        node = online[0] if len(online) == 1 else None
    if not node:
        return {"ok": False, "detail": "no online PVE node determined"}
    cap = scenario_capacity(scenario, manifest_by_name)
    node_status = _get_node_status(client, node)
    resources = client.cluster.resources.get(type="vm") or []
    mem = node_status.get("memory") or {}
    total = int(mem.get("total") or 0)
    used = int(mem.get("used") or 0)
    allocated = sum(
        int(item.get("maxmem") or 0)
        for item in resources
        if str(item.get("node") or "") == node
        and not item.get("template")
        and str(item.get("status") or "") == "running"
        and str(item.get("type") or "qemu") == "qemu"
    )
    reserve = max(0, int(settings.range_host_reserve_mb)) * 1024**2
    available = max(0, total - max(allocated, used) - reserve)
    clone_storage = _configured_clone_storage()
    try:
        storage_status = _get_storage_status(client, node, clone_storage)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "detail": f"cannot read storage {clone_storage}: {exc}"}
    free = int(storage_status.get("avail") or 0)
    memory_ok = total > 0 and available >= cap["memory_bytes"]
    storage_ok = free >= cap["storage_bytes"]
    problems = []
    if not memory_ok:
        problems.append(
            f"needs {cap['memory_bytes'] / 1024**3:.1f} GiB RAM, "
            f"{available / 1024**3:.1f} GiB available"
        )
    if not storage_ok:
        problems.append(
            f"needs {cap['storage_bytes'] / 1024**3:.1f} GiB on {clone_storage}, "
            f"{free / 1024**3:.1f} GiB free"
        )
    return {
        "ok": not problems,
        "node": node,
        "memory_needed_bytes": cap["memory_bytes"],
        "memory_available_bytes": available,
        "storage_needed_bytes": cap["storage_bytes"],
        "storage_free_bytes": free,
        "clone_storage": clone_storage,
        "detail": "; ".join(problems) if problems else "enough memory and storage",
    }


async def retire_baselines(
    session: AsyncSession,
    *,
    scenario_names: set[str] | None = None,
    only_stale: bool = False,
    instance: int | None = None,
) -> list[dict[str, Any]]:
    """Stop and delete persistent baseline VMs plus their DB rows."""
    rows = (
        await session.execute(
            select(models.SnapshotBaseline, models.Scenario).join(
                models.Scenario, models.SnapshotBaseline.scenario_id == models.Scenario.id
            )
        )
    ).all()
    targets: list[tuple[Any, Any]] = []
    for baseline, scenario in rows:
        if scenario_names is not None and str(scenario.name) not in scenario_names:
            continue
        if instance is not None and int(getattr(baseline, "instance", 1)) != instance:
            continue
        if only_stale and int(getattr(baseline, "scenario_version", 0)) == int(
            getattr(scenario, "version", -1)
        ):
            continue
        targets.append((baseline, scenario))
    if not targets:
        return []

    target_vmids = {int(baseline.pve_vmid) for baseline, _ in targets}
    active_vmids = {
        int(vmid)
        for vmid in (
            await session.execute(
                select(models.Asset.pve_vmid)
                .join(models.Run, models.Asset.run_id == models.Run.id)
                .where(models.Run.status.in_([models.RunStatus.PENDING, models.RunStatus.RUNNING]))
                .where(models.Asset.pve_vmid.is_not(None))
            )
        )
        .scalars()
        .all()
        if vmid is not None
    }
    busy = sorted(target_vmids & active_vmids)
    if busy:
        raise RuntimeError(
            "cannot retire baselines while an active run uses them "
            f"(vmids: {', '.join(str(v) for v in busy)})"
        )

    client = proxmox_svc.get_proxmox_client()
    # Check all of them first, so a refusal leaves the scenario whole.
    await load_mark(session)
    for baseline, _scenario in targets:
        vm = client.nodes(str(baseline.pve_node)).qemu(int(baseline.pve_vmid))
        try:
            config = vm.config.get()
        except Exception as exc:  # noqa: BLE001
            if not _is_missing_vm_error(exc):
                raise
            continue
        refuse_protected_vm(int(baseline.pve_vmid), config)
    retired: list[dict[str, Any]] = []
    for baseline, scenario in targets:
        vmid = int(baseline.pve_vmid)
        node = str(baseline.pve_node)
        vm_state = "deleted"
        try:
            current = client.nodes(node).qemu(vmid).status.current.get() or {}
            if str(current.get("status") or "") == "running":
                try:
                    client.nodes(node).qemu(vmid).status.stop.post()
                    deadline = time.monotonic() + 60
                    while time.monotonic() < deadline:
                        current = client.nodes(node).qemu(vmid).status.current.get() or {}
                        if str(current.get("status") or "") == "stopped":
                            break
                        await asyncio.sleep(1)
                except Exception as exc:  # noqa: BLE001
                    if "does not exist" not in str(exc).lower():
                        raise
            _wait_task(client, node, client.nodes(node).qemu(vmid).delete())
        except Exception as exc:  # noqa: BLE001
            message = str(exc).lower()
            if "does not exist" in message or "no such" in message or "not found" in message:
                vm_state = "missing"
            else:
                raise
        await session.delete(baseline)
        await session.commit()
        retired.append(
            {
                "scenario": str(scenario.name),
                "role": str(baseline.role),
                "vmid": vmid,
                "instance": int(getattr(baseline, "instance", 1)),
                "scenario_version": int(getattr(baseline, "scenario_version", 0)),
                "vm_state": vm_state,
            }
        )
    return retired


# ---------------------------------------------------------------------------
# Guest-agent / PVE helpers for baking
# ---------------------------------------------------------------------------


def _wait_task(client: Any, node: str, result: Any, *, timeout_s: float = 600.0) -> Any:
    if not isinstance(result, str) or not result.startswith("UPID:"):
        return result
    deadline = time.monotonic() + timeout_s
    while True:
        status = client.nodes(node).tasks(result).status.get() or {}
        if str(status.get("status") or "").lower() == "stopped":
            exitstatus = str(status.get("exitstatus") or "")
            if exitstatus != "OK":
                raise RuntimeError(f"PVE task failed ({exitstatus}): {result}")
            return result
        if time.monotonic() >= deadline:
            raise TimeoutError(f"PVE task timed out after {timeout_s}s: {result}")
        time.sleep(1.0)


def _wait_vm_unlocked(
    client: Any, node: str, vmid: int, *, timeout_s: float = 120.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    while True:
        config = client.nodes(node).qemu(vmid).config.get() or {}
        if not config.get("lock"):
            return config
        if time.monotonic() >= deadline:
            raise TimeoutError(f"VM {vmid} stayed locked ({config.get('lock')})")
        time.sleep(1.0)


def _wait_vm_status(
    client: Any,
    node: str,
    vmid: int,
    target: str,
    *,
    timeout_s: float = 180.0,
) -> None:
    deadline = time.monotonic() + timeout_s
    while True:
        status = client.nodes(node).qemu(vmid).status.current.get() or {}
        if str(status.get("status") or "") == target:
            return
        if time.monotonic() >= deadline:
            raise TimeoutError(f"VM {vmid} did not reach status {target!r}")
        time.sleep(2.0)


def _find_template(client: Any, name: str) -> int | None:
    resources = client.cluster.resources.get(type="vm") or []
    for item in resources:
        if item.get("template") and item.get("name") == name:
            return int(item["vmid"])
    return None


def _find_storage_volume(
    client: Any, node: str, storage: str, content: str, filename: str
) -> str | None:
    try:
        items = client.nodes(node).storage(storage).content.get() or []
    except Exception:  # noqa: BLE001
        return None
    suffix = f"/{filename}"
    for item in items:
        volid = str(item.get("volid") or "")
        if volid.endswith(suffix) and (not content or str(item.get("content") or "") == content):
            return volid
    return None


def _qga_try_exec(
    client: Any, node: str, vmid: int, command: list[str], *, timeout_s: float = 60.0
) -> tuple[bool, int, str, str]:
    """Run a guest-agent command; return (agent_ready, exitcode, stdout, stderr)."""
    try:
        result = client.nodes(node).qemu(vmid).agent("exec").post(command=command)
    except Exception as exc:  # noqa: BLE001
        if "guest agent is not running" in str(exc).lower():
            return False, -1, "", ""
        raise
    pid = result.get("pid") if isinstance(result, dict) else None
    if pid is None:
        return False, -1, "", ""
    deadline = time.monotonic() + timeout_s
    while True:
        status = client.nodes(node).qemu(vmid).agent("exec-status").get(pid=pid) or {}
        if status.get("exited"):
            return (
                True,
                int(status.get("exitcode") or 0),
                str(status.get("out-data") or ""),
                str(status.get("err-data") or ""),
            )
        if time.monotonic() >= deadline:
            raise TimeoutError(f"guest-agent command timed out on VM {vmid}")
        time.sleep(1.0)


def _bake_check_script(packages: list[str]) -> str:
    quoted = " ".join(shlex.quote(pkg) for pkg in packages)
    return (
        f"test -f {BAKE_MARKER} || exit 3\n"
        f"for pkg in {quoted}; do\n"
        "  dpkg-query -W -f='${Status}' \"$pkg\" 2>/dev/null "
        '| grep -q "install ok installed" || { echo "missing:$pkg"; exit 4; }\n'
        "done\n"
        "systemctl is-active --quiet qemu-guest-agent || exit 5\n"
        "echo ready\n"
    )


# ---------------------------------------------------------------------------
# Seed ISO + Debian bake
# ---------------------------------------------------------------------------


def build_seed_iso(work_dir: Path, *, template: str, packages: list[str]) -> Path:
    """Create a NoCloud seed ISO (label ``cidata``) for first-boot package install."""
    user_data_path = work_dir / "user-data"
    meta_data_path = work_dir / "meta-data"
    network_path = work_dir / "network-config"
    iso_path = work_dir / "seed.iso"

    package_args = " ".join(shlex.quote(pkg) for pkg in packages)
    script = f"""#!/bin/sh
set -eux
export DEBIAN_FRONTEND=noninteractive
for i in $(seq 1 90); do
  if getent hosts deb.debian.org >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
apt-get update
apt-get install -y --no-install-recommends {package_args}
systemctl daemon-reload || true
systemctl enable qemu-guest-agent >/dev/null 2>&1 || true
udevadm control --reload-rules || true
udevadm trigger --action=add --subsystem-match=virtio-ports || true
systemctl start qemu-guest-agent || true
apt-get clean
rm -rf /var/lib/apt/lists/*
{{
  echo "=== date ==="; date
  echo "=== virtio-ports ==="; ls -la /dev/virtio-ports 2>&1 || true
  echo "=== lsmod ==="; lsmod | grep -i virtio || true
  echo "=== systemctl status ==="; systemctl status qemu-guest-agent --no-pager 2>&1 || true
  echo "=== journal ==="; journalctl -u qemu-guest-agent --no-pager -n 40 2>&1 || true
}} > /var/lib/oxblood-bake-diag.txt 2>&1 || true
touch {BAKE_MARKER}
"""
    lines = ["#cloud-config", "runcmd:", "  - |"]
    lines.extend("    " + line for line in script.splitlines())
    user_data_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    meta_data_path.write_text(
        f"instance-id: oxblood-bake-{template}-{uuid.uuid4().hex[:8]}\n"
        "local-hostname: oxblood-bake\n",
        encoding="utf-8",
    )
    network_path.write_text(
        "version: 2\n"
        "ethernets:\n"
        "  eth0:\n"
        "    match:\n"
        '      name: "e*"\n'
        "    dhcp4: true\n"
        "    dhcp6: false\n",
        encoding="utf-8",
    )

    exe = shutil.which("genisoimage") or shutil.which("mkisofs")
    if not exe:
        raise RuntimeError(
            "genisoimage/mkisofs is required to build the cloud-init seed ISO; "
            "rebuild the API image (it installs genisoimage)"
        )
    subprocess.run(
        [
            exe,
            "-quiet",
            "-output",
            str(iso_path),
            "-volid",
            "cidata",
            "-joliet",
            "-rock",
            str(user_data_path),
            str(meta_data_path),
            str(network_path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return iso_path


async def bake_template(
    entry: dict[str, Any],
    *,
    node: str,
    force: bool = False,
    log: Callable[[str], None] | None = None,
    timeout_s: float | None = None,
) -> dict[str, Any]:
    """Bake one manifest entry into a PVE template (Debian cloud images).

    Returns a dict with ``status`` in ``{"created", "skipped", "manual"}``.
    """
    name = str(entry["name"])
    kind = str(entry.get("kind") or "manual")

    def _log(message: str) -> None:
        if log is not None:
            log(message)

    client = proxmox_svc.get_proxmox_client()
    existing_vmid = _find_template(client, name)
    if existing_vmid is not None and not force:
        return {
            "name": name,
            "status": "skipped",
            "vmid": existing_vmid,
            "reason": "already exists",
        }
    if kind != "debian-cloud":
        return {
            "name": name,
            "status": "manual",
            "vmid": existing_vmid,
            "reason": f"{kind} template requires a manual/gated install",
        }

    disk_storage = str(entry.get("disk_storage") or DEFAULT_BAKE_DISK_STORAGE)
    upload_storage = str(entry.get("upload_storage") or DEFAULT_UPLOAD_STORAGE)
    bake_bridge = str(entry.get("bake_bridge") or DEFAULT_BAKE_BRIDGE)
    cores = int(entry.get("cores") or 2)
    memory_mb = int(entry.get("memory_mb") or DEFAULT_TEMPLATE_RAM_MB)
    disk_gb = int(entry.get("disk_gb") or DEFAULT_TEMPLATE_DISK_GB)
    packages = [str(pkg) for pkg in (entry.get("packages") or [])]
    if not packages:
        raise ValueError(f"{name}: manifest entry has no packages list")

    if existing_vmid is not None and force:
        _log(f"deleting existing template {name} (vmid={existing_vmid})")
        _wait_task(client, node, client.nodes(node).qemu(existing_vmid).delete())
        await asyncio.sleep(2)

    image_path = await ensure_cloud_image(entry)
    if image_path is None:
        raise RuntimeError(
            f"{name}: cloud image not found ({entry.get('base_image')}) and no download URL"
        )
    _log(f"using cloud image {image_path}")

    image_volid = _find_storage_volume(client, node, upload_storage, "import", image_path.name)
    if image_volid is None:
        _log(f"uploading {image_path.name} to {upload_storage}...")
        progress = await admin_svc.upload_qcow2(
            image_path,
            node,
            upload_storage,
            filename=image_path.name,
            content="import",
        )
        if progress.status != "success" or not progress.result_volid:
            raise RuntimeError(f"{name}: cloud image upload failed: {progress.error}")
        image_volid = progress.result_volid
    else:
        _log(f"reusing uploaded cloud image {image_volid}")

    seed_volid: str | None = None
    vmid: int | None = None
    vm_created = False
    with tempfile.TemporaryDirectory(prefix="oxblood-bake-") as tmp:
        iso_local = build_seed_iso(Path(tmp), template=name, packages=packages)
        iso_filename = f"{BAKE_VM_PREFIX}{name}-{uuid.uuid4().hex[:8]}.iso"
        _log(f"uploading cloud-init seed ISO to {upload_storage}...")
        progress = await admin_svc.upload_qcow2(
            iso_local,
            node,
            upload_storage,
            filename=iso_filename,
            content="iso",
        )
        if progress.status != "success" or not progress.result_volid:
            raise RuntimeError(f"{name}: seed ISO upload failed: {progress.error}")
        seed_volid = progress.result_volid

    try:
        vmid = int(client.cluster.nextid.get())
        vm_name = f"{BAKE_VM_PREFIX}{name}"
        _log(f"creating bake VM {vm_name} (vmid={vmid})")
        _wait_task(
            client,
            node,
            client.nodes(node).qemu.post(
                vmid=vmid,
                name=vm_name,
                memory=memory_mb,
                cores=cores,
                sockets=1,
                scsihw="virtio-scsi-single",
                ostype="l26",
                agent=1,
                net0=f"virtio,bridge={bake_bridge}",
                ide2=f"{seed_volid},media=cdrom",
                boot="order=scsi0",
            ),
        )
        vm_created = True
        _log("importing cloud image disk...")
        _wait_task(
            client,
            node,
            client.nodes(node)
            .qemu(vmid)
            .config.post(scsi0=f"{disk_storage}:0,import-from={image_volid}"),
        )
        _wait_vm_unlocked(client, node, vmid)
        _log("booting bake VM...")
        _wait_task(client, node, client.nodes(node).qemu(vmid).status.start.post())

        deadline_s = timeout_s or float(os.environ.get("OXBLOOD_BAKE_TIMEOUT_S", "1200"))
        started_at = time.monotonic()
        deadline = started_at + deadline_s
        last_progress = started_at
        check_script = _bake_check_script(packages)
        verified = False
        while time.monotonic() < deadline:
            try:
                ready, exitcode, stdout, stderr = _qga_try_exec(
                    client,
                    node,
                    vmid,
                    ["/bin/sh", "-c", check_script],
                    timeout_s=min(90.0, max(5.0, deadline - time.monotonic())),
                )
            except Exception as exc:  # noqa: BLE001
                if "guest agent is not running" in str(exc).lower():
                    ready, exitcode, stdout, stderr = False, -1, "", ""
                else:
                    status = (client.nodes(node).qemu(vmid).status.current.get() or {}).get(
                        "status"
                    )
                    if str(status or "") != "running":
                        raise RuntimeError(
                            f"bake VM {vmid} stopped before package install finished "
                            f"(status={status}): {exc}"
                        ) from exc
                    raise
            if not ready:
                status = (client.nodes(node).qemu(vmid).status.current.get() or {}).get("status")
                if str(status or "") != "running":
                    raise RuntimeError(
                        f"bake VM {vmid} stopped before guest agent became ready (status={status})"
                    )
                if time.monotonic() - last_progress >= 15.0:
                    _log(
                        "waiting for cloud-init package install / guest agent "
                        f"({int(time.monotonic() - started_at)}s elapsed)"
                    )
                    last_progress = time.monotonic()
                await asyncio.sleep(5.0)
                continue
            if exitcode == 0:
                verified = True
                break
            if exitcode == 3:
                await asyncio.sleep(3.0)
                continue
            raise RuntimeError(
                f"bake verification failed on VM {vmid} (rc={exitcode}): "
                f"{(stderr or stdout).strip()}"
            )
        if not verified:
            raise TimeoutError(
                f"bake VM {vmid} did not finish package installation within {deadline_s:.0f}s"
            )

        _log(
            f"package install verified ({int(time.monotonic() - started_at)}s); growing root fs to {disk_gb} GiB"
        )
        _wait_task(
            client,
            node,
            client.nodes(node).qemu(vmid).resize.put(disk="scsi0", size=f"{disk_gb}G"),
        )
        await asyncio.sleep(2.0)
        min_disk_bytes = max(0, (disk_gb - 1) * 1024**3)
        min_root_kb = int(disk_gb * 1024**2 * 0.9)
        grow_script = (
            "set -u\n"
            "rootdev=$(findmnt -n -o SOURCE /) || exit 2\n"
            'disk="/dev/$(lsblk -no PKNAME "$rootdev" | head -n1)" || exit 2\n'
            'partnum=$(cat "/sys/class/block/$(basename "$rootdev")/partition") || exit 2\n'
            "for i in $(seq 1 20); do\n"
            f'  [ "$(blockdev --getsize64 "$disk")" -ge {min_disk_bytes} ] && break\n'
            "  sleep 1\n"
            "done\n"
            'growpart "$disk" "$partnum"; grc=$?\n'
            '[ "$grc" -le 1 ] || exit "$grc"\n'
            'resize2fs "$rootdev" || exit $?\n'
            "total_kb=$(df -Pk / | awk 'NR==2 {print $2}')\n"
            f'[ "$total_kb" -ge {min_root_kb} ] || {{ echo "root fs too small: $total_kb KiB"; exit 7; }}\n'
            'echo "root fs ${total_kb} KiB"\n'
        )
        grow_ready, grow_rc, grow_out, grow_err = _qga_try_exec(
            client,
            node,
            vmid,
            ["/bin/sh", "-c", grow_script],
            timeout_s=120.0,
        )
        if not grow_ready or grow_rc != 0:
            raise RuntimeError(
                f"root filesystem grow failed on VM {vmid} "
                f"(rc={grow_rc}): {(grow_err or grow_out).strip()}"
            )
        _log(f"root filesystem grown: {grow_out.strip()}")
        _log("shutting down bake VM")

        try:
            _wait_task(client, node, client.nodes(node).qemu(vmid).status.shutdown.post())
        except Exception:  # noqa: BLE001
            pass
        try:
            _wait_vm_status(client, node, vmid, "stopped", timeout_s=120.0)
        except TimeoutError:
            _log("graceful shutdown timed out; forcing stop")
            try:
                _wait_task(client, node, client.nodes(node).qemu(vmid).status.stop.post())
            except Exception:  # noqa: BLE001
                pass
            _wait_vm_status(client, node, vmid, "stopped", timeout_s=60.0)

        _log("finalizing template config")
        _wait_task(client, node, client.nodes(node).qemu(vmid).config.post(delete="ide2"))
        _wait_vm_unlocked(client, node, vmid)
        _wait_task(
            client,
            node,
            client.nodes(node)
            .qemu(vmid)
            .config.post(
                ide2=f"{disk_storage}:cloudinit",
                citype="nocloud",
                ciuser="debian",
                ipconfig0="ip=dhcp",
                ciupgrade=0,
                name=name,
                tags="oxblood-template",
                description=f"OxBlood template baked from {image_path.name}; packages: {', '.join(packages)}",
            ),
        )
        _wait_vm_unlocked(client, node, vmid)
        template_result = client.nodes(node).qemu(vmid).template.post()
        _wait_task(client, node, template_result)
        # PVE's /template endpoint can return before the conversion task has
        # committed and propagated into cluster resources. Wait for both so an
        # immediate verify/readiness pass sees the new template.
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            config = client.nodes(node).qemu(vmid).config.get() or {}
            if str(config.get("template") or "").lower() in {"1", "true"}:
                break
            await asyncio.sleep(1.0)
        else:
            raise TimeoutError(f"template conversion did not finish for VM {vmid}")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            resources = client.cluster.resources.get(type="vm") or []
            if any(str(item.get("name")) == name and item.get("template") for item in resources):
                break
            await asyncio.sleep(1.0)
        _log(f"template {name} created (vmid={vmid})")
        return {
            "name": name,
            "status": "created",
            "vmid": vmid,
            "packages": packages,
            "image": image_path.name,
        }
    except Exception:
        if vmid is not None and vm_created:
            try:
                client.nodes(node).qemu(vmid).status.stop.post()
            except Exception:  # noqa: BLE001
                pass
            await asyncio.sleep(2)
            try:
                _wait_task(client, node, client.nodes(node).qemu(vmid).delete())
            except Exception:  # noqa: BLE001
                pass
        raise
    finally:
        if seed_volid:
            try:
                client.nodes(node).storage(upload_storage).content(seed_volid).delete()
            except Exception:  # noqa: BLE001
                pass


# ---------------------------------------------------------------------------
# Verify
# ---------------------------------------------------------------------------


async def verify_templates(
    *,
    manifest_file: str | Path | None = None,
    scenarios_dir: str | Path | None = None,
    scenario_names: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Return a list of verification results for scenario-required templates."""
    results: list[dict[str, Any]] = []
    try:
        manifest_by_name = manifest_index(load_manifest(manifest_file))
    except Exception:  # noqa: BLE001
        manifest_by_name = {}
    catalog, errors = load_scenarios(scenarios_dir)
    for error in errors:
        results.append({"name": "scenarios", "ok": False, "detail": error})
    if scenario_names is not None:
        catalog = [scenario for scenario in catalog if scenario.name in scenario_names]
    requirements = derive_template_requirements(catalog)
    required = sorted(requirements)
    client = proxmox_svc.get_proxmox_client()
    node = proxmox_svc.get_configured_node()
    if node is None:
        online = [
            str(n.get("node"))
            for n in (client.nodes.get() or [])
            if str(n.get("status") or "") == "online" and n.get("node")
        ]
        node = online[0] if len(online) == 1 else None
    if not node:
        results.append({"name": "node", "ok": False, "detail": "no online PVE node determined"})
        return results

    vm_rows = client.nodes(node).qemu.get() or []
    templates = {str(r.get("name")): r for r in vm_rows if r.get("template")}
    leftover = sorted(
        str(r.get("name")) for r in vm_rows if str(r.get("name") or "").startswith(BAKE_VM_PREFIX)
    )
    results.append(
        {
            "name": "leftover-bake-vms",
            "ok": not leftover,
            "detail": "none" if not leftover else ", ".join(leftover),
        }
    )

    for name in required:
        record = templates.get(name)
        if record is None:
            results.append({"name": name, "ok": False, "detail": "template missing on PVE"})
            continue
        vmid = int(record["vmid"])
        entry = manifest_by_name.get(name, {})
        details: list[str] = []
        ok = True
        try:
            config = client.nodes(node).qemu(vmid).config.get() or {}
        except Exception as exc:  # noqa: BLE001
            results.append({"name": name, "ok": False, "detail": f"config read failed: {exc}"})
            continue
        if not record.get("template"):
            ok = False
            details.append("template flag missing")
        kind = str(entry.get("kind") or "")
        if kind != "appliance" and not _json_ok(config.get("agent")):
            ok = False
            details.append("qemu-guest-agent not enabled (agent != enabled/1)")
        if str(entry.get("kind") or "") == "debian-cloud":
            if "cloudinit" not in str(config.get("ide2") or "") and "cloudinit" not in str(
                config.get("ide3") or ""
            ):
                ok = False
                details.append("cloud-init drive missing")
        disk_gb = int(entry.get("disk_gb") or 0)
        max_disk = int(record.get("maxdisk") or 0)
        if disk_gb and max_disk < disk_gb * 1024**3:
            ok = False
            details.append(f"disk {max_disk / 1024**3:.1f} GiB < {disk_gb} GiB")
        results.append(
            {
                "name": name,
                "ok": ok,
                "vmid": vmid,
                "detail": "; ".join(details) if details else "ok",
            }
        )
    return results


# ---------------------------------------------------------------------------
# Sync helpers
# ---------------------------------------------------------------------------


async def sync_scenarios(
    session: AsyncSession, scenarios_dir: str | Path | None = None
) -> dict[str, Any]:
    base = Path(scenarios_dir) if scenarios_dir is not None else default_scenarios_dir()
    report = await sync_files(session, [base])
    payload = report.as_dict()
    payload["ok"] = report.ok
    return payload
