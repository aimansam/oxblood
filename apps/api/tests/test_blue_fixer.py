"""The Blue fix checker: building the check command, reading the result, and running it.

Covers the three fix kinds (a stolen account disabled, a share closed to guests, a backup
closed to strangers), the pure builders and parsers, and the executor against the database
and the mock adapter. A secret may ride in the guest command but must never reach ``detail``.
"""

from __future__ import annotations

import asyncio

import pytest
from app.db import models as auth_models
from app.db import models_drill as m
from app.runners.adapter import GuestExecResult
from app.runners.mock_adapter import MockProxmoxAdapter
from app.services.blue_fixer import (
    FixCheckResult,
    _build_credential,
    _build_rsync,
    _build_share,
    _parse_credential,
    _parse_rsync,
    _parse_share,
    run_fix_check,
)
from app.services.drill_service import create_drill, seed_drill_from_scenario
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

# The known credentials the bank scenario ships; the checks try these exact strings.
SVC = {"target": "dc01", "account": "oxblood\\svc_app", "secret": "AppSvc@2024!"}
SHARE = {
    "target": "file_server",
    "share": "CompanyFiles",
    "staff_account": "oxblood\\it_admin",
    "staff_secret": "ItAdmin!2026",
}
BACKUP = {
    "target": "backup_server",
    "module": "archives",
    "account": "bak_svc",
    "secret": "BakSvc!2026",
}


# --- pure builders (no DB) -------------------------------------------------------------


def test_credential_check_runs_on_windows_and_hides_no_marker():
    windows, script = _build_credential(SVC)
    assert windows is True
    assert "ValidateCredentials" in script
    assert "CRED_REJECTED" in script and "CRED_VALID" in script
    assert "svc_app" in script  # the SAM name, domain stripped
    assert "AppSvc@2024!" in script  # the secret rides in the command...


def test_share_and_rsync_checks_run_on_linux():
    s_win, s_script = _build_share(SHARE)
    r_win, r_script = _build_rsync(BACKUP)
    assert s_win is False and r_win is False
    assert "smbclient" not in s_script and "GUEST_RC=" in s_script and "STAFF_RC=" in s_script
    assert "rsync" in r_script and "ANON_RC=" in r_script and "AUTH_RC=" in r_script


def test_a_builder_without_its_params_declines():
    assert _build_credential({"target": "dc01"}) is None
    assert _build_share({"target": "file_server", "share": "X"}) is None
    assert _build_rsync({"target": "backup_server", "module": "archives"}) is None


# --- pure parsers (no DB) --------------------------------------------------------------


def test_credential_passes_when_the_password_is_refused():
    assert _parse_credential("CRED_REJECTED\n").passed is True
    assert _parse_credential("CRED_VALID\n").passed is False
    unknown = _parse_credential("")
    assert unknown.passed is False and unknown.ran is False


def test_share_passes_only_when_guests_are_out_and_staff_still_read():
    assert _parse_share("GUEST_RC=1\nSTAFF_RC=0\n").passed is True
    assert _parse_share("GUEST_RC=0\nSTAFF_RC=0\n").passed is False  # guests still in
    assert _parse_share("GUEST_RC=1\nSTAFF_RC=1\n").passed is False  # staff locked out
    bad = _parse_share("nothing here")
    assert bad.passed is False and bad.ran is False


def test_rsync_passes_only_when_strangers_are_out_and_the_account_works():
    assert _parse_rsync("ANON_RC=10\nAUTH_RC=0\n").passed is True
    assert _parse_rsync("ANON_RC=0\nAUTH_RC=0\n").passed is False  # anon still in
    assert _parse_rsync("ANON_RC=10\nAUTH_RC=5\n").passed is False  # account broken
    bad = _parse_rsync("")
    assert bad.passed is False and bad.ran is False


def test_no_detail_message_leaks_a_secret():
    for result in (
        _parse_credential("CRED_REJECTED"),
        _parse_credential("CRED_VALID"),
        _parse_share("GUEST_RC=1\nSTAFF_RC=0"),
        _parse_rsync("ANON_RC=1\nAUTH_RC=0"),
    ):
        assert "AppSvc@2024!" not in result.detail
        assert "ItAdmin!2026" not in result.detail
        assert "BakSvc!2026" not in result.detail


# --- executor against the database and the mock adapter --------------------------------


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@pytest.fixture
def sessionmaker():
    engine = isolated_engine()
    try:
        yield async_sessionmaker(bind=engine, expire_on_commit=False)
    finally:
        _run(engine.dispose())


def _fix(drill_id, key, kind, params):
    return m.DrillFix(
        drill_id=drill_id,
        fix_key=key,
        prompt="?",
        check_kind=kind,
        check_params=params,
        points=60,
        sort_order=0,
    )


def test_run_fix_check_targets_the_right_machine_and_hides_the_secret(sessionmaker):
    async def _case():
        async with sessionmaker() as s:
            scenario = auth_models.Scenario(
                name="bank-fixer",
                title="t",
                version=1,
                difficulty="advanced",
                duration_min=30,
                tags=[],
                authors=[],
                spec={"spec": {}},
            )
            s.add(scenario)
            await s.flush()
            run = auth_models.Run(scenario_id=scenario.id)
            s.add(run)
            await s.flush()
            for role, vmid in (("dc01", 100), ("file_server", 116), ("backup_server", 117)):
                s.add(
                    auth_models.Asset(
                        run_id=run.id, role=role, template="t", pve_vmid=vmid, pve_node="pve"
                    )
                )
            drill = await create_drill(s, title="Fixer Drill")
            s.add(_fix(drill.id, "f1-stop-svc-app", "credential_rejected", SVC))
            s.add(_fix(drill.id, "f3-close-share", "share_guest_closed", SHARE))
            s.add(_fix(drill.id, "f4-close-backup", "rsync_anon_closed", BACKUP))
            await s.commit()

            # Each machine answers as if the fix is in place.
            replies = {
                100: "CRED_REJECTED",
                116: "GUEST_RC=1\nSTAFF_RC=0",
                117: "ANON_RC=23\nAUTH_RC=0",
            }
            adapter = MockProxmoxAdapter(templates={"dc": 100, "fs": 116, "bak": 117})
            adapter.guest_responder = lambda vmid, script, windows: GuestExecResult(
                exit_code=0, stdout=replies[vmid], stderr=""
            )

            fixes = (
                (await s.execute(select(m.DrillFix).where(m.DrillFix.drill_id == drill.id)))
                .scalars()
                .all()
            )
            by_key = {f.fix_key: f for f in fixes}
            for key in ("f1-stop-svc-app", "f3-close-share", "f4-close-backup"):
                result = await run_fix_check(
                    s, drill_id=drill.id, fix=by_key[key], run_id=run.id, adapter=adapter
                )
                assert result.passed is True and result.ran is True
                for secret in ("AppSvc@2024!", "ItAdmin!2026", "BakSvc!2026"):
                    assert secret not in result.detail

            # The DC was checked with PowerShell on vmid 100; the file server over bash on 116.
            by_vmid = {vmid: win for vmid, _s, win in adapter.guest_commands}
            assert by_vmid[100] is True and by_vmid[116] is False and by_vmid[117] is False
            # The secret reached the command but not the returned detail.
            dc_script = next(sc for vmid, sc, _w in adapter.guest_commands if vmid == 100)
            assert "AppSvc@2024!" in dc_script

    _run(_case())


def test_run_fix_check_cannot_run_without_the_machine_or_a_known_kind(sessionmaker):
    async def _case():
        async with sessionmaker() as s:
            scenario = auth_models.Scenario(
                name="bank-fixer2",
                title="t",
                version=1,
                difficulty="advanced",
                duration_min=30,
                tags=[],
                authors=[],
                spec={"spec": {}},
            )
            s.add(scenario)
            await s.flush()
            run = auth_models.Run(scenario_id=scenario.id)
            s.add(run)
            await s.flush()
            # No assets provisioned at all.
            drill = await create_drill(s, title="Fixer Drill 2")
            s.add(_fix(drill.id, "f1", "credential_rejected", SVC))
            s.add(_fix(drill.id, "fx", "nonsense_kind", {"target": "dc01"}))
            await s.commit()
            fixes = (
                (await s.execute(select(m.DrillFix).where(m.DrillFix.drill_id == drill.id)))
                .scalars()
                .all()
            )
            by_key = {f.fix_key: f for f in fixes}
            adapter = MockProxmoxAdapter(templates={})

            missing = await run_fix_check(
                s, drill_id=drill.id, fix=by_key["f1"], run_id=run.id, adapter=adapter
            )
            assert missing.passed is False and missing.ran is False

            unknown = await run_fix_check(
                s, drill_id=drill.id, fix=by_key["fx"], run_id=run.id, adapter=adapter
            )
            assert unknown.passed is False and unknown.ran is False

    _run(_case())


def test_seed_copies_the_scenario_fixes_onto_the_drill(sessionmaker):
    async def _case():
        async with sessionmaker() as s:
            spec = {
                "spec": {
                    "blue": {
                        "fixes": [
                            {
                                "id": "f1-stop-svc-app",
                                "prompt": "Stop the stolen service account.",
                                "points": 60,
                                "position": "responder",
                                "nice": ["T1260", "S0806"],
                                "check": {"kind": "credential_rejected", **SVC},
                            },
                            {
                                "id": "f4-close-backup",
                                "prompt": "Close the backup to strangers.",
                                "points": 40,
                                "position": "responder",
                                "nice": ["T1251", "S0077"],
                                "check": {"kind": "rsync_anon_closed", **BACKUP},
                            },
                            {"id": "", "prompt": "no key", "check": {"kind": "x"}},  # skipped
                        ]
                    }
                }
            }
            scenario = auth_models.Scenario(
                name="bank-seed",
                title="t",
                version=1,
                difficulty="advanced",
                duration_min=30,
                tags=[],
                authors=[],
                spec=spec,
            )
            s.add(scenario)
            await s.flush()
            drill = await create_drill(s, title="Seed Drill")
            seeded = await seed_drill_from_scenario(s, drill, scenario)
            assert seeded["fixes"] == 2

            rows = (
                (
                    await s.execute(
                        select(m.DrillFix)
                        .where(m.DrillFix.drill_id == drill.id)
                        .order_by(m.DrillFix.sort_order)
                    )
                )
                .scalars()
                .all()
            )
            assert [r.fix_key for r in rows] == ["f1-stop-svc-app", "f4-close-backup"]
            f1 = rows[0]
            assert f1.check_kind == "credential_rejected"
            assert "kind" not in f1.check_params  # kind is split out into check_kind
            assert f1.check_params["account"] == "oxblood\\svc_app"
            assert f1.points == 60 and f1.position == "responder"

            # Seeding is idempotent: a second pass adds nothing.
            again = await seed_drill_from_scenario(s, drill, scenario)
            assert again["fixes"] == 0

    _run(_case())


def test_result_defaults_to_ran():
    assert FixCheckResult(True, "ok").ran is True
