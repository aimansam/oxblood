"""The development test range must be usable only on an install that opted in to it."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml
from app.core.auth import Role, sign_token
from app.core.config import get_settings
from app.db import models
from app.db.base import Base
from app.services.pve_setup import load_scenarios
from app.services.scenario_sync import sync_files
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .pgutil import isolated_engine

SCENARIOS = Path(__file__).resolve().parents[3] / "scenarios"
DEV_FILE = SCENARIOS / "dev" / "dev-range.scenario.yaml"


@pytest.fixture
def switch(monkeypatch):
    """Set the two settings that decide it, as a deployment would."""

    def _set(dev_scenarios: str | None, env: str = "dev") -> None:
        monkeypatch.delenv("OXBLOOD_DEV_SCENARIOS", raising=False)
        if dev_scenarios is not None:
            monkeypatch.setenv("OXBLOOD_DEV_SCENARIOS", dev_scenarios)
        monkeypatch.setenv("OXBLOOD_ENV", env)
        get_settings.cache_clear()

    yield _set
    monkeypatch.undo()
    get_settings.cache_clear()


@pytest.fixture
async def session():
    engine = isolated_engine()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSession(engine, expire_on_commit=False) as s:
        yield s
    await engine.dispose()


async def _active(session) -> set[str]:
    rows = await session.execute(
        select(models.Scenario.name).where(models.Scenario.archived_at.is_(None))
    )
    return set(rows.scalars())


def test_every_scenario_in_the_dev_folder_is_marked():
    files = list((SCENARIOS / "dev").rglob("*.scenario.y*ml"))
    assert files
    for path in files:
        assert yaml.safe_load(path.read_text())["metadata"].get("dev_only") is True, path.name


@pytest.mark.parametrize(
    ("dev_scenarios", "env", "offered"),
    [
        (None, "dev", False),  # what a live install that never set OXBLOOD_ENV looks like
        ("false", "dev", False),
        ("true", "staging", False),
        ("true", "production", False),
        ("true", "dev", True),
    ],
)
async def test_offered_and_synced_only_when_switched_on(
    switch, session, dev_scenarios, env, offered
):
    switch(dev_scenarios, env)
    catalog, errors = load_scenarios(SCENARIOS)
    assert not errors
    names = {s.name for s in catalog}
    assert ("dev-range" in names) is offered
    assert {"bank-harimau", "hospital-pantai-damai"} <= names

    report = await sync_files(session, [SCENARIOS])
    assert report.ok
    assert await _active(session) == names


async def test_switching_off_archives_an_installed_one(switch, session, tmp_path):
    shutil.copy(DEV_FILE, tmp_path)
    switch("true")
    await sync_files(session, [tmp_path])
    assert await _active(session) == {"dev-range"}
    switch("false")
    report = await sync_files(session, [tmp_path])
    assert report.archived == ["dev-range"]
    assert await _active(session) == set()


def test_admin_cannot_get_round_the_switch(client, switch):
    headers = {"X-Oxblood-Token": sign_token("admin-test", Role.ADMIN.value, 3600)}
    text = DEV_FILE.read_text()

    def post(path: str, **kwargs):
        return client.post(path, headers=headers, **kwargs)

    switch("true")
    assert post("/api/v1/scenarios", json={"yaml": text}).status_code == 200
    assert client.delete("/api/v1/scenarios/dev-range", headers=headers).status_code == 200
    assert post("/api/v1/scenarios/dev-range/restore").status_code == 200
    assert client.delete("/api/v1/scenarios/dev-range", headers=headers).status_code == 200

    switch(None)
    assert post("/api/v1/scenarios", json={"yaml": text}).status_code == 403
    assert post("/api/v1/scenarios", json={"path": str(DEV_FILE)}).status_code == 403
    assert post("/api/v1/scenarios/dev-range/restore").status_code == 403
    assert post("/api/v1/admin/scenarios/dev-range/install").status_code == 404
