"""Team positions, who worked on a capture, and the skill record that comes out of it."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.core.auth import sign_token
from app.db.models import User
from app.db.models_drill import (
    Drill,
    DrillFlag,
    DrillParticipant,
    DrillRound,
    DrillSkillCredit,
    DrillStatus,
    DrillTeam,
)
from app.db.session import get_sessionmaker
from app.services.account_cleanup import delete_account, final_roster
from app.services.positions import plan
from app.services.teams import set_captain
from sqlalchemy import create_engine, delete, select, text, update

from .pgutil import sync_url

WEB, FILES, BLUE = "FLAG{web}", "FLAG{files}", "FLAG{blue}"
PLAYERS = ("ana", "ben", "cy", "dee", "eve")
ANA, BEN, CY, DEE, EVE = range(1, 6)
APP, CONF, RECOGNIZE = "S0656", "S0532", "S0544"


def run(coro):
    return asyncio.run(coro)


def auth(sub, role="red"):
    return {"X-Oxblood-Token": sign_token(sub, role, 3600)}


BOSS = ("boss", "leader")


async def _flags(db, drill_id):
    db.add_all(
        [
            DrillFlag(
                drill_id=drill_id,
                name="red-web",
                value=WEB,
                sort_order=1,
                nice=["T1118", APP],
                position="external_tester",
            ),
            DrillFlag(
                drill_id=drill_id,
                name="red-files",
                value=FILES,
                sort_order=2,
                nice=["T1118", CONF],
                position="internal_tester",
            ),
            DrillFlag(drill_id=drill_id, name="blue-source", value=BLUE, sort_order=3),
        ]
    )


@pytest.fixture(autouse=True)
def _numbers_from_one():
    """The tests name exercises and players by number; a table emptied by its test keeps counting."""
    engine = create_engine(sync_url())
    with engine.begin() as conn:
        conn.execute(text("truncate users, drills restart identity cascade"))
    engine.dispose()


@pytest.fixture
def cup(client):
    """Ana, Ben and Cy (Alpha, Red first) against Dee and Eve (Bravo). Round 1 is running."""

    async def setup():
        async with get_sessionmaker()() as db:
            now = datetime.now(UTC)
            db.add_all([User(sub=n, password_hash="x", role="red") for n in PLAYERS])
            db.add(
                Drill(
                    title="Cup",
                    drill_type="team",
                    status=DrillStatus.ACTIVE,
                    actual_start_at=now,
                    max_participants=20,
                )
            )
            await db.flush()
            db.add_all(
                [
                    DrillTeam(drill_id=1, name="Alpha", position=1, captain_user_id=ANA),
                    DrillTeam(drill_id=1, name="Bravo", position=2, captain_user_id=DEE),
                ]
            )
            await db.flush()
            for uid in (ANA, BEN, CY, DEE, EVE):
                team = 1 if uid <= CY else 2
                db.add(
                    DrillParticipant(
                        drill_id=1,
                        user_id=uid,
                        role="red" if team == 1 else "blue",
                        drill_team_id=team,
                    )
                )
            for number, (a, b) in enumerate((("red", "blue"), ("blue", "red")), start=1):
                db.add(
                    DrillRound(
                        drill_id=1,
                        number=number,
                        name=f"Round {number}",
                        status="active" if number == 1 else "pending",
                        assignments={"1": {"side": a}, "2": {"side": b}},
                        started_at=now if number == 1 else None,
                    )
                )
            await _flags(db, 1)
            await db.commit()

    run(setup())
    return client


def change(*statements):
    async def go():
        async with get_sessionmaker()() as db:
            for statement in statements:
                await db.execute(statement)
            await db.commit()

    run(go())


def second_round():
    change(
        update(DrillRound).where(DrillRound.number == 1).values(status="finished"),
        update(DrillRound).where(DrillRound.number == 2).values(status="active"),
    )


def end(drill_id=1):
    change(
        update(Drill)
        .where(Drill.id == drill_id)
        .values(status=DrillStatus.COMPLETED, actual_end_at=datetime.now(UTC))
    )


def submit(client, sub, value, drill_id=1):
    body = {"drill_id": drill_id, "lab_flag_id": 0, "flag_value": value}
    response = client.post("/api/v2/submissions", json=body, headers=auth(sub))
    assert response.status_code == 200, response.text
    return response.json()


def worked(client, who, ask, *user_ids):
    body = {k: ask[k] for k in ("flag_id", "round_id", "team_id")} | {"user_ids": list(user_ids)}
    return client.put("/api/v2/drills/1/skills/workers", json=body, headers=auth(*who))


def choose(client, team, user_id, *positions, who=BOSS):
    return client.put(
        f"/api/v2/drills/1/teams/{team}/members/{user_id}/positions",
        json={"positions": list(positions)},
        headers=auth(*who),
    )


def mine(client, sub):
    response = client.get("/api/v2/skills/mine", headers=auth(sub))
    assert response.status_code == 200, response.text
    return response.json()


def states(record):
    return {s["code"]: s["state"] for job in record["jobs"] for s in job["statements"]}


def report(client, drill_id=1):
    response = client.get(f"/api/v2/drills/{drill_id}/quality", headers=auth(*BOSS))
    assert response.status_code == 200, response.text
    return response.json()["skills"]


# --- who worked on it -------------------------------------------------------


def test_a_red_capture_asks_the_team_and_credits_the_submitter_until_somebody_answers(cup):
    choose(cup, 1, CY, "external_tester")
    got = submit(cup, "ben", WEB)
    assert got["is_correct"] and got["learned"]["skills"] == [
        "Assessing application vulnerabilities"
    ]
    ask = got["learned"]["ask"]
    # Ben sent it, and Cy's position leads this step.
    assert [(m["name"], m["ticked"]) for m in ask["members"]] == [
        ("ana", False),
        ("ben", True),
        ("cy", True),
    ]
    # Skipped: Cy's tick was only a suggestion.
    assert [states(mine(cup, n))[APP] for n in ("ana", "ben", "cy")] == ["team", "shown", "team"]
    points = got["points_earned"]

    assert worked(cup, ("ben", "red"), ask, BEN, CY).status_code == 200
    assert [states(mine(cup, n))[APP] for n in ("ana", "ben", "cy")] == ["team", "shown", "shown"]
    board = cup.get("/api/v2/drills/1/scoreboard", headers=auth(*BOSS)).json()
    assert board["teams"][0]["total"] == points + got["first_blood_bonus"]


def test_wrong_repeated_and_unlabelled_answers_do_not_ask(cup):
    assert submit(cup, "ben", "FLAG{nope}")["learned"] is None
    submit(cup, "ben", WEB)
    assert submit(cup, "ana", WEB)["learned"] is None
    # Blue's flags of today prove no skill.
    assert submit(cup, "dee", BLUE)["learned"] is None
    assert states(mine(cup, "dee")) == {}


def test_only_the_submitter_changes_it_and_only_while_the_round_runs(cup):
    ask = submit(cup, "ben", WEB)["learned"]["ask"]
    assert worked(cup, ("ana", "red"), ask, ANA).status_code == 403
    assert worked(cup, ("dee", "red"), ask, DEE).status_code == 403
    assert worked(cup, ("ben", "red"), ask, BEN, DEE).status_code == 422
    assert worked(cup, ("ben", "red"), {**ask, "flag_id": 999}, BEN).status_code == 403
    second_round()
    refused = worked(cup, ("ben", "red"), ask, ANA)
    assert refused.status_code == 409 and "operator" in refused.json()["detail"]
    end()
    assert worked(cup, BOSS, ask, ANA).status_code == 200
    assert worked(cup, BOSS, {**ask, "round_id": 2}, ANA).status_code == 404
    assert [states(mine(cup, n))[APP] for n in ("ana", "ben")] == ["shown", "team"]
    assert report(cup)["captures"][0]["set_by"] == "boss"


def test_the_team_is_the_one_of_that_moment(cup):
    submit(cup, "ben", WEB)
    change(update(DrillParticipant).where(DrillParticipant.user_id == CY).values(drill_team_id=2))
    assert states(mine(cup, "cy"))[APP] == "team"
    second_round()
    submit(cup, "dee", WEB)
    assert states(mine(cup, "eve"))[APP] == "team"
    # Ana was in the first team only, whatever the second one takes later.
    submit(cup, "dee", FILES)
    assert CONF not in states(mine(cup, "ana"))


# --- the record -------------------------------------------------------------


def test_open_skills_show_only_once_the_exercise_is_over(cup):
    submit(cup, "ben", WEB)
    assert set(states(mine(cup, "ben"))) == {APP, "T1118"}
    second_round()
    end()
    assert states(mine(cup, "ben")) == {APP: "shown", "T1118": "shown", CONF: "open"}
    # Bravo attacked in round 2 and took nothing.
    assert states(mine(cup, "eve")) == {APP: "open", "T1118": "open", CONF: "open"}


def test_a_record_names_the_job_and_the_proof(cup):
    submit(cup, "ben", WEB)
    record = mine(cup, "ben")
    red, *blue = record["jobs"]
    assert (red["name"], red["tasks"], red["skills"], red["played"]) == (
        "Vulnerability Analysis",
        15,
        18,
        True,
    )
    # Blue framework data now exists (the question skills), so the blue jobs are
    # measurable even though Ben showed nothing blue in this red-only submission.
    assert [job["measured"] for job in blue] == [True, True]
    proof = red["statements"][0]["proofs"][0]
    assert (proof["exercise"], proof["step"], proof["round"]) == ("Cup", "red-web", 1)
    assert record["version"] == "2.2.0" and record["exercises"] == 1


def test_free_play_credits_the_player_without_asking(client):
    async def setup():
        async with get_sessionmaker()() as db:
            db.add_all([User(sub=n, password_hash="x", role="red") for n in ("ana", "ben")])
            db.add(
                Drill(title="Free", status=DrillStatus.ACTIVE, actual_start_at=datetime.now(UTC))
            )
            await db.flush()
            for uid in (1, 2):
                db.add(DrillParticipant(drill_id=1, user_id=uid, role="red"))
            await _flags(db, 1)
            await db.commit()

    run(setup())
    learned = submit(client, "ana", WEB)["learned"]
    assert "ask" not in learned and learned["skills"]
    assert submit(client, "ana", WEB)["learned"] is None
    submit(client, "ben", WEB)  # a flag scores once per player there
    end()
    assert states(mine(client, "ana"))[APP] == states(mine(client, "ben"))[APP] == "shown"
    skills = report(client)
    assert skills["captures"] == [] and all(p["next"] == [] for p in skills["players"])


def test_players_see_only_their_own_record(cup):
    assert cup.get("/api/v2/skills/mine").status_code == 401
    assert cup.get("/api/v2/skills/players/2", headers=auth("ana")).status_code == 403
    seen = cup.get("/api/v2/skills/players/2", headers=auth(*BOSS))
    assert seen.status_code == 200 and seen.json()["user"] == "ben"
    assert cup.get("/api/v2/skills/players/99", headers=auth(*BOSS)).status_code == 404
    assert cup.get("/api/v2/skills/mine", headers=auth(*BOSS)).status_code == 404


def test_the_record_of_a_deleted_account_stays_in_the_report(cup):
    choose(cup, 1, BEN, "external_tester")
    submit(cup, "ben", WEB)
    end()
    before = next(p for p in report(cup)["players"] if p["user"] == "ben")

    async def remove():
        async with get_sessionmaker()() as db:
            await delete_account(db, await db.get(User, BEN))
            await db.commit()
            left = (await db.execute(select(DrillSkillCredit.user_id))).scalars().all()
            return sorted(set(left)), final_roster(await db.get(Drill, 1))

    left, roster = run(remove())
    assert left == [ANA, CY]  # what the team has to show does not go with the submitter
    assert roster[0]["positions"] == ["External tester"]
    after = next(p for p in report(cup)["players"] if p["user"] == "ben")
    assert after["user_id"] is None and after["next"] == []
    assert (after["skills"], after["positions"]) == (before["skills"], before["positions"])


def test_an_exercise_without_labels_has_no_skills_part(cup):
    change(update(DrillFlag).values(nice=[]))
    assert submit(cup, "ben", WEB)["learned"] is None
    end()
    assert report(cup) is None
    assert mine(cup, "ben")["exercises"] == 0


# --- the report -------------------------------------------------------------


def test_the_report_names_what_nobody_showed(cup):
    submit(cup, "ben", WEB)
    end()
    skills = report(cup)
    assert [t["code"] for t in skills["trained"]] == [CONF, APP, "T1118"]
    assert skills["missing"] == ["Analyzing software configurations"]
    assert [p["user"] for p in skills["players"]] == list(PLAYERS)
    assert skills["captures"][0]["set_by"] is None


def test_the_next_position_is_one_not_tried_and_then_the_one_with_most_to_show(cup):
    choose(cup, 1, BEN, "external_tester", "log_analyst")
    submit(cup, "ben", WEB)
    submit(cup, "ben", FILES)
    second_round()
    end()

    def upcoming(name):
        row = next(p for p in report(cup)["players"] if p["user"] == name)
        return {n["side"]: (n["position"], n["reason"]) for n in row["next"]}

    assert upcoming("ben") == {
        "red": ("Internal tester", "Not tried yet."),
        "blue": ("Responder", "Not tried yet."),
    }
    choose_now = update(DrillParticipant).where(DrillParticipant.user_id == BEN)
    change(choose_now.values(positions=["external_tester", "internal_tester"]))
    assert upcoming("ben")["red"] == ("Internal tester", "1 skill still to show.")


# --- positions --------------------------------------------------------------


def test_positions_are_chosen_by_the_teacher_and_the_captain_is_incident_lead(cup):
    assert choose(cup, 1, BEN, "log_analyst", "external_tester").json() == {
        "positions": ["external_tester", "log_analyst"]
    }
    assert choose(cup, 1, BEN, "incident_lead").status_code == 409
    assert choose(cup, 1, BEN, "boss").status_code == 409
    assert choose(cup, 2, BEN, "responder").status_code == 404
    assert choose(cup, 1, BEN, "responder", who=("ben", "red")).status_code == 403

    def seen(sub):
        mission = cup.get("/api/v2/drills/mine", headers=auth(sub)).json()["open"][0]
        return [p["name"] for p in mission["positions"]]

    assert seen("ben") == ["External tester", "Log analyst"]
    assert seen("ana") == ["Incident lead"]

    async def captain():
        async with get_sessionmaker()() as db:
            await set_captain(db, 1, 1, BEN)

    run(captain())
    assert seen("ana") == [] and seen("ben")[-1] == "Incident lead"
    end()
    assert choose(cup, 1, BEN, "responder").status_code == 409


def test_the_mission_shows_skills_as_they_come(cup):
    def skills(sub):
        mission = cup.get("/api/v2/drills/mine", headers=auth(sub)).json()["open"][0]
        return [(s["label"], s["state"]) for s in mission["skills"]]

    assert skills("ana") == []
    submit(cup, "ben", WEB)
    label = "Assessing application vulnerabilities"
    assert (skills("ben"), skills("ana")) == ([(label, "shown")], [(label, "team")])


def test_fill_keeps_what_was_chosen_and_follows_the_next_position(cup):
    choose(cup, 1, ANA, "internal_tester")

    # Dee was external tester in an earlier exercise, so the other one comes first now.
    async def earlier():
        async with get_sessionmaker()() as db:
            then = datetime.now(UTC) - timedelta(days=7)
            db.add(
                Drill(
                    title="Earlier",
                    status=DrillStatus.COMPLETED,
                    actual_start_at=then,
                    actual_end_at=then,
                )
            )
            await db.flush()
            team = DrillTeam(drill_id=2, name="Old", position=1)
            db.add(team)
            await db.flush()
            db.add(
                DrillParticipant(
                    drill_id=2,
                    user_id=DEE,
                    role="red",
                    drill_team_id=team.id,
                    positions=["external_tester"],
                )
            )
            db.add(
                DrillRound(
                    drill_id=2,
                    number=1,
                    name="Round 1",
                    status="finished",
                    assignments={str(team.id): {"side": "red"}},
                )
            )
            await db.commit()

    run(earlier())

    def fill():
        response = cup.post("/api/v2/drills/1/positions/fill", headers=auth(*BOSS))
        assert response.status_code == 200, response.text
        return response.json()["changed"]

    assert fill() == 4  # Ana already has everything
    teams = cup.get("/api/v2/drills/1/teams", headers=auth(*BOSS)).json()["teams"]
    got = {m["sub"]: m["positions"] for t in teams for m in t["members"]}
    assert got["ana"] == ["internal_tester"]  # the captain of three only leads as Blue
    assert got["ben"][0] == got["cy"][0] == "external_tester"
    assert {got["ben"][1], got["cy"][1]} == {"log_analyst", "responder"}
    assert got["dee"] == ["internal_tester", "responder"]
    assert got["eve"] == ["external_tester", "log_analyst"]
    assert fill() == 0


@pytest.mark.parametrize(
    ("players", "red", "blue"),
    [
        (1, (1, 1), (1, 1)),
        (2, (1, 1), (1, 1)),
        (3, (2, 1), (1, 1)),
        (4, (2, 2), (2, 1)),
        (5, (3, 2), (3, 1)),
        (6, (3, 3), (4, 1)),
    ],
)
def test_positions_are_spread_by_the_size_of_the_team(players, red, blue):
    members = list(range(1, players + 1))

    def count(side, *positions):
        given = plan(side, members, 1, {}, {})
        assert side == "blue" or set(given) == set(members)
        return tuple(sum(p in got for got in given.values()) for p in positions)

    assert count("red", "external_tester", "internal_tester") == red
    assert count("blue", "log_analyst", "responder") == blue


def test_an_empty_team_and_a_team_that_lost_a_player(cup):
    assert plan("red", [], None, {}, {}) == {}
    submit(cup, "ben", WEB)
    change(delete(DrillParticipant).where(DrillParticipant.user_id == CY))
    end()
    assert "cy" not in [p["user"] for p in report(cup)["players"]]
