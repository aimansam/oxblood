#!/usr/bin/env python3
"""Clean OxBlood PVE setup artifacts safely.

Cleans the infrastructure created/used by tools/pve_setup.py:
  - auto-bake templates from templates/manifest.yaml (e.g. tpl-debian-base)
  - uploaded cloud-image import volumes for those templates
  - leftover bake VMs (oxblood-bake-*) and seed ISOs (oxblood-bake-*.iso)
  - persistent snapshot baselines (DB rows + PVE VMs), unless skipped

It does not touch DB scenario rows, pre-existing manual templates
(Windows/OPNsense), or unrelated VMs.

Usage:
    scripts/pve_cleanup.sh                 # detect, show targets, confirm, clean
    scripts/pve_cleanup.sh --dry-run       # detect and show only
    scripts/pve_cleanup.sh --yes           # non-interactive
    scripts/pve_cleanup.sh --scenario bank-harimau
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
API_PATH = ROOT / "apps" / "api"
if API_PATH.is_dir():
    sys.path.insert(0, str(API_PATH))

from app.db import models  # noqa: E402
from app.db.session import get_sessionmaker  # noqa: E402
from app.services import proxmox as proxmox_svc  # noqa: E402
from app.services import pve_setup  # noqa: E402
from sqlalchemy import select  # noqa: E402


def _resolve_node(client: Any) -> str | None:
    node = proxmox_svc.get_configured_node()
    if node:
        return node
    try:
        online = [
            str(item.get("node"))
            for item in (client.nodes.get() or [])
            if str(item.get("status") or "") == "online" and item.get("node")
        ]
    except Exception:  # noqa: BLE001
        return None
    return online[0] if len(online) == 1 else None


def _delete_vm(client: Any, node: str, vmid: int) -> str:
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
        pve_setup._wait_task(client, node, client.nodes(node).qemu(vmid).delete())
        return "deleted"
    except Exception as exc:  # noqa: BLE001
        message = str(exc).lower()
        if "does not exist" in message or "not found" in message or "no such" in message:
            return "missing"
        raise


def _delete_volume(client: Any, node: str, volid: str) -> str:
    storage, _, _ = volid.partition(":")
    try:
        result = client.nodes(node).storage(storage).content(volid).delete()
        pve_setup._wait_task(client, node, result)
        return "deleted"
    except Exception as exc:  # noqa: BLE001
        message = str(exc).lower()
        if "does not exist" in message or "no such" in message or "not found" in message:
            return "missing"
        raise


async def _detect_targets(
    session: Any,
    manifest_by_name: dict[str, dict[str, Any]],
    client: Any,
    node: str,
    args: argparse.Namespace,
) -> dict[str, Any]:
    targets: dict[str, Any] = {
        "templates": [],
        "uploads": [],
        "bake_vms": [],
        "bake_isos": [],
        "baselines": [],
        "blocked": [],
    }
    qemu_rows = client.nodes(node).qemu.get() or []

    if args.templates:
        auto_names = {name for name, entry in manifest_by_name.items() if entry.get("auto_bake")}
        for item in qemu_rows:
            name = str(item.get("name") or "")
            if name in auto_names:
                targets["templates"].append(
                    {
                        "name": name,
                        "vmid": int(item["vmid"]),
                        "node": node,
                        "template": bool(item.get("template")),
                    }
                )

    auto_entries = [entry for entry in manifest_by_name.values() if entry.get("auto_bake")]
    upload_storages = {str(entry.get("upload_storage") or "local") for entry in auto_entries}
    content_cache: dict[str, list[dict[str, Any]]] = {}

    def _content(storage: str) -> list[dict[str, Any]]:
        if storage not in content_cache:
            try:
                content_cache[storage] = client.nodes(node).storage(storage).content.get() or []
            except Exception:  # noqa: BLE001
                content_cache[storage] = []
        return content_cache[storage]

    if args.uploads:
        seen: set[str] = set()
        for entry in auto_entries:
            rel = entry.get("base_image")
            if not rel:
                continue
            filename = Path(str(rel)).name
            storage = str(entry.get("upload_storage") or "local")
            for item in _content(storage):
                volid = str(item.get("volid") or "")
                if (
                    str(item.get("content") or "") == "import"
                    and volid.endswith("/" + filename)
                    and volid not in seen
                ):
                    seen.add(volid)
                    targets["uploads"].append({"node": node, "storage": storage, "volid": volid})

    if args.bake_leftovers:
        for item in qemu_rows:
            name = str(item.get("name") or "")
            if name.startswith(pve_setup.BAKE_VM_PREFIX):
                targets["bake_vms"].append(
                    {
                        "name": name,
                        "vmid": int(item["vmid"]),
                        "node": node,
                        "status": str(item.get("status") or ""),
                    }
                )
        seen_iso: set[str] = set()
        for storage in sorted(upload_storages | {"local"}):
            for item in _content(storage):
                volid = str(item.get("volid") or "")
                if (
                    str(item.get("content") or "") == "iso"
                    and "/" + pve_setup.BAKE_VM_PREFIX in volid
                    and volid.endswith(".iso")
                    and volid not in seen_iso
                ):
                    seen_iso.add(volid)
                    targets["bake_isos"].append({"node": node, "storage": storage, "volid": volid})

    if args.baselines:
        rows = (
            await session.execute(
                select(models.SnapshotBaseline, models.Scenario).join(
                    models.Scenario,
                    models.SnapshotBaseline.scenario_id == models.Scenario.id,
                )
            )
        ).all()
        scenario_filter = set(args.scenario) if args.scenario else None
        selected_rows = []
        for baseline, scenario in rows:
            if scenario_filter is not None and str(scenario.name) not in scenario_filter:
                continue
            if args.instance is not None and int(getattr(baseline, "instance", 1)) != args.instance:
                continue
            selected_rows.append((baseline, scenario))
            targets["baselines"].append(
                {
                    "scenario": str(scenario.name),
                    "role": str(baseline.role),
                    "vmid": int(baseline.pve_vmid),
                    "node": str(baseline.pve_node),
                    "instance": int(getattr(baseline, "instance", 1)),
                    "scenario_version": int(getattr(baseline, "scenario_version", 0)),
                }
            )
        baseline_vmids = {int(baseline.pve_vmid) for baseline, _ in selected_rows}
        if baseline_vmids:
            active = sorted(
                {
                    int(vmid)
                    for vmid in (
                        await session.execute(
                            select(models.Asset.pve_vmid)
                            .join(models.Run, models.Asset.run_id == models.Run.id)
                            .where(
                                models.Run.status.in_(
                                    [
                                        models.RunStatus.PENDING,
                                        models.RunStatus.RUNNING,
                                    ]
                                )
                            )
                            .where(models.Asset.pve_vmid.is_not(None))
                        )
                    )
                    .scalars()
                    .all()
                    if vmid is not None
                }
                & baseline_vmids
            )
            if active:
                targets["blocked"].append(
                    {
                        "reason": "active run uses baseline VMIDs",
                        "vmids": active,
                    }
                )
    return targets


def _target_count(targets: dict[str, Any]) -> int:
    return sum(
        len(targets.get(key) or [])
        for key in ("templates", "uploads", "bake_vms", "bake_isos", "baselines")
    )


def _print_targets(targets: dict[str, Any]) -> None:
    print("OxBlood setup cleanup targets")
    print("=" * 72)
    templates = targets.get("templates") or []
    if templates:
        print("Templates:")
        for item in templates:
            print(f"  - {item['name']} (vmid={item['vmid']})")
    uploads = targets.get("uploads") or []
    if uploads:
        print("Uploaded cloud images:")
        for item in uploads:
            print(f"  - {item['volid']}")
    bake_vms = targets.get("bake_vms") or []
    if bake_vms:
        print("Leftover bake VMs:")
        for item in bake_vms:
            print(f"  - {item['name']} (vmid={item['vmid']}, {item.get('status') or 'unknown'})")
    bake_isos = targets.get("bake_isos") or []
    if bake_isos:
        print("Leftover bake ISOs:")
        for item in bake_isos:
            print(f"  - {item['volid']}")
    baselines = targets.get("baselines") or []
    if baselines:
        print("Snapshot baselines:")
        by_scenario: dict[str, list[dict[str, Any]]] = {}
        for item in baselines:
            key = f"{item['scenario']} (instance {item['instance']}, v{item['scenario_version']})"
            by_scenario.setdefault(key, []).append(item)
        for key, items in sorted(by_scenario.items()):
            vmids = ", ".join(
                f"{item['role']}={item['vmid']}" for item in sorted(items, key=lambda x: x["role"])
            )
            print(f"  - {key}: {vmids}")
    for blocked in targets.get("blocked") or []:
        print(f"  ! Blocked: {blocked['reason']} (vmids: {', '.join(map(str, blocked['vmids']))})")
    if _target_count(targets) == 0:
        print("Nothing to clean.")


async def _execute_cleanup(
    session: Any,
    targets: dict[str, Any],
    args: argparse.Namespace,
    client: Any,
) -> dict[str, Any]:
    report: dict[str, Any] = {"deleted": [], "errors": []}
    for item in targets.get("bake_vms") or []:
        try:
            state = _delete_vm(client, item["node"], int(item["vmid"]))
            report["deleted"].append({"kind": "bake_vm", **item, "state": state})
        except Exception as exc:  # noqa: BLE001
            report["errors"].append({"kind": "bake_vm", **item, "error": str(exc)})

    if targets.get("baselines"):
        try:
            retired = await pve_setup.retire_baselines(
                session,
                scenario_names=set(args.scenario) if args.scenario else None,
                only_stale=False,
                instance=args.instance,
            )
            for item in retired:
                report["deleted"].append({"kind": "baseline", **item})
        except Exception as exc:  # noqa: BLE001
            report["errors"].append({"kind": "baseline", "error": str(exc)})

    for item in targets.get("templates") or []:
        try:
            state = _delete_vm(client, item["node"], int(item["vmid"]))
            report["deleted"].append({"kind": "template", **item, "state": state})
        except Exception as exc:  # noqa: BLE001
            report["errors"].append({"kind": "template", **item, "error": str(exc)})

    for kind in ("bake_isos", "uploads"):
        for item in targets.get(kind) or []:
            node = item.get("node")
            try:
                state = _delete_volume(client, node, item["volid"])
                report["deleted"].append({"kind": kind, **item, "state": state})
            except Exception as exc:  # noqa: BLE001
                report["errors"].append({"kind": kind, **item, "error": str(exc)})
    return report


async def _run(args: argparse.Namespace) -> int:
    if args.json and not args.yes and not args.dry_run:
        print("error: cleanup is interactive; pass --yes with --json", file=sys.stderr)
        return 2
    try:
        manifest_by_name = pve_setup.manifest_index(pve_setup.load_manifest(args.manifest))
    except Exception as exc:  # noqa: BLE001
        print(f"error: cannot load manifest: {exc}", file=sys.stderr)
        return 2
    try:
        client = proxmox_svc.get_proxmox_client()
        node = _resolve_node(client)
        if not node:
            print("error: cannot determine online PVE node", file=sys.stderr)
            return 2
        sm = get_sessionmaker()
        async with sm() as session:
            targets = await _detect_targets(session, manifest_by_name, client, node, args)
            if args.json:
                print(json.dumps({"targets": targets}, indent=2, default=str))
            else:
                _print_targets(targets)
            if targets.get("blocked"):
                if not args.json:
                    print("\nRefusing to clean: stop active runs using these VMIDs first.")
                return 1
            if _target_count(targets) == 0 or args.dry_run:
                return 0
            if not args.yes:
                print(
                    "\nDelete all targets above? This stops/deletes VMs, template disks, "
                    "baselines and uploaded images. [y/N]: ",
                    end="",
                    flush=True,
                )
                line = sys.stdin.readline()
                if line.strip().lower() not in {"y", "yes"}:
                    print("Cancelled; nothing changed.")
                    return 0
            report = await _execute_cleanup(session, targets, args, client)
        if args.json:
            print(json.dumps({"cleanup": report}, indent=2, default=str))
        else:
            print(f"\nDeleted: {len(report['deleted'])} item(s)")
            for item in report["deleted"]:
                label = item.get("name") or item.get("role") or item.get("volid")
                print(f"  - {item['kind']} {label}: {item.get('state') or 'deleted'}")
            if report["errors"]:
                print(f"Errors: {len(report['errors'])}")
                for item in report["errors"]:
                    label = item.get("name") or item.get("volid")
                    print(f"  - {item['kind']} {label}: {item['error']}")
        return 0 if not report["errors"] else 1
    except Exception as exc:  # noqa: BLE001
        print(f"error: cleanup failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Clean OxBlood PVE setup artifacts (templates, uploads, baselines, bake leftovers)"
    )
    parser.add_argument("--yes", action="store_true", help="skip confirmation (non-interactive)")
    parser.add_argument("--dry-run", action="store_true", help="show targets and exit")
    parser.add_argument("--json", action="store_true", help="print JSON output")
    parser.add_argument("--manifest", help="path to templates/manifest.yaml")
    parser.add_argument(
        "--scenario",
        action="append",
        help="only clean snapshot baselines for this scenario (repeatable)",
    )
    parser.add_argument("--instance", type=int, help="only clean this baseline instance")
    parser.add_argument(
        "--no-templates",
        dest="templates",
        action="store_false",
        default=True,
        help="do not delete auto-bake templates",
    )
    parser.add_argument(
        "--no-uploads",
        dest="uploads",
        action="store_false",
        default=True,
        help="do not delete uploaded cloud-image volumes",
    )
    parser.add_argument(
        "--no-bake-leftovers",
        dest="bake_leftovers",
        action="store_false",
        default=True,
        help="do not delete leftover bake VMs/ISOs",
    )
    parser.add_argument(
        "--no-baselines",
        dest="baselines",
        action="store_false",
        default=True,
        help="do not retire snapshot baselines",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
