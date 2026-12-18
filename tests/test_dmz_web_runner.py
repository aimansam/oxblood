"""DMZ web / Bank Harimau web runner seed and OpenVPN DNS push tests."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = "tpl-debian-dmz-web-2026.12.2"


def _load(name: str) -> dict:
    return yaml.safe_load(
        (ROOT / "scenarios" / f"{name}.scenario.yaml").read_text(encoding="utf-8")
    )


def _seed(runner, name: str, template: str = TEMPLATE):
    from app.db import models
    from app.db.models import AssetStatus

    spec = _load(name)["spec"]
    return runner._build_seed_spec(
        asset=models.Asset(
            run_id=7, role="dmz_gateway", template=template, status=AssetStatus.PLANNED
        ),
        asset_spec={"role": "dmz_gateway", "template": template},
        scenario_spec=spec,
    )


def test_hospital_dmz_web_seed_renders_hospital_profile() -> None:
    from app.runners.mock_adapter import MockProxmoxAdapter
    from app.runners.runner import Runner

    dmz = _seed(Runner(adapter=MockProxmoxAdapter()), "hospital-pantai-damai")
    assert dmz is not None
    assert dmz.timeout_seconds is not None and dmz.timeout_seconds >= 300
    assert "/opt/oxblood-webapp/app.py" not in dmz.files
    env = dmz.files["/opt/oxblood/dmz-web/.env"]
    assert "WEB_DOMAIN=pantaidamai.lab" in env
    assert "AD_DOMAIN=pantai.lab" in env
    assert "CAREERS_HOST=careers.pantaidamai.lab" in env
    assert "WEBMIN_ADMIN_PASSWORD=W3bmin-It-Ops!2026" in env
    assert "PIVOT_USER=svc_portal" in env
    assert "PIVOT_PASSWORD=PortalSvc@2026!" in env
    assert "PIVOT_HOST=dc01.pantai.lab" in env
    assert "FLAG{" not in env
    assert "/opt/oxblood/flags/red-hospital-portal.txt" in dmz.files
    dns_internal = dmz.files["/opt/oxblood/dmz-web/infra/dns/dns-internal/dnsmasq.conf"]
    assert "server=/pantai.lab/10.30.40.10" in dns_internal
    assert "chat.pantaidamai.lab" in dns_internal
    assert "bankharimau" not in dns_internal
    nginx_public = dmz.files["/opt/oxblood/dmz-web/infra/nginx/public.conf"]
    assert "careers.pantaidamai.lab" in nginx_public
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


def test_bank_harimau_web_seed_renders_htb_user_and_root_flags() -> None:
    from app.runners.mock_adapter import MockProxmoxAdapter
    from app.runners.runner import Runner

    dmz = _seed(Runner(adapter=MockProxmoxAdapter()), "bank-harimau")
    assert dmz is not None
    assert dmz.timeout_seconds is not None and dmz.timeout_seconds >= 300
    assert "/opt/oxblood-webapp/app.py" not in dmz.files
    env = dmz.files["/opt/oxblood/bank-web/.env"]
    assert "USER_FLAG=FLAG{bank_web_user}" in env
    assert "WEB_DOMAIN=bankharimau.lab" in env
    assert "SQLI_DB_PASSWORD=SqliUser!2026" in env
    assert dmz.files["/root/root.txt"].strip() == "FLAG{bank_web_root}"
    assert "/opt/oxblood/flags/red-root.txt" not in dmz.files
    assert "/opt/oxblood/flags/red-user.txt" not in dmz.files
    joined = "\n".join(dmz.runcmd or [])
    assert "/opt/oxblood/bank-web" in joined
    assert "compose.registry.yaml" in joined
    assert "--pull never --no-build" in joined
    assert "seed-all.sh" in joined


def test_openvpn_ccd_pushes_side_specific_dns_and_search_domains() -> None:
    from app.runners.openvpn import build_ccd_files

    server = {"red": {"ip": "10.201.10.2"}, "blue": {"ip": "10.201.20.2"}}
    for name in ("bank-harimau", "hospital-pantai-damai"):
        entry = _load(name)["spec"]["entry"]
        ccd = build_ccd_files(server, entry=entry)
        red = ccd["/etc/openvpn/oxblood/ccd/red"]
        blue = ccd["/etc/openvpn/oxblood/ccd/blue"]
        assert 'push "dhcp-option DNS 10.30.10.40"' in red
        assert "10.30.40.40" not in red
        assert 'push "dhcp-option DNS 10.30.40.40"' in blue


def test_scenarios_use_shared_dmz_web_template_and_dns() -> None:
    for name, domain in (
        ("bank-harimau", "bankharimau.lab"),
        ("hospital-pantai-damai", "pantaidamai.lab"),
    ):
        scenario = _load(name)
        assert scenario["metadata"]["version"] in (2, 13)
        dmz = next(asset for asset in scenario["spec"]["assets"] if asset["role"] == "dmz_gateway")
        assert dmz["template"] == TEMPLATE
        assert scenario["spec"]["entry"]["red"]["dns"] == ["10.30.10.40"]
        assert scenario["spec"]["entry"]["blue"]["dns"] == ["10.30.40.40"]
        assert domain in scenario["spec"]["entry"]["red"]["search"]


def test_bank_scenario_uses_htb_flags_and_dead_end_sqli() -> None:
    spec = _load("bank-harimau")["spec"]
    flags = {f["id"]: f for f in spec["flags"]}
    assert "red-user" in flags and "red-root" in flags
    assert "red-dmz-foothold" not in flags
    assert flags["red-user"]["objective"] in spec["objectives"]["red"]
    assert flags["red-root"]["objective"] in spec["objectives"]["red"]
    detail = spec["vulnerabilities"][0]["detail"]
    assert "SQLi dead end" in detail
    assert "network.bankharimau.lab:31443" in detail
    assert "Docker" in detail
    assert spec["seed"]["bank_web"]["user_flag_id"] == "red-user"
    assert spec["seed"]["bank_web"]["root_flag_id"] == "red-root"
