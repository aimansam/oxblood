"""Blue's sign-ins: what is put on the machines, and when the repair account works."""

from __future__ import annotations

import asyncio
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from app.db.models import Asset, Run, Scenario
from app.db.models_drill import Drill, DrillFix, DrillRound, DrillStatus
from app.runners.adapter import GuestExecResult
from app.runners.blue_accounts import blue_account, linux_seed, repair_lock_script
from app.runners.mock_adapter import MockProxmoxAdapter
from app.runners.openvpn import (
    build_openvpn_gateway_files_and_commands,
    generate_run_openvpn,
    routed_networks,
)
from app.services.blue_repair_access import sync_repair_access
from app.services.guest_smb import list_share
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

BANK = yaml.safe_load(
    (Path(__file__).parents[3] / "scenarios/bank-harimau.scenario.yaml").read_text()
)["spec"]
SPEC = {
    "blue": {
        "accounts": {
            "investigation": {"user": "look", "password": "Look!2026"},
            "repair": {"user": "mend", "password": "Mend!2026"},
            "backup": {"user": "bak", "password": "Back!2026"},
        }
    }
}


# --- what goes on the machines ----------------------------------------------------------


def test_a_scenario_without_blue_accounts_gets_none():
    assert blue_account({}, "repair") is None
    for role in ("file_server", "backup_server", "dmz_gateway"):
        assert linux_seed(role, {}) == ({}, [])


def test_each_machine_gets_only_the_accounts_it_needs():
    files, commands = linux_seed("dmz_gateway", SPEC)
    text = "\n".join(commands)
    assert "usermod -aG adm,docker look" in text and "mend" not in text
    assert list(files) == ["/etc/ssh/sshd_config.d/10-oxblood-blue.conf"]

    files, commands = linux_seed("file_server", SPEC)
    text = "\n".join(commands)
    assert "smbpasswd -a -s look" in text
    assert "/etc/samba/smb.conf" in files["/etc/sudoers.d/oxblood-repair"]
    assert "Match User look,mend" in files["/etc/ssh/sshd_config.d/10-oxblood-blue.conf"]

    files, commands = linux_seed("backup_server", SPEC)
    assert files["/etc/rsyncd.secrets"] == "bak:Back!2026\n"
    assert "chmod 600 /etc/rsyncd.secrets" in commands
    assert "/etc/rsyncd.conf" in files["/etc/sudoers.d/oxblood-repair"]

    assert linux_seed("vpn_gateway", SPEC) == ({}, [])


def test_the_repair_account_starts_locked():
    for role in ("file_server", "backup_server"):
        _, commands = linux_seed(role, SPEC)
        assert commands.index("usermod -e 1 mend") > commands.index(
            "echo 'mend:Mend!2026' | chpasswd"
        )
    assert repair_lock_script("file_server", "mend", unlocked=True)[1].startswith("usermod -e -1 ")
    assert repair_lock_script("file_server", "mend", unlocked=False)[1].startswith("usermod -e 1 ")
    windows, script = repair_lock_script("dc01", "mend", unlocked=True)
    assert windows and "Enable-ADAccount" in script and "-eq $true" in script


def test_the_bank_names_all_three_and_makes_the_repair_account_on_the_domain():
    names = {use: blue_account(BANK, use) for use in ("investigation", "repair", "backup")}
    assert all(names.values())
    dc = next(a for a in BANK["assets"] if a["role"] == "dc01")
    setup = yaml.safe_dump(dc, width=10_000)
    assert names["repair"][0] in setup and names["repair"][1] in setup
    # The checks sign in with the same accounts the machines are given.
    blue = BANK["blue"]
    share = next(f["check"] for f in blue["fixes"] if f["check"]["kind"] == "share_guest_closed")
    assert (share["staff_account"].split("\\")[-1], share["staff_secret"]) == names["investigation"]
    backup = next(s["check"] for s in blue["services"] if s["check"]["kind"] == "backup_pull")
    assert (backup["account"], backup["secret"]) == names["backup"]


def test_the_share_check_is_a_script_the_shell_accepts():
    line = list_share("SMB", "Finance$", "OXBLOOD\\look", "pa'ss word")
    assert subprocess.run(["bash", "-n", "-c", line], check=False).returncode == 0
    assert "smbclient" not in line
    # Where Samba's library is missing nothing is printed, which reads as "could not check".
    out = subprocess.run(
        ["bash", "-c", f"python3() {{ return 1; }}; {line}"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.stdout == ""


# --- the way to the backup network -------------------------------------------------------


def test_the_vpn_gateway_reaches_the_backup_network_from_the_side_that_is_allowed():
    gateway = next(a for a in BANK["assets"] if a["role"] == "vpn_gateway")
    assert routed_networks(gateway, BANK) == {"10.30.60.0/24": "10.30.40.1"}
    assert routed_networks(gateway, {**BANK, "routing_policy": {"rules": []}}) == {}

    _, commands = build_openvpn_gateway_files_and_commands(
        generate_run_openvpn(),
        entry=BANK["entry"],
        networks=BANK["networks"],
        routes={"10.30.60.0/24": "10.30.40.1"},
    )
    assert "ip route replace 10.30.60.0/24 via 10.30.40.1" in commands


# --- when it is unlocked -----------------------------------------------------------------


@pytest.fixture
def maker():
    engine = isolated_engine()
    yield async_sessionmaker(engine, expire_on_commit=False)
    asyncio.run(engine.dispose())


def test_the_repair_account_is_let_in_with_the_fixing_phase_and_locked_again(maker):
    seen: list[tuple[int, str]] = []
    answer = {"stdout": "REPAIR_OK"}

    def respond(vmid, script, windows):
        seen.append((vmid, script))
        return GuestExecResult(exit_code=0, stdout=answer["stdout"], stderr="")

    adapter = MockProxmoxAdapter(templates={"a": 100, "b": 116, "c": 117})
    adapter.guest_responder = respond

    async def go():
        async with maker() as db:
            scenario = Scenario(
                name="s",
                title="S",
                version=1,
                difficulty="advanced",
                duration_min=60,
                tags=[],
                authors=[],
                spec={"spec": SPEC},
            )
            db.add(scenario)
            await db.flush()
            run_row = Run(scenario_id=scenario.id)
            db.add(run_row)
            await db.flush()
            for role, vmid in (("dc01", 100), ("file_server", 116), ("backup_server", 117)):
                db.add(
                    Asset(run_id=run_row.id, role=role, template="t", pve_vmid=vmid, pve_node="p")
                )
            now = datetime.now(UTC)
            drill = Drill(
                title="d",
                max_participants=20,
                status=DrillStatus.ACTIVE,
                scenario_id=scenario.id,
                actual_start_at=now,
                environment_config={"provision_run_id": run_row.id},
            )
            db.add(drill)
            await db.flush()
            db.add(
                DrillFix(
                    drill_id=drill.id,
                    fix_key="f",
                    prompt="p",
                    check_kind="credential_rejected",
                    check_params={},
                    points=40,
                )
            )
            round_ = DrillRound(
                drill_id=drill.id,
                number=1,
                name="Round 1",
                status="active",
                assignments={},
                started_at=now,
            )
            db.add(round_)
            await db.commit()

            async def tick():
                seen.clear()
                changed = await sync_repair_access(db, adapter=adapter)
                return bool(changed), [vmid for vmid, _ in seen], " ".join(s for _, s in seen)

            changed, machines, text = await tick()
            assert changed and machines == [100, 116, 117] and "Disable-ADAccount" in text
            assert await tick() == (False, [], "")  # nothing new to do

            round_.started_at = now - timedelta(hours=1)  # fixing is open
            await db.commit()
            answer["stdout"] = ""  # a machine that does not do it is tried again
            assert (await tick())[0] is False
            answer["stdout"] = "REPAIR_OK"
            changed, machines, text = await tick()
            assert changed and machines == [100, 116, 117] and "Enable-ADAccount" in text

            round_.status = "finished"
            await db.commit()
            changed, _, text = await tick()
            assert changed and "Disable-ADAccount" in text

            drill.environment_config = {
                **drill.environment_config,
                "range_reset": {"status": "resetting"},
            }
            await db.commit()
            assert await tick() == (False, [], "")

    asyncio.run(go())
