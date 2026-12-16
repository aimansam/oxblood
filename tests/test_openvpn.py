"""OpenVPN PKI, gateway seed, and .ovpn profile tests (no database)."""

from __future__ import annotations

from app.db import models
from app.runners import openvpn
from app.runners.mock_adapter import MockProxmoxAdapter
from app.runners.runner import Runner
from cryptography import x509


def test_generate_run_openvpn_creates_valid_pki() -> None:
    server = openvpn.generate_run_openvpn()
    assert server["listen_port"] == 1194
    assert server["red"]["ip"] == "10.200.10.2"
    assert server["blue"]["ip"] == "10.200.20.2"
    ca = x509.load_pem_x509_certificate(server["ca_cert"].encode())
    server_cert = x509.load_pem_x509_certificate(server["server_cert"].encode())
    red_cert = x509.load_pem_x509_certificate(server["red"]["cert"].encode())
    blue_cert = x509.load_pem_x509_certificate(server["blue"]["cert"].encode())
    assert ca.subject != server_cert.subject
    assert server_cert.issuer == ca.subject
    assert red_cert.issuer == ca.subject
    assert blue_cert.issuer == ca.subject
    assert server["red"]["key"] != server["blue"]["key"]


def test_build_server_config_and_ccd_files() -> None:
    server = openvpn.generate_run_openvpn()
    cfg = openvpn.build_server_config(server)
    assert "port 1194" in cfg
    assert "proto udp" in cfg
    assert "server 10.200.0.0 255.255.0.0" in cfg
    assert "client-config-dir /etc/openvpn/oxblood/ccd" in cfg
    ccd = openvpn.build_ccd_files(server)
    assert set(ccd) == {
        "/etc/openvpn/oxblood/ccd/red",
        "/etc/openvpn/oxblood/ccd/blue",
    }
    assert "ifconfig-push 10.200.10.2 255.255.0.0" in ccd["/etc/openvpn/oxblood/ccd/red"]
    assert "ifconfig-push 10.200.20.2 255.255.0.0" in ccd["/etc/openvpn/oxblood/ccd/blue"]


def test_gateway_files_and_commands() -> None:
    server = openvpn.generate_run_openvpn()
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
    files, commands = openvpn.build_openvpn_gateway_files_and_commands(
        server, entry=entry, networks=networks
    )
    assert "/etc/openvpn/oxblood/server.conf" in files
    assert "/etc/openvpn/oxblood/ca.crt" in files
    assert "/etc/systemd/system/oxblood-openvpn.service" in files
    assert any("systemctl restart oxblood-openvpn" in c for c in commands)
    assert any("MASQUERADE" in c and "10.200.10.0/24" in c for c in commands)
    assert any("FORWARD" in c and "tun0" in c and "10.30.10.0/24" in c for c in commands)
    assert any("FORWARD" in c and "tun0" in c and "10.30.60.0/24" in c for c in commands)
    assert any("DROP" in c for c in commands)


def test_build_client_config_embeds_pki_and_routes() -> None:
    server = openvpn.generate_run_openvpn()
    conf = openvpn.build_client_config(
        side="red",
        server=server,
        allowed_ips=["10.30.10.0/24"],
        endpoint="198.51.100.10:1194",
    )
    assert "remote 198.51.100.10 1194" in conf
    assert "route 10.30.10.0 255.255.255.0" in conf
    assert "<ca>" in conf and "<cert>" in conf and "<key>" in conf
    assert server["ca_cert"].strip() in conf
    assert server["red"]["cert"].strip() in conf
    assert server["red"]["key"].strip() in conf
    assert server["blue"]["cert"].strip() not in conf
    assert server["blue"]["key"].strip() not in conf
    assert "remote-cert-tls server" in conf


def test_vpn_gateway_seed_writes_openvpn_files_and_secrets() -> None:
    runner = Runner(MockProxmoxAdapter())
    asset = models.Asset(run_id=8, role="vpn_gateway", template="tpl-debian-base")
    seed = runner._build_seed_spec(
        asset=asset,
        asset_spec={"role": "vpn_gateway", "template": "tpl-debian-base"},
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
    assert "/etc/openvpn/oxblood/server.conf" in seed.files
    assert "/etc/openvpn/oxblood/ccd/red" in seed.files
    assert any("oxblood-openvpn" in c for c in seed.runcmd)
    ovpn = runner._openvpn_secrets[8]
    cfg = seed.files["/etc/openvpn/oxblood/server.conf"]
    assert "port 1194" in cfg
    assert ovpn["ca_cert"].strip() in seed.files["/etc/openvpn/oxblood/ca.crt"]
    assert ovpn["server_cert"].strip() in seed.files["/etc/openvpn/oxblood/server.crt"]
    assert ovpn["server_key"].strip() in seed.files["/etc/openvpn/oxblood/server.key"]
    assert ovpn["red"]["cert"].strip() not in seed.files["/etc/openvpn/oxblood/ccd/red"]
