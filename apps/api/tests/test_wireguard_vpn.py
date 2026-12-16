"""vpn-config endpoint tests (requires the PostgreSQL test database)."""

from __future__ import annotations

import asyncio

from app.core.auth import sign_token
from app.db import models as db_models
from app.db.models_drill import Drill, DrillParticipant, DrillStatus
from app.db.session import get_sessionmaker
from app.runners.openvpn import generate_run_openvpn
from app.runners.runner import build_runner
from app.runners.wireguard import generate_run_wireguard


def _seed_vpn_drill() -> tuple[int, int]:
    """Create a user + scenario + drill + participant. Returns (drill_id, run_id)."""

    async def _go() -> tuple[int, int]:
        async with get_sessionmaker()() as s:
            u = db_models.User(sub="red-player", password_hash="x", role="red")
            s.add(u)
            await s.flush()
            sc = db_models.Scenario(
                name="byom-vpn-test",
                title="BYOM VPN test",
                version=1,
                difficulty="smoke",
                duration_min=60,
                tags=[],
                authors=[],
                spec={
                    "spec": {
                        "entry": {
                            "mode": "vpn",
                            "red": {"vlan": "public_vlan", "routes": ["public_vlan"]},
                            "blue": {"vlan": "internal_vlan", "routes": ["internal_vlan"]},
                        },
                        "networks": [
                            {"name": "public_vlan", "cidr": "10.30.10.0/24"},
                            {"name": "internal_vlan", "cidr": "10.30.40.0/24"},
                        ],
                    }
                },
            )
            s.add(sc)
            await s.flush()
            run_id = 42
            d = Drill(
                title="BYOM VPN drill",
                scenario_id=sc.id,
                status=DrillStatus.SCHEDULED,
                environment_config={"provision_run_id": run_id},
            )
            s.add(d)
            await s.flush()
            s.add(DrillParticipant(drill_id=d.id, user_id=u.id, role="red"))
            await s.commit()
            return d.id, run_id

    return asyncio.run(_go())


def test_vpn_config_returns_players_side(client) -> None:
    drill_id, run_id = _seed_vpn_drill()
    build_runner()._wireguard_secrets[run_id] = generate_run_wireguard()  # noqa: SLF001
    try:
        resp = client.get(
            f"/api/v2/drills/{drill_id}/vpn-config",
            headers={"X-Oxblood-Token": sign_token("red-player", "red", 3600)},
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/plain")
        assert "oxblood-red.conf" in resp.headers["content-disposition"]
        wg = build_runner()._wireguard_secrets[run_id]  # noqa: SLF001
        assert wg["red"]["private"] in resp.text
        assert "AllowedIPs = 10.30.10.0/24" in resp.text
        # A red player must never receive the blue peer's private key.
        assert wg["blue"]["private"] not in resp.text
    finally:
        build_runner()._wireguard_secrets.pop(run_id, None)  # noqa: SLF001


def test_vpn_config_requires_prepared_range(client) -> None:
    drill_id, run_id = _seed_vpn_drill()
    resp = client.get(
        f"/api/v2/drills/{drill_id}/vpn-config",
        headers={"X-Oxblood-Token": sign_token("red-player", "red", 3600)},
    )
    # No wireguard secrets stored for this run.
    assert resp.status_code == 409


def test_openvpn_config_returns_players_side(client) -> None:
    drill_id, run_id = _seed_vpn_drill()
    build_runner()._openvpn_secrets[run_id] = generate_run_openvpn()  # noqa: SLF001
    try:
        resp = client.get(
            f"/api/v2/drills/{drill_id}/openvpn-config",
            headers={"X-Oxblood-Token": sign_token("red-player", "red", 3600)},
        )
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("application/x-openvpn-profile")
        assert "oxblood-red.ovpn" in resp.headers["content-disposition"]
        ovpn = build_runner()._openvpn_secrets[run_id]  # noqa: SLF001
        assert ovpn["red"]["cert"].strip() in resp.text
        assert ovpn["red"]["key"].strip() in resp.text
        assert "route 10.30.10.0 255.255.255.0" in resp.text
        assert "remote" not in resp.text or "Endpoint not configured" in resp.text
        assert ovpn["blue"]["cert"].strip() not in resp.text
        assert ovpn["blue"]["key"].strip() not in resp.text
    finally:
        build_runner()._openvpn_secrets.pop(run_id, None)  # noqa: SLF001


def test_openvpn_config_requires_prepared_range(client) -> None:
    drill_id, run_id = _seed_vpn_drill()
    resp = client.get(
        f"/api/v2/drills/{drill_id}/openvpn-config",
        headers={"X-Oxblood-Token": sign_token("red-player", "red", 3600)},
    )
    assert resp.status_code == 409
