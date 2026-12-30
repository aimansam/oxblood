"""The Blue incident report: the on/off switch, saving a draft, the prefilled times, and submitting."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.db.models import Asset, Run, Scenario, User
from app.db.models_drill import (
    Drill,
    DrillParticipant,
    DrillQuestion,
    DrillQuestionAnswer,
    DrillReport,
    DrillRound,
    DrillStatus,
)
from app.services import blue_report as report
from app.services import teams as svc
from app.services.competition_flags import CompetitionError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def maker():
    engine = isolated_engine()
    yield async_sessionmaker(engine, expire_on_commit=False)
    run(engine.dispose())


async def _world(db, *, enabled=True, captain_is_blue1=True):
    """A live team drill with the report on, a running round, and one correct time answer."""
    scenario = Scenario(
        name="bank-report",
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
    db.add(Asset(run_id=run_row.id, role="dc01", template="t", pve_vmid=100, pve_node="pve"))
    drill = Drill(
        title="Report trial",
        max_participants=20,
        status=DrillStatus.ACTIVE,
        scenario_id=scenario.id,
        actual_start_at=datetime.now(UTC),
        environment_config={"blue_report": {"enabled": enabled}},
    )
    db.add(drill)
    await db.flush()
    users = {}
    for sub in ("blue1", "blue2"):
        u = User(sub=sub, password_hash="x", role="blue")
        db.add(u)
        await db.flush()
        db.add(DrillParticipant(drill_id=drill.id, user_id=u.id, role="blue", status="registered"))
        users[sub] = u.id
    # One time question the team answered correctly, for the prefill.
    q = DrillQuestion(
        drill_id=drill.id,
        question_key="q4",
        prompt="When did they sign in?",
        source="dc01_security_log",
        event="first_internal_logon",
        field="time",
        points=40,
        sort_order=0,
    )
    db.add(q)
    await db.flush()
    await db.commit()

    teams = await svc.ensure_teams(db, drill.id, 2)
    await svc.plan_rounds(db, drill.id, 1)
    round_ = await svc.start_round(db, drill.id, 1)
    blue = next(t for t in teams if svc.side_for_team(round_, t.id) == "blue")
    await svc.assign_member(db, drill.id, users["blue1"], blue.id)
    await svc.assign_member(db, drill.id, users["blue2"], blue.id)
    await svc.set_captain(db, drill.id, blue.id, users["blue1" if captain_is_blue1 else "blue2"])
    # blue1's correct time answer, for the prefill.
    db.add(
        DrillQuestionAnswer(
            drill_id=drill.id,
            question_id=q.id,
            round_id=round_.id,
            team_id=blue.id,
            user_id=users["blue1"],
            answer_text="10:05",
            is_correct=True,
            points_earned=40,
            attempt_number=1,
        )
    )
    await db.commit()
    return drill, blue, users, round_


def test_the_report_offers_five_parts_and_the_teams_correct_times(maker):
    async def go():
        async with maker() as db:
            drill, blue, users, _round = await _world(db)
            ctx = await report.report_context(db, drill.id, users["blue1"], fallback_side="blue")
            out = await report.get_report(db, ctx)
            assert out["enabled"] is True and out["status"] == "draft"
            assert [p["key"] for p in out["parts"]] == [
                "what_happened",
                "timeline",
                "affected",
                "actions",
                "prevention",
            ]
            assert out["prefill"] == [{"prompt": "When did they sign in?", "answer": "10:05"}]
            assert out["is_captain"] is True and out["can_submit"] is True

    run(go())


def test_any_blue_player_saves_a_draft_but_only_the_captain_submits(maker):
    async def go():
        async with maker() as db:
            drill, blue, users, _round = await _world(db)
            # blue2 (not captain) saves a draft.
            ctx2 = await report.report_context(db, drill.id, users["blue2"], fallback_side="blue")
            saved = await report.save_report(
                db, ctx2, answers={"what_happened": "An account was stolen."}
            )
            assert saved["answers"]["what_happened"] == "An account was stolen."
            assert saved["status"] == "draft"
            # blue2 may not submit.
            with pytest.raises(CompetitionError) as not_cap:
                await report.submit_report(db, ctx2, answers={})
            assert not_cap.value.status == 403
            # The captain submits; the draft text is kept.
            ctx1 = await report.report_context(db, drill.id, users["blue1"], fallback_side="blue")
            done = await report.submit_report(
                db, ctx1, answers={"prevention": "Rotate the password."}
            )
            assert done["status"] == "submitted"
            assert done["answers"]["what_happened"] == "An account was stolen."
            assert done["answers"]["prevention"] == "Rotate the password."
            row = (
                await db.execute(select(DrillReport).where(DrillReport.drill_id == drill.id))
            ).scalar_one()
            assert row.submitted_by == users["blue1"] and row.submitted_at is not None

    run(go())


def test_submitting_empty_is_refused(maker):
    async def go():
        async with maker() as db:
            drill, blue, users, _round = await _world(db)
            ctx = await report.report_context(db, drill.id, users["blue1"], fallback_side="blue")
            with pytest.raises(CompetitionError) as empty:
                await report.submit_report(db, ctx, answers={})
            assert empty.value.status == 422

    run(go())


def test_the_report_is_refused_when_switched_off_and_switched_only_before_the_start(maker):
    async def go():
        async with maker() as db:
            drill, blue, users, _round = await _world(db, enabled=False)
            ctx = await report.report_context(db, drill.id, users["blue1"], fallback_side="blue")
            out = await report.get_report(db, ctx)
            assert out["enabled"] is False and out["can_edit"] is False
            with pytest.raises(CompetitionError) as off:
                await report.save_report(db, ctx, answers={"what_happened": "x"})
            assert off.value.status == 409
            with pytest.raises(CompetitionError) as late:
                await report.set_enabled(db, drill.id, enabled=True)
            assert late.value.status == 409
            drill.status = DrillStatus.SCHEDULED
            await db.commit()
            assert await report.set_enabled(db, drill.id, enabled=True) is True

    run(go())


def test_blue_writes_for_fifteen_minutes_after_the_round_and_then_no_more(maker):
    async def go():
        async with maker() as db:
            drill, blue, users, round_ = await _world(db)
            await svc.finish_round(db, drill.id, 1)
            ctx = await report.report_context(db, drill.id, users["blue1"], fallback_side="blue")
            assert ctx.round.id == round_.id
            saved = await report.save_report(db, ctx, answers={"actions": "Reset the password."})
            assert saved["can_edit"] is True
            assert saved["closes_at"] == ctx.round.ended_at + timedelta(minutes=15)

            ctx.round.ended_at -= timedelta(minutes=16)
            await db.commit()
            assert (await report.get_report(db, ctx))["can_submit"] is False
            with pytest.raises(CompetitionError) as over:
                await report.save_report(db, ctx, answers={"actions": "Too late."})
            assert over.value.status == 409

    run(go())


def test_two_teammates_writing_at_once_keep_each_others_parts(maker):
    async def go():
        async with maker() as db:
            drill, blue, users, _round = await _world(db)
            for sub, part in (("blue1", "affected"), ("blue2", "actions")):
                ctx = await report.report_context(db, drill.id, users[sub], fallback_side="blue")
                out = await report.save_report(db, ctx, answers={part: f"by {sub}"})
            assert (out["answers"]["affected"], out["answers"]["actions"]) == (
                "by blue1",
                "by blue2",
            )
            # An emptied box is a change too.
            out = await report.save_report(db, ctx, answers={"affected": ""})
            assert out["answers"]["affected"] == ""

    run(go())


def test_every_round_a_team_defends_has_its_own_report(maker):
    async def go():
        async with maker() as db:
            drill, blue, users, round_ = await _world(db)
            ctx = await report.report_context(db, drill.id, users["blue1"], fallback_side="blue")
            await report.submit_report(db, ctx, answers={"actions": "first"})
            await svc.finish_round(db, drill.id, 1)
            db.add(
                DrillRound(
                    drill_id=drill.id,
                    number=2,
                    name="Round 2",
                    status="active",
                    assignments=round_.assignments,
                )
            )
            await db.commit()
            ctx = await report.report_context(db, drill.id, users["blue1"], fallback_side="blue")
            out = await report.get_report(db, ctx)
            assert (out["round"], out["status"], out["answers"]["actions"]) == (
                "Round 2",
                "draft",
                "",
            )
            assert out["prefill"] == []  # the times of round 1 belong to another attack

    run(go())


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-q"])
