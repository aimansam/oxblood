"""Tests for tools/preflight.py (no live calls -- uses httpx MockTransport).

We don't hit the real API -- we use httpx's
MockTransport to fake each endpoint and assert the report structure.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import httpx


def _load_module():
    if "preflight" in sys.modules:
        del sys.modules["preflight"]
    spec = importlib.util.spec_from_file_location(
        "preflight",
        Path(__file__).resolve().parent.parent / "tools" / "preflight.py",
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    # CRITICAL: register in sys.modules BEFORE exec_module so @dataclass
    # can find the module via sys.modules.get(cls.__module__).
    sys.modules["preflight"] = mod
    spec.loader.exec_module(mod)
    return mod


def _run_with_handlers(handlers, monkeypatch, argv=()):
    """Run preflight.main() with the given URL -> handler mapping."""
    mod = _load_module()

    def _route(request):
        for prefix, handler in handlers.items():
            if str(request.url).startswith(prefix):
                return handler(request)
        return httpx.Response(404, json={"detail": "no handler"})

    transport = httpx.MockTransport(_route)
    original_client = httpx.Client

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return original_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", patched_client)
    monkeypatch.setattr(sys, "argv", ["preflight.py", *argv])
    return mod.main()


def _ok_health(r):
    return httpx.Response(200, json={"status": "ok", "env": "dev", "version": "0.1.0"})


def _prox_ok(r):
    return httpx.Response(200, json={"ok": True, "version": "9.1.7"})


def _nodes(r):
    return httpx.Response(200, json={"items": [{"node": "pve"}]})


def _scenarios_ok(r):
    return httpx.Response(
        200,
        json={
            "items": [
                {"id": 3, "name": "first-live-drill", "archived_at": None},
                {"id": 1, "name": "lateral-movement-baseline", "archived_at": None},
            ]
        },
    )


def _metrics(r):
    return httpx.Response(
        200,
        text="# HELP oxblood_runs_total x\n# TYPE oxblood_runs_total counter\n",
    )


# --- happy path ---------------------------------------------------------


def _ok_acl(req):
    """Permissions response: PVEVMAdmin on / with all drill privs (default)."""
    return httpx.Response(
        200,
        json={
            "items": {
                "/": {
                    "VM.Allocate": 1,
                    "VM.Clone": 1,
                    "VM.PowerMgmt": 1,
                    "VM.Audit": 1,
                    "VM.Snapshot": 1,
                    "VM.Console": 1,
                    "VM.Backup": 1,
                    "VM.Config.Cloudinit": 1,
                    "VM.Config.Network": 1,
                    "VM.Config.CPU": 1,
                    "VM.Config.Memory": 1,
                    "VM.Config.Disk": 1,
                    "VM.Config.Options": 1,
                    "VM.Config.HWType": 1,
                    "VM.Config.CDROM": 1,
                    "VM.Migrate": 1,
                    "VM.Replicate": 1,
                    "VM.GuestAgent.Audit": 1,
                    "VM.GuestAgent.FileRead": 1,
                    "VM.GuestAgent.FileWrite": 1,
                    "VM.GuestAgent.FileSystemMgmt": 1,
                    "VM.GuestAgent.Unrestricted": 1,
                    "VM.Snapshot.Rollback": 1,
                },
            },
            "total_paths": 1,
            "write_paths": ["/"],
        },
    )


def test_all_checks_pass_when_everything_is_up(monkeypatch):
    handlers = {
        "http://localhost:8000/healthz": _ok_health,
        "http://localhost:8000/api/v1/proxmox/health": _prox_ok,
        "http://localhost:8000/api/v1/proxmox/nodes": _nodes,
        "http://localhost:8000/api/v1/proxmox/permissions": _ok_acl,
        "http://localhost:8000/api/v1/proxmox/templates": lambda r: httpx.Response(
            200, json={"items": [{"name": "tpl-debian-cloudinit", "vmid": 9000}]}
        ),
        "http://localhost:8000/api/v1/scenarios": _scenarios_ok,
        "http://localhost:8000/metrics": _metrics,
    }
    assert _run_with_handlers(handlers, monkeypatch) == 0


# --- template missing --------------------------------------------------


def test_template_missing_prints_actionable_hint(monkeypatch, capsys):
    handlers = {
        "http://localhost:8000/healthz": _ok_health,
        "http://localhost:8000/api/v1/proxmox/health": _prox_ok,
        "http://localhost:8000/api/v1/proxmox/nodes": _nodes,
        "http://localhost:8000/api/v1/proxmox/permissions": _ok_acl,
        "http://localhost:8000/api/v1/proxmox/templates": lambda r: httpx.Response(
            200, json={"items": []}
        ),
        "http://localhost:8000/api/v1/scenarios": _scenarios_ok,
        "http://localhost:8000/metrics": _metrics,
    }
    rc = _run_with_handlers(handlers, monkeypatch)
    out = capsys.readouterr().out
    assert rc == 1
    assert "Template" in out
    assert "make upload-template" in out
    assert "qemu-guest-agent" in out


# --- promox not configured ---------------------------------------------


def test_promox_not_configured_skips_pve_checks(monkeypatch, capsys):
    handlers = {
        "http://localhost:8000/healthz": _ok_health,
        "http://localhost:8000/api/v1/proxmox/health": lambda r: httpx.Response(
            503, json={"detail": "Proxmox not configured"}
        ),
        "http://localhost:8000/api/v1/scenarios": lambda r: httpx.Response(200, json={"items": []}),
        "http://localhost:8000/metrics": _metrics,
    }
    rc = _run_with_handlers(handlers, monkeypatch)
    out = capsys.readouterr().out
    assert rc == 1
    assert "PROXMOX_* configured" in out
    assert "PVE nodes reachable" in out
    assert "skipped" in out


def test_missing_sign_in_is_not_blamed_on_proxmox(monkeypatch, capsys):
    def refused(r):
        return httpx.Response(401, json={"detail": "sign in"})

    handlers = {
        "http://localhost:8000/healthz": _ok_health,
        "http://localhost:8000/api/v1/proxmox/": refused,
        "http://localhost:8000/api/v1/scenarios": refused,
        "http://localhost:8000/metrics": _metrics,
    }
    assert _run_with_handlers(handlers, monkeypatch) == 1
    out = capsys.readouterr().out
    assert "needs an admin or leader sign-in" in out
    assert "OXBLOOD_TOKEN" in out
    assert "MockProxmoxAdapter" not in out


# --- arg parsing -------------------------------------------------------


def test_custom_scenario_and_template_args(monkeypatch):
    handlers = {
        "http://localhost:8000/healthz": _ok_health,
        "http://localhost:8000/api/v1/proxmox/health": lambda r: httpx.Response(
            503, json={"detail": "x"}
        ),
        "http://localhost:8000/api/v1/scenarios": lambda r: httpx.Response(200, json={"items": []}),
        "http://localhost:8000/metrics": _metrics,
    }
    rc = _run_with_handlers(
        handlers,
        monkeypatch,
        argv=["--scenario", "hospital-pantai-damai", "--template", "tpl-ubuntu-2204"],
    )
    # Just confirms we ran with the args -- not everything passes.
    assert rc == 1


# --- ACL check ------------------------------------------------------------


def _acl_handlers(perms_response=None, perms_status=200, **kwargs):
    """Build a handlers dict for ACL/permissions-related tests.

    perms_response is the body returned by /api/v1/proxmox/permissions.
    perms_status is the HTTP status.
    Any extra kwargs are added as additional handlers.
    """

    def perms(req):
        return httpx.Response(perms_status, json=perms_response or {})

    base = {
        "http://localhost:8000/healthz": _ok_health,
        "http://localhost:8000/api/v1/proxmox/health": _prox_ok,
        "http://localhost:8000/api/v1/proxmox/nodes": _nodes,
        "http://localhost:8000/api/v1/proxmox/permissions": perms,
        "http://localhost:8000/api/v1/proxmox/templates": lambda r: httpx.Response(
            200, json={"items": [{"name": "tpl-debian-cloudinit", "vmid": 9000}]}
        ),
        "http://localhost:8000/api/v1/scenarios": _scenarios_ok,
        "http://localhost:8000/metrics": _metrics,
    }
    base.update(kwargs)
    return base


def test_acl_propagated_root_grant_passes(monkeypatch):
    """PVEVMAdmin on / with all drill privs present → PASS.

    This mirrors the real-world PVE setup: PVEVMAdmin role granted on
    / with propagate=1, which lists every VM.* priv under / in
    /access/permissions.
    """
    handlers = _acl_handlers(
        perms_response={
            "items": {
                "/": {
                    "VM.Allocate": 1,
                    "VM.Clone": 1,
                    "VM.PowerMgmt": 1,
                },
            },
            "total_paths": 1,
            "write_paths": ["/"],
        }
    )
    assert _run_with_handlers(handlers, monkeypatch) == 0


def test_acl_legacy_vms_path_also_accepted(monkeypatch):
    """PVE 8.x lists drill privs under /vms instead of / → still PASS.

    Some PVE versions list privileges under the legacy /vms path
    rather than /. Either path covering all DRILL_PRIVS passes.
    """
    handlers = _acl_handlers(
        perms_response={
            "items": {
                "/": {"VM.Audit": 1},  # only audit on /, not enough on its own
                "/vms": {
                    "VM.Allocate": 1,
                    "VM.Clone": 1,
                    "VM.PowerMgmt": 1,
                },
            },
            "total_paths": 2,
            "write_paths": ["/vms"],
        }
    )
    assert _run_with_handlers(handlers, monkeypatch) == 0


def test_acl_v2vm_path_accepted(monkeypatch):
    """PVE 9.x with /v2/vm → PASS.

    Newer PVE versions use /v2/vm in /access/permissions.
    """
    handlers = _acl_handlers(
        perms_response={
            "items": {
                "/v2/vm": {
                    "VM.Allocate": 1,
                    "VM.Clone": 1,
                    "VM.PowerMgmt": 1,
                },
            },
            "total_paths": 1,
            "write_paths": ["/v2/vm"],
        }
    )
    assert _run_with_handlers(handlers, monkeypatch) == 0


def test_acl_only_pveauditor_fails(monkeypatch, capsys):
    """Only read privs (PVEAuditor equivalent) → FAIL with pveum hint."""
    handlers = _acl_handlers(
        perms_response={
            "items": {
                "/": {
                    "VM.Audit": 1,
                    "VM.Console": 1,
                },
            },
            "total_paths": 1,
            "write_paths": [],  # no write paths = no VM.Allocate/Clone/PowerMgmt
        }
    )
    rc = _run_with_handlers(handlers, monkeypatch)
    out = capsys.readouterr().out
    assert rc == 1
    assert "ACL grants PVEVMAdmin" in out
    assert "pveum acl modify" in out
    assert "PVEVMAdmin" in out  # hint should mention the right role


def test_acl_empty_response_fails_with_pveum_hint(monkeypatch, capsys):
    """Empty permissions response (no paths) → FAIL with pveum hint."""
    handlers = _acl_handlers(perms_response={"items": {}, "total_paths": 0, "write_paths": []})
    rc = _run_with_handlers(handlers, monkeypatch)
    out = capsys.readouterr().out
    assert rc == 1
    assert "ACL grants PVEVMAdmin" in out
    assert "no drill privileges" in out
    assert "pveum acl modify" in out


def test_acl_502_fails_with_pveum_hint(monkeypatch, capsys):
    """If the permissions endpoint errors, check should still fail cleanly."""

    def bad_perms(req):
        return httpx.Response(502, text="upstream error")

    handlers = _acl_handlers()
    handlers["http://localhost:8000/api/v1/proxmox/permissions"] = bad_perms
    rc = _run_with_handlers(handlers, monkeypatch)
    out = capsys.readouterr().out
    assert rc == 1
    assert "ACL grants PVEVMAdmin" in out
    assert "502" in out


def test_acl_partial_coverage_lists_missing(monkeypatch, capsys):
    """Partial drill privs → FAIL with explicit list of missing privs."""
    handlers = _acl_handlers(
        perms_response={
            "items": {
                "/": {
                    "VM.Allocate": 1,
                    "VM.Clone": 1,
                    # VM.PowerMgmt missing on purpose
                },
            },
            "total_paths": 1,
            "write_paths": ["/"],
        }
    )
    rc = _run_with_handlers(handlers, monkeypatch)
    out = capsys.readouterr().out
    assert rc == 1
    assert "VM.PowerMgmt" in out  # the missing priv is named
    assert "pveum acl modify" in out
