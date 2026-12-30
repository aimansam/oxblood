"""The operator's side of Blue: the report switch, opening fixing early, and Blue's work in the report."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from app.core.auth import sign_token
from app.db.models import Scenario, User
from app.db.models_drill import (
    Drill,
    DrillFix,
    DrillFixCheck,
    DrillQuestion,
    DrillQuestionAnswer,
    DrillQuestionObservation,
    DrillReport,
    DrillRound,
    DrillScoreEvent,
    DrillStatus,
    DrillTeam,
)
from app.db.session import get_sessionmaker
from app.services.drill_service import seed_drill_from_scenario
from sqlalchemy import select

BANK = Path(__file__).resolve().parents[3] / "scenarios" / "bank-harimau.scenario.yaml"


def auth(role: str = "leader") -> dict[str, str]:
    return {"X-Oxblood-Token": sign_token("olga", role, 3600)}


def make(*, status=DrillStatus.ACTIVE, teams=2, started_ago=5, env=None, blue=True) -> int:
    """A bank exercise; with teams, round 1 runs (first team Blue) and round 2 waits."""

    async def go() -> int:
        async with get_sessionmaker()() as db:
            spec = yaml.safe_load(BANK.read_text())
            if not blue:
                spec["spec"].pop("blue")
            scenario = Scenario(
                name="bank-harimau",
                title="Bank",
                version=1,
                difficulty="advanced",
                duration_min=60,
                tags=[],
                authors=[],
                spec=spec,
            )
            db.add(scenario)
            await db.flush()
            start = datetime.now(UTC) - timedelta(minutes=started_ago)
            live = status != DrillStatus.SCHEDULED
            drill = Drill(
                title="Blue",
                max_participants=20,
                status=status,
                scenario_id=scenario.id,
                actual_start_at=start if live else None,
                environment_config=env or {},
            )
            db.add(drill)
            await db.flush()
            await seed_drill_from_scenario(db, drill, scenario)
            ids = []
            for n in range(1, teams + 1):
                team = DrillTeam(drill_id=drill.id, name=f"Team {n}", position=n)
                db.add(team)
                await db.flush()
                ids.append(team.id)
            if ids:
                for n in (1, 2):
                    db.add(
                        DrillRound(
                            drill_id=drill.id,
                            number=n,
                            name=f"Round {n}",
                            status="active" if n == 1 and live else "pending",
                            started_at=start if n == 1 and live else None,
                            assignments={
                                str(t): {"side": "blue" if i == n - 1 else "red"}
                                for i, t in enumerate(ids)
                            },
                        )
                    )
            await db.commit()
            return drill.id

    return asyncio.run(go())


def env_of(drill_id: int) -> dict:
    async def go():
        async with get_sessionmaker()() as db:
            return dict((await db.get(Drill, drill_id)).environment_config or {})

    return asyncio.run(go())


@pytest.mark.parametrize(("chosen", "stored"), [(False, False), (True, True), (None, True)])
def test_the_format_switches_the_report(client, chosen, stored):
    drill = make(status=DrillStatus.SCHEDULED, teams=0)
    body = {"mode": "team", "teams": 2, "rounds": 2, "blue_report": chosen}
    response = client.put(f"/api/v2/drills/{drill}/format", json=body, headers=auth())
    assert response.status_code == 200, response.text
    assert env_of(drill)["blue_report"]["enabled"] is stored


def test_a_choice_made_first_survives_the_seeding_and_no_blue_work_means_no_switch(client):
    kept = make(env={"blue_report": {"enabled": False}})
    assert env_of(kept)["blue_report"] == {"enabled": False}


def test_a_scenario_without_blue_work_has_no_report(client):
    assert "blue_report" not in env_of(make(blue=False))


@pytest.mark.parametrize("teams", [0, 2])
def test_the_operator_sees_when_fixing_opens_and_can_open_it(client, teams):
    drill = make(teams=teams)
    url = f"/api/v2/drills/{drill}/fixes"
    before = client.get(f"{url}/opening", headers=auth()).json()
    assert (before["applies"], before["open"]) == (True, False)
    opens = datetime.fromisoformat(before["opens_at"])
    assert timedelta(minutes=24) < opens - datetime.now(UTC) < timedelta(minutes=26)

    assert client.post(f"{url}/open", headers=auth("blue")).status_code == 403
    assert client.get(f"{url}/opening", headers=auth("blue")).status_code == 403
    opened = client.post(f"{url}/open", headers=auth())
    assert opened.status_code == 200, opened.text
    assert client.get(f"{url}/opening", headers=auth()).json()["open"] is True


def test_nothing_opens_between_rounds_or_where_nothing_is_fixed(client):
    drill = make()

    async def end_round():
        async with get_sessionmaker()() as db:
            for row in (await db.execute(select(DrillRound))).scalars():
                row.status = "finished" if row.number == 1 else row.status
            await db.commit()

    asyncio.run(end_round())
    state = client.get(f"/api/v2/drills/{drill}/fixes/opening", headers=auth()).json()
    assert state == {"applies": True, "open": False, "opens_at": None}
    assert client.post(f"/api/v2/drills/{drill}/fixes/open", headers=auth()).status_code == 409


@pytest.mark.parametrize(
    "kwargs", [{"teams": 4}, {"blue": False}, {"status": DrillStatus.SCHEDULED}]
)
def test_the_control_is_hidden_where_it_means_nothing(client, kwargs):
    drill = make(**kwargs)
    assert (
        client.get(f"/api/v2/drills/{drill}/fixes/opening", headers=auth()).json()["applies"]
        is False
    )


def test_the_report_shows_each_blue_round(client):
    drill = make()

    async def play() -> list[str]:
        async with get_sessionmaker()() as db:
            blue = (await db.execute(select(DrillTeam).order_by(DrillTeam.id))).scalars().first()
            round_ = (
                await db.execute(select(DrillRound).where(DrillRound.number == 1))
            ).scalar_one()
            questions = (
                (
                    await db.execute(
                        select(DrillQuestion).order_by(DrillQuestion.sort_order, DrillQuestion.id)
                    )
                )
                .scalars()
                .all()
            )
            fixes = (
                (await db.execute(select(DrillFix).order_by(DrillFix.sort_order))).scalars().all()
            )
            ana = User(sub="ana", password_hash="x", role="blue")
            db.add(ana)
            await db.flush()
            here = {"drill_id": drill, "round_id": round_.id, "team_id": blue.id}
            # Red did the first three things; Blue got one right at the second try, one wrong.
            for q in questions[:3]:
                db.add(
                    DrillQuestionObservation(
                        drill_id=drill,
                        round_id=round_.id,
                        question_id=q.id,
                        observed_value="x",
                        observed_at=datetime.now(UTC),
                    )
                )
            for n, (q, text, right) in enumerate(
                [
                    (questions[0], "no", False),
                    (questions[0], "x", True),
                    (questions[1], "bad", False),
                ]
            ):
                db.add(
                    DrillQuestionAnswer(
                        **here,
                        question_id=q.id,
                        user_id=ana.id,
                        answer_text=text,
                        is_correct=right,
                        points_earned=0,
                        attempt_number=n + 1,
                    )
                )
            for fix, passed, final in [
                (fixes[0], True, False),
                (fixes[0], True, True),
                (fixes[1], True, False),
                (fixes[1], False, True),
                (fixes[2], False, False),
            ]:
                db.add(DrillFixCheck(**here, fix_id=fix.id, passed=passed, final=final))
            db.add(
                DrillReport(
                    **here,
                    status="marked",
                    marks={"what_happened": {"score": 20, "reason": "Clear"}},
                )
            )
            lost = DrillScoreEvent(**here, kind="service", points=-50, reason="Portal down")
            db.add_all(
                [
                    DrillScoreEvent(**here, kind="answer", points=18),
                    DrillScoreEvent(**here, kind="first_blood", points=5),
                    DrillScoreEvent(**here, kind="fix", points=60),
                    DrillScoreEvent(**here, kind="report", points=20),
                    lost,
                ]
            )
            await db.flush()
            db.add(DrillScoreEvent(**here, kind="undo", points=50, undoes_id=lost.id))
            await db.commit()
            return [q.prompt for q in questions]

    prompts = asyncio.run(play())
    response = client.get(f"/api/v2/drills/{drill}/quality", headers=auth())
    assert response.status_code == 200, response.text
    [blue] = response.json()["blue"]  # round 2 has not been played
    assert (blue["round"], blue["team"]) == ("Round 1", "Team 1")
    assert blue["points"] == {"questions": 18, "fixes": 60, "bonus": 5, "services": 0, "report": 20}
    assert [q["prompt"] for q in blue["questions"]] == prompts
    states = [q["state"] for q in blue["questions"]]
    assert states[:4] == ["right", "wrong", "open", "not_reached"]
    assert (blue["questions"][0]["answer"], blue["questions"][0]["tries"]) == ("x", 2)
    assert [f["state"] for f in blue["fixes"][:3]] == ["fixed", "undone", "open"]
    assert blue["report"]["status"] == "marked"
    assert [m["score"] for m in blue["report"]["marks"]] == [20]
