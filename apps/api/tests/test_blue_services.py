"""The Blue service checker: building the user-like check, reading the result, and running it."""

from __future__ import annotations

import asyncio

import pytest
from app.db import models as auth_models
from app.db import models_drill as m
from app.runners.adapter import GuestExecResult
from app.runners.mock_adapter import MockProxmoxAdapter
from app.services.blue_services import (
    ServiceCheckResult,
    _build_backup,
    _build_file,
    _build_http,
    _build_signin,
    _parse_backup,
    _parse_file,
    _parse_http,
    _parse_signin,
    run_service_check,
)
from app.services.drill_service import create_drill, seed_drill_from_scenario
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

WWW = {"target": "dmz_gateway", "url": "http://localhost/"}
SIGNIN = {"target": "dc01", "account": "oxblood\\it_admin", "secret": "ItAdmin!2026"}
SHARE = {
    "target": "file_server",
    "share": "CompanyFiles",
    "account": "oxblood\\it_admin",
    "secret": "ItAdmin!2026",
}
BACKUP = {
    "target": "backup_server",
    "module": "archives",
    "account": "bak_svc",
    "secret": "BakSvc!2026",
}


# --- pure builders (no DB) -------------------------------------------------------------


def test_http_check_runs_on_linux_and_reads_the_status_code():
    windows, script = _build_http(WWW)
    assert windows is False
    assert "curl" in script and "HTTP=" in script and "http://localhost/" in script


def test_http_check_opens_the_site_by_name_at_the_machines_own_address():
    _, script = _build_http({"url": "https://a.lab:31443/", "address": "10.30.10.40"})
    assert "--connect-to '::10.30.10.40:'" in script and "'https://a.lab:31443/'" in script


def test_signin_check_runs_on_windows():
    windows, script = _build_signin(SIGNIN)
    assert windows is True
    assert "ValidateCredentials" in script and "it_admin" in script
    assert "ItAdmin!2026" in script  # the secret rides in the command...


def test_file_and_backup_checks_run_on_linux():
    f_win, f_script = _build_file(SHARE)
    b_win, b_script = _build_backup(BACKUP)
    assert f_win is False and b_win is False
    assert "smbclient" not in f_script and "SMB=" in f_script
    assert "rsync" in b_script and "RSYNC=" in b_script


def test_a_builder_without_its_params_declines():
    assert _build_http({"target": "dmz_gateway"}) is None
    assert _build_signin({"target": "dc01"}) is None
    assert _build_file({"target": "file_server", "share": "X"}) is None
    assert _build_backup({"target": "backup_server", "module": "archives"}) is None


# --- pure parsers (no DB) --------------------------------------------------------------


def test_http_is_up_on_a_2xx_or_3xx_reply():
    assert _parse_http("HTTP=200").up is True
    assert _parse_http("HTTP=301").up is True
    assert _parse_http("HTTP=503").up is False
    assert _parse_http("HTTP=000").up is False  # curl could not connect
    none = _parse_http("")
    assert none.up is False and none.ran is False


def test_signin_file_and_backup_read_their_markers():
    assert _parse_signin("CRED_VALID").up is True
    assert _parse_signin("CRED_REJECTED").up is False
    assert _parse_signin("").ran is False
    assert _parse_file("SMB=0").up is True
    assert _parse_file("SMB=1").up is False
    assert _parse_file("").ran is False
    assert _parse_backup("RSYNC=0").up is True
    assert _parse_backup("RSYNC=23").up is False
    assert _parse_backup("").ran is False


def test_no_detail_message_leaks_a_secret():
    for result in (
        _parse_signin("CRED_VALID"),
        _parse_signin("CRED_REJECTED"),
        _parse_file("SMB=0"),
        _parse_backup("RSYNC=0"),
    ):
        assert "ItAdmin!2026" not in result.detail and "BakSvc!2026" not in result.detail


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


def _service(drill_id, key, kind, params):
    return m.DrillService(
        drill_id=drill_id,
        service_key=key,
        name=key,
        check_kind=kind,
        check_params=params,
        sort_order=0,
    )


def test_run_service_check_targets_the_right_machine(sessionmaker):
    async def _case():
        async with sessionmaker() as s:
            scenario = auth_models.Scenario(
                name="bank-svc",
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
            for role, vmid in (
                ("dmz_gateway", 111),
                ("dc01", 100),
                ("file_server", 116),
                ("backup_server", 117),
            ):
                s.add(
                    auth_models.Asset(
                        run_id=run.id, role=role, template="t", pve_vmid=vmid, pve_node="pve"
                    )
                )
            drill = await create_drill(s, title="Service Drill")
            s.add(_service(drill.id, "www", "http_ok", WWW))
            s.add(_service(drill.id, "signin", "domain_signin", SIGNIN))
            s.add(_service(drill.id, "share", "file_readable", SHARE))
            s.add(_service(drill.id, "backup", "backup_pull", BACKUP))
            await s.commit()

            replies = {111: "HTTP=200", 100: "CRED_VALID", 116: "SMB=0", 117: "RSYNC=0"}
            adapter = MockProxmoxAdapter(templates={"w": 111, "d": 100, "f": 116, "b": 117})
            adapter.guest_responder = lambda vmid, script, windows: GuestExecResult(
                exit_code=0, stdout=replies[vmid], stderr=""
            )

            rows = (
                (await s.execute(select(m.DrillService).where(m.DrillService.drill_id == drill.id)))
                .scalars()
                .all()
            )
            for svc in rows:
                res = await run_service_check(
                    s, drill_id=drill.id, service=svc, run_id=run.id, adapter=adapter
                )
                assert res.up is True and res.ran is True

            by_vmid = {vmid: win for vmid, _s, win in adapter.guest_commands}
            assert by_vmid[100] is True  # the DC sign-in is PowerShell
            assert by_vmid[111] is False and by_vmid[116] is False and by_vmid[117] is False

    _run(_case())


def test_run_service_check_cannot_run_without_the_machine_or_a_known_kind(sessionmaker):
    async def _case():
        async with sessionmaker() as s:
            scenario = auth_models.Scenario(
                name="bank-svc2",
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
            drill = await create_drill(s, title="Service Drill 2")
            s.add(_service(drill.id, "www", "http_ok", WWW))  # no dmz_gateway asset
            s.add(_service(drill.id, "weird", "nonsense", {"target": "dmz_gateway"}))
            await s.commit()
            rows = {
                r.service_key: r
                for r in (
                    await s.execute(
                        select(m.DrillService).where(m.DrillService.drill_id == drill.id)
                    )
                )
                .scalars()
                .all()
            }
            adapter = MockProxmoxAdapter(templates={})

            missing = await run_service_check(
                s, drill_id=drill.id, service=rows["www"], run_id=run.id, adapter=adapter
            )
            assert missing.up is False and missing.ran is False
            unknown = await run_service_check(
                s, drill_id=drill.id, service=rows["weird"], run_id=run.id, adapter=adapter
            )
            assert unknown.up is False and unknown.ran is False

    _run(_case())


def test_seed_copies_the_scenario_services_onto_the_drill(sessionmaker):
    async def _case():
        async with sessionmaker() as s:
            spec = {
                "spec": {
                    "blue": {
                        "services": [
                            {
                                "id": "www-public",
                                "name": "Public website",
                                "check": {"kind": "http_ok", **WWW},
                            },
                            {
                                "id": "backup",
                                "name": "Backup service",
                                "check": {"kind": "backup_pull", **BACKUP},
                            },
                            {"id": "", "name": "no key", "check": {"kind": "http_ok"}},  # skipped
                        ]
                    }
                }
            }
            scenario = auth_models.Scenario(
                name="bank-svc-seed",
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
            drill = await create_drill(s, title="Seed Services")
            seeded = await seed_drill_from_scenario(s, drill, scenario)
            assert seeded["services"] == 2
            rows = (
                (
                    await s.execute(
                        select(m.DrillService)
                        .where(m.DrillService.drill_id == drill.id)
                        .order_by(m.DrillService.sort_order)
                    )
                )
                .scalars()
                .all()
            )
            assert [r.service_key for r in rows] == ["www-public", "backup"]
            assert rows[0].check_kind == "http_ok"
            assert "kind" not in rows[0].check_params
            assert rows[0].check_params["url"] == "http://localhost/"
            # Idempotent.
            again = await seed_drill_from_scenario(s, drill, scenario)
            assert again["services"] == 0

    _run(_case())


def test_result_defaults_to_ran():
    assert ServiceCheckResult(True, "ok").ran is True


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-q"])
