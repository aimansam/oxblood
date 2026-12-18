"""Hospital Pantai Damai: same BYOM network setup as Bank Harimau, distinct seed."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str) -> dict:
    return yaml.safe_load(
        (ROOT / "scenarios" / f"{name}.scenario.yaml").read_text(encoding="utf-8")
    )


def test_hospital_metadata_and_same_network_setup_as_bank_harimau() -> None:
    bank = _load("bank-harimau")
    hospital = _load("hospital-pantai-damai")
    assert hospital["metadata"]["name"] == "hospital-pantai-damai"
    assert hospital["metadata"]["title"] == "Hospital Pantai Damai"
    assert hospital["metadata"]["organization"] == "Hospital Pantai Damai"
    for key in ("networks", "routing_policy", "provisioning"):
        assert hospital["spec"][key] == bank["spec"][key], key
    for side in ("red", "blue"):
        assert (
            hospital["spec"]["entry"][side]["vlan"]
            == bank["spec"]["entry"][side]["vlan"]
        )
        assert (
            hospital["spec"]["entry"][side]["routes"]
            == bank["spec"]["entry"][side]["routes"]
        )
    bank_assets = bank["spec"]["assets"]
    hospital_assets = hospital["spec"]["assets"]
    assert [
        (a["role"], a["networks"], a.get("vm_name")) for a in hospital_assets
    ] == [(a["role"], a["networks"], a.get("vm_name")) for a in bank_assets]
    for bank_asset, hospital_asset in zip(bank_assets, hospital_assets):
        if bank_asset["role"] == "dmz_gateway":
            assert bank_asset["template"] == "tpl-debian-dmz-web-2026.12.1"
            assert hospital_asset["template"] == "tpl-debian-base"
        else:
            assert hospital_asset["template"] == bank_asset["template"]


def test_hospital_seed_is_distinct_from_bank_harimau() -> None:
    bank = _load("bank-harimau")["spec"]
    hospital = _load("hospital-pantai-damai")["spec"]
    bank_flag_values = {flag["value"] for flag in bank["flags"]}
    hospital_flag_values = {flag["value"] for flag in hospital["flags"]}
    assert bank_flag_values.isdisjoint(hospital_flag_values)
    assert {flag["id"] for flag in bank["flags"]}.isdisjoint(
        {flag["id"] for flag in hospital["flags"]}
    )
    # Objectives referenced by flags must exist verbatim in the objectives list.
    for side, title in ((flag["side"], flag["objective"]) for flag in hospital["flags"]):
        assert title in hospital["objectives"][side]

    dc = next(a for a in hospital["assets"] if a["role"] == "dc01")
    dc_commands = "\n".join(
        command for phase in dc["windows_setup"]["phases"] for command in phase["commands"]
    )
    assert "pantai.lab" in dc_commands and "PANTAI" in dc_commands
    assert "svc_portal" in dc_commands and "PortalSvc@2026!" in dc_commands
    assert "clin_user" in dc_commands and "ClinUser!2026" in dc_commands
    assert "hos_admin" in dc_commands and "HospAdmin@2026!" in dc_commands
    assert "svc_app" not in dc_commands
    assert "oxblood.lab" not in dc_commands

    ws = next(a for a in hospital["assets"] if a["role"] == "normal_workstation")
    ws_commands = "\n".join(
        command for phase in ws["windows_setup"]["phases"] for command in phase["commands"]
    )
    assert "pantai.lab" in ws_commands
    assert "clin_user.txt" in ws_commands
    assert "ws_user.txt" not in ws_commands


def test_runner_renders_hospital_dmz_smb_and_rsync_seed() -> None:
    from app.db import models
    from app.runners.mock_adapter import MockProxmoxAdapter
    from app.runners.runner import Runner

    spec = _load("hospital-pantai-damai")["spec"]
    runner = Runner(adapter=MockProxmoxAdapter())
    scenario_spec = {"flags": spec["flags"], "seed": spec["seed"], "networks": []}

    dmz = runner._build_seed_spec(
        asset=models.Asset(run_id=1, role="dmz_gateway", template="tpl-debian-base"),
        asset_spec={"role": "dmz_gateway", "template": "tpl-debian-base"},
        scenario_spec=scenario_spec,
    )
    assert dmz is not None
    app_py = dmz.files["/opt/oxblood-webapp/app.py"]
    compile(app_py, "app.py", "exec")
    assert "pantai-portal-2026" in app_py
    assert "red-hospital-portal.txt" in app_py
    assert "dc01.pantai.lab" in app_py
    assert "svc_portal" in app_py and "PortalSvc@2026!" in app_py
    assert "oxblood-admin-2024" not in app_py
    assert "svc_app" not in app_py

    fs = runner._build_seed_spec(
        asset=models.Asset(run_id=1, role="file_server", template="tpl-debian-base"),
        asset_spec={"role": "file_server", "template": "tpl-debian-base"},
        scenario_spec=scenario_spec,
    )
    assert fs is not None
    smb = fs.files["/etc/samba/smb.conf"]
    assert "workgroup = PANTAI" in smb
    assert "[PatientFiles]" in smb
    assert "Hospital patient records archive" in smb
    assert "CompanyFiles" not in smb

    bak = runner._build_seed_spec(
        asset=models.Asset(run_id=1, role="backup_server", template="tpl-debian-base"),
        asset_spec={"role": "backup_server", "template": "tpl-debian-base"},
        scenario_spec=scenario_spec,
    )
    assert bak is not None
    rsync = bak.files["/etc/rsyncd.conf"]
    assert "[patient-archives]" in rsync
    assert "Hospital backup archives" in rsync
    assert "[archives]" not in rsync


def test_bank_harimau_seed_defaults_still_render() -> None:
    from app.db import models
    from app.db.models import AssetStatus
    from app.runners.mock_adapter import MockProxmoxAdapter
    from app.runners.runner import Runner

    spec = _load("bank-harimau")["spec"]
    runner = Runner(adapter=MockProxmoxAdapter())
    scenario_spec = {"flags": spec["flags"], "networks": []}
    dmz = runner._build_seed_spec(
        asset=models.Asset(
            run_id=2, role="dmz_gateway", template="tpl-debian-base", status=AssetStatus.PLANNED
        ),
        asset_spec={"role": "dmz_gateway", "template": "tpl-debian-base"},
        scenario_spec=scenario_spec,
    )
    assert dmz is not None
    app_py = dmz.files["/opt/oxblood-webapp/app.py"]
    assert "oxblood-admin-2024" in app_py
    assert "red-dmz-foothold.txt" in app_py
    assert "svc_app" in app_py and "AppSvc@2024!" in app_py
    fs = runner._build_seed_spec(
        asset=models.Asset(run_id=2, role="file_server", template="tpl-debian-base"),
        asset_spec={"role": "file_server", "template": "tpl-debian-base"},
        scenario_spec=scenario_spec,
    )
    assert fs is not None
    assert "[CompanyFiles]" in fs.files["/etc/samba/smb.conf"]
