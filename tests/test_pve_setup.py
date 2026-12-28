"""Unit tests for PVE setup readiness, manifest, bake planning and sync checks."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from app.services import admin as admin_svc
from app.services import pve_setup

ROOT = Path(__file__).resolve().parent.parent


def test_manifest_has_minimal_template_set() -> None:
    manifest = pve_setup.load_manifest()
    index = pve_setup.manifest_index(manifest)
    assert set(index) == {
        "tpl-debian-base",
        "tpl-debian-dmz-web-2026.12.2",
        "tpl-win2022-ad-auto",
        "tpl-win11-enterprise",
        "tpl-opnsense",
    }
    debian = index["tpl-debian-base"]
    assert debian["auto_bake"] is True
    assert debian["kind"] == "debian-cloud"
    assert "python3-flask" in debian["packages"]
    for name in (
        "tpl-debian-dmz-web-2026.12.2",
        "tpl-win2022-ad-auto",
        "tpl-win11-enterprise",
        "tpl-opnsense",
    ):
        assert index[name]["auto_bake"] is False


def test_scenario_requirements_use_debian_base_and_win11_enterprise() -> None:
    catalog, errors = pve_setup.load_scenarios()
    assert not errors
    requirements = pve_setup.derive_template_requirements(catalog)
    assert "tpl-debian-base" in requirements
    assert "tpl-win11-enterprise" in requirements
    assert "tpl-opnsense" in requirements
    assert "tpl-win2022-ad-auto" in requirements
    for obsolete in (
        "tpl-debian-vpn",
        "tpl-debian-dmz-docker",
        "tpl-debian-file-server",
        "tpl-debian-backup-server",
        "tpl-win11",
    ):
        assert obsolete not in requirements


def test_template_list_comes_from_beside_the_scenarios_in_use(tmp_path, monkeypatch) -> None:
    """An image and an older mounted checkout must not mix scenarios and template lists."""
    monkeypatch.delenv("OXBLOOD_SETUP_MANIFEST", raising=False)
    (tmp_path / "scenarios").mkdir()
    (tmp_path / "templates").mkdir()
    listed = tmp_path / "templates" / "manifest.yaml"
    listed.write_text("templates: []\n")
    monkeypatch.setenv("OXBLOOD_SCENARIOS_DIR", str(tmp_path / "scenarios"))
    assert pve_setup.manifest_path() == listed
    listed.unlink()
    assert pve_setup.manifest_path() == ROOT / "templates" / "manifest.yaml"


def test_bake_plan_skips_present_and_only_auto_bakes_debian() -> None:
    index = pve_setup.manifest_index(pve_setup.load_manifest())
    required = [
        "tpl-debian-base",
        "tpl-opnsense",
        "tpl-win11-enterprise",
        "tpl-unknown",
        "tpl-kali-gui-xrdp",
    ]
    present = ["tpl-opnsense", "tpl-win11-enterprise", "tpl-kali-gui-xrdp"]
    plan = {item.name: item for item in pve_setup.build_bake_plan(index, required, present)}
    assert plan["tpl-debian-base"].action == "bake"
    assert plan["tpl-opnsense"].action == "skip"
    assert plan["tpl-win11-enterprise"].action == "skip"
    assert plan["tpl-kali-gui-xrdp"].action == "skip"
    assert plan["tpl-kali-gui-xrdp"].kind == "unknown"
    assert plan["tpl-unknown"].action == "manual"
    assert plan["tpl-unknown"].kind == "unknown"


def test_bake_plan_force_rebuilds_only_auto_bake_templates() -> None:
    index = pve_setup.manifest_index(pve_setup.load_manifest())
    required = ["tpl-debian-base", "tpl-opnsense"]
    plan = {
        item.name: item for item in pve_setup.build_bake_plan(index, required, required, force=True)
    }
    assert plan["tpl-debian-base"].action == "bake"
    assert plan["tpl-opnsense"].action == "manual"


def test_scenario_capacity_uses_scenario_resources_and_linked_clone_delta() -> None:
    index = pve_setup.manifest_index(pve_setup.load_manifest())
    scenario = pve_setup.ScenarioInfo(
        name="capacity-test",
        version=1,
        path=Path("capacity-test.scenario.yaml"),
        spec={
            "provisioning": {"mode": "linked_clone", "linked_clone_reserve_mb": 1024},
            "assets": [
                {"role": "a", "template": "tpl-debian-base"},
                {"role": "b", "template": "tpl-win11-enterprise"},
                {
                    "role": "c",
                    "template": "tpl-debian-base",
                    "count": 2,
                    "resources": {"ram_mb": 1024},
                },
            ],
        },
    )
    cap = pve_setup.scenario_capacity(scenario, index)
    assert cap["memory_mb"] == 2048 + 4096 + 2 * 1024
    assert cap["vm_count"] == 4
    assert cap["linked_clone"] is True
    assert cap["storage_bytes"] == 4 * 1024 * 1024**2


def test_scenario_sync_mismatches_detects_version_and_missing_rows() -> None:
    catalog = [
        pve_setup.ScenarioInfo("a", 2, Path("a.yaml"), {}),
        pve_setup.ScenarioInfo("b", 3, Path("b.yaml"), {}),
    ]
    rows = [
        SimpleNamespace(name="a", version=1, archived_at=None),
        SimpleNamespace(name="c", version=1, archived_at=None),
    ]
    mismatches = pve_setup._scenario_sync_mismatches(catalog, rows)
    assert any("a: local v2 != DB v1" in item for item in mismatches)
    assert any("b: not in DB" in item for item in mismatches)
    assert any("c: in DB but not on disk" in item for item in mismatches)


def test_resolve_uploaded_volume_prefers_content_list() -> None:
    class _Content:
        def __init__(self) -> None:
            self.items = [
                {"volid": "local:iso/other.iso", "content": "iso"},
                {"volid": "local:iso/bake.iso", "content": "iso"},
            ]

        def get(self) -> list[dict]:
            return self.items

    class _Client:
        def __init__(self) -> None:
            self.nodes_called = False

        def nodes(self, _node: str):
            return SimpleNamespace(storage=lambda _storage: SimpleNamespace(content=_Content()))

    volid = admin_svc.resolve_uploaded_volume(_Client(), "pve", "local", "iso", "bake.iso")
    assert volid == "local:iso/bake.iso"
    fallback = admin_svc.resolve_uploaded_volume(
        _Client(), "pve", "local", "import", "missing.qcow2"
    )
    assert fallback == "local:import/missing.qcow2"


def test_build_seed_iso_invokes_genisoimage_with_cidata_label(tmp_path, monkeypatch) -> None:
    calls: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        Path(cmd[cmd.index("-output") + 1]).write_bytes(b"iso")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(pve_setup.shutil, "which", lambda name: f"/usr/bin/{name}")
    iso = pve_setup.build_seed_iso(
        tmp_path, template="tpl-debian-base", packages=["qemu-guest-agent", "samba"]
    )
    assert iso.name == "seed.iso"
    assert iso.read_bytes() == b"iso"
    cmd = calls[0]
    assert cmd[cmd.index("-volid") + 1] == "cidata"
    user_data = (tmp_path / "user-data").read_text()
    assert "apt-get install" in user_data
    assert "qemu-guest-agent" in user_data
    assert "samba" in user_data
    assert "/var/lib/oxblood-bake-done" in user_data
    meta = (tmp_path / "meta-data").read_text()
    assert "instance-id: oxblood-bake-tpl-debian-base-" in meta
    network = (tmp_path / "network-config").read_text()
    assert "dhcp4: true" in network


@pytest.mark.asyncio
async def test_collect_readiness_reports_missing_debian_base_and_bake_plan(
    tmp_path, monkeypatch
) -> None:
    scenarios_dir = tmp_path / "scenarios"
    scenarios_dir.mkdir()
    (scenarios_dir / "demo.scenario.yaml").write_text(
        yaml.safe_dump(
            {
                "apiVersion": "oxblood/v1",
                "kind": "Scenario",
                "metadata": {
                    "name": "demo",
                    "title": "Demo",
                    "version": 1,
                    "difficulty": "basic",
                    "duration_min": 30,
                },
                "spec": {
                    "assets": [
                        {"role": "vpn_gateway", "kind": "vm", "template": "tpl-debian-base"},
                        {
                            "role": "normal_workstation",
                            "kind": "vm",
                            "template": "tpl-win11-enterprise",
                        },
                    ],
                },
            }
        ),
        encoding="utf-8",
    )

    from app.core.config import get_settings

    monkeypatch.setenv("OXBLOOD_OPENVPN_ENDPOINT", "vpn.example.org:1194")
    get_settings.cache_clear()

    import app.services.db as db_svc

    async def _ping() -> None:
        return None

    monkeypatch.setattr(db_svc, "ping_db", _ping)

    from app.services.admin import PveProbeResult

    monkeypatch.setattr(
        pve_setup,
        "_probe_pve",
        lambda: PveProbeResult(
            reachable=True,
            version="9.2.32 (9)",
            pve_user="oxblood@pam",
            has_drill_privs=True,
            has_setup_privs=True,
            drill_privs_present=["VM.Allocate", "VM.Clone", "VM.PowerMgmt"],
            drill_privs_missing=[],
            setup_privs_present=[
                "Datastore.AllocateSpace",
                "Datastore.Allocate",
                "Datastore.Audit",
            ],
            setup_privs_missing=[],
            storage=[],
            nodes=["pve"],
            error=None,
        ),
    )

    class _FakeClient:
        def __init__(self) -> None:
            self.nodes_obj = SimpleNamespace(get=lambda: [{"node": "pve", "status": "online"}])
            self.cluster = SimpleNamespace(resources=SimpleNamespace(get=lambda type="vm": []))

        def nodes(self, _node: str):
            return self.nodes_obj

    fake_client = _FakeClient()
    monkeypatch.setattr(pve_setup.proxmox_svc, "get_proxmox_client", lambda: fake_client)
    monkeypatch.setattr(
        pve_setup,
        "_list_pve_templates",
        lambda node: [
            {"vmid": 110, "name": "tpl-win11-enterprise", "node": node, "status": "stopped"}
        ],
    )
    monkeypatch.setattr(
        pve_setup,
        "_get_node_status",
        lambda client, node: {
            "memory": {"total": 16 * 1024**3, "used": 2 * 1024**3, "free": 14 * 1024**3}
        },
    )
    monkeypatch.setattr(
        pve_setup,
        "_get_storage_status",
        lambda client, node, storage: {
            "avail": 64 * 1024**3,
            "total": 128 * 1024**3,
            "active": 1,
        },
    )
    monkeypatch.setattr(pve_setup, "_get_storage_content", lambda client, node, storage: [])

    async def _sync_ok(report, _session, _catalog) -> None:
        report.add("scenarios-sync", "sync", "pass", "in sync")

    async def _baselines_ok(report, _session, _catalog, _manifest) -> None:
        report.add("baselines", "baselines", "pass", "no auto_baseline scenarios")

    monkeypatch.setattr(pve_setup, "_add_sync_check", _sync_ok)
    monkeypatch.setattr(pve_setup, "_add_baselines_check", _baselines_ok)

    class _FakeSession:
        pass

    report = await pve_setup.collect_readiness(
        _FakeSession(),  # type: ignore[arg-type]
        scenarios_dir=scenarios_dir,
        skip_api_check=True,
    )

    assert report.required_templates == ["tpl-debian-base", "tpl-win11-enterprise"]
    assert report.missing_templates == ["tpl-debian-base"]
    assert report.present_templates == ["tpl-win11-enterprise"]
    check_by_name = {check.name: check for check in report.checks}
    assert check_by_name["templates"].status == "fail"
    assert "tpl-debian-base" in check_by_name["templates"].detail
    assert check_by_name["vpn-endpoint"].status == "pass"
    assert check_by_name["manifest"].status == "pass"
    assert check_by_name["privileges"].status == "pass"
    assert check_by_name["storage-bake"].status == "pass"
    plan = {item["name"]: item for item in report.bake_plan}
    assert plan["tpl-debian-base"]["action"] == "bake"
    assert plan["tpl-win11-enterprise"]["action"] == "skip"
    assert report.ok is False


def test_admin_setup_routes_require_admin_and_delegate(monkeypatch) -> None:
    from app.core.auth import Role, sign_token
    from app.main import app
    from fastapi.testclient import TestClient

    token = sign_token("admin-test", Role.ADMIN.value, 3600)
    headers = {"X-Oxblood-Token": token}

    async def _fake_readiness(_session, skip_api_check: bool = True) -> pve_setup.SetupReport:
        assert skip_api_check is True
        report = pve_setup.SetupReport()
        report.add("pve", "pve", "pass", "ok")
        return report

    async def _fake_sync(_session, _scenarios_dir=None) -> dict:
        return {
            "ok": True,
            "created": [],
            "updated": [],
            "unchanged": [],
            "skipped": [],
            "archived": [],
        }

    monkeypatch.setattr(pve_setup, "collect_readiness", _fake_readiness)
    monkeypatch.setattr(pve_setup, "sync_scenarios", _fake_sync)

    with TestClient(app) as client:
        no_auth = client.get("/api/v1/admin/setup/readiness")
        assert no_auth.status_code == 401
        readiness = client.get("/api/v1/admin/setup/readiness", headers=headers)
        assert readiness.status_code == 200
        body = readiness.json()
        assert body["ok"] is True
        assert body["checks"][0]["name"] == "pve"
        synced = client.post("/api/v1/admin/sync-scenarios", headers=headers)
        assert synced.status_code == 200
        assert synced.json()["ok"] is True


@pytest.mark.asyncio
async def test_collect_readiness_fails_when_vpn_endpoint_unset(monkeypatch) -> None:
    from app.core.config import get_settings

    monkeypatch.setenv("OXBLOOD_OPENVPN_ENDPOINT", "")
    get_settings.cache_clear()

    import app.services.db as db_svc

    async def _ping() -> None:
        return None

    monkeypatch.setattr(db_svc, "ping_db", _ping)

    from app.services.admin import PveProbeResult

    monkeypatch.setattr(
        pve_setup,
        "_probe_pve",
        lambda: PveProbeResult(
            reachable=False,
            version=None,
            pve_user="(not configured)",
            has_drill_privs=False,
            has_setup_privs=False,
            drill_privs_present=[],
            drill_privs_missing=["VM.Allocate", "VM.Clone", "VM.PowerMgmt"],
            setup_privs_present=[],
            setup_privs_missing=["Datastore.AllocateSpace"],
            storage=[],
            nodes=[],
            error="PROXMOX_HOST is not set",
        ),
    )

    async def _sync_ok(report, _session, _catalog) -> None:
        report.add("scenarios-sync", "sync", "pass", "in sync")

    async def _baselines_ok(report, _session, _catalog, _manifest) -> None:
        report.add("baselines", "baselines", "pass", "no auto_baseline scenarios")

    monkeypatch.setattr(pve_setup, "_add_sync_check", _sync_ok)
    monkeypatch.setattr(pve_setup, "_add_baselines_check", _baselines_ok)

    class _FakeSession:
        pass

    report = await pve_setup.collect_readiness(
        _FakeSession(),  # type: ignore[arg-type]
        scenarios_dir=ROOT / "scenarios",
        skip_api_check=True,
    )
    by_name = {check.name: check for check in report.checks}
    assert by_name["vpn-endpoint"].status == "fail"
    assert by_name["pve"].status == "fail"
    assert report.ok is False
    assert any(c.category in {"pve"} for c in report.blocking_failures())


def test_expected_role_names_expands_counts() -> None:
    roles = pve_setup.expected_role_names(
        {
            "assets": [
                {"role": "dc01"},
                {"role": "victim", "count": 2},
            ]
        }
    )
    assert roles == {"dc01", "victim_1", "victim_2"}


def test_baseline_coverage_reports_missing_partial_stale_ready() -> None:
    scenarios = [
        pve_setup.ScenarioInfo(
            "a",
            2,
            Path("a.yaml"),
            {
                "provisioning": {"auto_baseline": True},
                "assets": [{"role": "dc01"}, {"role": "ws", "count": 2}],
            },
        ),
        pve_setup.ScenarioInfo(
            "b",
            3,
            Path("b.yaml"),
            {
                "provisioning": {"auto_baseline": True},
                "assets": [{"role": "ws"}],
            },
        ),
        pve_setup.ScenarioInfo(
            "manual",
            1,
            Path("c.yaml"),
            {"provisioning": {"auto_baseline": False}, "assets": [{"role": "x"}]},
        ),
    ]
    db_scenarios = {
        "a": SimpleNamespace(id=1, version=2, archived_at=None),
        "b": SimpleNamespace(id=2, version=3, archived_at=None),
        "manual": SimpleNamespace(id=3, version=1, archived_at=None),
    }
    rows = [
        SimpleNamespace(scenario_id=1, scenario_version=1, instance=1, role="dc01", status="ready"),
        SimpleNamespace(scenario_id=2, scenario_version=3, instance=1, role="ws", status="ready"),
    ]
    coverage = pve_setup.baseline_coverage(scenarios, db_scenarios, rows)
    assert any(item.startswith("a:") for item in coverage["stale"])
    assert coverage["ready"] == ["b"]
    coverage2 = pve_setup.baseline_coverage(scenarios, db_scenarios, [])
    assert len(coverage2["missing"]) == 2
    assert coverage2["missing"][0].startswith("a (3 VMs)")
    rows2 = [
        SimpleNamespace(scenario_id=1, scenario_version=2, instance=1, role="dc01", status="ready")
    ]
    coverage3 = pve_setup.baseline_coverage([scenarios[0]], {"a": db_scenarios["a"]}, rows2)
    assert any("ws_1" in item for item in coverage3["partial"])


def test_baseline_capacity_check_gates_on_memory_and_storage(monkeypatch) -> None:
    index = pve_setup.manifest_index(pve_setup.load_manifest())
    scenario = pve_setup.ScenarioInfo(
        "cap",
        1,
        Path("cap.yaml"),
        {
            "provisioning": {"mode": "linked_clone", "linked_clone_reserve_mb": 1024},
            "assets": [{"role": "a", "template": "tpl-debian-base"}],
        },
    )
    monkeypatch.setattr(pve_setup, "_configured_clone_storage", lambda: "local-lvm")
    monkeypatch.setattr(pve_setup.proxmox_svc, "get_configured_node", lambda: "pve")

    class _Client:
        nodes = SimpleNamespace(get=lambda: [{"node": "pve", "status": "online"}])
        cluster = SimpleNamespace(resources=SimpleNamespace(get=lambda type="vm": []))

    monkeypatch.setattr(pve_setup.proxmox_svc, "get_proxmox_client", lambda: _Client())
    monkeypatch.setattr(
        pve_setup,
        "_get_node_status",
        lambda _client, _node: {"memory": {"total": 8 * 1024**3, "used": 2 * 1024**3}},
    )
    monkeypatch.setattr(
        pve_setup,
        "_get_storage_status",
        lambda _client, _node, _storage: {"avail": 16 * 1024**3, "active": 1},
    )
    ok = pve_setup.baseline_capacity_check(scenario, index)
    assert ok["ok"] is True, ok
    monkeypatch.setattr(
        pve_setup,
        "_get_node_status",
        lambda _client, _node: {"memory": {"total": 2 * 1024**3, "used": 2 * 1024**3}},
    )
    blocked = pve_setup.baseline_capacity_check(scenario, index)
    assert blocked["ok"] is False
    assert blocked["memory_ok"] is False
    assert "GiB of memory" in blocked["detail"]


def test_parse_scenario_selection_accepts_numbers_names_and_all() -> None:
    catalog = [
        pve_setup.ScenarioInfo("bank-harimau", 11, Path("a.yaml"), {}, "Bank Harimau", 45),
        pve_setup.ScenarioInfo(
            "hospital-pantai-damai", 1, Path("b.yaml"), {}, "Hospital Pantai Damai", 120
        ),
    ]
    assert pve_setup.parse_scenario_selection("1", catalog) == ["bank-harimau"]
    assert pve_setup.parse_scenario_selection("2, 1", catalog) == [
        "bank-harimau",
        "hospital-pantai-damai",
    ]
    assert pve_setup.parse_scenario_selection("bank-harimau", catalog) == ["bank-harimau"]
    assert pve_setup.parse_scenario_selection("all", catalog) == [
        "bank-harimau",
        "hospital-pantai-damai",
    ]
    assert pve_setup.parse_scenario_selection("", catalog) == [
        "bank-harimau",
        "hospital-pantai-damai",
    ]
    assert pve_setup.parse_scenario_selection("9", catalog) is None
    assert pve_setup.parse_scenario_selection("nope", catalog) is None


def test_build_scenario_install_states_maps_statuses() -> None:
    catalog = [
        pve_setup.ScenarioInfo(
            "bank-harimau",
            11,
            Path("a.yaml"),
            {
                "provisioning": {"auto_baseline": True},
                "assets": [{"role": "vpn_gateway", "template": "tpl-debian-base"}],
            },
            "Bank Harimau",
            120,
        ),
        pve_setup.ScenarioInfo(
            "hospital-pantai-damai",
            4,
            Path("b.yaml"),
            {
                "provisioning": {"auto_baseline": False},
                "assets": [{"role": "ws", "template": "tpl-win11-enterprise"}],
            },
            "Hospital Pantai Damai",
            90,
        ),
    ]
    manifest = pve_setup.manifest_index(pve_setup.load_manifest())
    db_scenarios = {"bank-harimau": SimpleNamespace(id=1, version=11, archived_at=None)}
    rows = [
        SimpleNamespace(
            scenario_id=1, instance=1, scenario_version=11, role="vpn_gateway", status="ready"
        )
    ]
    states = {
        item["name"]: item
        for item in pve_setup.build_scenario_install_states(
            catalog,
            db_scenarios,
            rows,
            manifest,
            ["tpl-debian-base", "tpl-win11-enterprise"],
        )
    }
    bank = states["bank-harimau"]
    assert bank["installed"] is True
    assert bank["templates"]["ready"] is True
    assert bank["baselines"]["state"] == "ready"
    assert bank["ready"] is True
    assert bank["status"] == "ready"
    hospital = states["hospital-pantai-damai"]
    assert hospital["installed"] is False
    assert hospital["status"] == "available"
    assert hospital["baselines"]["state"] == "not_required"

    # missing baseline -> needs_baselines; missing auto template -> needs_templates
    states2 = {
        item["name"]: item
        for item in pve_setup.build_scenario_install_states(
            catalog, db_scenarios, [], manifest, ["tpl-win11-enterprise"]
        )
    }
    assert states2["bank-harimau"]["templates"]["missing"] == ["tpl-debian-base"]
    assert states2["bank-harimau"]["templates"]["bakeable"] == ["tpl-debian-base"]
    assert states2["bank-harimau"]["status"] == "needs_templates"

    states3 = {
        item["name"]: item
        for item in pve_setup.build_scenario_install_states(
            catalog, db_scenarios, [], manifest, ["tpl-debian-base", "tpl-win11-enterprise"]
        )
    }
    assert states3["bank-harimau"]["baselines"]["state"] == "missing"
    assert states3["bank-harimau"]["status"] == "needs_baselines"
    assert states3["bank-harimau"]["ready"] is False

    stale = [
        SimpleNamespace(
            scenario_id=1, instance=1, scenario_version=10, role="vpn_gateway", status="ready"
        )
    ]
    states4 = {
        item["name"]: item
        for item in pve_setup.build_scenario_install_states(
            catalog, db_scenarios, stale, manifest, ["tpl-debian-base", "tpl-win11-enterprise"]
        )
    }
    assert states4["bank-harimau"]["baselines"]["state"] == "stale"


def test_admin_scenario_install_routes(monkeypatch) -> None:
    from app.core.auth import Role, sign_token
    from app.db.session import get_session
    from app.main import app
    from app.routers.admin import wizard
    from fastapi.testclient import TestClient

    token = sign_token("admin-test", Role.ADMIN.value, 3600)
    headers = {"X-Oxblood-Token": token}

    async def _fake_list(_session) -> dict:
        return {
            "scenarios": [{"name": "bank-harimau", "status": "ready"}],
            "templates_error": None,
            "errors": [],
        }

    monkeypatch.setattr(pve_setup, "list_installable_scenarios", _fake_list)
    monkeypatch.setattr(
        pve_setup,
        "load_scenarios",
        lambda *_a, **_k: (
            [pve_setup.ScenarioInfo("bank-harimau", 11, Path("a.yaml"), {})],
            [],
        ),
    )

    class _FakeSession:  # nothing is installed yet
        async def execute(self, *_args, **_kwargs):
            return SimpleNamespace(scalar_one_or_none=lambda: None)

    async def _override():
        yield _FakeSession()

    monkeypatch.setitem(app.dependency_overrides, get_session, _override)
    calls: list[tuple] = []

    async def _fake_bg(job_id, name, title, action, actor, instance=None) -> None:
        calls.append((name, action, actor))
        await wizard._write_scenario_job(job_id, name, title, action, "done", "Done.", "done")

    monkeypatch.setattr(wizard, "_scenario_job_bg", _fake_bg)

    with TestClient(app) as client:
        listed = client.get("/api/v1/admin/scenarios/installable", headers=headers)
        assert listed.status_code == 200
        assert listed.json()["scenarios"][0]["name"] == "bank-harimau"
        missing = client.post("/api/v1/admin/scenarios/nope/install", headers=headers)
        assert missing.status_code == 404
        installed = client.post("/api/v1/admin/scenarios/bank-harimau/install", headers=headers)
        assert installed.status_code == 200
        body = installed.json()
        assert body["scenario"] == "bank-harimau"
        assert body["job_id"]
        assert calls == [("bank-harimau", "install", "admin-test")]


def test_admin_scenario_uninstall_route(monkeypatch) -> None:
    from app.core.auth import Role, sign_token
    from app.db.session import get_session
    from app.main import app
    from app.routers.admin import wizard
    from fastapi.testclient import TestClient

    token = sign_token("admin-test", Role.ADMIN.value, 3600)
    headers = {"X-Oxblood-Token": token}
    exists = {"value": False}

    class _Result:
        def scalar_one_or_none(self):
            if exists["value"]:
                return SimpleNamespace(name="bank-harimau", title="Bank Harimau", archived_at=None)
            return None

    class _FakeSession:
        async def execute(self, *_args, **_kwargs):
            return _Result()

    async def _override():
        yield _FakeSession()

    calls: list[tuple] = []

    async def _fake_bg(job_id, name, title, action, actor, instance=None) -> None:
        calls.append((name, action, actor, instance))
        await wizard._write_scenario_job(job_id, name, title, action, "done", "Done.", "done")

    async def _unused(_db, _row) -> None:
        return None

    monkeypatch.setattr(wizard, "_scenario_job_bg", _fake_bg)
    monkeypatch.setattr(wizard, "require_unused", _unused)
    app.dependency_overrides[get_session] = _override
    try:
        with TestClient(app) as client:
            assert (
                client.post(
                    "/api/v1/admin/scenarios/bank-harimau/uninstall", headers=headers
                ).status_code
                == 404
            )
            exists["value"] = True
            no_auth = client.post("/api/v1/admin/scenarios/bank-harimau/uninstall")
            assert no_auth.status_code == 401
            response = client.post(
                "/api/v1/admin/scenarios/bank-harimau/uninstall",
                headers=headers,
                json={"instance": 2},
            )
            assert response.status_code == 200
            body = response.json()
            assert body["scenario"] == "bank-harimau"
            assert body["job_id"]
            assert calls == [("bank-harimau", "uninstall", "admin-test", 2)]
    finally:
        app.dependency_overrides.pop(get_session, None)
