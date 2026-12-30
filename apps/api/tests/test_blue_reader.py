"""The Blue scoring reader: parsing logs, picking the first event, and recording it."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from app.db import models as auth_models
from app.db import models_drill as m
from app.runners.adapter import GuestExecResult
from app.runners.mock_adapter import MockProxmoxAdapter
from app.services.blue_reader import (
    collect_observations,
    internal_vpn_ignore,
    parse_rsync_log,
    parse_security_log,
    parse_web_log,
    read_round,
    resolve_event,
)
from app.services.drill_service import create_drill
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

IGNORE = ["10.30.40.5", "10.201.20.0/24"]  # Blue's VPN gateway address and overlay

# iso | account | ip | logontype  (what the DC01 PowerShell prints)
DC01 = "\n".join(
    [
        "2026-12-30T10:00:05.1234567Z|svc_app|10.30.40.40|3",  # Red's first real sign-in
        "2026-12-30T10:05:00.0Z|ws_user|10.30.40.40|3",  # Red's second account
        "2026-12-30T09:59:00.0Z|it_admin|10.30.40.5|3",  # Blue investigating: ignored
        "2026-12-30T09:58:00.0Z|DC01$|10.30.40.40|3",  # machine account: dropped at parse
        "2026-12-30T10:01:00.0Z|svc_app|10.30.40.40|2",  # interactive logon: dropped at parse
        "2026-12-30T09:57:00.0Z|SYSTEM|-|3",  # well-known: dropped at parse
        "junk without enough pipes",
    ]
)

# docker logs -t: a leading RFC3339 stamp, then the nginx access line.
WEB = "\n".join(
    [
        "2026-12-30T10:02:03.123456789Z 10.30.10.5 - - [30/Dec/2026:10:02:03 +0000] "
        '"GET /files/documents/it-handover.txt HTTP/1.1" 200 1234',
        "2026-12-30T10:03:00.000000000Z 10.30.10.5 - - [30/Dec/2026:10:03:00 +0000] "
        '"GET /documents/it-handover.txt HTTP/1.1" 404 0',
    ]
)

# rsyncd log, already narrowed to "rsync on" lines by the read command's grep.
RSYNC = "\n".join(
    [
        "2026/12/30 10:07:30 [123] rsync on archives/ from unknown (10.30.40.40)",
        "2026/12/30 10:08:00 [124] rsync on archives/ from unknown (10.30.40.5)",
    ]
)


# --- pure parsing and first-event logic (no DB) ----------------------------------------


def test_security_parse_drops_machines_well_known_and_local_logons():
    events = parse_security_log(DC01)
    assert [e.account for e in events] == ["it_admin", "svc_app", "ws_user"]


def test_first_internal_logon_skips_blue_and_takes_the_earliest():
    first = resolve_event("first_internal_logon", parse_security_log(DC01), IGNORE)
    assert first is not None and first.account == "svc_app" and first.source_ip == "10.30.40.40"
    assert first.at == datetime(2026, 12, 30, 10, 0, 5, 123456, tzinfo=UTC)


def test_second_account_logon_is_the_first_different_account():
    second = resolve_event("first_second_account_logon", parse_security_log(DC01), IGNORE)
    assert second is not None and second.account == "ws_user"
    assert second.at == datetime(2026, 12, 30, 10, 5, 0, tzinfo=UTC)


def test_only_blue_address_leaves_nothing_to_find():
    only_blue = "2026-12-30T10:00:00.0Z|it_admin|10.30.40.5|3"
    assert resolve_event("first_internal_logon", parse_security_log(only_blue), IGNORE) is None


def test_web_download_is_the_earliest_handover_hit():
    first = resolve_event("first_handover_download", parse_web_log(WEB), IGNORE)
    assert first is not None
    assert first.at == datetime(2026, 12, 30, 10, 2, 3, 123456, tzinfo=UTC)
    assert first.source_ip == "10.30.10.5"


def test_rsync_transfer_skips_blues_own_fetch():
    first = resolve_event("first_transfer", parse_rsync_log(RSYNC), IGNORE)
    assert first is not None and first.source_ip == "10.30.40.40"
    assert first.at == datetime(2026, 12, 30, 10, 7, 30, tzinfo=UTC)


def test_internal_vpn_ignore_is_host_five_of_the_internal_vlan():
    spec = {"networks": [{"name": "internal_vlan", "cidr": "10.30.40.0/24"}]}
    assert internal_vpn_ignore(spec) == ["10.30.40.5"]


def _q(qid: int, source: str, event: str, field: str) -> m.DrillQuestion:
    return m.DrillQuestion(id=qid, source=source, event=event, field=field)


def test_collect_reads_every_field_off_its_source():
    questions = [
        _q(1, "dc01_security_log", "first_internal_logon", "source_ip"),
        _q(2, "dc01_security_log", "first_internal_logon", "account"),
        _q(3, "dmz_web_log", "first_handover_download", "time"),
        _q(4, "dc01_security_log", "first_internal_logon", "time"),
        _q(5, "dc01_security_log", "first_second_account_logon", "time"),
        _q(6, "backup_rsync_log", "first_transfer", "time"),
    ]
    outputs = {"dc01_security_log": DC01, "dmz_web_log": WEB, "backup_rsync_log": RSYNC}
    found = collect_observations(questions, outputs, IGNORE)
    assert found[1].value == "10.30.40.40"
    assert found[2].value == "svc_app"
    assert found[3].at == datetime(2026, 12, 30, 10, 2, 3, 123456, tzinfo=UTC)
    assert found[4].at == datetime(2026, 12, 30, 10, 0, 5, 123456, tzinfo=UTC)
    assert found[5].at == datetime(2026, 12, 30, 10, 5, 0, tzinfo=UTC)
    assert found[6].at == datetime(2026, 12, 30, 10, 7, 30, tzinfo=UTC)
    assert all(o.evidence for o in found.values())


def test_setup_blues_accounts_and_the_servers_own_checks_are_not_the_attack():
    log = "\n".join(
        [
            "2026-12-30T09:00:00.0Z|Administrator|10.30.40.21|3",  # WS01 joining the domain
            "2026-12-30T10:00:01.0Z|it_admin|10.30.40.40|3",  # a service check
            "2026-12-30T10:00:02.0Z|svc_app|10.30.40.10|3",  # DC01 to itself: a fix check
            "2026-12-30T10:00:03.0Z|svc_app|fe80::1|3",
            "2026-12-30T10:04:00.0Z|svc_app|10.30.40.40|3",
        ]
    )
    found = collect_observations(
        [_q(1, "dc01_security_log", "first_internal_logon", "source_ip")],
        {"dc01_security_log": log},
        IGNORE,
        since=datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
        ignore_accounts=["IT_admin"],
        own_address={"dc01_security_log": "10.30.40.10"},
    )
    assert found[1].value == "10.30.40.40"
    assert found[1].at == datetime(2026, 12, 30, 10, 4, tzinfo=UTC)


def test_collect_skips_a_source_that_did_not_answer():
    assert (
        collect_observations([_q(1, "backup_rsync_log", "first_transfer", "time")], {}, IGNORE)
        == {}
    )


# --- read_round against the database and the mock adapter ------------------------------


def _run(coro):
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


@pytest.fixture
def sessionmaker():
    async def _build():
        engine = isolated_engine()
        return engine, async_sessionmaker(bind=engine, expire_on_commit=False)

    engine, maker = _run(_build())
    try:
        yield maker
    finally:
        _run(engine.dispose())


def test_read_round_stores_the_first_event_and_is_idempotent(sessionmaker):
    async def _case():
        async with sessionmaker() as s:
            scenario = auth_models.Scenario(
                name="bank-reader",
                title="Bank Reader",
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
            for role, vmid in (("dc01", 100), ("dmz_gateway", 111), ("backup_server", 117)):
                s.add(
                    auth_models.Asset(
                        run_id=run.id, role=role, template="t", pve_vmid=vmid, pve_node="pve"
                    )
                )
            drill = await create_drill(s, title="Reader Drill")
            specs = [
                ("q1-entry-host", "dc01_security_log", "first_internal_logon", "source_ip"),
                ("q4-dc-signin", "dc01_security_log", "first_internal_logon", "time"),
                ("q3-doc-download", "dmz_web_log", "first_handover_download", "time"),
                ("q6-backup-copy", "backup_rsync_log", "first_transfer", "time"),
            ]
            for sort, (key, source, event, field) in enumerate(specs):
                s.add(
                    m.DrillQuestion(
                        drill_id=drill.id,
                        question_key=key,
                        prompt="?",
                        source=source,
                        event=event,
                        field=field,
                        sort_order=sort,
                    )
                )
            await s.commit()

            adapter = MockProxmoxAdapter(templates={"dc": 100, "dmz": 111, "bak": 117})
            by_vmid = {100: DC01, 111: WEB, 117: RSYNC}
            adapter.guest_responder = lambda vmid, script, windows: GuestExecResult(
                exit_code=0, stdout=by_vmid[vmid], stderr=""
            )

            found = await read_round(
                s,
                drill_id=drill.id,
                run_id=run.id,
                round_id=None,
                adapter=adapter,
                ignore_sources=["10.30.40.5"],
            )
            assert len(found) == 4
            # DC01 is read with PowerShell; the Linux hosts with bash.
            windows_for = {vmid: win for vmid, _s, win in adapter.guest_commands}
            assert (
                windows_for[100] is True and windows_for[111] is False and windows_for[117] is False
            )

            stored = (
                (
                    await s.execute(
                        select(m.DrillQuestionObservation).where(
                            m.DrillQuestionObservation.drill_id == drill.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(stored) == 4
            entry = next(o for o in stored if o.observed_value == "10.30.40.40")
            assert "svc_app" in entry.evidence

            # A second pass finds the same events but adds no rows (earliest is kept).
            await read_round(
                s,
                drill_id=drill.id,
                run_id=run.id,
                round_id=None,
                adapter=adapter,
                ignore_sources=["10.30.40.5"],
            )
            again = (
                (
                    await s.execute(
                        select(m.DrillQuestionObservation).where(
                            m.DrillQuestionObservation.drill_id == drill.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(again) == 4

    _run(_case())
