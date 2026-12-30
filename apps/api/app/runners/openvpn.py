"""OpenVPN PKI, gateway config, and downloadable ``.ovpn`` profile generation.

The ``vpn_gateway`` runs one dual-side OpenVPN server on UDP 1194. Red clients
receive a static overlay address in 10.201.10.0/24 and Blue in 10.201.20.0/24;
client configs only route the side's declared VLAN CIDRs through the tunnel.
"""

from __future__ import annotations

import ipaddress
from datetime import UTC, datetime, timedelta
from typing import Any

OPENVPN_PORT = 1194
OPENVPN_NET = "10.201.0.0/16"
OPENVPN_SERVER_IP = "10.201.0.1"
OPENVPN_RED_NET = "10.201.10.0/24"
OPENVPN_BLUE_NET = "10.201.20.0/24"
OPENVPN_RED_CLIENT_IP = "10.201.10.2"
OPENVPN_BLUE_CLIENT_IP = "10.201.20.2"

_PKI_DIR = "/etc/openvpn/oxblood"
_CCD_DIR = f"{_PKI_DIR}/ccd"


def resolve_entry_cidrs(entry: dict, networks: list) -> tuple[list[str], list[str]]:
    """Resolve each side's ``routes`` (network names) to their CIDRs."""
    by_name = {
        str(net.get("name")): str(net.get("cidr"))
        for net in networks
        if isinstance(net, dict) and net.get("name") and net.get("cidr")
    }

    def cidrs(side: str) -> list[str]:
        names = ((entry.get(side) or {}).get("routes")) or []
        return [by_name[name] for name in names if name in by_name]

    return cidrs("red"), cidrs("blue")


def build_forward_rules(
    red_cidrs: list[str],
    blue_cidrs: list[str],
    *,
    interface: str = "tun0",
    red_net: str = OPENVPN_RED_NET,
    blue_net: str = OPENVPN_BLUE_NET,
    drop_net: str = OPENVPN_NET,
) -> list[str]:
    """iptables FORWARD rules: each overlay may only reach its own routes."""
    rules = [
        f"iptables -A FORWARD -i {interface} -s {red_net} -d {cidr} -j ACCEPT" for cidr in red_cidrs
    ]
    rules += [
        f"iptables -A FORWARD -i {interface} -s {blue_net} -d {cidr} -j ACCEPT"
        for cidr in blue_cidrs
    ]
    rules.append(f"iptables -A FORWARD -i {interface} -s {drop_net} -j DROP")
    return rules


def _ec_key_pem() -> tuple[Any, str]:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    return key, pem


def _cert_pem(
    *,
    common_name: str,
    key: Any,
    issuer_name: Any,
    issuer_key: Any,
    is_ca: bool = False,
    usage: str = "client",
) -> str:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    name = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "OxBlood Cyber Range"),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        ]
    )
    now = datetime.now(UTC)
    builder = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(issuer_name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=3650))
        .add_extension(
            x509.BasicConstraints(ca=is_ca, path_length=None),
            critical=True,
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_encipherment=False,
                content_commitment=False,
                data_encipherment=False,
                key_agreement=not is_ca and usage == "server",
                key_cert_sign=is_ca,
                crl_sign=is_ca,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
    )
    if is_ca:
        builder = builder.add_extension(
            x509.ExtendedKeyUsage(
                [ExtendedKeyUsageOID.SERVER_AUTH, ExtendedKeyUsageOID.CLIENT_AUTH]
            ),
            critical=False,
        )
    elif usage == "server":
        builder = builder.add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
    else:
        builder = builder.add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False
        )
    cert = builder.sign(private_key=issuer_key, algorithm=hashes.SHA256())
    return cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


def generate_run_openvpn() -> dict:
    """Create a fresh CA, server certificate, and red/blue client certificates."""
    from cryptography import x509
    from cryptography.x509.oid import NameOID

    ca_key, ca_key_pem = _ec_key_pem()
    ca_name = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "OxBlood Cyber Range"),
            x509.NameAttribute(NameOID.COMMON_NAME, "OxBlood Range CA"),
        ]
    )
    ca_cert = _cert_pem(
        common_name="OxBlood Range CA",
        key=ca_key,
        issuer_name=ca_name,
        issuer_key=ca_key,
        is_ca=True,
    )

    server_key, server_key_pem = _ec_key_pem()
    server_cert = _cert_pem(
        common_name="oxblood-server",
        key=server_key,
        issuer_name=ca_name,
        issuer_key=ca_key,
        usage="server",
    )

    red_key, red_key_pem = _ec_key_pem()
    red_cert = _cert_pem(
        common_name="red",
        key=red_key,
        issuer_name=ca_name,
        issuer_key=ca_key,
        usage="client",
    )
    blue_key, blue_key_pem = _ec_key_pem()
    blue_cert = _cert_pem(
        common_name="blue",
        key=blue_key,
        issuer_name=ca_name,
        issuer_key=ca_key,
        usage="client",
    )
    return {
        "listen_port": OPENVPN_PORT,
        "ca_cert": ca_cert,
        "server_cert": server_cert,
        "server_key": server_key_pem,
        "red": {"cert": red_cert, "key": red_key_pem, "ip": OPENVPN_RED_CLIENT_IP},
        "blue": {"cert": blue_cert, "key": blue_key_pem, "ip": OPENVPN_BLUE_CLIENT_IP},
    }


def build_server_config(server: dict) -> str:
    """Return ``/etc/openvpn/oxblood/server.conf``."""
    return (
        f"port {server['listen_port']}\n"
        "proto udp\n"
        "dev tun\n"
        "topology subnet\n"
        f"server {OPENVPN_NET.rsplit('/', 1)[0]} 255.255.0.0\n"
        "ifconfig-pool-persist /var/log/openvpn/ipp.txt\n"
        f"client-config-dir {_CCD_DIR}\n"
        f"ca {_PKI_DIR}/ca.crt\n"
        f"cert {_PKI_DIR}/server.crt\n"
        f"key {_PKI_DIR}/server.key\n"
        "dh none\n"
        "tls-version-min 1.2\n"
        "data-ciphers AES-256-GCM:AES-128-GCM\n"
        "auth SHA256\n"
        "keepalive 10 120\n"
        "persist-key\n"
        "persist-tun\n"
        "status /var/log/openvpn/openvpn-status.log\n"
        "verb 3\n"
    )


def _side_dns_options(entry: dict | None, side: str) -> list[str]:
    """Per-side DNS/search directives pushed through the client-config-dir."""
    if not isinstance(entry, dict):
        return []
    side_cfg = entry.get(side) or {}
    if not isinstance(side_cfg, dict):
        return []
    lines: list[str] = []
    for server in side_cfg.get("dns") or []:
        value = str(server or "").strip()
        if value:
            lines.append(f'push "dhcp-option DNS {value}"')
    search_domains = [
        str(domain or "").strip()
        for domain in (side_cfg.get("search") or [])
        if str(domain or "").strip()
    ]
    if search_domains:
        lines.append(f'push "dhcp-option DOMAIN {search_domains[0]}"')
        for domain in search_domains:
            lines.append(f'push "dhcp-option DOMAIN-ROUTE {domain}"')
    return lines


def build_ccd_files(server: dict, *, entry: dict | None = None) -> dict[str, str]:
    """Static per-side overlay addresses and side DNS/search settings."""
    red_lines = [f"ifconfig-push {server['red']['ip']} 255.255.0.0"]
    red_lines.extend(_side_dns_options(entry, "red"))
    blue_lines = [f"ifconfig-push {server['blue']['ip']} 255.255.0.0"]
    blue_lines.extend(_side_dns_options(entry, "blue"))
    return {
        f"{_CCD_DIR}/red": "\n".join(red_lines) + "\n",
        f"{_CCD_DIR}/blue": "\n".join(blue_lines) + "\n",
    }


def routed_networks(gateway: dict, spec: dict) -> dict[str, str]:
    """Networks a side may reach that lie behind the router: CIDR -> the router's address.

    The way there is the one the routing policy allows: from a network the gateway is on. Its default
    route may point at the other side of the router, where the same traffic is refused.
    """
    cidrs = {str(n.get("name")): str(n.get("cidr") or "") for n in spec.get("networks") or []}
    attached = [str(n) for n in gateway.get("networks") or []]
    wanted = {
        str(name)
        for side in ("red", "blue")
        for name in ((spec.get("entry") or {}).get(side) or {}).get("routes") or []
    }
    out: dict[str, str] = {}
    for rule in (spec.get("routing_policy") or {}).get("rules") or []:
        source, target = str(rule.get("from")), str(rule.get("to"))
        if target in wanted and target not in attached and source in attached:
            if cidrs.get(source) and cidrs.get(target):
                router = ipaddress.ip_network(cidrs[source], strict=False).network_address + 1
                out.setdefault(cidrs[target], str(router))
    return out


def build_openvpn_gateway_files_and_commands(
    server: dict,
    *,
    entry: dict,
    networks: list,
    routes: dict[str, str] | None = None,
) -> tuple[dict[str, str], list[str]]:
    """Files + runcmd to configure and start the dual-side OpenVPN server.

    ``routes``: network -> router address, for networks the gateway is not on itself.
    """
    red_cidrs, blue_cidrs = resolve_entry_cidrs(entry, networks)
    files: dict[str, str] = {
        f"{_PKI_DIR}/server.conf": build_server_config(server),
        f"{_PKI_DIR}/ca.crt": server["ca_cert"],
        f"{_PKI_DIR}/server.crt": server["server_cert"],
        f"{_PKI_DIR}/server.key": server["server_key"],
        **build_ccd_files(server, entry=entry),
        "/etc/systemd/system/oxblood-openvpn.service": (
            "[Unit]\n"
            "Description=OxBlood OpenVPN Gateway\n"
            "After=network-online.target\n"
            "Wants=network-online.target\n"
            "\n"
            "[Service]\n"
            "ExecStart=/usr/sbin/openvpn --config /etc/openvpn/oxblood/server.conf\n"
            "Restart=on-failure\n"
            "RestartSec=3\n"
            "\n"
            "[Install]\n"
            "WantedBy=multi-user.target\n"
        ),
    }
    commands = [
        "sysctl -w net.ipv4.ip_forward=1",
        *(f"ip route replace {cidr} via {via}" for cidr, via in (routes or {}).items()),
        # OpenVPN is the only BYOM entry; remove older WireGuard configs/routes
        # that may still exist in baseline snapshots.
        "systemctl disable --now wg-quick@wg0 >/dev/null 2>&1 || true",
        "rm -f /etc/wireguard/wg0.conf",
        "ip link del wg0 >/dev/null 2>&1 || true",
        "mkdir -p /var/log/openvpn /etc/openvpn/oxblood/ccd",
        "chmod 700 /etc/openvpn/oxblood && chmod 600 /etc/openvpn/oxblood/server.key",
        "systemctl daemon-reload",
        "systemctl enable oxblood-openvpn || true",
        "systemctl restart oxblood-openvpn",
        "sleep 2",
        "systemctl is-active --quiet oxblood-openvpn",
        f"iptables -t nat -A POSTROUTING -s {OPENVPN_RED_NET} -j MASQUERADE || true",
        f"iptables -t nat -A POSTROUTING -s {OPENVPN_BLUE_NET} -j MASQUERADE || true",
        *build_forward_rules(
            red_cidrs,
            blue_cidrs,
            interface="tun0",
            red_net=OPENVPN_RED_NET,
            blue_net=OPENVPN_BLUE_NET,
            drop_net=OPENVPN_NET,
        ),
    ]
    return files, commands


def _remote_lines(endpoint: str, listen_port: int) -> list[str]:
    endpoint = str(endpoint or "").strip()
    if not endpoint:
        return ["# Endpoint not configured (set OXBLOOD_OPENVPN_ENDPOINT)"]
    host = endpoint
    port = listen_port
    if ":" in endpoint:
        maybe_host, maybe_port = endpoint.rsplit(":", 1)
        if maybe_port.isdigit():
            host = maybe_host
            port = int(maybe_port)
    return [f"remote {host} {port}", "resolv-retry infinite", "nobind"]


def build_client_config(
    *,
    side: str,
    server: dict,
    allowed_ips: list[str],
    endpoint: str = "",
) -> str:
    """Build a self-contained ``.ovpn`` profile with inline CA/client cert/key."""
    peer = server[side]
    lines = [
        "client",
        "dev tun",
        "proto udp",
        *_remote_lines(endpoint, int(server["listen_port"])),
        "persist-key",
        "persist-tun",
        "remote-cert-tls server",
        "auth SHA256",
        "cipher AES-256-GCM",
        "data-ciphers AES-256-GCM:AES-128-GCM",
        "tls-version-min 1.2",
        "verb 3",
    ]
    for cidr in allowed_ips:
        try:
            network = ipaddress.ip_network(str(cidr), strict=False)
        except ValueError:
            continue
        if network.version == 4:
            lines.append(f"route {network.network_address} {network.netmask}")
    lines.extend(
        [
            "<ca>",
            str(server["ca_cert"]).strip(),
            "</ca>",
            "<cert>",
            str(peer["cert"]).strip(),
            "</cert>",
            "<key>",
            str(peer["key"]).strip(),
            "</key>",
        ]
    )
    return "\n".join(lines) + "\n"
