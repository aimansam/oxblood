"""Scoring a Blue team's answers: matching, decay, tries, first blood and the skill credit."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.db.models import User
from app.db.models_drill import (
    Drill,
    DrillParticipant,
    DrillQuestion,
    DrillQuestionObservation,
    DrillScoreEvent,
    DrillSkillCredit,
)
from app.services import blue_answers as ans
from app.services import teams as svc
from app.services.competition_flags import CompetitionError
from app.services.skills import practised, records
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine


def run(coro):
    return asyncio.run(coro)


# --- pure helpers --------------------------------------------------------------------------

REF = datetime(2026, 12, 30, 10, 5, 30, tzinfo=UTC)


def _obs(*, value=None, at=None):
    return DrillQuestionObservation(observed_value=value, observed_at=at)


def _q(field, *, accept=None, points=20):
    return DrillQuestion(
        id=1,
        drill_id=1,
        question_key="q",
        prompt="?",
        source="dc01_security_log",
        event="first_internal_logon",
        field=field,
        accept=accept or [],
        points=points,
    )


def test_player_time_reads_iso_and_bare_clock_times():
    assert ans.parse_player_time("2026-12-30T10:05:30Z", reference=None) == REF
    assert ans.parse_player_time("2026-12-30 10:05:30", reference=None) == REF
    assert ans.parse_player_time("10:05:30", reference=REF) == REF
    assert ans.parse_player_time("10:05", reference=REF) == REF.replace(second=0)
    assert ans.parse_player_time("not a time", reference=REF) is None


def test_text_answer_takes_the_log_value_or_an_accepted_form():
    q = _q("source_ip", accept=["DMZ01", "10.30.40.40"])
    obs = _obs(value="10.30.40.40")
    assert ans.answer_matches(q, obs, "10.30.40.40", tolerance_seconds=60)
    assert ans.answer_matches(q, obs, "  dmz01 ", tolerance_seconds=60)  # accepted form, loose
    assert not ans.answer_matches(q, obs, "WS01", tolerance_seconds=60)


def test_time_answer_counts_within_tolerance_either_way():
    q = _q("time", points=40)
    obs = _obs(at=REF)
    assert ans.answer_matches(q, obs, "10:06:20", tolerance_seconds=60)  # +50s
    assert ans.answer_matches(q, obs, "10:04:40", tolerance_seconds=60)  # -50s
    assert not ans.answer_matches(q, obs, "10:07:00", tolerance_seconds=60)  # +90s


def test_decay_is_full_then_linear_then_half():
    base = REF
    full = ans.decay_factor(base, base + timedelta(minutes=5), full_seconds=600, half_seconds=2400)
    mid = ans.decay_factor(base, base + timedelta(minutes=25), full_seconds=600, half_seconds=2400)
    late = ans.decay_factor(base, base + timedelta(minutes=50), full_seconds=600, half_seconds=2400)
    assert full == 1.0
    assert mid == pytest.approx(0.75, abs=0.02)  # halfway between the two marks
    assert late == 0.5


# --- the answer flow on the database -------------------------------------------------------


@pytest.fixture
def maker():
    engine = isolated_engine()
    yield async_sessionmaker(engine, expire_on_commit=False)
    run(engine.dispose())


async def _world(db, *, blue_members=1):
    drill = Drill(title="Bank", max_participants=20, actual_start_at=datetime.now(UTC))
    db.add(drill)
    await db.flush()
    subs = ["red1"] + [f"blue{i}" for i in range(1, blue_members + 1)]
    users = {}
    for sub in subs:
        u = User(sub=sub, password_hash="x", role="blue")
        db.add(u)
        await db.flush()
        users[sub] = u.id
        db.add(DrillParticipant(drill_id=drill.id, user_id=u.id, role="blue", status="registered"))
    await db.commit()
    teams = await svc.ensure_teams(db, drill.id, 2)
    await svc.plan_rounds(db, drill.id, 1)
    await svc.start_round(db, drill.id, 1)
    round_ = await svc.active_round(db, drill.id)
    blue = next(t for t in teams if svc.side_for_team(round_, t.id) == "blue")
    red = next(t for t in teams if svc.side_for_team(round_, t.id) == "red")
    await svc.assign_member(db, drill.id, users["red1"], red.id)
    for i in range(1, blue_members + 1):
        await svc.assign_member(db, drill.id, users[f"blue{i}"], blue.id)
    await db.commit()
    return drill.id, round_.id, blue.id, users


async def _question(
    db,
    drill_id,
    round_id,
    *,
    field,
    accept=None,
    points=20,
    value=None,
    at=None,
    nice=None,
    observe=True,
    key="q1",
    event="first_internal_logon",
):
    q = DrillQuestion(
        drill_id=drill_id,
        question_key=key,
        prompt="?",
        source="dc01_security_log",
        event=event,
        field=field,
        accept=accept or [],
        points=points,
        nice=nice or [],
        position="log_analyst",
    )
    db.add(q)
    await db.flush()
    if observe:
        db.add(
            DrillQuestionObservation(
                drill_id=drill_id,
                question_id=q.id,
                round_id=round_id,
                observed_value=value,
                observed_at=at,
                evidence="proof line",
            )
        )
    await db.commit()
    return q.id


def test_a_right_text_answer_scores_with_first_blood_and_a_skill_credit(maker):
    async def go():
        async with maker() as db:
            drill_id, round_id, blue_id, users = await _world(db)
            qid = await _question(
                db,
                drill_id,
                round_id,
                field="source_ip",
                accept=["DMZ01", "10.30.40.40"],
                points=20,
                value="10.30.40.40",
                nice=["S0866"],
            )
            ctx = await ans.answer_context(db, drill_id, users["blue1"], fallback_side="blue")
            result = await ans.submit_answer(db, ctx, question_id=qid, answer_text="dmz01")
            total = (
                await db.execute(
                    select(func.coalesce(func.sum(DrillScoreEvent.points), 0)).where(
                        DrillScoreEvent.drill_id == drill_id, DrillScoreEvent.team_id == blue_id
                    )
                )
            ).scalar()
            credit = (
                (
                    await db.execute(
                        select(DrillSkillCredit).where(DrillSkillCredit.question_id == qid)
                    )
                )
                .scalars()
                .all()
            )
            return result, total, credit, qid

    result, total, credit, qid = run(go())
    assert result["is_correct"] is True
    assert result["points_earned"] == 20
    assert result["first_blood"] is True and result["first_blood_bonus"] == 5
    assert total == 25  # 20 for the answer, 5 for first blood
    assert len(credit) == 1 and credit[0].question_id == qid and credit[0].worked is False


def test_a_time_answer_within_a_minute_scores_full_when_fresh(maker):
    async def go():
        async with maker() as db:
            drill_id, round_id, _blue, users = await _world(db)
            at = datetime.now(UTC).replace(microsecond=0)
            qid = await _question(
                db,
                drill_id,
                round_id,
                field="time",
                points=40,
                at=at,
                key="q4",
            )
            ctx = await ans.answer_context(db, drill_id, users["blue1"], fallback_side="blue")
            stamp = (at + timedelta(seconds=30)).strftime("%H:%M:%S")
            return await ans.submit_answer(db, ctx, question_id=qid, answer_text=stamp)

    result = run(go())
    assert result["is_correct"] is True and result["points_earned"] == 40


def test_a_wrong_answer_spends_a_try_and_the_fourth_is_refused(maker):
    async def go():
        async with maker() as db:
            drill_id, round_id, _blue, users = await _world(db)
            qid = await _question(
                db,
                drill_id,
                round_id,
                field="source_ip",
                value="10.30.40.40",
            )
            ctx = await ans.answer_context(db, drill_id, users["blue1"], fallback_side="blue")
            lefts = []
            for _ in range(3):
                r = await ans.submit_answer(db, ctx, question_id=qid, answer_text="wrong")
                lefts.append((r["is_correct"], r["tries_left"]))
            try:
                await ans.submit_answer(db, ctx, question_id=qid, answer_text="wrong")
                refused = None
            except CompetitionError as exc:
                refused = exc.status
            return lefts, refused

    lefts, refused = run(go())
    assert lefts == [(False, 2), (False, 1), (False, 0)]
    assert refused == 409


def test_answering_again_after_a_right_answer_is_refused(maker):
    async def go():
        async with maker() as db:
            drill_id, round_id, _blue, users = await _world(db)
            qid = await _question(
                db,
                drill_id,
                round_id,
                field="source_ip",
                accept=["10.30.40.40"],
                value="10.30.40.40",
            )
            ctx = await ans.answer_context(db, drill_id, users["blue1"], fallback_side="blue")
            await ans.submit_answer(db, ctx, question_id=qid, answer_text="10.30.40.40")
            try:
                await ans.submit_answer(db, ctx, question_id=qid, answer_text="10.30.40.40")
                return None
            except CompetitionError as exc:
                return exc.status

    assert run(go()) == 409


def test_an_unseen_event_cannot_be_answered_and_spends_no_try(maker):
    async def go():
        async with maker() as db:
            drill_id, round_id, _blue, users = await _world(db)
            qid = await _question(
                db,
                drill_id,
                round_id,
                field="time",
                points=40,
                observe=False,
                key="q6",
            )
            ctx = await ans.answer_context(db, drill_id, users["blue1"], fallback_side="blue")
            r1 = await ans.submit_answer(db, ctx, question_id=qid, answer_text="10:00:00")
            r2 = await ans.submit_answer(db, ctx, question_id=qid, answer_text="10:01:00")
            return r1, r2

    r1, r2 = run(go())
    assert r1["is_correct"] is False and r1["tries_left"] == 3
    assert r2["tries_left"] == 3  # still three: nothing was spent


def test_a_right_answer_shows_up_as_a_log_analyst_skill(maker):
    async def go():
        async with maker() as db:
            drill_id, round_id, _blue, users = await _world(db)
            qid = await _question(
                db,
                drill_id,
                round_id,
                field="source_ip",
                accept=["10.30.40.40"],
                value="10.30.40.40",
                nice=["S0866"],
            )
            ctx = await ans.answer_context(db, drill_id, users["blue1"], fallback_side="blue")
            await ans.submit_answer(db, ctx, question_id=qid, answer_text="10.30.40.40")
            shown = await practised(db, drill_id, users["blue1"])
            recs = await records(db, drill_id=drill_id, user_ids=[users["blue1"]])
            return shown, recs

    shown, recs = run(go())
    assert shown  # the mission page now lists a skill for the Blue player
    assert recs and recs[0].states().get("S0866") in {"shown", "team"}
    assert any("S0866" in p.codes for p in recs[0].proofs)


def test_only_the_blue_captain_answers_for_a_team(maker):
    async def go():
        async with maker() as db:
            drill_id, round_id, blue_id, users = await _world(db, blue_members=2)
            await svc.set_captain(db, drill_id, blue_id, users["blue1"])
            qid = await _question(
                db,
                drill_id,
                round_id,
                field="source_ip",
                accept=["10.30.40.40"],
                value="10.30.40.40",
            )
            ctx = await ans.answer_context(db, drill_id, users["blue2"], fallback_side="blue")
            try:
                await ans.submit_answer(db, ctx, question_id=qid, answer_text="10.30.40.40")
                return None
            except CompetitionError as exc:
                return exc.status

    assert run(go()) == 403
