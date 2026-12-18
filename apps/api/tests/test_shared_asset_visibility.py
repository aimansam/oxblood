"""BYOM/shared scenario assets must be visible to players on the range map."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from app.core.auth import sign_token
from app.db import models as auth_models
from app.db import models_drill as drill_models
from app.db.session import get_sessionmaker
from app.services.drill_service import create_drill
from app.services.users import create_user
from sqlalchemy import delete


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@pytest.fixture(autouse=True)
def _cleanup():
    sm = get_sessionmaker()
    yield

    async def _do():
        async with sm() as s:
            await s.execute(delete(drill_models.DrillEvent))
            await s.execute(delete(drill_models.DrillParticipant))
            await s.execute(delete(drill_models.DrillTeam))
            await s.execute(delete(drill_models.DrillRound))
            await s.execute(delete(drill_models.Drill))
            await s.execute(delete(auth_models.Asset))
            await s.execute(delete(auth_models.Run))
            await s.execute(delete(auth_models.Scenario))
            await s.execute(delete(auth_models.User))
            await s.commit()

    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(_do())
    except Exception:  # noqa: BLE001
        pass
    finally:
        loop.close()


async def _seed() -> tuple[int, int]:
    sm = get_sessionmaker()
    async with sm() as s:
        scenario = auth_models.Scenario(
            name="shared-byom",
            title="Shared BYOM",
            version=1,
            difficulty="beginner",
            duration_min=30,
            tags=[],
            authors=[],
            spec={
                "spec": {
                    "entry": {
                        "mode": "vpn",
                        "red": {"vlan": "public_vlan", "routes": ["public_vlan"]},
                        "blue": {
                            "vlan": "internal_vlan",
                            "routes": ["internal_vlan", "backup_vlan"],
                        },
                    },
                    "assets": [
                        {
                            "role": "dmz_gateway",
                            "networks": ["public_vlan", "internal_vlan"],
                        }
                    ],
                    "networks": [
                        {"name": "public_vlan", "cidr": "10.30.10.0/24"},
                        {"name": "internal_vlan", "cidr": "10.30.40.0/24"},
                        {"name": "backup_vlan", "cidr": "10.30.60.0/24"},
                    ],
                }
            },
        )
        s.add(scenario)
        await s.flush()
        run = auth_models.Run(
            scenario_id=scenario.id,
            status=auth_models.RunStatus.RUNNING,
            started_at=datetime.now(UTC),
        )
        s.add(run)
        await s.flush()
        asset = auth_models.Asset(
            run_id=run.id,
            role="dmz_gateway",
            template="tpl-debian-base",
            status=auth_models.AssetStatus.RUNNING,
            pve_vmid=9002,
            pve_node="pve",
            pve_ip="10.30.10.40",
        )
        s.add(asset)
        user = await create_user(s, sub="red-player", password="test-pass-1234", role="red")
        drill = await create_drill(
            s,
            title="Shared range drill",
            scenario_id=scenario.id,
            environment_config={
                "provision_run_id": run.id,
                "provision_status": "started",
            },
        )
        drill.status = drill_models.DrillStatus.ACTIVE
        s.add(
            drill_models.DrillParticipant(
                drill_id=drill.id, user_id=user.id, role="red", status="registered"
            )
        )
        await s.commit()
        return drill.id, asset.id


def test_red_player_sees_shared_machines_and_maps_but_not_console(client) -> None:
    drill_id, asset_id = _run(_seed())
    headers = {"X-Oxblood-Token": sign_token("red-player", "red", 3600)}

    threat_map = client.get(f"/api/v2/drills/{drill_id}/threat-map", headers=headers)
    assert threat_map.status_code == 200, threat_map.text
    body = threat_map.json()
    assert [row["role"] for row in body["assets"]] == ["dmz_gateway"]
    assert body["assets"][0]["side"] == "shared"
    scenario_assets = body["scenario"]["spec"]["spec"]["assets"]
    assert [row["role"] for row in scenario_assets] == ["dmz_gateway"]
    assert {net["name"] for net in body["networks"]} == {"public_vlan", "internal_vlan"}

    access = client.get(f"/api/v2/drills/{drill_id}/access", headers=headers)
    assert access.status_code == 200, access.text
    rows = access.json()["assets"]
    assert [row["role"] for row in rows] == ["dmz_gateway"]
    assert rows[0]["console_available"] is False

    console = client.post(f"/api/v2/drills/{drill_id}/access/{asset_id}/console", headers=headers)
    assert console.status_code == 403
    assert "Shared range machines" in console.text
