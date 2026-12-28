"""Deleting one range machine: what is recorded has to match what Proxmox did."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from app.core.auth import sign_token
from app.db import models
from app.db.session import get_sessionmaker
from app.routers import drills
from fastapi.testclient import TestClient
from sqlalchemy import select


class Adapter:
    def __init__(self, stop_error=None, destroy_error=None):
        self.stop_error, self.destroy_error, self.destroyed = stop_error, destroy_error, []

    async def stop_vm(self, vmid, node, force=False):
        if self.stop_error:
            raise self.stop_error

    async def destroy_vm(self, vmid, node):
        if self.destroy_error:
            raise self.destroy_error
        self.destroyed.append((vmid, node))


@pytest.fixture
def client():
    from app.main import app

    return TestClient(app)


async def machine():
    async with get_sessionmaker()() as db:
        scenario = models.Scenario(
            name="s", title="S", version=1, difficulty="easy", duration_min=1, spec={}
        )
        db.add(scenario)
        await db.flush()
        run = models.Run(scenario_id=scenario.id)
        db.add(run)
        await db.flush()
        asset = models.Asset(
            run_id=run.id,
            role="web",
            template="t",
            pve_vmid=501,
            pve_node="node-a",
            status=models.AssetStatus.RUNNING,
        )
        db.add(asset)
        await db.commit()
        return run.id, asset.id


async def saved(asset_id):
    async with get_sessionmaker()() as db:
        asset = await db.get(models.Asset, asset_id)
        logged = (await db.execute(select(models.AuditLog))).scalars().all()
        return asset, logged


def delete(client, monkeypatch, ids, adapter):
    monkeypatch.setattr(drills, "_get_runner", lambda: SimpleNamespace(_adapter=adapter))
    url = f"/api/v1/drills/{ids[0]}/assets/{ids[1]}/delete"
    headers = {"X-Oxblood-Token": sign_token("nadia", "leader", 600)}
    return client.post(url, json={"confirm": True}, headers=headers)


@pytest.mark.asyncio
async def test_a_deleted_machine_is_recorded_as_gone(client, monkeypatch):
    ids = await machine()
    adapter = Adapter(stop_error=RuntimeError("already stopped"))
    response = delete(client, monkeypatch, ids, adapter)
    assert response.status_code == 200, response.text
    assert adapter.destroyed == [(501, "node-a")]
    asset, logged = await saved(ids[1])
    assert asset.status == models.AssetStatus.STOPPED and asset.cleaned_at is not None
    assert [(r.action.value, r.actor, r.details["pve_vmid"]) for r in logged] == [
        ("asset.cleaned", "nadia", 501)
    ]
    # Asking again does not touch Proxmox a second time.
    assert delete(client, monkeypatch, ids, adapter).json()["note"] == "already cleaned"
    assert len(adapter.destroyed) == 1


@pytest.mark.asyncio
async def test_a_machine_that_could_not_be_deleted_is_not_called_gone(client, monkeypatch):
    ids = await machine()
    response = delete(client, monkeypatch, ids, Adapter(destroy_error=RuntimeError("busy")))
    assert response.status_code == 502
    assert response.json()["detail"] == "VM 501 was not deleted: busy"
    asset, logged = await saved(ids[1])
    assert asset.status == models.AssetStatus.ORPHANED and asset.cleaned_at is None
    assert asset.error == "delete failed: busy" and logged == []
    # Once Proxmox lets go, the same request works.
    assert delete(client, monkeypatch, ids, Adapter()).status_code == 200
