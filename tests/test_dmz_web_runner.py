"""DMZ web challenge runner seed and OpenVPN DNS push tests."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str) -> dict:
    return yaml.safe_load(
        (ROOT / "scenarios" / f"{name}.scenario.yaml").read_text(encoding="utf-8")
    )


def test_dmz_web_seed_uses_new_template_stack_and_pivot_message() -> None:
    from app.db import models
    from app.db.models import AssetStatus
    from app.runners.mock_adapter import MockProxmoxAdapter
    from app.runners.runner import Runner

    spec = _load("bank-harimau")["spec"]
    runner = Runner(adapter=MockProxmoxAdapter())
    template = "tpl-debian-dmz-web-2026.12.1"
    dmz = runner._build_seed_spec(
        asset=models.Asset(
            run_id=7, role="dmz_gateway", template=template, status=AssetStatus.PLANNED
        ),
        asset_spec={"role": "dmz_gateway", "template": template},
        scenario_spec={"flags": spec["flags"], "networks": spec["networks"]},
    )
    assert dmz is not None
    assert dmz.timeout_seconds is not None and dmz.timeout_seconds >= 300
    assert "/opt/oxblood-webapp/app.py" not in dmz.files
    env = dmz.files["/opt/oxblood/dmz-web/.env"]
    assert "WEBMIN_ADMIN_PASSWORD=W3bmin-It-Ops!2026" in env
    assert "PIVOT_USER=svc_app" in env
    assert "PIVOT_PASSWORD=AppSvc@2024!" in env
    assert "PIVOT_HOST=dc01.oxblood.lab" in env
    assert "FLAG{" not in env
    assert "/opt/oxblood/flags/red-dmz-foothold.txt" in dmz.files
    compile(
        dmz.files["/opt/oxblood/dmz-web/scripts/seed-dmz-pivot.py"],
        "seed-dmz-pivot.py",
        "exec",
    )
    joined = "\n".join(dmz.runcmd or [])
    assert "compose.registry.yaml" in joined
    assert "--pull never --no-build" in joined
    assert "seed-all.sh" in joined
    assert "seed-dmz-pivot.py" in joined


def test_openvpn_ccd_pushes_side_specific_dns_and_search_domains() -> None:
    from app.runners.openvpn import build_ccd_files

    server = {
        "red": {"ip": "10.201.10.2"},
        "blue": {"ip": "10.201.20.2"},
    }
    entry = _load("bank-harimau")["spec"]["entry"]
    ccd = build_ccd_files(server, entry=entry)
    red = ccd["/etc/openvpn/oxblood/ccd/red"]
    blue = ccd["/etc/openvpn/oxblood/ccd/blue"]
    assert 'push "dhcp-option DNS 10.30.10.40"' in red
    assert 'push "dhcp-option DOMAIN bankharimau.lab"' in red
    assert "10.30.40.40" not in red
    assert 'push "dhcp-option DNS 10.30.40.40"' in blue
    assert 'push "dhcp-option DOMAIN-ROUTE bankharimau.lab"' in blue
    assert 'push "dhcp-option DOMAIN-ROUTE oxblood.lab"' in blue


def test_bank_harimau_v12_uses_dmz_web_template_and_new_entry_dns() -> None:
    scenario = _load("bank-harimau")
    spec = scenario["spec"]
    assert scenario["metadata"]["version"] == 12
    dmz = next(asset for asset in spec["assets"] if asset["role"] == "dmz_gateway")
    assert dmz["template"] == "tpl-debian-dmz-web-2026.12.1"
    assert spec["entry"]["red"]["dns"] == ["10.30.10.40"]
    assert spec["entry"]["blue"]["dns"] == ["10.30.40.40"]
