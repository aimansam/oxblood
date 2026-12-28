"""Mission Control's Proxmox line: true for operators too, and quiet about the details."""

from __future__ import annotations

import pytest
from app.core.auth import sign_token
from app.db import models as catalog
from app.db.models_drill import Drill, DrillStatus
from app.db.session import get_sessionmaker
from app.routers.drills_v2 import crud
from app.services.proxmox import ProxmoxAPIError, ProxmoxNotConfiguredError
from fastapi.testclient import TestClient

URL = "/api/v2/drills/range-status"


@pytest.fixture
def client():
    from app.main import app

    return TestClient(app)


def as_(role):
    return {"X-Oxblood-Token": sign_token("someone", role, 600)}


def fake(monkeypatch, result):
    def guests():
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(crud, "list_virtual_machines", guests)


@pytest.mark.parametrize(
    "error,expected",
    [
        (ProxmoxNotConfiguredError("PVE_HOST is not set"), "not_set_up"),
        (ProxmoxAPIError("ConnectTimeout: secret-host"), "unreachable"),
    ],
)
def test_operators_learn_that_proxmox_is_not_there(client, monkeypatch, error, expected):
    fake(monkeypatch, error)
    response = client.get(URL, headers=as_("leader"))
    assert response.status_code == 200
    assert response.json() == {
        "proxmox": expected,
        "machines_running": None,
        "machines_total": None,
    }


@pytest.mark.parametrize("role", ["red", "blue"])
def test_players_cannot_read_it(client, role):
    assert client.get(URL, headers=as_(role)).status_code == 403


@pytest.mark.asyncio
async def test_it_counts_the_machines_of_every_match_and_nothing_else(client, monkeypatch):
    async with get_sessionmaker()() as db:
        scenario = catalog.Scenario(name="s", title="S", difficulty="easy", duration_min=1, spec={})
        db.add(scenario)
        await db.flush()
        runs = [catalog.Run(scenario_id=scenario.id) for _ in range(3)]
        db.add_all(runs)
        await db.flush()
        for vmid, run in ((501, runs[0]), (502, runs[1]), (503, runs[2])):
            db.add(catalog.Asset(run_id=run.id, role="web", template="t", pve_vmid=vmid))
        env = {"provision_run_id": runs[0].id, "match_runs": {"2": runs[1].id}}
        db.add(Drill(title="Two matches", status=DrillStatus.ACTIVE, environment_config=env))
        old = {"provision_run_id": runs[2].id}
        db.add(Drill(title="Over", status=DrillStatus.COMPLETED, environment_config=old))
        await db.commit()
    fake(
        monkeypatch,
        [
            {"vmid": 501, "status": "running"},
            {"vmid": 502, "status": "stopped"},
            {"vmid": 503, "status": "running"},
            {"vmid": 900, "status": "running"},
        ],
    )
    assert client.get(URL, headers=as_("leader")).json() == {
        "proxmox": "connected",
        "machines_running": 1,
        "machines_total": 2,
    }
