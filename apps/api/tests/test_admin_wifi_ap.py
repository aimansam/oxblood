"""Admin Wi-Fi AP settings endpoint tests."""

from __future__ import annotations

from app.core.auth import sign_token


def test_wifi_ap_config_requires_admin(client) -> None:
    assert client.get("/api/v1/admin/wifi-ap").status_code == 401
    red = {"X-Oxblood-Token": sign_token("red-1", "red", 3600)}
    assert client.get("/api/v1/admin/wifi-ap", headers=red).status_code == 403


def test_wifi_ap_config_returns_defaults(client) -> None:
    admin = {"X-Oxblood-Token": sign_token("admin-1", "admin", 3600)}
    r = client.get("/api/v1/admin/wifi-ap", headers=admin)
    assert r.status_code == 200
    body = r.json()
    assert body["ssid"] == "OxBlood-Range"
    # The repo is public, so no password may come from it.
    assert body["passphrase"] is None
    assert body["gateway"] == "192.168.50.1"
    assert body["portal_url"] == "http://oxblood:5000/app/"
    assert "opvn" not in body
    assert "ap setup" in body["host_setup_command"]


def test_the_command_is_safe_to_paste_and_leaves_the_password_out(client, monkeypatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "wifi_ap_ssid", "Range; reboot")
    monkeypatch.setattr(settings, "wifi_ap_passphrase", "only-on-this-server")
    admin = {"X-Oxblood-Token": sign_token("admin-1", "admin", 3600)}
    body = client.get("/api/v1/admin/wifi-ap", headers=admin).json()
    assert body["passphrase"] == "only-on-this-server"
    assert "--ssid 'Range; reboot'" in body["host_setup_command"]
    assert "only-on-this-server" not in body["host_setup_command"]
