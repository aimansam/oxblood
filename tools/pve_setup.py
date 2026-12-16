#!/usr/bin/env python3
"""Idempotent Proxmox VE setup for OxBlood: check, bake, verify, sync, ensure.

Run inside the API container (recommended, via scripts/pve_setup.sh):
    python /workdir/tools/pve_setup.py check
    python /workdir/tools/pve_setup.py bake
    python /workdir/tools/pve_setup.py verify
    python /workdir/tools/pve_setup.py sync
    python /workdir/tools/pve_setup.py ensure

Commands:
    check   Read-only PASS/WARN/FAIL readiness report (doctor).
    bake    Build missing auto-bake templates from templates/manifest.yaml.
    verify  Re-check required templates and spot-check their PVE configuration.
    sync    Upsert scenario YAML files into the database.
    ensure  check -> bake -> verify -> sync -> final check.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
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


def _print_report(report: pve_setup.SetupReport) -> None:
    print("OxBlood PVE setup readiness")
    print("=" * 72)
    for check in report.checks:
        tag = check.status.upper()
        print(f"[{tag:<4}] {check.name:<22} {check.detail}")
        if check.status != "pass" and check.hint:
            print(f"       -> {check.hint}")
    fails = sum(1 for c in report.checks if c.status == "fail")
    warns = sum(1 for c in report.checks if c.status == "warn")
    print("-" * 72)
    if fails:
        print(f"NOT READY: {fails} failure(s), {warns} warning(s)")
    elif warns:
        print(f"READY with warnings: {warns} warning(s)")
    else:
        print("READY")
    if report.missing_templates:
        print(f"Missing templates: {', '.join(report.missing_templates)}")
    if report.unused_templates:
        print(f"Unused PVE templates: {', '.join(report.unused_templates)}")


def _print_bake_plan(plan: list[dict[str, Any]]) -> None:
    for item in plan:
        action = str(item.get("action", "")).upper()
        print(f"[{action:<6}] {item.get('name')}: {item.get('reason')}")


def _resolve_node() -> str | None:
    node = proxmox_svc.get_configured_node()
    if node:
        return node
    try:
        client = proxmox_svc.get_proxmox_client()
        online = [
            str(item.get("node"))
            for item in (client.nodes.get() or [])
            if str(item.get("status") or "") == "online" and item.get("node")
        ]
    except Exception:  # noqa: BLE001
        return None
    return online[0] if len(online) == 1 else None


def _present_templates(node: str) -> list[str]:
    proxmox_svc.clear_cache()
    records = proxmox_svc.list_templates(node)
    return sorted({str(item.get("name")) for item in records if item.get("name")})


async def _sync_and_print(scenarios_dir: str | None, as_json: bool) -> int:
    sm = get_sessionmaker()
    async with sm() as session:
        payload = await pve_setup.sync_scenarios(session, scenarios_dir)
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
    else:
        for key in ("created", "updated", "unchanged", "skipped"):
            print(f"{key}: {len(payload.get(key) or [])}")
        print(f"archived: {len(payload.get('archived') or [])}")
        for item in payload.get("skipped") or []:
            print(f"  skipped {item.get('source_path')}: {item.get('error')}")
    return 0 if payload.get("ok") else 1


async def _bake_missing(
    manifest_by_name: dict[str, dict[str, Any]],
    required: list[str],
    present: list[str],
    *,
    node: str,
    force: bool,
    windows: bool,
    log: Any = print,
) -> tuple[list[dict[str, Any]], list[str]]:
    plan = pve_setup.build_bake_plan(manifest_by_name, required, present, force=force)
    results: list[dict[str, Any]] = []
    still_missing: list[str] = []
    for item in plan:
        if item.action == "skip":
            log(f"[SKIP]   {item.name}: {item.reason}")
            continue
        if item.action == "manual":
            if item.kind == "windows" and windows:
                log(
                    f"[WINDOWS] {item.name}: run `python3 tools/auto_install_windows.py` "
                    "on the host (SSH + autounattend/floppy path)"
                )
            else:
                log(f"[MANUAL] {item.name}: {item.reason}")
            still_missing.append(item.name)
            continue
        log(f"[BAKE]   {item.name}: {item.reason}")
        try:
            result = await pve_setup.bake_template(
                manifest_by_name[item.name],
                node=node,
                force=force,
                log=lambda message: log(f"         {message}"),
            )
        except Exception as exc:  # noqa: BLE001
            log(f"[FAIL]   {item.name}: {type(exc).__name__}: {exc}")
            results.append({"name": item.name, "status": "error", "error": str(exc)})
            still_missing.append(item.name)
            continue
        results.append(result)
        if result.get("status") == "created":
            log(f"[DONE]   {item.name} (vmid={result.get('vmid')})")
        else:
            still_missing.append(item.name)
    return results, still_missing


async def _run_baselines(
    session: Any,
    manifest_by_name: dict[str, dict[str, Any]],
    catalog: list[pve_setup.ScenarioInfo],
    *,
    scenario_names: list[str] | None,
    instance: int,
    snapshot_name: str,
    retire_stale: bool,
    rebuild: bool,
    retire_only: bool,
    log: Any,
) -> tuple[int, dict[str, Any]]:
    results: list[dict[str, Any]] = []
    by_name = {scenario.name: scenario for scenario in catalog}
    if scenario_names:
        selected = []
        for name in scenario_names:
            if name not in by_name:
                log(f"[FAIL]   {name}: scenario not found under scenarios/")
                results.append({"scenario": name, "status": "error", "error": "unknown scenario"})
            else:
                selected.append(by_name[name])
    else:
        selected = [scenario for scenario in catalog if pve_setup.scenario_auto_baseline(scenario)]

    if not selected:
        log("[SKIP]   no scenario has auto_baseline enabled")
        return 0, {"results": results}

    failed = False
    for scenario in selected:
        row = (
            await session.execute(
                select(models.Scenario).where(models.Scenario.name == scenario.name)
            )
        ).scalar_one_or_none()
        if row is None or row.archived_at is not None:
            failed = True
            log(f"[FAIL]   {scenario.name}: not in DB; run sync first")
            results.append(
                {"scenario": scenario.name, "status": "error", "error": "not in DB / archived"}
            )
            continue
        if scenario.version is not None and row.version != scenario.version:
            failed = True
            log(
                f"[FAIL]   {scenario.name}: local v{scenario.version} != DB v{row.version}; "
                "run sync first"
            )
            results.append(
                {
                    "scenario": scenario.name,
                    "status": "error",
                    "error": f"local v{scenario.version} != DB v{row.version}",
                }
            )
            continue

        retired: list[dict[str, Any]] = []
        if retire_stale or rebuild or retire_only:
            only_stale = retire_stale and not rebuild
            retired = await pve_setup.retire_baselines(
                session,
                scenario_names={scenario.name},
                only_stale=only_stale,
                instance=instance,
            )
            for item in retired:
                log(
                    f"[RETIRE] {scenario.name}/{item['role']} vmid={item['vmid']} "
                    f"(vm {item['vm_state']})"
                )

        if retire_only:
            results.append({"scenario": scenario.name, "status": "retired", "retired": retired})
            continue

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
        expected = pve_setup.expected_role_names(scenario.spec)
        ready_roles = {
            item.role
            for item in existing
            if item.scenario_version == row.version and item.status == "ready"
        }
        if existing and expected and expected <= ready_roles:
            log(f"[KEEP]   {scenario.name}: baselines already ready for v{row.version}")
            results.append(
                {
                    "scenario": scenario.name,
                    "status": "up_to_date",
                    "scenario_version": row.version,
                    "vms": len(ready_roles),
                }
            )
            continue
        if existing:
            failed = True
            log(
                f"[FAIL]   {scenario.name}: existing baselines are stale/incomplete "
                f"(v{sorted({item.scenario_version for item in existing})}, "
                f"{len(existing)} VMs); use --retire-stale or --rebuild"
            )
            results.append(
                {
                    "scenario": scenario.name,
                    "status": "error",
                    "error": "stale/incomplete baselines",
                }
            )
            continue

        capacity = pve_setup.baseline_capacity_check(scenario, manifest_by_name)
        if not capacity.get("ok"):
            failed = True
            log(f"[BLOCK]  {scenario.name}: {capacity.get('detail')}")
            results.append(
                {
                    "scenario": scenario.name,
                    "status": "blocked",
                    "detail": capacity.get("detail"),
                }
            )
            continue

        log(f"[BUILD]  {scenario.name}: cloning, seeding and snapshotting {len(expected)} VMs...")
        from app.runners.runner import build_runner

        runner = build_runner()
        started_at = time.monotonic()
        task = asyncio.create_task(
            runner.build_snapshot_baselines(
                int(row.id),
                session,
                actor="pve_setup",
                snapshot_name=snapshot_name,
                instance=instance,
            )
        )
        while not task.done():
            done, _pending = await asyncio.wait({task}, timeout=15)
            if not done:
                log(
                    f"         still building baselines for {scenario.name} "
                    f"({int(time.monotonic() - started_at)}s elapsed)"
                )
        try:
            built = task.result()
        except Exception as exc:  # noqa: BLE001
            failed = True
            log(f"[FAIL]   {scenario.name}: {type(exc).__name__}: {exc}")
            results.append({"scenario": scenario.name, "status": "error", "error": str(exc)})
            continue
        log(
            f"[DONE]   {scenario.name}: {len(built)} baseline VM(s) captured "
            f"in {int(time.monotonic() - started_at)}s"
        )
        results.append(
            {
                "scenario": scenario.name,
                "status": "built",
                "scenario_version": row.version,
                "snapshot_name": snapshot_name,
                "vms": [
                    {
                        "role": item.role,
                        "vmid": item.pve_vmid,
                        "snapshot": item.snapshot_name,
                    }
                    for item in built
                ],
            }
        )

    return (1 if failed else 0), {"results": results}


def cmd_check(args: argparse.Namespace) -> int:
    async def _run() -> pve_setup.SetupReport:
        sm = get_sessionmaker()
        async with sm() as session:
            return await pve_setup.collect_readiness(
                session,
                manifest_file=args.manifest,
                scenarios_dir=args.scenarios_dir,
                api_base=args.api_base,
            )

    report = asyncio.run(_run())
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        _print_report(report)
    return 0 if report.ok else 1


def cmd_bake(args: argparse.Namespace) -> int:
    async def _run() -> int:
        try:
            manifest_by_name = pve_setup.manifest_index(pve_setup.load_manifest(args.manifest))
        except Exception as exc:  # noqa: BLE001
            print(f"error: cannot load manifest: {exc}", file=sys.stderr)
            return 2
        catalog, errors = pve_setup.load_scenarios(args.scenarios_dir)
        if errors:
            for error in errors:
                print(f"error: {error}", file=sys.stderr)
            return 2
        required = sorted(pve_setup.derive_template_requirements(catalog))
        node = _resolve_node()
        if not node:
            print("error: cannot determine online PVE node", file=sys.stderr)
            return 2
        present = _present_templates(node)
        results, missing = await _bake_missing(
            manifest_by_name,
            required,
            present,
            node=node,
            force=args.force,
            windows=args.windows,
        )
        payload = {"results": results, "missing": missing}
        if args.json:
            print(json.dumps(payload, indent=2, default=str))
        elif missing:
            print(f"Still missing: {', '.join(missing)}")
        return 0 if not missing else 1

    return asyncio.run(_run())


def cmd_verify(args: argparse.Namespace) -> int:
    results = asyncio.run(
        pve_setup.verify_templates(
            manifest_file=args.manifest,
            scenarios_dir=args.scenarios_dir,
        )
    )
    all_ok = all(item.get("ok") for item in results)
    if args.json:
        print(json.dumps({"ok": all_ok, "results": results}, indent=2, default=str))
    else:
        for item in results:
            tag = "PASS" if item.get("ok") else "FAIL"
            print(f"[{tag}] {item.get('name')}: {item.get('detail')}")
    return 0 if all_ok else 1


def cmd_sync(args: argparse.Namespace) -> int:
    return asyncio.run(_sync_and_print(args.scenarios_dir, args.json))


async def _baseline_plan(
    session: Any,
    catalog: list[pve_setup.ScenarioInfo],
    manifest_by_name: dict[str, dict[str, Any]],
    *,
    instance: int = 1,
) -> dict[str, Any]:
    """Detect which auto_baseline scenarios still need a build and whether they fit."""
    auto = [scenario for scenario in catalog if pve_setup.scenario_auto_baseline(scenario)]
    if not auto:
        return {"build": [], "blocked": [], "stale": []}
    scenario_rows = (await session.execute(select(models.Scenario))).scalars().all()
    db_scenarios = {str(row.name): row for row in scenario_rows}
    baseline_rows = (await session.execute(select(models.SnapshotBaseline))).scalars().all()
    coverage = pve_setup.baseline_coverage(
        catalog, db_scenarios, list(baseline_rows), instance=instance
    )
    ready = set(coverage["ready"])
    stale_names = {item.split(":", 1)[0] for item in coverage["stale"]}
    partial_names = {item.split(":", 1)[0] for item in coverage["partial"]}
    build: list[dict[str, Any]] = []
    blocked: list[dict[str, Any]] = []
    stale: list[str] = []
    for scenario in auto:
        if scenario.name in ready:
            continue
        if scenario.name in stale_names or scenario.name in partial_names:
            stale.append(scenario.name)
            continue
        try:
            capacity = pve_setup.baseline_capacity_check(scenario, manifest_by_name)
        except Exception as exc:  # noqa: BLE001
            blocked.append({"scenario": scenario.name, "detail": f"{type(exc).__name__}: {exc}"})
            continue
        if not capacity.get("ok"):
            blocked.append({"scenario": scenario.name, "detail": capacity.get("detail")})
        else:
            build.append({"scenario": scenario.name, "capacity": capacity})
    return {"build": build, "blocked": blocked, "stale": stale}


def cmd_baselines(args: argparse.Namespace) -> int:
    async def _run() -> int:
        try:
            manifest_by_name = pve_setup.manifest_index(pve_setup.load_manifest(args.manifest))
        except Exception as exc:  # noqa: BLE001
            print(f"error: cannot load manifest: {exc}", file=sys.stderr)
            return 2
        catalog, errors = pve_setup.load_scenarios(args.scenarios_dir)
        if errors:
            for error in errors:
                print(f"error: {error}", file=sys.stderr)
            return 2
        sm = get_sessionmaker()
        async with sm() as session:
            code, payload = await _run_baselines(
                session,
                manifest_by_name,
                catalog,
                scenario_names=args.scenario,
                instance=args.instance,
                snapshot_name=args.snapshot_name,
                retire_stale=args.retire_stale,
                rebuild=args.rebuild,
                retire_only=args.retire_only,
                log=print if not args.json else (lambda _msg: None),
            )
        if args.json:
            print(json.dumps(payload, indent=2, default=str))
        return code

    return asyncio.run(_run())


def cmd_setup(args: argparse.Namespace) -> int:
    """Guided from-zero setup: detect conditions, show plan, confirm, then run."""

    async def _run() -> int:
        sm = get_sessionmaker()
        async with sm() as session:
            if args.json:
                print("error: setup is interactive; omit --json", file=sys.stderr)
                return 2
            try:
                manifest_by_name = pve_setup.manifest_index(pve_setup.load_manifest(args.manifest))
            except Exception as exc:  # noqa: BLE001
                print(f"error: cannot load manifest: {exc}", file=sys.stderr)
                return 2
            catalog, scenario_errors = pve_setup.load_scenarios(args.scenarios_dir)
            if scenario_errors:
                for error in scenario_errors:
                    print(f"error: {error}", file=sys.stderr)
                return 2

            print("\n[1/3] Detecting conditions (doctor / readiness) ...\n")
            report = await pve_setup.collect_readiness(
                session,
                manifest_file=args.manifest,
                scenarios_dir=args.scenarios_dir,
                api_base=args.api_base,
            )
            _print_report(report)

            blocking = report.blocking_failures()
            scenario_check = next((c for c in report.checks if c.name == "scenarios"), None)
            if scenario_check is not None and scenario_check.status == "fail":
                blocking.append(scenario_check)
            if blocking:
                print("\nCannot start setup: fix these blocking conditions first:")
                for check in blocking:
                    print(f"  - {check.name}: {check.detail}")
                return 1

            print("\n[2/4] Select scenario(s) to install")
            if not catalog:
                print("  No scenario YAML files found under scenarios/.")
                return 1
            if args.scenario:
                selected_names = pve_setup.parse_scenario_selection(
                    ",".join(args.scenario), catalog
                )
                if not selected_names:
                    print(
                        "error: unknown scenario selection: " + ", ".join(args.scenario),
                        file=sys.stderr,
                    )
                    return 2
            elif args.yes:
                selected_names = sorted(scenario.name for scenario in catalog)
            else:
                for index, scenario in enumerate(catalog, start=1):
                    meta = [f"v{scenario.version}"] if scenario.version is not None else []
                    if scenario.duration_min:
                        meta.append(f"{scenario.duration_min} min")
                    if pve_setup.scenario_auto_baseline(scenario):
                        meta.append("auto-baseline")
                    label = f" — {scenario.title}" if scenario.title else ""
                    print(f"  {index}. {scenario.name}{label} ({', '.join(meta)})")
                selected_names = None
                while selected_names is None:
                    print(
                        "Scenario(s) [numbers or names, comma-separated; empty/all = all]: ",
                        end="",
                        flush=True,
                    )
                    line = sys.stdin.readline()
                    if not line:
                        print("\nCancelled; nothing changed.")
                        return 0
                    selected_names = pve_setup.parse_scenario_selection(line, catalog)
                    if selected_names is None:
                        print("Invalid selection; try e.g. 1, bank-harimau, or all.")
            print(f"  Selected: {', '.join(selected_names)}")
            selected_set = set(selected_names)
            selected_catalog = [scenario for scenario in catalog if scenario.name in selected_set]
            required_selected = set(pve_setup.derive_template_requirements(selected_catalog))

            bake_actions = [
                item["name"]
                for item in report.bake_plan
                if item.get("action") == "bake" and item["name"] in required_selected
            ]
            manual_templates = [
                item["name"]
                for item in report.bake_plan
                if item.get("action") == "manual" and item["name"] in required_selected
            ]
            sync_check = next((c for c in report.checks if c.name == "scenarios-sync"), None)
            sync_needed = sync_check is not None and sync_check.status == "fail"
            baseline_plan: dict[str, Any] = {"build": [], "blocked": [], "stale": []}
            if not args.no_baselines:
                baseline_plan = await _baseline_plan(session, selected_catalog, manifest_by_name)
            build_baselines = [item["scenario"] for item in baseline_plan["build"]]

            print("\n[3/4] Setup plan")
            print(f"  Scenario(s): {', '.join(selected_names)}")
            steps: list[tuple[str, str]] = []
            if bake_actions:
                steps.append(("bake", f"Bake missing templates: {', '.join(bake_actions)}"))
                steps.append(("verify", "Verify required templates on PVE"))
            if sync_needed:
                steps.append(("sync", "Sync scenario YAML files into the DB"))
            if build_baselines:
                steps.append(
                    (
                        "baselines",
                        "Build snapshot baselines: "
                        + ", ".join(
                            f"{item['scenario']} ({item['capacity'].get('detail', 'capacity ok')})"
                            for item in baseline_plan["build"]
                        ),
                    )
                )
            if steps:
                for _action, text in steps:
                    print(f"  - {text}")
            else:
                print("  (no automated setup steps needed)")
            if manual_templates:
                print(f"  ! Manual templates required: {', '.join(manual_templates)}")
            if baseline_plan.get("stale"):
                print(
                    "  ! Stale/incomplete baselines (retire first): "
                    + ", ".join(baseline_plan["stale"])
                    + " -> scripts/pve_setup.sh baselines --retire-stale"
                )
            for item in baseline_plan.get("blocked", []):
                print(f"  ! Baseline build skipped for {item['scenario']}: {item['detail']}")
            manual_checks = [
                check for check in report.failures() if check.category in {"vpn", "capacity"}
            ]
            if manual_checks:
                print("  ! Remaining conditions to fix manually:")
                for check in manual_checks:
                    print(f"    - {check.name}: {check.detail}")

            if not steps:
                if report.ok:
                    print("\nEverything is already up to date.")
                    return 0
                print("\nNo automated steps available; fix the remaining conditions above.")
                return 1

            if not args.yes:
                print("\n[4/4] Confirmation")
                prompt = "Proceed with the setup steps above? [y/N]: "
                print(prompt, end="", flush=True)
                try:
                    answer = sys.stdin.readline().strip().lower()
                except KeyboardInterrupt:
                    print()
                    return 1
                if answer not in {"y", "yes"}:
                    print("Cancelled; nothing changed.")
                    return 0

            print("\n[4/4] Running setup ...\n")
            required = sorted(required_selected)
            node = _resolve_node()
            if not node:
                print("error: cannot determine online PVE node", file=sys.stderr)
                return 2

            if bake_actions:
                bake_results, still_missing = await _bake_missing(
                    manifest_by_name,
                    required,
                    report.present_templates,
                    node=node,
                    force=False,
                    windows=False,
                    log=print,
                )
                if any(item.get("status") == "error" for item in bake_results):
                    print("\nBake failed; stopping before verify/sync.")
                    return 1
                if still_missing:
                    print(f"Still missing templates: {', '.join(still_missing)}")
            else:
                print("[SKIP]   no missing auto-bake templates")

            verify_results = await pve_setup.verify_templates(
                manifest_file=args.manifest,
                scenarios_dir=args.scenarios_dir,
                scenario_names=selected_set,
            )
            verify_ok = True
            print("\nVerify:")
            for item in verify_results:
                tag = "PASS" if item.get("ok") else "FAIL"
                print(f"[{tag}] {item.get('name')}: {item.get('detail')}")
                if not item.get("ok"):
                    verify_ok = False

            sync_payload: dict[str, Any] = {}
            sync_ok = True
            if sync_needed:
                try:
                    sync_payload = await pve_setup.sync_scenarios(session, args.scenarios_dir)
                except Exception as exc:  # noqa: BLE001
                    sync_payload = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
                sync_ok = bool(sync_payload.get("ok"))
                print(
                    f"\nSync: created={len(sync_payload.get('created') or [])} "
                    f"updated={len(sync_payload.get('updated') or [])} "
                    f"skipped={len(sync_payload.get('skipped') or [])} "
                    f"archived={len(sync_payload.get('archived') or [])}"
                )
            else:
                print("\n[SKIP]   scenarios already in sync")

            baseline_code: int | None = None
            if build_baselines:
                if verify_ok and sync_ok:
                    print()
                    baseline_code, _payload = await _run_baselines(
                        session,
                        manifest_by_name,
                        catalog,
                        scenario_names=build_baselines,
                        instance=1,
                        snapshot_name="clean-baseline",
                        retire_stale=False,
                        rebuild=False,
                        retire_only=False,
                        log=print,
                    )
                else:
                    print("\nBaselines skipped: fix verify/sync failures first.")
                    baseline_code = 1

            final_report = await pve_setup.collect_readiness(
                session,
                manifest_file=args.manifest,
                scenarios_dir=args.scenarios_dir,
                api_base=args.api_base,
            )
            print("\nFinal readiness:")
            _print_report(final_report)
            return (
                0
                if (final_report.ok and verify_ok and sync_ok and baseline_code in (None, 0))
                else 1
            )

    return asyncio.run(_run())


def cmd_ensure(args: argparse.Namespace) -> int:
    async def _run() -> int:
        sm = get_sessionmaker()
        async with sm() as session:
            report = await pve_setup.collect_readiness(
                session,
                manifest_file=args.manifest,
                scenarios_dir=args.scenarios_dir,
                api_base=args.api_base,
            )
            if args.json:
                print(json.dumps({"phase": "check", "report": report.to_dict()}, indent=2))
            else:
                _print_report(report)
            blocking = report.blocking_failures()
            if blocking:
                if not args.json:
                    print("\nRefusing to bake: fix the blocking failures above first.")
                return 1

            try:
                manifest_by_name = pve_setup.manifest_index(pve_setup.load_manifest(args.manifest))
            except Exception as exc:  # noqa: BLE001
                print(f"error: cannot load manifest: {exc}", file=sys.stderr)
                return 2
            catalog, _errors = pve_setup.load_scenarios(args.scenarios_dir)
            required = sorted(pve_setup.derive_template_requirements(catalog))
            node = _resolve_node()
            if not node:
                print("error: cannot determine online PVE node", file=sys.stderr)
                return 2

            bake_results, missing = await _bake_missing(
                manifest_by_name,
                required,
                report.present_templates,
                node=node,
                force=args.force,
                windows=args.windows,
                log=(lambda msg: None) if args.json else print,
            )
            verify_results = await pve_setup.verify_templates(
                manifest_file=args.manifest,
                scenarios_dir=args.scenarios_dir,
            )
            sync_payload: dict[str, Any] = {}
            try:
                sync_payload = await pve_setup.sync_scenarios(session, args.scenarios_dir)
            except Exception as exc:  # noqa: BLE001
                sync_payload = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
            verify_ok = all(item.get("ok") for item in verify_results)
            sync_ok = bool(sync_payload.get("ok"))
            baseline_code: int | None = None
            baseline_payload: dict[str, Any] | None = None
            if args.baselines:
                if verify_ok and sync_ok:
                    baseline_code, baseline_payload = await _run_baselines(
                        session,
                        manifest_by_name,
                        catalog,
                        scenario_names=None,
                        instance=1,
                        snapshot_name="clean-baseline",
                        retire_stale=False,
                        rebuild=False,
                        retire_only=False,
                        log=(lambda _msg: None) if args.json else print,
                    )
                else:
                    baseline_code = 1
                    baseline_payload = {
                        "results": [],
                        "error": "skipped: verify/sync must pass before building baselines",
                    }
                    if not args.json:
                        print("\nBaselines skipped: fix verify/sync failures first.")
            final_report = await pve_setup.collect_readiness(
                session,
                manifest_file=args.manifest,
                scenarios_dir=args.scenarios_dir,
                api_base=args.api_base,
            )

        if args.json:
            print(
                json.dumps(
                    {
                        "phase": "ensure",
                        "bake": bake_results,
                        "missing": missing,
                        "verify": verify_results,
                        "sync": sync_payload,
                        "baselines": baseline_payload,
                        "report": final_report.to_dict(),
                    },
                    indent=2,
                    default=str,
                )
            )
        else:
            print("\nVerify:")
            for item in verify_results:
                tag = "PASS" if item.get("ok") else "FAIL"
                print(f"[{tag}] {item.get('name')}: {item.get('detail')}")
            print(
                "\nSync: "
                f"created={len(sync_payload.get('created') or [])} "
                f"updated={len(sync_payload.get('updated') or [])} "
                f"skipped={len(sync_payload.get('skipped') or [])} "
                f"archived={len(sync_payload.get('archived') or [])}"
            )
            print()
            _print_report(final_report)

        return (
            0 if (final_report.ok and verify_ok and sync_ok and baseline_code in (None, 0)) else 1
        )

    return asyncio.run(_run())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="OxBlood PVE setup and template bake")
    parser.add_argument("--json", action="store_true", help="print JSON output")
    parser.add_argument("--manifest", help="path to templates/manifest.yaml")
    parser.add_argument("--scenarios-dir", help="path to the scenarios directory")
    parser.add_argument("--api-base", default=os.environ.get("OXBLOOD_API_BASE"))
    sub = parser.add_subparsers(dest="command", required=True)

    def _add_common(subparser: argparse.ArgumentParser) -> None:
        subparser.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
        subparser.add_argument("--manifest", default=argparse.SUPPRESS)
        subparser.add_argument("--scenarios-dir", default=argparse.SUPPRESS)
        subparser.add_argument("--api-base", default=argparse.SUPPRESS)

    p_setup = sub.add_parser(
        "setup", help="guided from-zero setup: detect conditions, show plan, confirm, run"
    )
    _add_common(p_setup)
    p_setup.add_argument(
        "--yes", action="store_true", help="skip the confirmation prompt (non-interactive)"
    )
    p_setup.add_argument(
        "--no-baselines",
        action="store_true",
        help="do not plan/build snapshot baselines in this setup run",
    )
    p_setup.add_argument(
        "--scenario",
        action="append",
        help="scenario name or number to install (repeatable; skips the scenario prompt)",
    )

    p_check = sub.add_parser("check", help="readiness report (doctor)")
    _add_common(p_check)

    p_bake = sub.add_parser("bake", help="bake missing auto-bake templates")
    _add_common(p_bake)
    p_bake.add_argument("--force", action="store_true", help="rebuild templates that exist")
    p_bake.add_argument(
        "--windows",
        action="store_true",
        help="note the gated Windows automation path for missing Windows templates",
    )

    p_verify = sub.add_parser("verify", help="verify templates")
    _add_common(p_verify)

    p_sync = sub.add_parser("sync", help="sync scenario YAML files into the DB")
    _add_common(p_sync)

    p_baselines = sub.add_parser(
        "baselines", help="build/retire persistent snapshot baselines for auto_baseline scenarios"
    )
    _add_common(p_baselines)
    p_baselines.add_argument(
        "--scenario",
        action="append",
        help="scenario name to target (repeatable; default: all auto_baseline scenarios)",
    )
    p_baselines.add_argument(
        "--instance", type=int, default=1, help="baseline instance (default 1)"
    )
    p_baselines.add_argument(
        "--snapshot-name",
        default="clean-baseline",
        help="PVE snapshot name (default clean-baseline)",
    )
    p_baselines.add_argument(
        "--retire-stale",
        action="store_true",
        help="retire baselines from older scenario versions before building",
    )
    p_baselines.add_argument(
        "--rebuild",
        action="store_true",
        help="retire all existing baselines for selected scenarios before building",
    )
    p_baselines.add_argument(
        "--retire-only",
        action="store_true",
        help="only retire baselines (honors --retire-stale/--rebuild, skips building)",
    )

    p_ensure = sub.add_parser("ensure", help="check -> bake -> verify -> sync [-> baselines]")
    _add_common(p_ensure)
    p_ensure.add_argument("--force", action="store_true", help="rebuild templates that exist")
    p_ensure.add_argument(
        "--windows",
        action="store_true",
        help="note the gated Windows automation path for missing Windows templates",
    )
    p_ensure.add_argument(
        "--baselines",
        action="store_true",
        help="after sync, build missing snapshot baselines for auto_baseline scenarios",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    if argv is None:
        argv = sys.argv[1:]
    if not argv:
        argv = ["setup"]
    args = parser.parse_args(argv)
    handlers = {
        "setup": cmd_setup,
        "check": cmd_check,
        "bake": cmd_bake,
        "verify": cmd_verify,
        "sync": cmd_sync,
        "baselines": cmd_baselines,
        "ensure": cmd_ensure,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
