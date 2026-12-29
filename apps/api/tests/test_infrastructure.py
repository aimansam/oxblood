"""The Infrastructure page's data: honest about what could not be read, and never in others' way."""

from __future__ import annotations

import asyncio
import time

import pytest
from app.core.auth import sign_token
from app.db import models as catalog
from app.db.models_drill import Drill, DrillStatus
from app.db.session import get_sessionmaker
from app.services import infrastructure, proxmox, pve_sdn
from httpx import ASGITransport, AsyncClient
from proxmoxer.core import ResourceException

URL = "/api/v2/infrastructure"
GB = 1024**3


class Api:
    """Stands in for proxmoxer: ``client.nodes("pve").qemu.get()`` looks up "nodes/pve/qemu"."""

    def __init__(self, answers, path=""):
        self.answers, self.path = answers, path

    def __getattr__(self, name):
        return type(self)(self.answers, f"{self.path}/{name}".strip("/"))

    def __call__(self, name):
        return type(self)(self.answers, f"{self.path}/{name}")

    def get(self, **query):
        answer = self.answers["/".join([self.path, *query.values()])]
        if isinstance(answer, Exception):
            raise answer
        return answer() if callable(answer) else answer


def guest(vmid, name, status="running", **more):
    return {"vmid": vmid, "name": name, "node": "pve", "status": status, "type": "qemu", **more}


@pytest.fixture
def pve(monkeypatch):
    answers = {
        "cluster/resources/vm": [guest(501, "web"), guest(900, "home-server", type="lxc")],
        "nodes/pve/storage": [
            # The disk keeps 2 GB for itself: free is what can be used, not total minus used.
            {"storage": "ssd", "avail": 8 * GB, "used": 90 * GB, "total": 100 * GB}
        ],
        "storage": [{"storage": "ssd", "content": "images"}, {"storage": "new", "content": "iso"}],
        "nodes": [
            {"node": "pve", "status": "online", "cpu": 0.1, "maxcpu": 16, "mem": 1, "maxmem": 4}
        ],
        "nodes/pve/qemu": [guest(1, "tpl-web", template=1)],
    }
    monkeypatch.setattr(proxmox, "get_proxmox_client", lambda: Api(answers))
    monkeypatch.setattr(proxmox, "_DB_OVERLAY", {"host": "h", "node": "pve"})

    async def ifaces(auth):
        return [{"iface": "vmbr200", "type": "bridge", "active": 1}]

    monkeypatch.setattr(pve_sdn, "get_active_auth", lambda node: node)
    monkeypatch.setattr(pve_sdn, "list_node_ifaces", ifaces)
    yield answers
    proxmox.clear_cache()


async def seed():
    """Bank is installed with two saved machines; one is in use by the running exercise."""
    spec = {
        "spec": {
            "assets": [
                {"role": "web", "template": "tpl-web"},
                {"role": "dc", "template": "tpl-dc"},
            ],
            "networks": [{"name": "dmz", "cidr": "10.0.0.0/24", "vlan_id": 210}],
        }
    }
    async with get_sessionmaker()() as db:
        bank = catalog.Scenario(
            name="bank", title="Bank", difficulty="easy", duration_min=1, spec=spec
        )
        db.add(bank)
        await db.flush()
        run = catalog.Run(scenario_id=bank.id)
        later = catalog.Run(scenario_id=bank.id)
        db.add_all([run, later])
        await db.flush()
        for vmid, role in ((501, "web"), (502, "dc")):
            db.add(
                catalog.SnapshotBaseline(
                    scenario_id=bank.id,
                    scenario_version=1,
                    role=role,
                    template="t",
                    pve_vmid=vmid,
                    pve_node="pve",
                )
            )
        for owner in (run, later):
            db.add(catalog.Asset(run_id=owner.id, role="web", template="t", pve_vmid=501))
        live = Drill(
            title="Cup", status=DrillStatus.ACTIVE, environment_config={"provision_run_id": run.id}
        )
        db.add(live)
        await db.flush()
        planned = {"provision_run_id": later.id}
        db.add(Drill(title="Next", status=DrillStatus.SCHEDULED, environment_config=planned))
        await db.commit()
        return live.id


async def ask(role="admin", *also):
    from app.main import app

    headers = {"X-Oxblood-Token": sign_token("someone", role, 600)}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        return await client.get(URL, headers=headers)


@pytest.mark.asyncio
async def test_it_says_what_each_machine_is_for_and_which_are_gone(pve):
    cup = await seed()
    body = (await ask()).json()
    assert body["proxmox"] == "connected" and body["node"] == "pve"
    assert [(m["vmid"], m["status"], m["used_for"]) for m in body["machines"]] == [
        (501, "running", {"title": "Cup", "drill_id": cup}),  # the one that runs, not the next one
        (502, "missing", {"title": "Bank", "drill_id": None}),
        (900, "running", None),
    ]
    assert body["machines"][1]["name"] == "dc" and body["machines"][2]["container"]


@pytest.mark.asyncio
async def test_storage_has_sizes_and_warns_when_little_is_left(pve):
    items = (await ask()).json()["storage"]["items"]
    assert items == [
        {"name": "ssd", "holds": ["images"], "free": 8 * GB, "total": 100 * GB, "low": True},
        {"name": "new", "holds": ["iso"], "free": None, "total": None, "low": False},
    ]


@pytest.mark.asyncio
async def test_templates_say_who_needs_them_and_networks_are_checked(pve):
    await seed()
    body = (await ask()).json()
    assert body["templates"] == {
        "items": [
            {"name": "tpl-dc", "present": False, "needed_by": ["Bank"]},
            {"name": "tpl-web", "present": True, "needed_by": ["Bank"]},
        ],
        "error": None,
    }
    assert body["networks"]["items"] == [{"name": "vmbr200", "used_by": None, "present": True}]


@pytest.mark.asyncio
async def test_operators_see_only_the_range_and_players_nothing(pve):
    await seed()
    response = await ask("leader")
    assert response.status_code == 200
    assert [m["vmid"] for m in response.json()["machines"]] == [501, 502]
    assert "home-server" not in response.text
    assert [(await ask(role)).status_code for role in ("red", "blue")] == [403, 403]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "problem,state",
    [
        (proxmox.ProxmoxNotConfiguredError("PROXMOX_HOST is not set"), "not_set_up"),
        (ConnectionError("secret-host"), "unreachable"),
        (ResourceException(401, "secret-host", ""), "refused"),
    ],
)
async def test_without_proxmox_nothing_is_called_missing(pve, problem, state):
    await seed()
    pve["cluster/resources/vm"] = problem
    response = await ask()
    body = response.json()
    assert body["proxmox"] == state and body["machines"] == []
    assert {t["present"] for t in body["templates"]["items"]} == {None}
    assert body["networks"]["items"][0]["present"] is None
    assert body["templates"]["error"] and body["networks"]["error"] and body["storage"]["error"]
    assert "secret-host" not in response.text


@pytest.mark.asyncio
async def test_one_failed_part_does_not_hide_the_others_or_look_missing(pve, monkeypatch):
    await seed()
    pve["nodes/pve/qemu"] = TimeoutError()

    async def silent(auth):
        raise pve_sdn.SdnError("PVE request failed")

    monkeypatch.setattr(pve_sdn, "list_node_ifaces", silent)
    body = (await ask()).json()
    assert {t["present"] for t in body["templates"]["items"]} == {None}
    assert body["templates"]["error"] and body["networks"]["error"]
    assert body["networks"]["items"][0]["present"] is None
    assert body["storage"]["error"] is None and len(body["machines"]) == 3


@pytest.mark.asyncio
async def test_the_node_is_never_guessed(pve, monkeypatch):
    await seed()
    monkeypatch.setattr(proxmox, "_DB_OVERLAY", {"host": "h", "node": None})
    pve["nodes"] = [{"node": "tower", "status": "online"}]
    pve["nodes/tower/qemu"] = []
    assert (await ask()).json()["node"] == "tower"
    pve["nodes"] = [{"node": n, "status": "online"} for n in ("a", "b")]
    body = (await ask()).json()
    assert body["node"] is None and "Settings" in body["networks"]["error"]
    monkeypatch.setattr(proxmox, "_DB_OVERLAY", {"host": "h", "node": "typo"})
    pve["nodes/typo/qemu"] = []
    assert "no node called typo" in (await ask()).json()["networks"]["error"]


@pytest.mark.asyncio
async def test_conflicts_between_scenarios_are_reported(pve):
    await seed()
    async with get_sessionmaker()() as db:
        nets = {"spec": {"networks": [{"name": "lan", "cidr": "10.9.0.0/24", "vlan_id": 210}]}}
        db.add(catalog.Scenario(name="h", title="H", difficulty="easy", duration_min=1, spec=nets))
        await db.commit()
    assert "VLAN 210" in (await ask()).json()["networks"]["conflicts"][0]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path",
    [
        URL,
        "/api/v1/admin/pve-guests",
        "/api/v1/admin/storage",
        "/api/v1/admin/probe",
        "/api/v1/admin/drill-template-status",
        "/api/v1/admin/service-status",
        "/api/v1/admin/setup/readiness",
        "/api/v1/admin/assets/orphans",
        "/api/v1/proxmox/nodes",
        "/api/v1/proxmox/health",
    ],
)
async def test_a_silent_proxmox_does_not_hold_up_anyone_else(monkeypatch, path):
    from app.main import app

    waited = []

    class Silent(Api):
        def get(self, **query):
            waited.append(self.path)
            time.sleep(0.4)
            raise ConnectionError("timed out")

    monkeypatch.setattr(proxmox, "get_proxmox_client", lambda: Silent({}))
    monkeypatch.setattr("app.services.admin.get_proxmox_client", lambda: Silent({}))
    monkeypatch.setattr("app.services.orphan_cleanup.get_proxmox_client", lambda: Silent({}))
    creds = {"host": "h", "user": "u@pve", "token_id": "u@pve!t", "token_secret": "s", "node": "n"}
    monkeypatch.setattr(proxmox, "_DB_OVERLAY", creds)
    proxmox.clear_cache()
    headers = {"X-Oxblood-Token": sign_token("someone", "admin", 600)}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as client:
        asking = asyncio.create_task(client.get(path, headers=headers))
        longest = 0.0
        while not asking.done():
            start = time.monotonic()
            await asyncio.sleep(0.01)
            longest = max(longest, time.monotonic() - start)
    await asking
    assert waited, "this path never asked Proxmox"
    assert longest < 0.3, f"the app stood still for {longest:.1f} s"


def test_low_storage_uses_the_same_limit_as_the_connection_settings():
    assert infrastructure.LOW_STORAGE == 0.15
