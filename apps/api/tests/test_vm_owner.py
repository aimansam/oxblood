"""Installs sharing one Proxmox must never remove each other's VMs."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest
from app.core.config import get_settings
from app.db import models
from app.db.base import Base
from app.runners.adapter import CloneSpec
from app.runners.real_adapter import RealProxmoxAdapter
from app.services import orphan_cleanup, pve_setup, vm_owner
from app.services.proxmox import ProxmoxAPIError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .pgutil import isolated_engine

OURS = "oxblood-install-aaaaaaaaaaaa"
THEIRS = "oxblood-install-bbbbbbbbbbbb"


@pytest.fixture(autouse=True)
def our_mark(monkeypatch):
    monkeypatch.setattr(vm_owner, "_loaded_mark", OURS)


@pytest.fixture
async def session():
    engine = isolated_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSession(engine, expire_on_commit=False) as s:
        s.add(
            models.Scenario(
                name="demo", title="Demo", version=1, difficulty="beginner", duration_min=5, spec={}
            )
        )
        await s.commit()
        yield s
    await engine.dispose()


def _adapter(config: dict) -> tuple[RealProxmoxAdapter, MagicMock]:
    adapter = RealProxmoxAdapter(host="pve", port=8006, user="u", token_id="u!t", token_secret="x")
    adapter._client = MagicMock()
    vm = adapter._client.nodes("pve").qemu(500)
    vm.config.get.return_value = config
    vm.status.current.get.return_value = {"status": "stopped"}
    vm.snapshot.get.return_value = [{"name": "clean-baseline"}]
    return adapter, vm


# --- the mark -----------------------------------------------------------------


async def test_mark_comes_from_the_database_server(session, monkeypatch):
    monkeypatch.setattr(vm_owner, "_loaded_mark", None)
    assert vm_owner.current_mark() is None
    mark = await vm_owner.load_mark(session)
    assert mark.startswith("oxblood-install-") and len(mark) == len(OURS)
    assert vm_owner.current_mark() == mark
    monkeypatch.setattr(vm_owner, "_loaded_mark", None)
    assert await vm_owner.load_mark(session) == mark


async def test_a_rebuilt_install_can_take_over_with_the_old_id(session, monkeypatch):
    monkeypatch.setenv("OXBLOOD_INSTALL_ID", "bbbbbbbbbbbb")
    get_settings.cache_clear()
    try:
        assert await vm_owner.load_mark(session) == THEIRS
        vm_owner.refuse_protected_vm(500, {"tags": THEIRS})
        with pytest.raises(ProxmoxAPIError, match="OXBLOOD_INSTALL_ID=aaaaaaaaaaaa"):
            vm_owner.refuse_protected_vm(500, {"tags": OURS})
    finally:
        monkeypatch.undo()
        get_settings.cache_clear()


def test_marked_vms_are_left_alone_while_our_mark_is_unknown(monkeypatch):
    monkeypatch.setattr(vm_owner, "_loaded_mark", None)
    with pytest.raises(ProxmoxAPIError, match="another OxBlood install"):
        vm_owner.refuse_protected_vm(500, {"tags": OURS})


# --- creating and removing ----------------------------------------------------


def test_clone_is_marked_and_keeps_the_other_template_tags():
    adapter, vm = _adapter({"tags": f"windows;{THEIRS};gui"})
    adapter._client.nodes("pve").qemu(500).config.get.return_value["scsi0"] = "x:1,size=20G"
    asyncio.run(
        adapter.clone_vm(
            CloneSpec(source_vmid=9, new_vmid=500, node="pve", name="oxblood-1-DC01", tags=(OURS,))
        )
    )
    written = [c.kwargs["tags"] for c in vm.config.post.call_args_list if "tags" in c.kwargs]
    assert written == [f"gui;{OURS};windows"]


ACTIONS = {
    "stop": (lambda a: a.stop_vm(500, "pve"), lambda vm: vm.status.stop.post),
    "delete": (lambda a: a.destroy_vm(500, "pve"), lambda vm: vm.delete),
    "reset": (
        lambda a: a.restore_vm_snapshot(500, "pve", "clean-baseline"),
        lambda vm: vm.snapshot("clean-baseline").rollback.post,
    ),
}


@pytest.mark.parametrize("action", ACTIONS)
def test_another_installs_vm_is_never_stopped_deleted_or_reset(action):
    run, effect = ACTIONS[action]
    adapter, vm = _adapter({"name": "DC01", "tags": f"windows;{THEIRS}"})
    with pytest.raises(ProxmoxAPIError, match="another OxBlood install"):
        asyncio.run(run(adapter))
    effect(vm).assert_not_called()


@pytest.mark.parametrize("tags", [OURS, "windows", None])
@pytest.mark.parametrize("action", ACTIONS)
def test_our_own_and_older_unmarked_vms_still_work(action, tags, monkeypatch):
    run, effect = ACTIONS[action]
    adapter, vm = _adapter({"name": "DC01", "tags": tags})
    monkeypatch.setattr(adapter, "_wait_for_task", AsyncMock())
    asyncio.run(run(adapter))
    effect(vm).assert_called_once()


# --- the "Remove unused VMs" button -------------------------------------------


def _inventory(monkeypatch, *vms: tuple) -> None:
    client = MagicMock()
    client.cluster.resources.get.return_value = [
        {"vmid": vmid, "node": "pve", "name": name, "status": "stopped", "tags": tags, **extra}
        for vmid, name, tags, extra in vms
    ]
    monkeypatch.setattr(orphan_cleanup, "get_proxmox_client", lambda: client)


async def _asset(session, vmid, *, status, run_status=models.RunStatus.SUCCEEDED):
    run = models.Run(scenario_id=1, started_by="t", status=run_status)
    session.add(run)
    await session.flush()
    old = datetime.now(UTC) - timedelta(hours=1)
    session.add(
        models.Asset(
            run_id=run.id,
            role="dc01",
            kind="vm",
            template="t",
            status=status,
            pve_vmid=vmid,
            pve_node="pve",
            created_at=old,
            updated_at=old,
        )
    )
    await session.commit()


async def test_button_lists_and_deletes_only_our_marked_vms(session, monkeypatch):
    _inventory(
        monkeypatch,
        (501, "oxblood-7-DC01", f"windows;{OURS}", {}),
        (502, "WS01", OURS, {}),  # a saved machine has its short name
        (503, "oxblood-29-VPN01", THEIRS, {}),
        (504, "oxblood-29-DC01", "windows", {}),  # from before marking
        (505, "oxblood-29-FW01", None, {}),
        (506, "tpl", OURS, {"template": 1}),
        (507, "oxblood-8-FS01", OURS, {}),  # in use
    )
    # Old records about these VMs do not make them ours.
    for vmid in (503, 504):
        await _asset(session, vmid, status=models.AssetStatus.STOPPED)
    await _asset(
        session, 507, status=models.AssetStatus.RUNNING, run_status=models.RunStatus.RUNNING
    )
    assert {c.vmid for c in await orphan_cleanup.list_pve_unused_vms(session)} == {501, 502}

    adapter = MagicMock(stop_vm=AsyncMock(), destroy_vm=AsyncMock())
    result = await orphan_cleanup.cleanup_pve_unused_vms(
        session, adapter, "admin", targets=[{"vmid": v, "node": "pve"} for v in range(501, 508)]
    )
    assert [c.args[0] for c in adapter.destroy_vm.call_args_list] == [501, 502]
    assert result.destroyed == 2 and len(result.failed) == 5


async def test_failed_teardowns_follow_the_same_rule(session, monkeypatch):
    for vmid in (510, 511, 512, 513):
        await _asset(session, vmid, status=models.AssetStatus.ORPHANED)
    _inventory(
        monkeypatch,
        (510, "oxblood-1-DC01", OURS, {}),
        (511, "DC01", THEIRS, {}),  # the number was reused by the other install
        (512, "oxblood-1-DC01", "windows", {}),
    )
    # 513 no longer exists: cleaning it up only closes the record.
    adapter = MagicMock(stop_vm=AsyncMock(), destroy_vm=AsyncMock())
    await orphan_cleanup.cleanup_orphans(session, adapter, "admin")
    assert sorted(c.args[0] for c in adapter.destroy_vm.call_args_list) == [510, 513]


# --- uninstalling with a database copied from another install -------------------


async def test_uninstall_refuses_everything_when_one_vm_is_not_ours(session, monkeypatch):
    tags = {520: OURS, 521: None, 522: THEIRS}
    for vmid in tags:
        session.add(
            models.SnapshotBaseline(
                scenario_id=1,
                scenario_version=1,
                role=f"r{vmid}",
                template="t",
                pve_vmid=vmid,
                pve_node="pve",
                snapshot_name="clean-baseline",
                status="ready",
            )
        )
    await session.commit()
    vms = {vmid: MagicMock() for vmid in tags}
    for vmid, vm in vms.items():
        vm.config.get.return_value = {"tags": tags[vmid]}
        vm.status.current.get.return_value = {"status": "stopped"}
    client = MagicMock()
    client.nodes.return_value.qemu.side_effect = lambda vmid: vms[vmid]
    monkeypatch.setattr(pve_setup.proxmox_svc, "get_proxmox_client", lambda: client)
    monkeypatch.setattr(pve_setup, "_wait_task", lambda *_a, **_k: None)

    with pytest.raises(ProxmoxAPIError, match="VM 522 belongs to another"):
        await pve_setup.retire_baselines(session, scenario_names={"demo"})
    assert not any(vm.delete.called or vm.status.stop.post.called for vm in vms.values())
    assert len((await session.execute(select(models.SnapshotBaseline))).all()) == 3

    # With that one fixed, and another already gone, the rest is removed as before.
    vms[522].config.get.return_value = {"tags": OURS}
    vms[521].config.get.side_effect = Exception("Configuration file 'x/521.conf' does not exist")
    assert len(await pve_setup.retire_baselines(session, scenario_names={"demo"})) == 3
    assert vms[520].delete.called and vms[522].delete.called
