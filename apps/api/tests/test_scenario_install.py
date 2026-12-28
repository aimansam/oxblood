"""Installing, updating and uninstalling a scenario, and what may not happen meanwhile."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from app.core.auth import sign_token
from app.db import models
from app.db.models_drill import Drill, DrillStatus
from app.db.session import get_sessionmaker
from app.routers.admin import wizard
from app.runners import runner as runner_mod
from app.services import admin as admin_svc
from app.services import pve_setup
from app.services.scenario_sync import sync_files
from sqlalchemy import select

SCENARIOS = Path(__file__).resolve().parents[3] / "scenarios"
NAME = "hospital-pantai-damai"
FILE = SCENARIOS / f"{NAME}.scenario.yaml"
BASE = f"/api/v1/admin/scenarios/{NAME}"


def run(coro):
    return asyncio.run(coro)


def auth(role="admin", sub="root"):
    return {"X-Oxblood-Token": sign_token(sub, role, 3600)}


async def in_db(work):
    async with get_sessionmaker()() as db:
        result = await work(db)
        await db.commit()
        return result


def catalog(client) -> set[str]:
    items = client.get("/api/v1/scenarios", headers=auth()).json()["items"]
    return {item["name"] for item in items}


def finished(client, response) -> dict:
    assert response.status_code == 200, response.text
    job = response.json()["job_id"]
    return client.get(f"/api/v1/admin/progress/scenario/{job}", headers=auth()).json()


def restart():
    """What the server does with the scenario folder every time it starts."""
    run(in_db(lambda db: sync_files(db, [SCENARIOS])))


async def _scenario(db) -> models.Scenario:
    return (
        await db.execute(select(models.Scenario).where(models.Scenario.name == NAME))
    ).scalar_one()


def add_drill(status=DrillStatus.SCHEDULED, title="Hospital day") -> int:
    async def work(db):
        drill = Drill(title=title, status=status, scenario_id=(await _scenario(db)).id)
        db.add(drill)
        await db.flush()
        return drill.id

    return run(in_db(work))


def add_saved_machine(version: int | None = None, role="dc01", vmid=901):
    async def work(db):
        row = await _scenario(db)
        db.add(
            models.SnapshotBaseline(
                scenario_id=row.id,
                scenario_version=version or row.version,
                role=role,
                template="t",
                pve_vmid=vmid,
                pve_node="pve",
                snapshot_name="clean-baseline",
                status="ready",
            )
        )

    run(in_db(work))


def saved_machines() -> list[tuple[int, int]]:
    async def work(db):
        rows = (await db.execute(select(models.SnapshotBaseline))).scalars()
        return sorted((r.pve_vmid, r.scenario_version) for r in rows)

    return run(in_db(work))


def audited() -> list[tuple[str, str | None]]:
    async def work(db):
        rows = await db.execute(
            select(models.AuditLog)
            .where(models.AuditLog.scenario_id.is_not(None))
            .order_by(models.AuditLog.id)
        )
        return [(r.action.value, r.actor) for r in rows.scalars()]

    return run(in_db(work))


@pytest.fixture
def app(client):
    """The shipped scenarios, as after a first start."""
    restart()
    assert NAME in catalog(client)
    return client


@pytest.fixture
def proxmox(monkeypatch):
    """A Proxmox with every template and plenty of room; building machines is faked."""
    templates = set(pve_setup.derive_template_requirements(pve_setup.load_scenarios(SCENARIOS)[0]))
    state = SimpleNamespace(templates=templates, deleted=[], built=0, room=True, build_error=None)
    monkeypatch.setattr(pve_setup, "_present_templates", lambda _r: ("pve", set(state.templates)))
    monkeypatch.setattr(pve_setup, "verify_templates", AsyncMock(return_value=[]))
    monkeypatch.setattr(
        pve_setup,
        "baseline_capacity_check",
        lambda *_a: {"ok": state.room, "memory_ok": state.room, "detail": "no room"},
    )
    client = MagicMock()
    client.nodes.return_value.qemu.return_value.config.get.return_value = {}
    monkeypatch.setattr(pve_setup.proxmox_svc, "get_proxmox_client", lambda: client)

    def delete(_client, _node, vmid):
        state.deleted.append(vmid)
        return "deleted"

    monkeypatch.setattr(pve_setup, "_delete_pve_vm", delete)

    async def build(scenario_id, db, **_kw):
        if state.build_error:
            raise RuntimeError(state.build_error)
        row = await db.get(models.Scenario, scenario_id)
        roles = pve_setup.expected_role_names(row.spec["spec"])
        rows = [
            models.SnapshotBaseline(
                scenario_id=row.id,
                scenario_version=row.version,
                role=role,
                template="t",
                pve_vmid=1000 + i,
                pve_node="pve",
                snapshot_name="clean-baseline",
                status="ready",
            )
            for i, role in enumerate(sorted(roles))
        ]
        db.add_all(rows)
        await db.commit()
        state.built += 1
        return rows

    monkeypatch.setattr(
        runner_mod, "build_runner", lambda: SimpleNamespace(build_snapshot_baselines=build)
    )
    return state


def test_an_uninstalled_scenario_stays_away_after_a_restart(app, proxmox):
    job = finished(app, app.post(f"{BASE}/uninstall", headers=auth(), json={}))
    assert (job["status"], job["message"]) == ("done", "Hospital Pantai Damai is uninstalled.")
    assert NAME not in catalog(app)
    restart()
    assert NAME not in catalog(app)

    assert finished(app, app.post(f"{BASE}/install", headers=auth()))["status"] == "done"
    restart()
    assert NAME in catalog(app)
    assert audited() == [("scenario.deleted", "root"), ("scenario.created", "root")]


def test_a_file_that_was_only_missing_still_comes_back(app, tmp_path):
    run(in_db(lambda db: sync_files(db, [tmp_path])))
    assert NAME not in catalog(app)
    restart()
    assert NAME in catalog(app)


def test_a_failed_install_does_not_list_the_organization(app, proxmox):
    finished(app, app.post(f"{BASE}/uninstall", headers=auth(), json={}))
    proxmox.templates.discard("tpl-win11-enterprise")
    job = finished(app, app.post(f"{BASE}/install", headers=auth()))
    assert job["status"] == "error"
    assert "tpl-win11-enterprise" in job["message"]
    assert NAME not in catalog(app)


def test_install_replaces_saved_machines_of_an_older_version(app, proxmox):
    add_saved_machine(version=1, vmid=901)
    job = finished(app, app.post(f"{BASE}/install", headers=auth()))
    assert (job["status"], job["warnings"]) == ("done", [])
    assert proxmox.deleted == [901]
    assert proxmox.built == 1
    assert len(saved_machines()) == 7
    assert 901 not in {vmid for vmid, _ in saved_machines()}

    finished(app, app.post(f"{BASE}/install", headers=auth()))
    assert (proxmox.deleted, proxmox.built) == ([901], 1)  # nothing left to do
    assert audited() == [("scenario.updated", "root")] * 2


def test_old_saved_machines_are_kept_when_new_ones_would_not_fit(app, proxmox):
    add_saved_machine(version=1, vmid=901)
    proxmox.room = False
    job = finished(app, app.post(f"{BASE}/install", headers=auth()))
    assert job["status"] == "done"
    assert "start slowly" in job["message"]
    assert "no room" in job["warnings"][0]
    assert proxmox.deleted == []


def test_a_failed_save_is_a_warning_not_a_success(app, proxmox):
    proxmox.build_error = "DC01 did not boot"
    job = finished(app, app.post(f"{BASE}/install", headers=auth()))
    assert "start slowly" in job["message"]
    assert "DC01 did not boot" in job["warnings"][0]


@pytest.mark.parametrize("status", [DrillStatus.ACTIVE, DrillStatus.PAUSED])
def test_nothing_changes_under_a_live_exercise(app, proxmox, status):
    add_drill(status)
    for action in ("install", "uninstall"):
        refused = app.post(f"{BASE}/{action}", headers=auth(), json={})
        assert refused.status_code == 409
        assert "“Hospital day”" in refused.json()["detail"]


def test_a_scheduled_exercise_blocks_uninstall_but_not_install(app, proxmox):
    drill = add_drill()
    refused = app.post(f"{BASE}/uninstall", headers=auth(), json={})
    assert refused.status_code == 409
    assert "“Hospital day”" in refused.json()["detail"]
    assert app.delete(f"/api/v1/scenarios/{NAME}", headers=auth()).status_code == 409
    assert NAME in catalog(app)

    listed = app.get("/api/v1/admin/scenarios/installable", headers=auth()).json()["scenarios"]
    row = next(s for s in listed if s["name"] == NAME)
    assert row["exercises"] == [{"id": drill, "title": "Hospital day", "status": "scheduled"}]
    assert finished(app, app.post(f"{BASE}/install", headers=auth()))["status"] == "done"


def test_an_exercise_cannot_be_prepared_without_its_scenario(app):
    drill = add_drill()

    async def archive(db):
        (await _scenario(db)).archived_at = models.datetime.now(models.UTC)

    run(in_db(archive))
    refused = app.post(f"/api/v2/drills/{drill}/prepare", headers=auth())
    assert refused.status_code == 409
    assert "not installed any more" in refused.json()["detail"]


def test_only_one_job_at_a_time(app, proxmox):
    async def start():
        return await wizard._start_scenario_job("bank-harimau", "Bank Harimau", "install")

    job = run(start())
    for action in ("install", "uninstall"):
        refused = app.post(f"{BASE}/{action}", headers=auth(), json={})
        assert refused.status_code == 409
        assert refused.json()["detail"] == (
            "Bank Harimau is being installed. Wait until it finishes."
        )
    # Whoever opens the page now can follow it.
    listed = app.get("/api/v1/admin/progress", headers=auth()).json()["items"]
    assert [(j["job_id"], j["title"]) for j in listed] == [(job, "Bank Harimau")]

    run(wizard._write_scenario_job(job, "bank-harimau", "", "install", "done", "", "done"))
    assert admin_svc.running_scenario_job() is None
    assert app.post(f"{BASE}/uninstall", headers=auth(), json={}).status_code == 200


def test_readiness_is_for_operators_and_tells_unreachable_from_missing(app, proxmox, monkeypatch):
    def status():
        response = app.get("/api/v1/scenarios/readiness", headers=auth("leader", "nadia"))
        return {i["name"]: (i["status"], i["detail"]) for i in response.json()["items"]}[NAME]

    assert app.get("/api/v1/scenarios/readiness", headers=auth("red")).status_code == 403
    assert status() == ("needs_baselines", None)
    proxmox.templates.discard("tpl-opnsense")
    assert status() == ("needs_templates", "tpl-opnsense")

    def down(_refresh):
        raise ConnectionError("no route to 192.0.2.1")

    monkeypatch.setattr(pve_setup, "_present_templates", down)
    state, detail = status()
    assert state == "unknown"
    assert "did not answer" in detail
    assert "192.0.2.1" not in detail


async def test_deleting_a_machine_does_not_stop_the_server():
    """Proxmox needs seconds for one machine; other requests must be answered meanwhile."""
    started = time.monotonic()
    client = MagicMock()
    client.nodes.return_value.tasks.return_value.status.get.side_effect = lambda: {
        "status": "stopped" if time.monotonic() - started > 1.5 else "running",
        "exitstatus": "OK",
    }
    longest = 0.0

    async def others():
        nonlocal longest
        while True:
            before = time.monotonic()
            await asyncio.sleep(0.02)
            longest = max(longest, time.monotonic() - before)

    watcher = asyncio.create_task(others())
    await asyncio.sleep(0)
    await pve_setup._pve_task(client, "pve", lambda: "UPID:delete")
    watcher.cancel()
    assert time.monotonic() - started > 1.5
    assert longest < 0.5
