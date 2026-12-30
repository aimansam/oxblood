"""Referee marking of the incident report: validation, the scoreboard points, and re-marking."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.db.models import Scenario, User
from app.db.models_drill import (
    Drill,
    DrillParticipant,
    DrillReport,
    DrillScoreEvent,
    DrillSkillCredit,
    DrillStatus,
)
from app.services import blue_report as report
from app.services import blue_report_review as review
from app.services import skills
from app.services import teams as svc
from app.services.competition_flags import CompetitionError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

PARTS = ["what_happened", "timeline", "affected", "actions", "prevention"]


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def maker():
    engine = isolated_engine()
    yield async_sessionmaker(engine, expire_on_commit=False)
    run(engine.dispose())


async def _submitted_report(db):
    """A live team drill whose Blue captain has submitted a report. Returns ids."""
    scenario = Scenario(
        name="bank-mark",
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
    drill = Drill(
        title="Mark trial",
        max_participants=20,
        status=DrillStatus.ACTIVE,
        scenario_id=scenario.id,
        actual_start_at=datetime.now(UTC),
        environment_config={"blue_report": {"enabled": True}},
    )
    db.add(drill)
    await db.flush()
    u = User(sub="blue1", password_hash="x", role="blue")
    db.add(u)
    await db.flush()
    db.add(DrillParticipant(drill_id=drill.id, user_id=u.id, role="blue", status="registered"))
    await db.commit()

    teams = await svc.ensure_teams(db, drill.id, 2)
    await svc.plan_rounds(db, drill.id, 1)
    round_ = await svc.start_round(db, drill.id, 1)
    blue = next(t for t in teams if svc.side_for_team(round_, t.id) == "blue")
    await svc.assign_member(db, drill.id, u.id, blue.id)
    await svc.set_captain(db, drill.id, blue.id, u.id)
    ctx = await report.report_context(db, drill.id, u.id, fallback_side="blue")
    await report.submit_report(db, ctx, answers={p: f"text for {p}" for p in PARTS})
    row = (
        await db.execute(select(DrillReport).where(DrillReport.drill_id == drill.id))
    ).scalar_one()
    return drill, blue, row


def _marks(scores):
    return {p: {"score": s, "reason": f"because {p}"} for p, s in zip(PARTS, scores, strict=True)}


def _report_points(db, drill_id):
    return db.execute(
        select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
            DrillScoreEvent.drill_id == drill_id, DrillScoreEvent.kind == "report"
        )
    )


def test_marking_records_the_marks_and_puts_the_total_on_the_scoreboard(maker):
    async def go():
        async with maker() as db:
            drill, blue, row = await _submitted_report(db)
            out = await review.mark_report(
                db, drill.id, report_id=row.id, marks=_marks([20, 20, 10, 20, 0]), referee="ref1"
            )
            assert out["status"] == "marked" and out["points"] == 70
            assert out["marks"]["what_happened"] == {"score": 20, "reason": "because what_happened"}
            assert (await _report_points(db, drill.id)).scalar_one() == 70

    run(go())


def test_remarking_adjusts_the_scoreboard_by_the_difference(maker):
    async def go():
        async with maker() as db:
            drill, blue, row = await _submitted_report(db)
            await review.mark_report(
                db, drill.id, report_id=row.id, marks=_marks([20, 20, 20, 20, 20]), referee="ref1"
            )
            assert (await _report_points(db, drill.id)).scalar_one() == 100
            # The referee lowers two parts; the ledger nets to the new total, not the sum of both markings.
            await review.mark_report(
                db, drill.id, report_id=row.id, marks=_marks([20, 20, 0, 10, 20]), referee="ref1"
            )
            assert (await _report_points(db, drill.id)).scalar_one() == 70
            events = (
                await db.execute(
                    select(func.count())
                    .select_from(DrillScoreEvent)
                    .where(DrillScoreEvent.kind == "report")
                )
            ).scalar_one()
            assert events == 2  # the first award and the adjusting row

    run(go())


def test_marks_must_be_0_10_or_20_for_every_part(maker):
    async def go():
        async with maker() as db:
            drill, blue, row = await _submitted_report(db)
            with pytest.raises(CompetitionError) as bad:
                await review.mark_report(
                    db,
                    drill.id,
                    report_id=row.id,
                    marks=_marks([20, 20, 20, 20, 15]),
                    referee="ref1",
                )
            assert bad.value.status == 422
            # A missing part is refused too.
            partial = {p: {"score": 20} for p in PARTS[:4]}
            with pytest.raises(CompetitionError) as missing:
                await review.mark_report(
                    db, drill.id, report_id=row.id, marks=partial, referee="ref1"
                )
            assert missing.value.status == 422
            assert (await _report_points(db, drill.id)).scalar_one() == 0  # nothing scored

    run(go())


def test_a_draft_that_was_never_submitted_cannot_be_marked(maker):
    async def go():
        async with maker() as db:
            drill, blue, row = await _submitted_report(db)
            row.status = "draft"
            await db.commit()
            with pytest.raises(CompetitionError) as draft:
                await review.mark_report(
                    db,
                    drill.id,
                    report_id=row.id,
                    marks=_marks([20, 20, 20, 20, 20]),
                    referee="ref1",
                )
            assert draft.value.status == 409
            assert (await review.list_reports(db, drill.id))[0]["can_mark"] is False

            # The captain forgot to send it in: once the writing time is over it can be marked.
            round_ = await svc.finish_round(db, drill.id, 1)
            round_.ended_at -= timedelta(minutes=16)
            row.submitted_by = None
            await db.commit()
            assert (await review.list_reports(db, drill.id))[0]["can_mark"] is True
            await review.mark_report(
                db, drill.id, report_id=row.id, marks=_marks([20, 20, 20, 20, 20]), referee="ref1"
            )
            credit = (
                await db.execute(
                    select(DrillSkillCredit).where(DrillSkillCredit.report_id == row.id)
                )
            ).scalar_one()
            assert credit.worked is True  # the captain leads the report, sent in or not

    run(go())


def test_marking_again_after_an_undo_gives_the_full_new_total(maker):
    async def go():
        async with maker() as db:
            drill, blue, row = await _submitted_report(db)
            await review.mark_report(
                db, drill.id, report_id=row.id, marks=_marks([20, 20, 20, 20, 20]), referee="ref1"
            )
            event = (
                await db.execute(select(DrillScoreEvent).where(DrillScoreEvent.kind == "report"))
            ).scalar_one()
            await svc.undo_score_event(db, drill.id, event.id, "ref1")
            await review.mark_report(
                db, drill.id, report_id=row.id, marks=_marks([20, 20, 20, 0, 0]), referee="ref1"
            )
            total = (
                await db.execute(
                    select(func.sum(DrillScoreEvent.points)).where(
                        DrillScoreEvent.drill_id == drill.id
                    )
                )
            ).scalar_one()
            assert total == 60

    run(go())


def test_list_reports_shows_the_text_and_marks_for_the_referee(maker):
    async def go():
        async with maker() as db:
            drill, blue, row = await _submitted_report(db)
            await review.mark_report(
                db, drill.id, report_id=row.id, marks=_marks([20, 20, 20, 20, 20]), referee="ref1"
            )
            listed = await review.list_reports(db, drill.id)
            assert len(listed) == 1
            r = listed[0]
            assert r["status"] == "marked" and r["points"] == 100 and r["team_id"] == blue.id
            assert r["answers"]["timeline"] == "text for timeline"
            assert [p["key"] for p in r["parts"]] == PARTS

    run(go())


def test_a_marked_report_shows_the_incident_leads_skill(maker):
    async def go():
        async with maker() as db:
            drill, blue, row = await _submitted_report(db)
            await review.mark_report(
                db, drill.id, report_id=row.id, marks=_marks([20, 20, 20, 20, 20]), referee="ref1"
            )
            # A credit was written for the submitter, pointing at the report.
            credit = (
                await db.execute(
                    select(DrillSkillCredit).where(DrillSkillCredit.report_id == row.id)
                )
            ).scalar_one()
            assert credit.worked is True and credit.team_id == blue.id
            # The incident analysis skill now shows on the lead's mission screen.
            blue1 = (await db.execute(select(User.id).where(User.sub == "blue1"))).scalar_one()
            got = await skills.practised(db, drill.id, blue1)
            assert any("incident analysis" in s["label"].lower() for s in got)

    run(go())


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-q"])
