#!/usr/bin/env python3
"""Provision the Debian control VM that hosts the OxBlood portal inside PVE.

Run inside the API container (via scripts/pve_setup.sh control ...):
    python /workdir/tools/pve_control.py setup
    python /workdir/tools/pve_control.py status
    python /workdir/tools/pve_control.py down --yes

The VM is cloned from ``tpl-debian-base``, gets a static address on the
management bridge, installs Docker CE + Compose, clones the repository, writes
``/opt/oxblood/deploy/.env`` from the local env file (secrets stay on the VM),
and brings up the compose stack. Templates and range baselines are untouched.
"""

from __future__ import annotations

import argparse
import base64
import ipaddress
import os
import re
import shlex
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
API_PATH = ROOT / "apps" / "api"
if API_PATH.is_dir():
    sys.path.insert(0, str(API_PATH))

from app.services import proxmox as proxmox_svc  # noqa: E402
from app.services import pve_setup  # noqa: E402

DEFAULT_IP = os.environ.get("OXBLOOD_CONTROL_IP", "192.168.0.121")
DEFAULT_GATEWAY = os.environ.get("OXBLOOD_CONTROL_GATEWAY", "192.168.0.1")
DEFAULT_DNS = os.environ.get("OXBLOOD_CONTROL_DNS", "1.1.1.1")
DEFAULT_BRIDGE = os.environ.get("OXBLOOD_CONTROL_BRIDGE", "vmbr0")
DEFAULT_NAME = os.environ.get("OXBLOOD_CONTROL_NAME", "oxblood-control")
DEFAULT_VMID = int(os.environ.get("OXBLOOD_CONTROL_VMID", "130"))
DEFAULT_TEMPLATE = os.environ.get("OXBLOOD_CONTROL_TEMPLATE", "tpl-debian-base")
DEFAULT_REPO_URL = os.environ.get(
    "OXBLOOD_CONTROL_REPO_URL", "https://github.com/aimansam/oxblood.git"
)
DEFAULT_REPO_REF = os.environ.get("OXBLOOD_CONTROL_REPO_REF", "main")
DEFAULT_IMAGE = os.environ.get("OXBLOOD_CONTROL_IMAGE", "ghcr.io/aimansam/oxblood")
DEFAULT_IMAGE_TAG = os.environ.get("OXBLOOD_CONTROL_IMAGE_TAG", "latest")
DEFAULT_ENV_FILE = Path(os.environ.get("OXBLOOD_CONTROL_ENV_FILE", "/workdir/deploy/.env"))
REQUIRED_ENV = ("POSTGRES_PASSWORD", "OXBLOOD_TOKEN_SECRET")
CONTROL_ENV_OVERRIDES = {
    "OXBLOOD_SCENARIOS_DIR": "/app/scenarios",  # the ones in the image
    "OXBLOOD_SYNC_ON_STARTUP": "true",
    "OXBLOOD_REPO_ROOT": "..",
    # The control VM runs real exercises, whatever the developer's own .env says.
    "OXBLOOD_DEV_SCENARIOS": "false",
}


def _env_value(text: str, key: str) -> str | None:
    for line in text.splitlines():
        if line.startswith(f"{key}="):
            value = line.split("=", 1)[1].strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
                value = value[1:-1]
            return value
    return None


def render_control_env(text: str, *, overrides: dict[str, str] | None = None) -> str:
    """Return deploy/.env text with control-VM paths and validation applied."""
    values = dict(CONTROL_ENV_OVERRIDES)
    if overrides:
        values.update(overrides)
    lines = text.splitlines()
    seen: set[str] = set()
    rendered: list[str] = []
    for line in lines:
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", line)
        if match and match.group(1) in values:
            key = match.group(1)
            rendered.append(f"{key}={values[key]}")
            seen.add(key)
        else:
            rendered.append(line)
    for key, value in values.items():
        if key not in seen:
            rendered.append(f"{key}={value}")
    rendered_text = "\n".join(rendered).rstrip("\n") + "\n"
    for key in REQUIRED_ENV:
        if not (_env_value(rendered_text, key) or "").strip():
            raise ValueError(
                f"deploy/.env must define a non-empty {key} before creating the control VM"
            )
    return rendered_text


def _parse_ip(ip: str) -> tuple[str, int]:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError as exc:
        raise ValueError(f"invalid IPv4 address: {ip}") from exc
    if addr.version != 4:
        raise ValueError(f"only IPv4 is supported for the control VM: {ip}")
    return str(addr), 24


def _find_vm(client: Any, name: str) -> dict[str, Any] | None:
    resources = client.cluster.resources.get(type="vm") or []
    for item in resources:
        if str(item.get("name") or "") == name and not item.get("template"):
            return item
    return None


def _find_control_vm(client: Any, name: str) -> dict[str, Any] | None:
    return _find_vm(client, name)


def _resolve_node(client: Any) -> str:
    node = proxmox_svc.get_configured_node()
    if node:
        return node
    online = [
        str(item.get("node"))
        for item in (client.nodes.get() or [])
        if str(item.get("status") or "") == "online" and item.get("node")
    ]
    if len(online) == 1:
        return online[0]
    raise RuntimeError("cannot determine PVE node; set PROXMOX_NODE")


def _pick_vmid(client: Any, requested: int | None) -> int:
    used = {
        int(item.get("vmid"))
        for item in (client.cluster.resources.get(type="vm") or [])
        if item.get("vmid") is not None
    }
    if requested is not None:
        if requested in used:
            raise RuntimeError(f"VMID {requested} is already in use")
        return requested
    for candidate in range(DEFAULT_VMID, DEFAULT_VMID + 50):
        if candidate not in used:
            return candidate
    return int(client.cluster.nextid.get())


def _delete_vm(client: Any, node: str, vmid: int) -> None:
    current = client.nodes(node).qemu(vmid).status.current.get() or {}
    if str(current.get("status") or "") == "running":
        try:
            pve_setup._wait_task(client, node, client.nodes(node).qemu(vmid).status.stop.post())
        except Exception:  # noqa: BLE001
            pass
        pve_setup._wait_vm_status(client, node, vmid, "stopped", timeout_s=60.0)
    pve_setup._wait_task(client, node, client.nodes(node).qemu(vmid).delete())


def _wait_qga(client: Any, node: str, vmid: int, *, timeout_s: float = 240.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            ready, _code, _out, _err = pve_setup._qga_try_exec(
                client, node, vmid, ["/bin/sh", "-c", "echo ready"], timeout_s=15.0
            )
            if ready:
                return
        except Exception as exc:  # noqa: BLE001
            if "guest agent is not running" not in str(exc).lower():
                current = client.nodes(node).qemu(vmid).status.current.get() or {}
                if str(current.get("status") or "") != "running":
                    raise RuntimeError(f"control VM {vmid} stopped before guest agent was ready")
        time.sleep(3.0)
    raise TimeoutError(f"guest agent did not become ready on VM {vmid}")


def _qga_write_file(
    client: Any, node: str, vmid: int, path: str, content: str, *, mode: str = "600"
) -> None:
    encoded = base64.b64encode(content.encode("utf-8")).decode("ascii")
    chunks = [encoded[i : i + 4000] for i in range(0, len(encoded), 4000)] or [""]
    parent = str(Path(path).parent)
    first = (
        f"mkdir -p {shlex.quote(parent)} && : > {shlex.quote(path)} && "
        f"printf '%s' '{chunks[0]}' | base64 -d >> {shlex.quote(path)}"
    )
    steps = [first] + [
        f"printf '%s' '{chunk}' | base64 -d >> {shlex.quote(path)}" for chunk in chunks[1:]
    ]
    steps.append(f"chmod {shlex.quote(mode)} {shlex.quote(path)}")
    for step in steps:
        ready, code, out, err = pve_setup._qga_try_exec(
            client, node, vmid, ["/bin/sh", "-c", step], timeout_s=60.0
        )
        if not ready or code != 0:
            raise RuntimeError(
                f"failed to write {path} on VM {vmid} (rc={code}): {(err or out).strip()}"
            )


def _grow_root(client: Any, node: str, vmid: int, disk_gb: int) -> None:
    min_disk_bytes = max(0, (disk_gb - 1) * 1024**3)
    min_root_kb = int(disk_gb * 1024**2 * 0.9)
    script = (
        "set -u\n"
        "rootdev=$(findmnt -n -o SOURCE /) || exit 2\n"
        'disk="/dev/$(lsblk -no PKNAME "$rootdev" | head -n1)" || exit 2\n'
        'partnum=$(cat "/sys/class/block/$(basename "$rootdev")/partition") || exit 2\n'
        "for i in $(seq 1 20); do\n"
        f'  [ "$(blockdev --getsize64 "$disk")" -ge {min_disk_bytes} ] && break\n'
        "  sleep 1\n"
        "done\n"
        'growpart "$disk" "$partnum"; grc=$?\n'
        '[ "$grc" -le 1 ] || exit "$grc"\n'
        'resize2fs "$rootdev" || exit $?\n'
        "total_kb=$(df -Pk / | awk 'NR==2 {print $2}')\n"
        f'[ "$total_kb" -ge {min_root_kb} ] || {{ echo "root fs too small: $total_kb KiB"; exit 7; }}\n'
        'echo "root fs ${total_kb} KiB"\n'
    )
    ready, code, out, err = pve_setup._qga_try_exec(
        client, node, vmid, ["/bin/sh", "-c", script], timeout_s=120.0
    )
    if not ready or code != 0:
        raise RuntimeError(
            f"root filesystem grow failed on VM {vmid} (rc={code}): {(err or out).strip()}"
        )


def _bootstrap_script(repo_url: str, repo_ref: str) -> str:
    return f"""#!/bin/sh
set -eu
export DEBIAN_FRONTEND=noninteractive
for i in $(seq 1 60); do
  if getent hosts github.com >/dev/null 2>&1 && getent hosts download.docker.com >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
apt-get update
apt-get install -y --no-install-recommends ca-certificates curl gnupg git openssh-client
install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/debian/gpg -o /etc/apt/keyrings/docker.asc
chmod a+r /etc/apt/keyrings/docker.asc
. /etc/os-release
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/debian ${{VERSION_CODENAME}} stable" > /etc/apt/sources.list.d/docker.list
apt-get update
apt-get install -y --no-install-recommends docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
systemctl enable --now docker
if [ -d /opt/oxblood/.git ]; then
  cd /opt/oxblood
  git fetch --depth 1 origin {shlex.quote(repo_ref)}
  git checkout -f FETCH_HEAD
else
  git clone --depth 1 --branch {shlex.quote(repo_ref)} {shlex.quote(repo_url)} /opt/oxblood
fi
"""


def _compose_start_script() -> str:
    """Pull the published API image, falling back to a local build if pull fails."""
    compose = "docker compose -f deploy/docker-compose.yml"
    return (
        "cd /opt/oxblood && "
        f"if {compose} pull api; then "
        f"{compose} up -d --no-build --wait --wait-timeout 240; "
        "else "
        "echo 'warning: image pull failed; building locally' >&2 && "
        f"{compose} up -d --build --wait --wait-timeout 240; "
        "fi"
    )


def _http_ready(ip: str, *, timeout: float = 5.0) -> tuple[bool, str]:
    url = f"http://{ip}:5000/readyz"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            body = response.read(200).decode("utf-8", "replace").strip()
            return response.status == 200, f"{response.status} {body}"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def _wait_http(ip: str, *, timeout_s: float = 180.0) -> tuple[bool, str]:
    deadline = time.monotonic() + timeout_s
    last = ""
    while time.monotonic() < deadline:
        ok, last = _http_ready(ip)
        if ok:
            return True, last
        time.sleep(3.0)
    return False, last


def _status(args: argparse.Namespace) -> int:
    client = proxmox_svc.get_proxmox_client()
    vm = _find_control_vm(client, args.name)
    if not vm:
        print(f"control VM '{args.name}': not found")
        return 1
    vmid = int(vm["vmid"])
    node = str(vm.get("node") or _resolve_node(client))
    status = str(vm.get("status") or "unknown")
    ip = args.ip
    print(f"control VM '{args.name}': vmid={vmid} node={node} status={status} ip={ip}")
    ok, detail = _http_ready(ip)
    print(f"portal http://{ip}:5000/readyz: {'PASS' if ok else 'WARN'} ({detail})")
    return 0 if status == "running" else 2


def _down(args: argparse.Namespace) -> int:
    client = proxmox_svc.get_proxmox_client()
    vm = _find_control_vm(client, args.name)
    if not vm:
        print(f"control VM '{args.name}': not found")
        return 0
    if not args.yes:
        print(
            "error: refusing to delete the control VM without --yes (its PostgreSQL data is lost)"
        )
        return 2
    vmid = int(vm["vmid"])
    node = str(vm.get("node") or _resolve_node(client))
    _delete_vm(client, node, vmid)
    print(f"deleted control VM '{args.name}' (vmid={vmid})")
    return 0


def _setup(args: argparse.Namespace) -> int:
    try:
        ip, prefix = _parse_ip(args.ip)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    env_path = Path(args.env_file)
    if not env_path.is_file():
        print(f"error: env file not found: {env_path}", file=sys.stderr)
        return 2
    try:
        rendered_env = render_control_env(
            env_path.read_text(encoding="utf-8"),
            overrides={"OXBLOOD_API_IMAGE": args.image, "OXBLOOD_API_TAG": args.image_tag},
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    client = proxmox_svc.get_proxmox_client()
    node = _resolve_node(client)
    template_vmid = pve_setup._find_template(client, args.template)
    if template_vmid is None:
        print(
            f"error: template {args.template!r} not found; run scripts/pve_setup.sh bake first",
            file=sys.stderr,
        )
        return 2

    existing = _find_control_vm(client, args.name)
    if existing:
        vmid = int(existing["vmid"])
        if not args.recreate:
            print(
                f"control VM '{args.name}' already exists (vmid={vmid}); use status or --recreate"
            )
            return _status(args)
        print(f"recreating control VM '{args.name}' (deleting vmid={vmid})")
        _delete_vm(client, node, vmid)

    vmid = _pick_vmid(client, args.vmid)
    template_config = client.nodes(node).qemu(template_vmid).config.get() or {}
    template_disk = str(template_config.get("scsi0") or "")
    disk_storage = template_disk.split(":", 1)[0] if ":" in template_disk else "local-lvm"

    print(
        f"[..] cloning {args.template} (vmid={template_vmid}) -> control VM "
        f"'{args.name}' (vmid={vmid}) on {node}"
    )
    clone_result = (
        client.nodes(node)
        .qemu(template_vmid)
        .clone.post(
            newid=vmid,
            name=args.name,
            full=1,
            storage=disk_storage,
        )
    )
    pve_setup._wait_task(client, node, clone_result, timeout_s=900.0)
    pve_setup._wait_vm_unlocked(client, node, vmid, timeout_s=120.0)

    net0 = str(template_config.get("net0") or f"virtio,bridge={args.bridge}")
    net0 = re.sub(r"bridge=[^,]+", f"bridge={args.bridge}", net0)
    config = {
        "name": args.name,
        "cores": int(args.cores),
        "memory": int(args.memory_mb),
        "agent": 1,
        "onboot": 1,
        "net0": net0,
        "ipconfig0": f"ip={ip}/{prefix},gw={args.gateway}",
        "nameserver": args.dns,
        "ciuser": "debian",
        "ciupgrade": 0,
        "tags": "oxblood-control",
    }
    pve_setup._wait_task(client, node, client.nodes(node).qemu(vmid).config.post(**config))
    pve_setup._wait_vm_unlocked(client, node, vmid, timeout_s=120.0)
    print("[..] starting control VM")
    pve_setup._wait_task(client, node, client.nodes(node).qemu(vmid).status.start.post())
    _wait_qga(client, node, vmid)
    # Resize only after first boot. Resizing the cloned disk before boot can
    # trigger intermittent kernel panics on the Debian cloud image (the bake
    # path avoids pre-boot resize for the same reason).
    if int(args.disk_gb) > 0:
        print(f"[..] growing disk to {int(args.disk_gb)} GiB")
        try:
            pve_setup._wait_task(
                client,
                node,
                client.nodes(node)
                .qemu(vmid)
                .resize.put(disk="scsi0", size=f"{int(args.disk_gb)}G"),
                timeout_s=300.0,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] disk resize skipped: {exc}")
        pve_setup._wait_vm_unlocked(client, node, vmid, timeout_s=120.0)
        time.sleep(2.0)
    print("[..] growing root filesystem")
    _grow_root(client, node, vmid, int(args.disk_gb))

    print("[..] installing Docker + cloning repository inside control VM")
    bootstrap_path = "/tmp/oxblood-control-bootstrap.sh"
    _qga_write_file(
        client,
        node,
        vmid,
        bootstrap_path,
        _bootstrap_script(args.repo_url, args.repo_ref),
        mode="700",
    )
    ready, code, out, err = pve_setup._qga_try_exec(
        client,
        node,
        vmid,
        ["/bin/sh", bootstrap_path],
        timeout_s=1200.0,
    )
    if not ready or code != 0:
        print(
            f"error: control VM bootstrap failed (rc={code}): {(err or out)[-2000:]}",
            file=sys.stderr,
        )
        return 1

    print("[..] writing control VM environment file")
    _qga_write_file(
        client,
        node,
        vmid,
        "/opt/oxblood/deploy/.env",
        rendered_env,
        mode="600",
    )

    print("[..] pulling and starting portal compose stack (may take several minutes)")
    compose_script = _compose_start_script()
    ready, code, out, err = pve_setup._qga_try_exec(
        client,
        node,
        vmid,
        ["/bin/sh", "-c", compose_script],
        timeout_s=1800.0,
    )
    if not ready or code != 0:
        print(
            f"error: portal compose startup failed (rc={code}): {(err or out)[-2000:]}",
            file=sys.stderr,
        )
        return 1

    print("[..] waiting for portal readiness")
    ok, detail = _wait_http(ip, timeout_s=180.0)
    if not ok:
        print(f"[WARN] portal is not ready yet: {detail}")
    else:
        print("[..] turning on updates from the web UI and nightly backups")
        ready, code, out, err = pve_setup._qga_try_exec(
            client, node, vmid, ["/opt/oxblood/scripts/update.sh", "--setup"], timeout_s=300.0
        )
        if not ready or code != 0:
            print(
                f"[WARN] not turned on (rc={code}): {(err or out)[-500:]}\n"
                "       Run /opt/oxblood/scripts/update.sh --setup on the control VM."
            )
    print(f"Control VM ready: vmid={vmid} ip={ip}")
    print(f"Portal: http://{ip}:5000/app/")
    print(
        f"Next for the local AP: ./scripts/pve_setup.sh ap setup --portal-ip {ip} "
        "(OpenVPN endpoint stays 192.168.50.1:1194)."
    )
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="OxBlood Debian control VM provisioning")
    parser.add_argument("command", choices=["setup", "status", "down"])
    parser.add_argument("--name", default=DEFAULT_NAME)
    parser.add_argument("--vmid", type=int, default=None)
    parser.add_argument("--template", default=DEFAULT_TEMPLATE)
    parser.add_argument("--ip", default=DEFAULT_IP)
    parser.add_argument("--gateway", default=DEFAULT_GATEWAY)
    parser.add_argument("--dns", default=DEFAULT_DNS)
    parser.add_argument("--bridge", default=DEFAULT_BRIDGE)
    parser.add_argument("--cores", type=int, default=2)
    parser.add_argument("--memory-mb", type=int, default=4096)
    parser.add_argument("--disk-gb", type=int, default=40)
    parser.add_argument("--repo-url", default=DEFAULT_REPO_URL)
    parser.add_argument("--repo-ref", default=DEFAULT_REPO_REF)
    parser.add_argument("--image", default=DEFAULT_IMAGE)
    parser.add_argument("--image-tag", default=DEFAULT_IMAGE_TAG)
    parser.add_argument("--env-file", default=str(DEFAULT_ENV_FILE))
    parser.add_argument("--recreate", action="store_true")
    parser.add_argument("--yes", action="store_true", help="required for down")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "status":
        return _status(args)
    if args.command == "down":
        return _down(args)
    return _setup(args)


if __name__ == "__main__":
    raise SystemExit(main())
