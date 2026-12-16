"""WireGuard key generation and config building for bring-your-own-machine entry.

A ``vpn_gateway`` asset runs the WireGuard server: red peers land on one overlay
subnet and are routed into the scenario's red entry VLAN, blue peers on another
and routed into the blue entry VLAN. Keys are Curve25519 (X25519), generated here
with ``cryptography`` and base64-encoded the way WireGuard expects.

The runner seeds the server config onto the ``vpn_gateway``; per-peer configs are
handed out to participants in the player flow (a later step).
"""

from __future__ import annotations

import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

WG_LISTEN_PORT = 51820
# Per-side overlay subnets. The server owns .1 on each; the first peer is .2.
WG_RED_NET = "10.200.10.0/24"
WG_BLUE_NET = "10.200.20.0/24"
WG_RED_SERVER_IP = "10.200.10.1"
WG_BLUE_SERVER_IP = "10.200.20.1"
WG_RED_PEER_IP = "10.200.10.2"
WG_BLUE_PEER_IP = "10.200.20.2"


def generate_keypair() -> tuple[str, str]:
    """Return ``(private_key, public_key)`` as WireGuard base64 strings."""
    priv = X25519PrivateKey.generate()
    priv_b64 = base64.b64encode(
        priv.private_bytes(
            serialization.Encoding.Raw,
            serialization.PrivateFormat.Raw,
            serialization.NoEncryption(),
        )
    ).decode("ascii")
    pub_b64 = base64.b64encode(
        priv.public_key().public_bytes(
            serialization.Encoding.Raw,
            serialization.PublicFormat.Raw,
        )
    ).decode("ascii")
    return priv_b64, pub_b64


def generate_run_wireguard() -> dict:
    """One server keypair plus one red and one blue peer keypair.

    Returned as a dict the runner stores per run (see
    ``RunnerBase._wireguard_secrets``) so the seed and the later
    participant-issuance step agree on the same keys.
    """
    server_private, server_public = generate_keypair()
    red_private, red_public = generate_keypair()
    blue_private, blue_public = generate_keypair()
    return {
        "server_private": server_private,
        "server_public": server_public,
        "listen_port": WG_LISTEN_PORT,
        "red": {"private": red_private, "public": red_public, "ip": WG_RED_PEER_IP},
        "blue": {"private": blue_private, "public": blue_public, "ip": WG_BLUE_PEER_IP},
    }


def build_server_config(wg: dict) -> str:
    """Build ``/etc/wireguard/wg0.conf`` for a dual-side vpn_gateway."""
    return (
        "[Interface]\n"
        f"Address = {WG_RED_SERVER_IP}/24,{WG_BLUE_SERVER_IP}/24\n"
        f"ListenPort = {wg['listen_port']}\n"
        f"PrivateKey = {wg['server_private']}\n"
        "\n"
        "[Peer]\n"
        "# red\n"
        f"PublicKey = {wg['red']['public']}\n"
        f"AllowedIPs = {wg['red']['ip']}/32\n"
        "\n"
        "[Peer]\n"
        "# blue\n"
        f"PublicKey = {wg['blue']['public']}\n"
        f"AllowedIPs = {wg['blue']['ip']}/32\n"
    )


def vpn_gateway_files_and_commands(wg: dict) -> tuple[dict[str, str], list[str]]:
    """The files + runcmd the runner seeds onto a vpn_gateway asset.

    Masquerades both overlay subnets so peers can reach the drill VLANs without
    the VLAN hosts needing a route back to the overlay. Per-side ACLs (red ->
    entry VLAN only, blue -> entry VLAN + routes) are layered on in a later step.
    """
    files = {"/etc/wireguard/wg0.conf": build_server_config(wg)}
    commands = [
        "sysctl -w net.ipv4.ip_forward=1",
        "systemctl enable wg-quick@wg0 || true",
        "wg-quick up wg0 || true",
        f"iptables -t nat -A POSTROUTING -s {WG_RED_NET} -j MASQUERADE || true",
        f"iptables -t nat -A POSTROUTING -s {WG_BLUE_NET} -j MASQUERADE || true",
    ]
    return files, commands


def resolve_entry_cidrs(entry: dict, networks: list) -> tuple[list[str], list[str]]:
    """Resolve each side's ``routes`` (network names) to their CIDRs.

    Reads the scenario ``entry`` block: ``entry.red.routes`` and
    ``entry.blue.routes`` are lists of network names from ``spec.networks``.
    """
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
    red_cidrs: list[str], blue_cidrs: list[str], *, interface: str = "wg0"
) -> list[str]:
    """iptables FORWARD rules: each overlay may only reach its own routes.

    Red peers reach only the red routes; blue peers reach only the blue routes;
    any other overlay traffic is dropped. Layered on top of the masquerade rules
    so each side is isolated from the other's entry VLAN.
    """
    rules = [
        f"iptables -A FORWARD -i {interface} -s {WG_RED_NET} -d {cidr} -j ACCEPT"
        for cidr in red_cidrs
    ]
    rules += [
        f"iptables -A FORWARD -i {interface} -s {WG_BLUE_NET} -d {cidr} -j ACCEPT"
        for cidr in blue_cidrs
    ]
    rules.append(f"iptables -A FORWARD -i {interface} -s 10.200.0.0/16 -j DROP")
    return rules


def build_peer_config(
    *,
    side: str,
    wg: dict,
    allowed_ips: list[str],
    endpoint: str = "",
) -> str:
    """Build a participant's WireGuard client ``.conf`` for ``side``.

    ``allowed_ips`` are the CIDRs routed through the tunnel (the side's entry
    routes), so a player's own machine only reaches their side of the range.
    ``endpoint`` is the vpn_gateway's host:port as reachable by players.
    """
    peer = wg[side]
    lines = [
        "[Interface]",
        f"PrivateKey = {peer['private']}",
        f"Address = {peer['ip']}/32",
        "",
        "[Peer]",
        f"PublicKey = {wg['server_public']}",
        f"AllowedIPs = {', '.join(allowed_ips)}",
    ]
    if endpoint:
        lines.append(f"Endpoint = {endpoint}")
    return "\n".join(lines) + "\n"
