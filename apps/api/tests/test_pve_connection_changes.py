"""Changing the Proxmox connection: what may be left out, and what has to wait."""

from __future__ import annotations

import asyncio

import pytest
from app.core.auth import sign_token
from app.db.models_drill import Drill, DrillStatus
from app.db.session import get_sessionmaker
from app.services import proxmox
from app.services.proxmox import ProxmoxAPIError, set_db_overlay

URL = "/api/v1/admin/pve-config"


def admin():
    return {"X-Oxblood-Token": sign_token("root", "admin", 3600)}


SAVED = {
    "host": "https://192.0.2.10",
    "port": 8006,
    "user": "ox@pve",
    "token_id": "ox@pve!drill",
    "token_secret": "the-saved-secret",
    "verify_ssl": False,
    "node": "hv1",
    "clone_storage": "local-lvm",
    "seed_snippet_storage": "local",
}
SAME = {k: SAVED[k] for k in ("host", "port", "node", "clone_storage", "seed_snippet_storage")}


@pytest.fixture
def connected(client, monkeypatch):
    monkeypatch.setattr("app.services.proxmox.get_version", lambda: {"version": "9"})
    monkeypatch.setattr(
        "app.routers.admin.pve_config.list_storage",
        lambda: [
            {"storage": "local-lvm", "content": ["images"], "active": True},
            {"storage": "other", "content": ["images"], "active": True},
            {"storage": "local", "content": ["snippets"], "active": True},
        ],
    )
    set_db_overlay(dict(SAVED))
    yield client
    set_db_overlay(None)


def _live():
    async def go():
        async with get_sessionmaker()() as db:
            db.add(Drill(title="Bank", max_participants=5, status=DrillStatus.ACTIVE))
            await db.commit()

    asyncio.run(go())


def test_the_token_stays_when_it_is_left_out(connected):
    res = connected.post(URL, headers=admin(), json={**SAME, "clone_storage": "other"})
    assert res.status_code == 200, res.text
    assert "the-saved-secret" not in res.text
    now = proxmox._DB_OVERLAY
    assert (now["token_secret"], now["user"], now["clone_storage"]) == (
        "the-saved-secret",
        "ox@pve",
        "other",
    )


@pytest.mark.parametrize(
    "change", [{"host": "https://198.51.100.7"}, {"port": 9000}, {"token_id": "ox@pve!other"}]
)
def test_the_saved_secret_is_never_sent_to_another_host_or_with_another_token(
    connected, monkeypatch, change
):
    def asked():
        raise AssertionError("Proxmox must not be asked")

    monkeypatch.setattr("app.services.proxmox.get_version", asked)
    res = connected.post(URL, headers=admin(), json={**SAME, **change})
    assert res.status_code == 422
    assert "again" in res.text or "new token" in res.text
    assert proxmox._DB_OVERLAY == SAVED


def test_another_host_waits_until_the_exercise_is_over_but_a_new_token_does_not(connected):
    _live()
    elsewhere = {**SAME, "host": "https://198.51.100.7", "token_secret": "x"}
    refused = connected.post(URL, headers=admin(), json=elsewhere)
    assert refused.status_code == 409 and "Bank" in refused.json()["detail"]
    assert connected.delete(URL, headers=admin()).status_code == 409
    assert proxmox._DB_OVERLAY == SAVED
    renewed = {**SAME, "token_id": "ox@pve!new", "token_secret": "renewed"}
    assert connected.post(URL, headers=admin(), json=renewed).status_code == 200


def test_a_failed_check_says_whether_proxmox_refused_or_was_silent(connected, monkeypatch):
    def fails(text):
        def ask():
            raise ProxmoxAPIError(text)

        monkeypatch.setattr("app.services.proxmox.get_version", ask)
        return connected.post(URL, headers=admin(), json=SAME).json()["detail"]

    assert "refused this user and token" in fails("401 Unauthorized")
    assert "did not answer at https://192.0.2.10" in fails("timed out")


def test_the_answer_says_where_the_servers_own_settings_lead(connected, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings.proxmox, "host", "https://192.0.2.99")
    assert connected.get(URL, headers=admin()).json()["env_host"] == "https://192.0.2.99"
