"""Per-asset spawn, guest seeding and network attachment for the run orchestrator."""

from __future__ import annotations

import ipaddress
import logging
import secrets
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models
from app.db.models import AssetStatus, AuditAction
from app.runners import blue_accounts
from app.runners.adapter import CloneSpec, SeedSpec
from app.runners.bank_web import (
    BANK_WEB_SEED_TIMEOUT,
    build_bank_web_seed,
    is_bank_web_machine,
)
from app.runners.dmz_web import (
    DMZ_WEB_SEED_TIMEOUT,
    build_dmz_web_seed,
    is_dmz_web_template,
)
from app.runners.flag_files import LINUX_FLAG_DIR, is_windows_template, windows_flag_commands
from app.runners.guest_clock import windows_clock_commands
from app.runners.openvpn import (
    build_openvpn_gateway_files_and_commands,
    generate_run_openvpn,
    routed_networks,
)
from app.runners.runner_base import (
    RunnerBase,
    RunnerError,
    _static_ip_configs,
    _vm_name,
)
from app.services.vm_owner import load_mark

log = logging.getLogger("app.runners.runner")

# ---------------------------------------------------------------------------
# Attack-chain service payloads seeded at drill start.
# Each constant is a file body written via the guest agent.  The services must
# already be installed on the respective templates; the runner only drops
# config / code and starts them.
# ---------------------------------------------------------------------------

# DMZ gateway: a "DevOps admin dashboard" Flask app with three intentional
# weaknesses: (1) API key embedded in an HTML comment, (2) unauthenticated
# /api/exec command-execution endpoint, (3) domain credentials exposed in
# /api/config.  Running as root lets it read the root-only flag file.
_DMZ_WEBAPP = """\
from flask import Flask, request, jsonify
import subprocess

app = Flask(__name__)
_KEY = __DMZ_API_KEY__
_FLAG_PATH = __DMZ_FLAG_PATH__
_DB_HOST = __DMZ_DB_HOST__
_DB_USER = __DMZ_DB_USER__
_DB_PASS = __DMZ_DB_PASS__


def _auth():
    return request.headers.get("X-API-Key") == _KEY


@app.route("/")
def index():
    return (
        "<!DOCTYPE html><html><head><title>DMZ Operations Dashboard</title></head><body>"
        "<h1>Operations Dashboard</h1><p>Status: operational</p>"
        f"<!-- API key: {_KEY} -->"
        "</body></html>"
    )


@app.route("/api/status/flag")
def flag():
    if not _auth():
        return jsonify({"error": "unauthorized"}), 401
    try:
        with open(_FLAG_PATH) as fh:
            return jsonify({"flag": fh.read().strip()})
    except FileNotFoundError:
        return jsonify({"flag": "not_seeded"}), 503


@app.route("/api/config")
def config():
    if not _auth():
        return jsonify({"error": "unauthorized"}), 401
    return jsonify(
        {"db_host": _DB_HOST, "db_user": _DB_USER, "db_pass": _DB_PASS, "env": "production"}
    )


@app.route("/api/exec", methods=["POST"])
def exec_cmd():
    if not _auth():
        return jsonify({"error": "unauthorized"}), 401
    cmd = (request.get_json(silent=True) or {}).get("cmd", "")
    if not cmd:
        return jsonify({"error": "missing cmd"}), 400
    try:
        out = subprocess.check_output(cmd, shell=True, stderr=subprocess.STDOUT, timeout=15)
        return jsonify({"output": out.decode(errors="replace")})
    except subprocess.CalledProcessError as exc:
        return jsonify({"output": exc.output.decode(errors="replace"), "exit_code": exc.returncode})
    except subprocess.TimeoutExpired:
        return jsonify({"error": "timeout"}), 504


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=80)
"""


def render_dmz_webapp(
    *,
    api_key: str = "oxblood-admin-2024",
    flag_id: str = "red-dmz-foothold",
    db_host: str = "dc01.oxblood.lab",
    db_user: str = "svc_app",
    db_pass: str = "AppSvc@2024!",
) -> str:
    """Render the DMZ Flask app with scenario-specific seed values."""
    return (
        _DMZ_WEBAPP.replace("__DMZ_API_KEY__", repr(api_key))
        .replace("__DMZ_FLAG_PATH__", repr(f"/opt/oxblood/flags/{flag_id}.txt"))
        .replace("__DMZ_DB_HOST__", repr(db_host))
        .replace("__DMZ_DB_USER__", repr(db_user))
        .replace("__DMZ_DB_PASS__", repr(db_pass))
    )


_DMZ_WEBAPP_UNIT = """\
[Unit]
Description=Oxblood DMZ Operations Dashboard
After=network.target

[Service]
ExecStart=/usr/bin/python3 /opt/oxblood-webapp/app.py
Restart=on-failure
User=root
WorkingDirectory=/opt/oxblood-webapp

[Install]
WantedBy=multi-user.target
"""

# File server: Samba share with force user=root + guest ok on the flags path.
# Any host that can reach port 445 can list and retrieve flag files without
# credentials — a classic "readable root-owned share" misconfiguration.
_FILE_SERVER_SMB_CONF = """\
[global]
    workgroup = __SMB_WORKGROUP__
    server string = __SMB_SERVER_STRING__
    security = user
    map to guest = Bad User
    log file = /var/log/samba/log.%m
    max log size = 50

[__SMB_SHARE__]
    path = /opt/oxblood/flags
    comment = __SMB_SHARE_COMMENT__
    read only = yes
    guest ok = yes
    force user = root
    force group = root
    browseable = yes
"""


def render_file_server_smb_conf(
    *,
    workgroup: str = "OXBLOOD",
    share_name: str = "CompanyFiles",
    share_comment: str = "Company file archive",
    server_string: str = "Enterprise File Server",
) -> str:
    """Render the Samba config with scenario-specific share names."""
    return (
        _FILE_SERVER_SMB_CONF.replace("__SMB_WORKGROUP__", workgroup)
        .replace("__SMB_SERVER_STRING__", server_string)
        .replace("__SMB_SHARE__", share_name)
        .replace("__SMB_SHARE_COMMENT__", share_comment)
    )


# Backup server: rsyncd with an unauthenticated read-only module that serves
# the flags directory.  Running the daemon as root lets it read root-owned
# files.  No auth users are configured, so the module is world-accessible.
_BACKUP_SERVER_RSYNCD_CONF = """\
pid file = /var/run/rsyncd.pid
log file = /var/log/rsyncd.log
use chroot = yes
uid = root
gid = root

[__RSYNC_MODULE__]
    path = /opt/oxblood/flags
    comment = __RSYNC_COMMENT__
    read only = yes
    list = yes
"""


def render_backup_rsyncd_conf(
    *,
    module: str = "archives",
    comment: str = "Backup Archives",
) -> str:
    """Render the rsyncd config with scenario-specific module names."""
    return _BACKUP_SERVER_RSYNCD_CONF.replace("__RSYNC_MODULE__", module).replace(
        "__RSYNC_COMMENT__", comment
    )


# ---------------------------------------------------------------------------


class AssetSeedingMixin(RunnerBase):
    """Per-asset spawn, guest seeding and network attachment for the run orchestrator."""

    async def _spawn_asset(
        self,
        session: AsyncSession,
        asset: models.Asset,
        asset_spec: dict,
        node: str,
        actor: str | None = None,
    ) -> None:
        log.info(
            "runner.spawn_asset_start role=%s template=%s run_id=%s",
            asset.role,
            asset.template,
            asset.run_id,
        )

        async with self._pve_lifecycle_section("clone", run_id=asset.run_id, role=asset.role):
            template_vmid = await self._adapter.find_template(asset.template)
            if template_vmid is None:
                raise RunnerError(
                    f"template {asset.template!r} not found on PVE (role={asset.role!r})"
                )
            log.info(
                "runner.template_found role=%s template_vmid=%s",
                asset.role,
                template_vmid,
            )

            new_vmid = await self._adapter.allocate_vmid()
            log.info("runner.vmid_allocated role=%s new_vmid=%s", asset.role, new_vmid)

            resources = asset_spec.get("resources") or {}
            provisioning = (getattr(asset, "_oxblood_scenario_spec", {}) or {}).get(
                "provisioning", {}
            ) or {}
            linked_clone = provisioning.get("mode") == "linked_clone"
            # PVE 9 enforces strict DNS-1123 names on the clone VMID; underscores
            # in the role (e.g. ``drill_vm``) violate that. We strip them from
            # Keep the stable role in the DB while using the short name in PVE.
            role = asset.role
            sanitized_role = _vm_name(asset_spec, role) or role.replace("_", "")
            clone = CloneSpec(
                source_vmid=template_vmid,
                new_vmid=new_vmid,
                node=node,
                name=f"oxblood-{asset.run_id}-{sanitized_role}",
                template_name=asset.template,
                cores=resources.get("cores"),
                sockets=resources.get("sockets"),
                ram_mb=resources.get("ram_mb"),
                disk_gb=resources.get("disk_gb"),
                ip_configs=_static_ip_configs(
                    asset_spec, getattr(asset, "_oxblood_scenario_spec", {}) or {}
                ),
                full_clone=not linked_clone,
                tags=(await load_mark(session),),
            )
            asset.status = AssetStatus.CLONING
            await session.flush()

            log.info("runner.cloning_vm role=%s new_vmid=%s", asset.role, new_vmid)
            result = await self._adapter.clone_vm(clone)
            asset.pve_vmid = result.vmid
            asset.pve_node = result.node
            asset.status = AssetStatus.BOOTING
            await session.flush()
            # Publish clone progress immediately. Provisioning can take
            # several minutes and the operator UI must not wait for the
            # entire run transaction to finish before seeing this VM.
            await session.commit()
            log.info("runner.clone_complete role=%s vmid=%s", asset.role, result.vmid)

        seed = self._build_seed_spec(
            asset=asset,
            asset_spec=asset_spec,
            scenario_spec=getattr(asset, "_oxblood_scenario_spec", {}) or {},
        )
        async with self._pve_lifecycle_section(
            "boot", run_id=asset.run_id, role=asset.role, vmid=result.vmid
        ):
            # F3 multi-VM scenarios: attach NICs before the first boot.
            # Cloud-init/Linux guests discover NICs during early boot; adding
            # scenario bridges after start can leave the guest without DHCP/IP
            # and makes the UI look like the VM failed to boot.
            await self._attach_asset_networks(
                asset=asset,
                asset_spec=asset_spec,
                bridges_by_name=asset._f3_bridges_by_name,  # type: ignore[attr-defined]
                node=node,
            )
            await session.flush()

            if seed is not None:
                log.info("runner.seeding_vm role=%s vmid=%s", asset.role, result.vmid)
                await self._adapter.seed_vm(result.vmid, result.node, seed)

            log.info("runner.starting_vm role=%s vmid=%s", asset.role, result.vmid)
            await self._adapter.start_vm(result.vmid, result.node)
            log.info("runner.vm_started role=%s vmid=%s", asset.role, result.vmid)

            if seed is not None:
                await self._adapter.apply_guest_seed(
                    result.vmid,
                    result.node,
                    seed,
                    timeout_seconds=seed.timeout_seconds,
                )

            windows_verify = (asset_spec.get("windows_setup") or {}).get("verify") or {}
            if windows_verify:
                await self._adapter.verify_windows_role(
                    result.vmid,
                    result.node,
                    expected_ip=str(windows_verify.get("ip") or ""),
                    domain=str(windows_verify.get("domain") or ""),
                    controller=str(windows_verify.get("controller") or "member"),
                )
                log.info(
                    "runner.windows_verified role=%s vmid=%s ip=%s domain=%s controller=%s",
                    asset.role,
                    result.vmid,
                    windows_verify.get("ip"),
                    windows_verify.get("domain"),
                    windows_verify.get("controller", "member"),
                )

            state = await self._adapter.get_vm_state(result.vmid, result.node)
            log.info(
                "runner.vm_state role=%s vmid=%s status=%s ip=%s",
                asset.role,
                result.vmid,
                state.status,
                state.ip,
            )

            asset.pve_ip = state.ip
            asset.status = AssetStatus.RUNNING if state.status == "running" else AssetStatus.STOPPED
            await session.flush()

        await self._audit(
            session,
            action=AuditAction.ASSET_SPAWNED,
            actor=actor,
            run_id=asset.run_id,
            asset_id=asset.id,
            details={
                "role": asset.role,
                "vmid": result.vmid,
                "ip": state.ip,
                "seeded": seed is not None,
                "seed_files": len((seed.files if seed else {}) or {}),
                "seed_commands": len((seed.runcmd if seed else []) or []),
            },
        )
        # Make the completed machine visible before the next asset starts.
        await session.commit()

    def _build_seed_spec(
        self,
        *,
        asset: models.Asset,
        asset_spec: dict,
        scenario_spec: dict,
    ) -> SeedSpec | None:
        template = str(asset_spec.get("template") or asset.template or "").lower()
        if str(asset_spec.get("network_mode") or "").lower() == "trunk" or "opnsense" in template:
            log.info(
                "runner.seed.skip_firewall_appliance role=%s template=%s",
                asset.role,
                asset_spec.get("template") or asset.template,
            )
            return None
        windows_setup = asset_spec.get("windows_setup") or {}
        if ("win" in template or "windows" in template) and not bool(
            asset_spec.get("cloudbase_init")
            or asset_spec.get("cloudinit")
            or windows_setup.get("commands")
            or windows_setup.get("phases")
        ):
            log.info(
                "runner.seed.skip_windows_template role=%s template=%s",
                asset.role,
                asset_spec.get("template") or asset.template,
            )
            return None

        role = str(asset.role or asset_spec.get("role") or "asset")
        base_role = str(asset_spec.get("role") or role)
        access = asset_spec.get("access") or {}
        if role.startswith("red") or base_role.startswith("red"):
            ciuser = str(access.get("user") or "red")
            cipassword = str(access.get("password") or "red-team")
        elif role.startswith("blue") or base_role.startswith("blue"):
            ciuser = str(access.get("user") or "blue")
            cipassword = str(access.get("password") or "blue-team")
        else:
            ciuser = str(access.get("user") or "oxblood")
            cipassword = str(access.get("password") or "oxblood")

        objectives = scenario_spec.get("objectives") or {}
        files: dict[str, str] = {
            "/opt/oxblood/role.txt": role + "\n",
            "/opt/oxblood/objectives-red.txt": "\n".join(objectives.get("red") or []) + "\n",
            "/opt/oxblood/objectives-blue.txt": "\n".join(objectives.get("blue") or []) + "\n",
        }

        raw_seed_cfg = scenario_spec.get("seed")
        if not isinstance(raw_seed_cfg, dict):
            raw_seed_cfg = {}
        bank_web_mode = is_bank_web_machine(base_role, template, scenario_spec)

        matched_flags = []
        for flag in scenario_spec.get("flags") or []:
            planted = str(flag.get("planted_on_role") or "")
            if planted and (
                planted == role or planted == base_role or role.startswith(planted + "_")
            ):
                matched_flags.append(flag)

        is_windows = is_windows_template(template)
        windows_flags: dict[str, str] = {}
        for flag in matched_flags:
            flag_id = str(flag.get("id") or "flag")
            if is_windows:
                windows_flags[flag_id] = str(flag.get("value") or "")
            elif not bank_web_mode:
                files[f"{LINUX_FLAG_DIR}/{flag_id}.txt"] = str(flag.get("value") or "") + "\n"

        # Compact ranges keep Blue-team evidence on the investigation
        # workstation instead of dedicating a separate log-aggregator VM.
        # The bundle is only written when Blue flags are intentionally
        # planted on that workstation, so other scenarios retain their
        # existing topology and evidence flow.
        if base_role in {"blue_workstation", "blue_analyst"} and any(
            str(flag.get("side") or "") == "blue" for flag in matched_flags
        ):
            files["/opt/oxblood/evidence/incident-timeline.log"] = (
                "2026-01-01T09:12:44Z public_vlan workstation RDP to entry_workstation (10.30.10.30)\n"
                "2026-01-01T09:21:03Z entry_workstation WinRM to dc01_vlan (dc_server)\n"
                "2026-01-01T09:33:17Z dc_server DCSync-equivalent request observed\n"
                "2026-01-01T09:41:52Z dc01_vlan WinRM to workstation_vlan file_server — ransom note created\n"
            )

        runcmd = [
            "mkdir -p /opt/oxblood/flags",
            "mkdir -p /opt/oxblood/evidence",
            "chmod 755 /opt/oxblood",
            "chmod 700 /opt/oxblood/flags /opt/oxblood/evidence",
            "sysctl --system || true"
            if base_role == "router_fw" and "opnsense" not in template
            else "true",
        ]
        domain_password = self._windows_setup_secrets.setdefault(
            asset.run_id, f"D1videLab-{secrets.token_urlsafe(18)}!"
        )

        def render_windows_command(command: object) -> str:
            return str(command).replace("{{domain_password}}", domain_password)

        windows_commands = [
            render_windows_command(command)
            for command in (windows_setup.get("commands") or [])
            if str(command).strip()
        ]
        windows_phases: list[dict] = []
        for phase in windows_setup.get("phases") or []:
            if not isinstance(phase, dict):
                continue
            phase_commands = [
                render_windows_command(command)
                for command in (phase.get("commands") or [])
                if str(command).strip()
            ]
            if phase_commands:
                windows_phases.append(
                    {
                        "name": str(phase.get("name") or f"phase-{len(windows_phases) + 1}"),
                        "commands": phase_commands,
                        "reboot": bool(phase.get("reboot")),
                        "timeout_seconds": int(phase.get("timeout_seconds") or 900),
                    }
                )
        if is_windows and (windows_phases or windows_commands):
            # First, before anything reads or writes a time: the guest starts hours off.
            if windows_phases:
                windows_phases.insert(
                    0,
                    {
                        "name": "clock",
                        "commands": windows_clock_commands(),
                        "reboot": False,
                        "timeout_seconds": 300,
                    },
                )
            else:
                windows_commands[:0] = windows_clock_commands()
        if windows_flags:
            # Last, after every other step. A guest with phases runs only its phases, so the flags
            # have to be one of them.
            flag_commands = windows_flag_commands(windows_flags)
            if windows_phases:
                windows_phases.append(
                    {
                        "name": "flags",
                        "commands": flag_commands,
                        "reboot": False,
                        "timeout_seconds": 300,
                    }
                )
            else:
                windows_commands.extend(flag_commands)

        log.info(
            "runner.seed.plan role=%s template=%s windows_commands=%s windows_phases=%s files=%s commands=%s",
            role,
            asset_spec.get("template") or asset.template,
            len(windows_commands),
            len(windows_phases),
            len(files),
            len(runcmd),
        )

        # Intermediate file-breach scenarios use the blue log aggregator as
        # the investigation trail. Forward local syslog over TCP when the
        # scenario declares that role so telemetry is real, not decorative.
        log_asset = next(
            (
                candidate
                for candidate in (scenario_spec.get("assets") or [])
                if str(candidate.get("role") or "") == "log_aggregator"
            ),
            None,
        )
        if log_asset and base_role != "log_aggregator":
            log_networks = log_asset.get("networks") or []
            scenario_networks = {
                str(net.get("name")): net
                for net in (scenario_spec.get("networks") or [])
                if isinstance(net, dict)
            }
            log_network = scenario_networks.get(str(log_networks[0])) if log_networks else None
            if log_network and log_network.get("cidr"):
                try:
                    log_hosts = list(
                        ipaddress.ip_network(str(log_network["cidr"]), strict=False).hosts()
                    )
                    if len(log_hosts) > 30:
                        files["/etc/rsyslog.d/30-oxblood-forward.conf"] = (
                            f"*.* @@{log_hosts[30]}:514\n"
                        )
                        runcmd.append("systemctl restart rsyslog || true")
                except (ValueError, TypeError):
                    log.warning("runner.telemetry.invalid_log_network role=%s", role)

        event_log_by_role = {
            "web_gateway": "/var/log/oxblood-web-events.log",
            "file_server": "/var/log/oxblood-file-events.log",
            "backup_server": "/var/log/oxblood-backup-events.log",
        }
        event_log = event_log_by_role.get(base_role)
        if event_log:
            files[event_log] = (
                f"oxblood scenario asset={base_role} event=seeded\n"
                f"oxblood scenario asset={base_role} event=ready\n"
            )
            runcmd.append(f"logger -t oxblood-{base_role} scenario_asset_ready || true")

        if "win" not in template:
            blue_files, blue_commands = blue_accounts.linux_seed(base_role, scenario_spec)
            files.update(blue_files)
            runcmd.extend(blue_commands)

        # BYOM entry: VPN01 runs the OpenVPN server. Red clients land on the
        # red overlay and route into the red entry VLAN; blue clients land on
        # the blue overlay and route into the blue entry VLAN. PKI is generated
        # once per run and kept on the runner so participant profiles can be
        # issued later.
        if base_role == "vpn_gateway" and "win" not in template:
            entry = scenario_spec.get("entry") or {}
            networks = scenario_spec.get("networks") or []
            ovpn = self._openvpn_secrets.setdefault(asset.run_id, generate_run_openvpn())
            ovpn_files, ovpn_commands = build_openvpn_gateway_files_and_commands(
                ovpn,
                entry=entry,
                networks=networks,
                routes=routed_networks(asset_spec, scenario_spec),
            )
            files.update(ovpn_files)
            runcmd.extend(ovpn_commands)

        # Attack-chain services: seed config/code and start the service.
        # Templates must have the packages pre-installed; commands are no-ops
        # (|| true) if a package is missing so other seeding still completes.
        def _seed_section(key: str) -> dict[str, Any]:
            value = raw_seed_cfg.get(key)
            return value if isinstance(value, dict) else {}

        dmz_seed = _seed_section("dmz")
        bank_seed = _seed_section("bank_web")
        file_seed = _seed_section("file_server")
        backup_seed = _seed_section("backup_server")

        dmz_web_mode = (
            base_role == "dmz_gateway" and is_dmz_web_template(template) and not bank_web_mode
        )
        if (
            base_role == "dmz_gateway"
            and "win" not in template
            and not dmz_web_mode
            and not bank_web_mode
        ):
            dmz_flag_id = (
                next(
                    (
                        str(flag.get("id"))
                        for flag in matched_flags
                        if str(flag.get("side") or "red") == "red" and flag.get("id")
                    ),
                    "",
                )
                or "red-dmz-foothold"
            )
            files["/opt/oxblood-webapp/app.py"] = render_dmz_webapp(
                api_key=str(dmz_seed.get("api_key") or "oxblood-admin-2024"),
                flag_id=dmz_flag_id,
                db_host=str(dmz_seed.get("db_host") or "dc01.oxblood.lab"),
                db_user=str(dmz_seed.get("db_user") or "svc_app"),
                db_pass=str(dmz_seed.get("db_pass") or "AppSvc@2024!"),
            )
            files["/etc/systemd/system/oxblood-webapp.service"] = _DMZ_WEBAPP_UNIT
            runcmd.extend(
                [
                    "mkdir -p /opt/oxblood-webapp",
                    "systemctl daemon-reload",
                    "systemctl enable oxblood-webapp || true",
                    "systemctl restart oxblood-webapp || true",
                ]
            )

        seed_timeout: int | None = None
        if bank_web_mode:
            bank_files, bank_commands = build_bank_web_seed(bank_seed, flags=matched_flags)
            files.update(bank_files)
            runcmd.extend(bank_commands)
            seed_timeout = BANK_WEB_SEED_TIMEOUT
        elif dmz_web_mode:
            dmz_files, dmz_commands = build_dmz_web_seed(dmz_seed)
            files.update(dmz_files)
            runcmd.extend(dmz_commands)
            seed_timeout = DMZ_WEB_SEED_TIMEOUT

        if base_role == "file_server" and "win" not in template:
            files["/etc/samba/smb.conf"] = render_file_server_smb_conf(
                workgroup=str(file_seed.get("workgroup") or "OXBLOOD"),
                share_name=str(file_seed.get("share_name") or "CompanyFiles"),
                share_comment=str(file_seed.get("share_comment") or "Company file archive"),
            )
            runcmd.extend(
                [
                    "systemctl enable smbd nmbd || true",
                    "systemctl restart smbd nmbd || true",
                ]
            )

        if base_role == "backup_server" and "win" not in template:
            files["/etc/rsyncd.conf"] = render_backup_rsyncd_conf(
                module=str(backup_seed.get("module") or "archives"),
                comment=str(backup_seed.get("comment") or "Backup Archives"),
            )
            runcmd.extend(
                [
                    "systemctl enable rsync || true",
                    "systemctl restart rsync || true",
                ]
            )

        if (
            base_role == "router_fw"
            and "opnsense" not in template
            and str(asset_spec.get("network_mode") or "").lower() != "trunk"
        ):
            files["/etc/sysctl.d/99-oxblood-router.conf"] = (
                "net.ipv4.ip_forward=1\n"
                "net.ipv4.conf.all.rp_filter=0\n"
                "net.ipv4.conf.default.rp_filter=0\n"
            )
            routing = scenario_spec.get("routing_policy") or {}
            network_interfaces = {
                str(network): f"eth{index}"
                for index, network in enumerate(asset_spec.get("networks") or [])
            }
            nft_rules = [
                "table inet oxblood {",
                "  chain input { type filter hook input priority 0; policy accept; }",
                "  chain output { type filter hook output priority 0; policy accept; }",
                "  chain forward {",
                f"    type filter hook forward priority 0; policy {routing.get('default_forward', 'drop')};",
                "    ct state established,related accept",
            ]
            for rule in routing.get("rules") or []:
                source = network_interfaces.get(str(rule.get("from")))
                target = network_interfaces.get(str(rule.get("to")))
                if not source or not target:
                    continue

                def render_port(port: object) -> str:
                    value = str(port).strip()
                    if "-" in value:
                        start, end = value.split("-", 1)
                        return f"{int(start)}-{int(end)}"
                    return str(int(value))

                ports = ", ".join(render_port(port) for port in rule.get("ports") or [])
                if ports:
                    ports_expr = ports if len(rule.get("ports") or []) == 1 else f"{{ {ports} }}"
                    nft_rules.append(
                        f'    iifname "{source}" oifname "{target}" '
                        f"{rule.get('protocol')} dport {ports_expr} accept"
                    )
            nft_rules.extend(["  }", "}", ""])
            files["/etc/nftables.d/oxblood-policy.nft"] = "\n".join(nft_rules)
            # Loaded by the service at every boot: a reset restarts the router.
            files["/etc/nftables.conf"] = (
                '#!/usr/sbin/nft -f\nflush ruleset\ninclude "/etc/nftables.d/*.nft"\n'
            )
            runcmd.append("systemctl enable nftables && systemctl restart nftables")

        return SeedSpec(
            role=role,
            ciuser=ciuser,
            cipassword=cipassword,
            files=files,
            runcmd=runcmd,
            windows_commands=windows_commands or None,
            windows_phases=windows_phases or None,
            timeout_seconds=seed_timeout,
        )

    async def _attach_asset_networks(
        self,
        *,
        asset: models.Asset,
        asset_spec: dict,
        bridges_by_name: dict[str, str],
        node: str,
    ) -> None:
        """F3: attach NICs to the bridges this asset declares.

        Iterates ``asset_spec.networks[]`` in declaration order,
        records each as an additional NIC on the freshly cloned VM.
        Silently skips networks whose name is not in
        ``bridges_by_name`` (the runner validates the network
        declarations exist before this is called, so this should be
        unreachable in practice — but we don't want a typo to
        brick the runner with a KeyError here).
        """
        asset_networks = asset_spec.get("networks") or []
        vlan_by_name = getattr(asset, "_f3_vlan_by_name", {})
        network_mode = str(asset_spec.get("network_mode") or "").lower()
        template = str(asset_spec.get("template") or asset.template or "").lower()
        if network_mode == "trunk" or "opnsense" in template:
            vlan_ids = [vlan_by_name.get(str(net_name)) for net_name in asset_networks]
            trunk_vlans = sorted({int(vlan_id) for vlan_id in vlan_ids if vlan_id is not None})
            if not trunk_vlans:
                raise RunnerError(f"router asset {asset.role!r} has no VLAN IDs for trunk mode")
            bridge = bridges_by_name.get(str(asset_networks[0])) if asset_networks else None
            if bridge is None:
                raise RunnerError(f"router asset {asset.role!r} has no attached networks")
            await self._adapter.attach_network(
                asset.pve_vmid,  # type: ignore[arg-type]
                node,
                bridge,
                0,
                trunks=trunk_vlans,
            )
            log.info(
                "runner.networks.attached_trunk role=%s vmid=%s bridge=%s vlans=%s",
                asset.role,
                asset.pve_vmid,
                bridge,
                trunk_vlans,
            )
            return
        for nic_id, net_name in enumerate(asset_networks):
            bridge = bridges_by_name.get(net_name)
            if bridge is None:
                # A host that bridges two networks (a pivot) is useless with one
                # leg missing, so fail the run instead of cloning a broken range.
                raise RunnerError(
                    f"asset {asset.role!r} declares network {net_name!r} but no bridge "
                    "exists for it; refusing to attach fewer NICs than declared"
                )
            await self._adapter.attach_network(
                asset.pve_vmid,  # type: ignore[arg-type]
                node,
                bridge,
                nic_id,
                vlan_id=vlan_by_name.get(net_name),
            )
            log.info(
                "runner.networks.attached role=%s vmid=%s bridge=%s nic_id=%s",
                asset.role,
                asset.pve_vmid,
                bridge,
                nic_id,
            )
