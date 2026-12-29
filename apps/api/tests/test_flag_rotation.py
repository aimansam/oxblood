"""Per-round flag rotation: derived values, planting through the guest agent, safe failure."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml
from app.db import models
from app.db.base import Base
from app.db.models_drill import Drill, DrillFlag
from app.runners.flag_files import build_flag_seed
from app.runners.mock_adapter import MockProxmoxAdapter
from app.runners.runner import Runner, RunRequest
from app.services import flag_rotation
from app.services.flag_rotation import derive_flag_value, earlier_round_values, rotate_round_flags
from sqlalchemy.ext.asyncio import AsyncSession

from .pgutil import isolated_engine


def test_values_are_stable_and_differ_by_round_flag_and_drill_secret() -> None:
    a = derive_flag_value("seed", 1, "red-web")
    assert a == derive_flag_value("seed", 1, "red-web")
    assert a.startswith("FLAG{red-web_r1_") and a.endswith("}")
    assert (
        len({a, derive_flag_value("seed", 2, "red-web"), derive_flag_value("seed", 1, "blue-x")})
        == 3
    )
    assert derive_flag_value("other", 1, "red-web") != a
    assert earlier_round_values("seed", 3, "red-web") == {
        derive_flag_value("seed", 1, "red-web"),
        derive_flag_value("seed", 2, "red-web"),
    }


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(flag_rotation, "RETRY_AFTER_S", 0)


@pytest.fixture
def engine():
    eng = isolated_engine()
    yield eng
    import asyncio

    asyncio.run(eng.dispose())


@pytest.fixture
async def world(engine):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        scenario = models.Scenario(
            name="rot",
            title="rot",
            version=1,
            difficulty="beginner",
            duration_min=30,
            spec={
                "spec": {
                    "networks": [{"name": "n", "cidr": "10.10.0.0/24"}],
                    "assets": [
                        {"role": "web", "kind": "vm", "template": "tpl-x", "networks": ["n"]},
                        {"role": "db", "kind": "vm", "template": "tpl-x", "networks": ["n"]},
                    ],
                    "flags": [
                        {"id": "red-web", "side": "red", "planted_on_role": "web"},
                        {"id": "red-db", "side": "red", "planted_on_role": "db"},
                        {"id": "open-note", "side": "red"},
                    ],
                }
            },
        )
        session.add(scenario)
        await session.commit()
        adapter = MockProxmoxAdapter()
        adapter.seed_template("tpl-x", 9000)
        result = await Runner(adapter=adapter).start_run(
            RunRequest(scenario_id=scenario.id), session
        )
        drill = Drill(
            title="d",
            max_participants=20,
            scenario_id=scenario.id,
            environment_config={"provision_run_id": result.run_id},
        )
        session.add(drill)
        await session.flush()
        for i, name in enumerate(("red-web", "red-db", "open-note")):
            session.add(
                DrillFlag(drill_id=drill.id, name=name, value=f"FLAG{{old{i}}}", sort_order=i)
            )
        await session.commit()
        yield session, drill, adapter


async def _values(session, drill):
    from sqlalchemy import select

    rows = (
        await session.execute(select(DrillFlag).where(DrillFlag.drill_id == drill.id))
    ).scalars()
    return {f.name: f.value for f in rows}


@pytest.mark.asyncio
async def test_rotation_plants_then_saves_and_leaves_machineless_flags_alone(world) -> None:
    session, drill, adapter = world
    before = len(getattr(adapter, "seeds_applied", []))
    report = await rotate_round_flags(session, drill, 1, adapter)

    assert report["status"] == "rotated" and sorted(report["rotated"]) == ["red-db", "red-web"]
    values = await _values(session, drill)
    assert values["open-note"] == "FLAG{old2}"  # nothing to plant on: untouched
    seed = drill.environment_config["flag_seed"]
    assert values["red-web"] == derive_flag_value(seed, 1, "red-web")
    planted = {
        seed_spec.files["/opt/oxblood/flags/red-web.txt"].strip()
        for (_vm, _node, seed_spec) in adapter.seeds_applied[before:]
        if seed_spec.files and "/opt/oxblood/flags/red-web.txt" in seed_spec.files
    }
    assert planted == {values["red-web"]}  # the machine holds exactly what the database holds

    second = await rotate_round_flags(session, drill, 2, adapter)
    assert second["status"] == "rotated"
    assert (await _values(session, drill))["red-web"] != values["red-web"]
    assert drill.environment_config["flag_seed"] == seed  # one secret per drill


@pytest.mark.asyncio
async def test_a_failed_plant_keeps_the_old_value(world) -> None:
    session, drill, adapter = world
    real = adapter.apply_guest_seed

    async def flaky(vmid, node, seed):
        if "/opt/oxblood/flags/red-db.txt" in (seed.files or {}):
            raise RuntimeError("guest agent timeout")
        await real(vmid, node, seed)

    adapter.apply_guest_seed = flaky  # type: ignore[method-assign]
    report = await rotate_round_flags(session, drill, 1, adapter)

    assert report["status"] == "partial"
    assert report["rotated"] == ["red-web"]
    assert report["failed"][0]["flag"] == "red-db" and "timeout" in report["failed"][0]["error"]
    values = await _values(session, drill)
    assert values["red-db"] == "FLAG{old1}"  # still matches what is on the machine
    assert values["red-web"].startswith("FLAG{red-web_r1_")


@pytest.mark.asyncio
async def test_no_range_means_no_rotation(world) -> None:
    session, drill, _ = world
    drill.environment_config = {}
    report = await rotate_round_flags(session, drill, 1, None)
    assert report["status"] == "skipped"
    assert (await _values(session, drill))["red-web"] == "FLAG{old0}"


@pytest.mark.asyncio
async def test_separate_matches_get_a_value_per_team_planted_only_on_their_own_copy(world) -> None:
    from app.db.models_drill import DrillRound, DrillTeam, DrillTeamFlag
    from sqlalchemy import select

    session, drill, adapter = world
    runner = Runner(adapter=adapter)
    second = await runner.start_run(RunRequest(scenario_id=drill.scenario_id, instance=2), session)
    drill.environment_config = {
        **drill.environment_config,
        "match_mode": "separate",
        "match_runs": {"2": second.run_id},
    }
    for position, match in enumerate((1, 2, 1, 2), start=1):
        session.add(
            DrillTeam(drill_id=drill.id, name=f"T{position}", position=position, match_number=match)
        )
    await session.flush()
    teams = (await session.execute(select(DrillTeam).order_by(DrillTeam.position))).scalars().all()
    session.add(
        DrillRound(
            drill_id=drill.id,
            number=1,
            name="Round 1",
            status="active",
            assignments={str(t.id): {"side": "red" if t.position <= 2 else "blue"} for t in teams},
        )
    )
    await session.commit()

    before = len(adapter.seeds_applied)
    report = await rotate_round_flags(session, drill, 1, adapter)
    assert report["status"] == "rotated"
    rows = (await session.execute(select(DrillTeamFlag))).scalars().all()
    web = {r.team_id: r.value for r in rows if r.flag_name == "red-web"}
    # Red teams are T1 (match 1) and T2 (match 2): one value each, and they differ.
    assert set(web) == {teams[0].id, teams[1].id} and len(set(web.values())) == 2

    from app.db.models import Asset

    owner = {}
    for asset in (await session.execute(select(Asset))).scalars():
        owner[asset.pve_vmid] = asset.run_id
    first_run = drill.environment_config["provision_run_id"]
    planted = {}
    for vmid, _node, spec in adapter.seeds_applied[before:]:
        if spec.files and "/opt/oxblood/flags/red-web.txt" in spec.files:
            planted[owner[vmid]] = spec.files["/opt/oxblood/flags/red-web.txt"].strip()
    assert planted == {first_run: web[teams[0].id], second.run_id: web[teams[1].id]}


_BANK_SPEC = {"seed": {"bank_web": {"user_flag_id": "red-user", "root_flag_id": "red-root"}}}
_DMZ_TEMPLATE = "tpl-debian-dmz-web-2026.12.2"


def _seed(role: str, template: str, flag_id: str, value: str = "FLAG{new}", spec=None):
    return build_flag_seed(
        role=role, template=template, scenario_spec=spec or {}, flag_id=flag_id, value=value
    )


def test_bank_web_flags_go_where_the_challenges_read_them() -> None:
    root = _seed("dmz_gateway", _DMZ_TEMPLATE, "red-root", spec=_BANK_SPEC)
    assert root.files == {"/root/root.txt": "FLAG{new}\n"} and not root.runcmd

    user = _seed("dmz_gateway_2", _DMZ_TEMPLATE, "red-user", spec=_BANK_SPEC)
    script = "\n".join(user.runcmd or [])
    assert "flag='FLAG{new}'" in script and "/opt/oxblood/bank-web" in script
    assert not user.files and (user.timeout_seconds or 0) > 45
    assert subprocess.run(["sh", "-n"], input=script, text=True).returncode == 0

    # Any other flag there, or the same template without the bank stack, is an ordinary file.
    other = _seed("dmz_gateway", _DMZ_TEMPLATE, "red-extra", spec=_BANK_SPEC)
    assert list(other.files or {}) == ["/opt/oxblood/flags/red-extra.txt"]
    hospital = _seed("dmz_gateway", _DMZ_TEMPLATE, "red-user")
    assert list(hospital.files or {}) == ["/opt/oxblood/flags/red-user.txt"]


def _run_user_flag_script(tmp_path: Path, *, up_works: bool) -> tuple[int, str, str]:
    """Run the real script against a stand-in docker and curl."""
    stack = tmp_path / "stack"
    stack.mkdir()
    (stack / ".env").write_text("WEB_DOMAIN=x.lab\nUSER_FLAG=FLAG{old}\nCMDI_PORT=1\n")
    tools = tmp_path / "bin"
    tools.mkdir()
    (tools / "docker").write_text(
        '#!/bin/sh\necho "$*" >> ../calls\n'
        'case "$*" in\n'
        "  *printenv*) sed -n 's/^USER_FLAG=//p' .env ;;\n"
        f'  *" up "*) grep -q old .env || exit {0 if up_works else 1} ;;\n'
        "esac\n"
    )
    (tools / "curl").write_text("#!/bin/sh\nprintf 200\n")
    for tool in tools.iterdir():
        tool.chmod(0o755)
    seed = _seed("dmz_gateway", _DMZ_TEMPLATE, "red-user", spec=_BANK_SPEC)
    script = "set -eu\n" + "\n".join(seed.runcmd or [])
    done = subprocess.run(
        ["sh", "-c", script.replace("/opt/oxblood/bank-web", str(stack))],
        env={"PATH": f"{tools}:/usr/bin:/bin"},
        capture_output=True,
        text=True,
    )
    assert sorted(p.name for p in stack.iterdir()) == [".env"]
    return done.returncode, (stack / ".env").read_text(), (tmp_path / "calls").read_text()


def test_bank_web_user_flag_script_applies_the_value(tmp_path) -> None:
    code, env, calls = _run_user_flag_script(tmp_path, up_works=True)
    assert code == 0
    assert "USER_FLAG=FLAG{new}\n" in env and "FLAG{old}" not in env
    assert "WEB_DOMAIN=x.lab\n" in env and "CMDI_PORT=1\n" in env
    assert "restart -t 2 edge-public" in calls


def test_bank_web_user_flag_script_puts_the_old_value_back_on_failure(tmp_path) -> None:
    code, env, calls = _run_user_flag_script(tmp_path, up_works=False)
    assert code != 0
    assert "USER_FLAG=FLAG{old}\n" in env and "FLAG{new}" not in env
    assert calls.count(" up ") == 2  # the attempt, then the old value again


def test_windows_flags_are_written_with_powershell() -> None:
    seed = _seed("dc01", "tpl-win2022-ad-auto", "blue-x", "FLAG{it's}")
    assert not seed.files and not seed.runcmd
    script = "\n".join(seed.windows_commands or [])
    assert "Set-Content -Path 'C:\\oxblood\\flags\\blue-x.txt' -Value 'FLAG{it''s}'" in script
    assert script.startswith("$ErrorActionPreference = 'Stop'")


def test_linux_flags_do_not_lock_other_files_under_opt_oxblood() -> None:
    seed = _seed("file_server", "tpl-debian-base", "red-file")
    assert seed.runcmd == ["chmod 700 /opt/oxblood/flags"]


@pytest.mark.parametrize(
    "path",
    sorted((Path(__file__).resolve().parents[3] / "scenarios").glob("*.scenario.yaml")),
    ids=lambda p: p.name,
)
def test_every_machine_flag_is_planted_when_the_range_is_built(path) -> None:
    spec = yaml.safe_load(path.read_text())["spec"]
    runner = Runner(MockProxmoxAdapter())
    assets = {a["role"]: a for a in spec["assets"]}
    for flag in spec.get("flags") or []:
        role = flag.get("planted_on_role")
        if role not in assets:
            continue
        asset = models.Asset(run_id=1, role=role, template=assets[role].get("template") or "")
        seed = runner._build_seed_spec(asset=asset, asset_spec=assets[role], scenario_spec=spec)
        assert seed is not None, flag["id"]
        # The guest runs only the phases when there are any.
        ran = (
            [c for phase in seed.windows_phases for c in phase["commands"]]
            if seed.windows_phases
            else [
                *(seed.windows_commands or []),
                *(seed.runcmd or []),
                *(seed.files or {}).values(),
            ]
        )
        assert any(flag["value"] in text for text in ran), flag["id"]
