"""WireGuard helper and vpn_gateway seed tests (no database)."""

from __future__ import annotations

import base64

from app.db import models
from app.runners import wireguard
from app.runners.mock_adapter import MockProxmoxAdapter
from app.runners.runner import Runner
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey


def test_generate_keypair_returns_valid_keys() -> None:
    priv, pub = wireguard.generate_keypair()
    assert priv != pub
    raw = base64.b64decode(priv)
    assert len(raw) == 32
    # The public key must be the Curve25519 derivation of the private key.
    derived = base64.b64encode(
        X25519PrivateKey.from_private_bytes(raw)
        .public_key()
        .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    ).decode("ascii")
    assert derived == pub


def test_generate_run_wireguard_structure() -> None:
    wg = wireguard.generate_run_wireguard()
    assert set(wg) == {"server_private", "server_public", "listen_port", "red", "blue"}
    assert wg["red"]["ip"] == "10.200.10.2"
    assert wg["blue"]["ip"] == "10.200.20.2"


def test_build_server_config() -> None:
    wg = wireguard.generate_run_wireguard()
    cfg = wireguard.build_server_config(wg)
    assert wg["server_private"] in cfg
    assert wg["red"]["public"] in cfg
    assert wg["blue"]["public"] in cfg
    assert "Address = 10.200.10.1/24,10.200.20.1/24" in cfg
    assert "ListenPort = 51820" in cfg


def test_vpn_gateway_files_and_commands() -> None:
    wg = wireguard.generate_run_wireguard()
    files, commands = wireguard.vpn_gateway_files_and_commands(wg)
    assert list(files) == ["/etc/wireguard/wg0.conf"]
    assert any("MASQUERADE" in c and "10.200.10.0/24" in c for c in commands)
    assert any("MASQUERADE" in c and "10.200.20.0/24" in c for c in commands)
    assert any("ip_forward" in c for c in commands)


def test_resolve_entry_cidrs() -> None:
    entry = {
        "mode": "vpn",
        "red": {"vlan": "public_vlan", "routes": ["public_vlan"]},
        "blue": {"vlan": "internal_vlan", "routes": ["internal_vlan", "backup_vlan"]},
    }
    networks = [
        {"name": "public_vlan", "cidr": "10.30.10.0/24"},
        {"name": "internal_vlan", "cidr": "10.30.40.0/24"},
        {"name": "backup_vlan", "cidr": "10.30.60.0/24"},
    ]
    red, blue = wireguard.resolve_entry_cidrs(entry, networks)
    assert red == ["10.30.10.0/24"]
    assert blue == ["10.30.40.0/24", "10.30.60.0/24"]


def test_build_forward_rules_isolates_sides() -> None:
    rules = wireguard.build_forward_rules(["10.30.10.0/24"], ["10.30.40.0/24", "10.30.60.0/24"])
    assert any("10.200.10.0/24" in r and "10.30.10.0/24" in r and "ACCEPT" in r for r in rules)
    assert any("10.200.20.0/24" in r and "10.30.40.0/24" in r for r in rules)
    assert any("10.200.20.0/24" in r and "10.30.60.0/24" in r for r in rules)
    assert any("DROP" in r for r in rules)


def test_build_peer_config() -> None:
    wg = wireguard.generate_run_wireguard()
    conf = wireguard.build_peer_config(
        side="red", wg=wg, allowed_ips=["10.30.10.0/24"], endpoint="198.51.100.10:51820"
    )
    assert wg["red"]["private"] in conf
    assert wg["server_public"] in conf
    assert "AllowedIPs = 10.30.10.0/24" in conf
    assert "Endpoint = 198.51.100.10:51820" in conf


def test_vpn_gateway_seed_writes_wireguard_config() -> None:
    runner = Runner(MockProxmoxAdapter())
    asset = models.Asset(run_id=7, role="vpn_gateway", template="tpl-debian-base")
    seed = runner._build_seed_spec(
        asset=asset,
        asset_spec={"role": "vpn_gateway", "template": "tpl-debian-vpn"},
        scenario_spec={
            "assets": [{"role": "vpn_gateway", "networks": ["public_vlan", "internal_vlan"]}],
            "networks": [
                {"name": "public_vlan", "cidr": "10.30.10.0/24"},
                {"name": "internal_vlan", "cidr": "10.30.40.0/24"},
                {"name": "backup_vlan", "cidr": "10.30.60.0/24"},
            ],
            "entry": {
                "mode": "vpn",
                "red": {"vlan": "public_vlan", "routes": ["public_vlan"]},
                "blue": {"vlan": "internal_vlan", "routes": ["internal_vlan", "backup_vlan"]},
            },
        },
    )
    assert seed is not None
    assert "/etc/wireguard/wg0.conf" in seed.files
    assert any("wg-quick up wg0" in c for c in seed.runcmd)
    assert any("net.ipv4.ip_forward" in c for c in seed.runcmd)
    # Per-side FORWARD isolation: red overlay -> public only, blue overlay ->
    # internal + backup, everything else dropped.
    assert any("10.200.10.0/24" in c and "10.30.10.0/24" in c for c in seed.runcmd)
    assert any("10.200.20.0/24" in c and "10.30.40.0/24" in c for c in seed.runcmd)
    assert any("10.200.20.0/24" in c and "10.30.60.0/24" in c for c in seed.runcmd)
    assert any("DROP" in c for c in seed.runcmd)
    # Keys are stored once per run and reused (idempotent).
    wg = runner._wireguard_secrets[7]
    cfg = seed.files["/etc/wireguard/wg0.conf"]
    assert wg["server_private"] in cfg
    assert wg["red"]["public"] in cfg
    assert wg["blue"]["public"] in cfg
