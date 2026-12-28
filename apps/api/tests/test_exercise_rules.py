"""When flags score, who may score them, what each side may read, and how pauses count."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.core.auth import sign_token
from app.db.models import Scenario, User
from app.db.models_drill import (
    Drill,
    DrillEvent,
    DrillFlag,
    DrillObjective,
    DrillParticipant,
    DrillStatus,
    Score,
)
from app.db.session import get_sessionmaker
from app.services.drill_service import timeout_overdue_drills
from sqlalchemy import func, select

RED, RED_TWO, BLUE = "FLAG{red_one}", "FLAG{red_two}", "FLAG{blue_one}"
SPEC = {
    "spec": {
        "assets": [
            {"role": "web", "template": "t", "networks": ["dmz"]},
            {"role": "red_attacker", "template": "t", "networks": ["dmz"]},
        ],
        "networks": [{"name": "dmz"}],
        "attack_path": [{"asset": "web", "goal": "secret route"}],
    }
}


def run(coro):
    return asyncio.run(coro)


def auth(sub, role):
    return {"X-Oxblood-Token": sign_token(sub, role, 3600)}


def ana():
    return auth("ana", "red")


def ben():
    return auth("ben", "blue")


def lead():
    return auth("lead", "leader")


async def add(*rows):
    async with get_sessionmaker()() as db:
        db.add_all(rows)
        await db.commit()


@pytest.fixture
def drill(client):
    """A live exercise with ana (red) and ben (blue)."""

    async def setup():
        async with get_sessionmaker()() as db:
            users = [
                User(sub=n, password_hash="x", role=r)
                for n, r in (("ana", "red"), ("ben", "blue"), ("lead", "leader"))
            ]
            scenario = Scenario(
                name="bank",
                title="Bank",
                version=1,
                difficulty="beginner",
                duration_min=60,
                tags=[],
                authors=[],
                spec=SPEC,
            )
            db.add_all([scenario, *users])
            await db.flush()
            row = Drill(
                title="Live",
                max_participants=10,
                scenario_id=scenario.id,
                status=DrillStatus.ACTIVE,
                actual_start_at=datetime.now(UTC),
                duration_limit_minutes=60,
            )
            db.add(row)
            await db.flush()
            for user in users[:2]:
                db.add(
                    DrillParticipant(
                        drill_id=row.id, user_id=user.id, role=user.role, status="registered"
                    )
                )
            both, blue = (
                DrillObjective(drill_id=row.id, title=t, side=s, points=100)
                for t, s in (("Reach both servers", "red"), ("Trace the source", "blue"))
            )
            manual = DrillObjective(
                drill_id=row.id, title="Pivot", side="red", points=100, sort_order=1
            )
            db.add_all([both, blue, manual])
            await db.flush()
            for name, value, objective in (
                ("red-one", RED, both),
                ("red-two", RED_TWO, both),
                ("blue-one", BLUE, blue),
            ):
                db.add(
                    DrillFlag(drill_id=row.id, name=name, value=value, objective_id=objective.id)
                )
            await db.commit()
            return row.id

    return run(setup())


def change(drill_id, **values):
    async def go():
        async with get_sessionmaker()() as db:
            row = await db.get(Drill, drill_id)
            for key, value in values.items():
                setattr(row, key, value)
            await db.commit()

    run(go())


def submit(client, drill_id, headers, value):
    return client.post(
        "/api/v2/submissions",
        headers=headers,
        json={"drill_id": drill_id, "lab_flag_id": 0, "flag_value": value},
    )


def points():
    async def go():
        async with get_sessionmaker()() as db:
            return (
                await db.execute(select(func.coalesce(func.sum(Score.total_points), 0)))
            ).scalar()

    return run(go())


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (DrillStatus.SCHEDULED, "not started"),
        (DrillStatus.PAUSED, "paused"),
        (DrillStatus.COMPLETED, "over"),
        (DrillStatus.CANCELLED, "over"),
    ],
)
def test_nothing_scores_unless_the_exercise_is_running(client, drill, status, reason):
    change(drill, status=status)
    refused = submit(client, drill, ana(), RED)
    assert refused.status_code == 409 and reason in refused.json()["detail"]
    milestone = client.post(
        f"/api/v2/drills/{drill}/milestones", headers=ben(), json={"milestone": "detection"}
    )
    assert milestone.status_code == 409
    assert points() == 0

    change(drill, status=DrillStatus.ACTIVE)
    assert submit(client, drill, ana(), RED).json()["points_earned"] > 0


def test_nothing_scores_once_the_time_limit_has_passed(client, drill):
    change(drill, actual_start_at=datetime.now(UTC) - timedelta(minutes=61))
    assert submit(client, drill, ana(), RED).status_code == 409  # before the sweep has ended it


def test_a_flag_scores_only_for_the_side_it_belongs_to(client, drill):
    wrong = submit(client, drill, ben(), RED).json()
    assert wrong["is_correct"] is False and wrong["points_earned"] == 0
    assert wrong["message"] == "That is a red flag; you play blue."
    assert points() == 0
    assert submit(client, drill, ben(), "FLAG{nope}").json()["message"] is None

    assert submit(client, drill, ana(), RED).json()["first_blood"] is True  # ben did not take it
    assert submit(client, drill, ben(), BLUE).json()["is_correct"] is True


def test_each_side_reads_only_its_own_objectives_flags_and_events(client, drill):
    submit(client, drill, ana(), RED)
    submit(client, drill, ben(), BLUE)
    run(
        add(
            DrillEvent(drill_id=drill, kind="note", title="Lunch at noon"),
            # Written before captures carried a side.
            DrillEvent(drill_id=drill, kind="flag", title="Flag captured: red-old (+100 pts)"),
        )
    )
    base = f"/api/v2/drills/{drill}"

    def read(path, headers):
        return client.get(base + path, headers=headers).json()

    def titles(headers):
        return [o["title"] for o in read("/objectives", headers)["objectives"]]

    def events(headers):
        return " ".join(e["title"] for e in read("/timeline", headers)["events"])

    assert titles(ana()) == ["Reach both servers", "Pivot"]
    assert titles(ben()) == ["Trace the source"]
    assert len(titles(lead())) == 3
    assert [f["name"] for f in read("/flags", ben())["flags"]] == ["blue-one"]
    assert "blue-one" in events(ben()) and "red-" not in events(ben())
    assert "red-one" in events(ana()) and "blue-" not in events(ana())
    assert "Lunch at noon" in events(ana()) and "Lunch at noon" in events(ben())
    assert all(name in events(lead()) for name in ("red-one", "red-old", "blue-one"))


def test_an_objective_is_done_when_all_its_flags_are_captured(client, drill):
    def progress(headers):
        rows = client.get(f"/api/v2/drills/{drill}/objectives", headers=headers).json()
        return [
            (o["flags_captured"], o["flags_total"], o["done"], o["title"])
            for o in rows["objectives"]
        ]

    assert progress(ana()) == [(0, 2, False, "Reach both servers"), (0, 0, False, "Pivot")]
    submit(client, drill, ana(), RED)
    assert progress(ana())[0][:3] == (1, 2, False)
    submit(client, drill, ana(), RED_TWO)
    assert progress(ana())[0][:3] == (2, 2, True)
    assert progress(ben())[0][:3] == (0, 1, False)


def test_the_timeline_returns_the_latest_events_oldest_first(client, drill):
    start = datetime.now(UTC)
    run(
        add(
            *(
                DrillEvent(
                    drill_id=drill,
                    kind="note",
                    title=f"note {n}",
                    created_at=start + timedelta(seconds=n),
                )
                for n in range(60)
            )
        )
    )
    events = client.get(f"/api/v2/drills/{drill}/timeline?limit=50", headers=lead()).json()
    assert [e["title"] for e in events["events"]] == [f"note {n}" for n in range(10, 60)]
    assert events["events"][-1]["text"] == "Note: note 59"


def test_pauses_do_not_use_up_the_time_limit(client, drill):
    now = datetime.now(UTC)

    def at(minutes_ago, title):
        return DrillEvent(
            drill_id=drill,
            kind="lifecycle",
            title=title,
            created_at=now - timedelta(minutes=minutes_ago),
        )

    def clock():
        return client.get(f"/api/v2/drills/{drill}/threat-map", headers=lead()).json()["clock"]

    async def sweep():
        async with get_sessionmaker()() as db:
            return [d.id for d in await timeout_overdue_drills(db)]

    # 90 minutes ago, of which 40 were a pause: 50 of the 60 minutes are used.
    change(drill, actual_start_at=now - timedelta(minutes=90))
    run(add(at(80, "Drill paused"), at(40, "Drill resumed")))
    assert run(sweep()) == []
    seen = clock()
    assert 3000 <= seen["played_seconds"] < 3010
    assert seen["limit_seconds"] == 3600 and seen["running"] is True
    assert submit(client, drill, ana(), RED).status_code == 200

    # Paused again 5 minutes ago and stopped there: the clock stands still.
    run(add(at(5, "Drill paused")))
    change(drill, status=DrillStatus.PAUSED)
    seen = clock()
    assert 2700 <= seen["played_seconds"] < 2705 and seen["running"] is False

    # Without that pause ending, 60 minutes of play are over 15 minutes later.
    change(drill, status=DrillStatus.ACTIVE, actual_start_at=now - timedelta(minutes=110))
    run(add(at(4, "Drill resumed")))
    assert run(sweep()) == [drill]
    assert clock()["running"] is False


def test_pausing_through_the_api_stops_the_clock(client, drill):
    for action in ("pause", "resume"):
        assert client.post(
            f"/api/v2/drills/{drill}/{action}", headers=auth("root", "admin")
        ).is_success
    titles = [
        e["title"]
        for e in client.get(f"/api/v2/drills/{drill}/timeline", headers=lead()).json()["events"]
    ]
    assert titles == ["Drill paused", "Drill resumed"]


def test_only_operators_get_the_attack_path(client, drill):
    seen = client.get(f"/api/v2/drills/{drill}/threat-map", headers=lead()).json()
    assert seen["attack_path"] == ["web"]
    player = client.get(f"/api/v2/drills/{drill}/threat-map", headers=ana()).json()
    assert player["attack_path"] == [] and player["some_hidden"] is True
