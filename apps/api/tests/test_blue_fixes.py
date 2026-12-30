"""Scoring a Blue team's fixes: the open gate, the check flow, and the skill it shows."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.db.models import Asset, Run, Scenario, User
from app.db.models_drill import (
    Drill,
    DrillFix,
    DrillFixCheck,
    DrillParticipant,
    DrillScoreEvent,
    DrillStatus,
)
from app.runners.adapter import GuestExecResult
from app.runners.mock_adapter import MockProxmoxAdapter
from app.services import blue_fixes as fixes
from app.services import skills
from app.services import teams as svc
from app.services.competition_flags import CompetitionError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

DC01 = 100  # the domain controller that answers the credential checks
RESPONDER_NICE = ["T1260", "S0806"]  # a real blue Incident-Response task + skill


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def maker():
    engine = isolated_engine()
    yield async_sessionmaker(engine, expire_on_commit=False)
    run(engine.dispose())


async def _world(db):
    """A live drill with one Blue team, a running round, and two credential fixes on the DC."""
    scenario = Scenario(
        name="bank-fixes",
        title="t",
        version=1,
        difficulty="advanced",
        duration_min=60,
        tags=[],
        authors=[],
        spec={"spec": {}},
    )
    db.add(scenario)
    await db.flush()
    run_row = Run(scenario_id=scenario.id)
    db.add(run_row)
    await db.flush()
    db.add(Asset(run_id=run_row.id, role="dc01", template="t", pve_vmid=DC01, pve_node="pve"))

    drill = Drill(
        title="Fix trial",
        max_participants=20,
        status=DrillStatus.ACTIVE,
        scenario_id=scenario.id,
        actual_start_at=datetime.now(UTC),
    )
    db.add(drill)
    await db.flush()
    for sub in ("red1", "blue1"):
        u = User(sub=sub, password_hash="x", role="blue")
        db.add(u)
        await db.flush()
        db.add(DrillParticipant(drill_id=drill.id, user_id=u.id, role="blue", status="registered"))
    # f1 holds when svc_app is refused; f2 is a second DC credential (used for the failing case).
    db.add(
        DrillFix(
            drill_id=drill.id,
            fix_key="f1-stop-svc-app",
            prompt="Stop svc_app.",
            check_kind="credential_rejected",
            check_params={
                "target": "dc01",
                "account": "oxblood\\svc_app",
                "secret": "AppSvc@2024!",
            },
            points=60,
            position="responder",
            nice=RESPONDER_NICE,
            sort_order=0,
        )
    )
    db.add(
        DrillFix(
            drill_id=drill.id,
            fix_key="f2-stop-ws-user",
            prompt="Stop ws_user.",
            check_kind="credential_rejected",
            check_params={"target": "dc01", "account": "oxblood\\ws_user", "secret": "WsUser!2026"},
            points=60,
            position="responder",
            nice=RESPONDER_NICE,
            sort_order=1,
        )
    )
    # f3 targets a machine that is not provisioned, so its check can never run.
    db.add(
        DrillFix(
            drill_id=drill.id,
            fix_key="f3-close-share",
            prompt="Close the share.",
            check_kind="share_guest_closed",
            check_params={
                "target": "file_server",
                "share": "CompanyFiles",
                "staff_account": "oxblood\\it_admin",
                "staff_secret": "ItAdmin!2026",
            },
            points=40,
            position="responder",
            nice=RESPONDER_NICE,
            sort_order=2,
        )
    )
    await db.commit()

    teams = await svc.ensure_teams(db, drill.id, 2)
    await svc.plan_rounds(db, drill.id, 1)
    round_ = await svc.start_round(db, drill.id, 1)
    blue = next(t for t in teams if svc.side_for_team(round_, t.id) == "blue")
    blue_user = (await db.execute(select(User.id).where(User.sub == "blue1"))).scalar_one()
    await svc.assign_member(db, drill.id, blue_user, blue.id)
    return drill, run_row.id, blue, blue_user, round_


def _passing_adapter(output="CRED_REJECTED"):
    adapter = MockProxmoxAdapter(templates={"dc": DC01})
    adapter.guest_responder = lambda vmid, script, windows: GuestExecResult(
        exit_code=0, stdout=output, stderr=""
    )
    return adapter


def _fix(fixes_rows, key):
    return next(f for f in fixes_rows if f.fix_key == key)


def test_fixing_opens_thirty_minutes_in_or_when_a_referee_opens_it(maker):
    async def go():
        async with maker() as db:
            drill, _run_id, _blue, _bu, round_ = await _world(db)
            now = datetime.now(UTC)
            # Just started: closed.
            assert fixes.fixing_is_open(drill, round_, now=now) is False
            # Forty minutes in: open.
            round_.started_at = now - timedelta(minutes=40)
            assert fixes.fixing_is_open(drill, round_, now=now) is True
            # Back to the start, but the referee opens this round: open.
            round_.started_at = now
            await fixes.open_fixing(db, drill.id, round_id=round_.id)
            await db.refresh(drill)
            assert fixes.fixing_is_open(drill, round_, now=now) is True

    run(go())


def test_a_fix_scores_once_and_shows_the_responder_skill(maker):
    async def go():
        async with maker() as db:
            drill, run_id, blue, blue_user, round_ = await _world(db)
            round_.started_at = datetime.now(UTC) - timedelta(minutes=40)  # fixing open
            await db.commit()
            rows = (
                (await db.execute(select(DrillFix).where(DrillFix.drill_id == drill.id)))
                .scalars()
                .all()
            )
            f1 = _fix(rows, "f1-stop-svc-app")

            ctx = await fixes.answer_context(db, drill.id, blue_user, fallback_side="blue")
            adapter = _passing_adapter()

            first = await fixes.check_fix(db, ctx, fix_id=f1.id, run_id=run_id, adapter=adapter)
            assert first == {
                "passed": True,
                "ran": True,
                "awarded": True,
                "already": False,
                "points_earned": 60,
                "first_blood_bonus": 15,
                "detail": "The stolen password is refused.",
                "learned": first["learned"],
            }
            assert first["learned"] is not None

            # Checking again changes nothing: the points are already theirs.
            again = await fixes.check_fix(db, ctx, fix_id=f1.id, run_id=run_id, adapter=adapter)
            assert (
                again["passed"] is True and again["awarded"] is False and again["already"] is True
            )
            assert again["points_earned"] == 0

            # One fix ledger row, worth 60; two check rows (both passing).
            fix_points = (
                await db.execute(
                    select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
                        DrillScoreEvent.drill_id == drill.id, DrillScoreEvent.kind == "fix"
                    )
                )
            ).scalar_one()
            assert fix_points == 60
            checks = (
                await db.execute(
                    select(func.count())
                    .select_from(DrillFixCheck)
                    .where(DrillFixCheck.fix_id == f1.id)
                )
            ).scalar_one()
            assert checks == 2

            # The Responder skill now shows in the blue player's record.
            got = await skills.practised(db, drill.id, blue_user)
            assert any("incident response" in s["label"].lower() for s in got)

    run(go())


def test_a_fix_that_does_not_hold_or_cannot_run_scores_nothing(maker):
    async def go():
        async with maker() as db:
            drill, run_id, blue, blue_user, round_ = await _world(db)
            round_.started_at = datetime.now(UTC) - timedelta(minutes=40)
            await db.commit()
            rows = (
                (await db.execute(select(DrillFix).where(DrillFix.drill_id == drill.id)))
                .scalars()
                .all()
            )
            ctx = await fixes.answer_context(db, drill.id, blue_user, fallback_side="blue")

            # f2 still open on the DC: the password works, so the fix does not hold.
            f2 = _fix(rows, "f2-stop-ws-user")
            bad = await fixes.check_fix(
                db, ctx, fix_id=f2.id, run_id=run_id, adapter=_passing_adapter("CRED_VALID")
            )
            assert bad["passed"] is False and bad["awarded"] is False and bad["points_earned"] == 0
            # A failing check is still recorded for the audit.
            assert (
                await db.execute(
                    select(func.count())
                    .select_from(DrillFixCheck)
                    .where(DrillFixCheck.fix_id == f2.id)
                )
            ).scalar_one() == 1

            # f3's machine is not provisioned: the check cannot run, so nothing is recorded.
            f3 = _fix(rows, "f3-close-share")
            cant = await fixes.check_fix(
                db, ctx, fix_id=f3.id, run_id=run_id, adapter=_passing_adapter()
            )
            assert cant["ran"] is False and cant["awarded"] is False
            assert (
                await db.execute(
                    select(func.count())
                    .select_from(DrillFixCheck)
                    .where(DrillFixCheck.fix_id == f3.id)
                )
            ).scalar_one() == 0

            # No fix points on the ledger at all.
            assert (
                await db.execute(
                    select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
                        DrillScoreEvent.drill_id == drill.id, DrillScoreEvent.kind == "fix"
                    )
                )
            ).scalar_one() == 0

    run(go())


def test_check_is_refused_before_fixing_opens_and_for_non_blue(maker):
    async def go():
        async with maker() as db:
            drill, run_id, blue, blue_user, round_ = await _world(db)
            rows = (
                (await db.execute(select(DrillFix).where(DrillFix.drill_id == drill.id)))
                .scalars()
                .all()
            )
            f1 = _fix(rows, "f1-stop-svc-app")
            ctx = await fixes.answer_context(db, drill.id, blue_user, fallback_side="blue")

            # Round just started: fixing is not open.
            with pytest.raises(CompetitionError) as closed:
                await fixes.check_fix(
                    db, ctx, fix_id=f1.id, run_id=run_id, adapter=_passing_adapter()
                )
            assert closed.value.status == 409

            # Open it, but a Red player still may not run the fixes.
            round_.started_at = datetime.now(UTC) - timedelta(minutes=40)
            await db.commit()
            red_user = (await db.execute(select(User.id).where(User.sub == "red1"))).scalar_one()
            red_team = next(
                t
                for t in await svc.ensure_teams(db, drill.id, 2)
                if svc.side_for_team(round_, t.id) == "red"
            )
            await svc.assign_member(db, drill.id, red_user, red_team.id)
            red_ctx = await fixes.answer_context(db, drill.id, red_user, fallback_side="red")
            with pytest.raises(CompetitionError) as not_blue:
                await fixes.check_fix(
                    db, red_ctx, fix_id=f1.id, run_id=run_id, adapter=_passing_adapter()
                )
            assert not_blue.value.status == 409

    run(go())


def test_team_fix_status_tracks_passed_and_the_latest_note(maker):
    async def go():
        async with maker() as db:
            drill, run_id, blue, blue_user, round_ = await _world(db)
            round_.started_at = datetime.now(UTC) - timedelta(minutes=40)
            await db.commit()
            rows = (
                (await db.execute(select(DrillFix).where(DrillFix.drill_id == drill.id)))
                .scalars()
                .all()
            )
            f1 = _fix(rows, "f1-stop-svc-app")
            ctx = await fixes.answer_context(db, drill.id, blue_user, fallback_side="blue")

            await fixes.check_fix(db, ctx, fix_id=f1.id, run_id=run_id, adapter=_passing_adapter())
            status = await fixes.team_fix_status(db, ctx)
            assert status[f1.id]["passed"] is True
            assert status[f1.id]["detail"] == "The stolen password is refused."
            # A fix never checked has no status row.
            assert _fix(rows, "f2-stop-ws-user").id not in status

    run(go())


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-q"])
