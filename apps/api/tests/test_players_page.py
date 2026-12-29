"""What the Players page asks of the server: names, teams, new passwords, and results that last."""

from __future__ import annotations

import asyncio

import pytest
from app.core.auth import sign_token
from app.db.models import AuditAction, AuditLog, User
from app.db.models_drill import Drill, DrillEvent, DrillParticipant, DrillStatus, Score
from app.db.session import get_session
from app.routers import auth, players
from app.routers.drills_v2 import competition, participants
from app.services import memory_store
from app.services.account_cleanup import final_roster, purge_exercise_accounts
from app.services.users import username_base
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def world():
    memory_store.reset_for_tests()
    engine = isolated_engine()
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def setup():
        async with maker() as db:
            db.add_all([Drill(title=t, max_participants=6) for t in ("One", "Two")])
            await db.commit()

    run(setup())
    app = FastAPI()
    for module in (participants, competition):
        app.include_router(module.router, prefix="/api/v2/drills")
    app.include_router(players.router, prefix="/api/v2/players")
    app.include_router(auth.router, prefix="/api/v1/auth")

    async def test_session():
        async with maker() as db:
            yield db

    app.dependency_overrides[get_session] = test_session

    def in_db(work):
        async def go():
            async with maker() as db:
                result = await work(db)
                await db.commit()
                return result

        return run(go())

    operator = {"X-Oxblood-Token": sign_token("referee", "leader", 3600)}
    with TestClient(app, headers=operator) as client:
        yield client, in_db
    run(engine.dispose())


def add(client, names, side="red", team=None, drill=1) -> list[dict]:
    body = {"names": names, "side": side, "team_id": team}
    made = client.post(f"/api/v2/drills/{drill}/participants/bulk", json=body)
    assert made.status_code == 201, made.text
    return made.json()["players"]


def teams_of(client, count=4) -> list[dict]:
    if count:
        assert client.post("/api/v2/drills/1/teams", json={"count": count}).status_code == 200
    return client.get("/api/v2/drills/1/teams").json()["teams"]


def user_id(in_db, username) -> int:
    async def work(db):
        return (await db.execute(select(User.id).where(User.sub == username))).scalar_one()

    return in_db(work)


@pytest.mark.parametrize(
    ("name", "username"),
    [
        ("José Núñez", "jose.nunez"),
        ("Søren Weiß", "soren.weiss"),
        ("Nurul 'Ain binti Ali", "nurul.ain.binti.ali"),
        ("王小明", "王小明"),
        ("สมศักดิ์", "สมศักดิ์"),
        ("!!!", "player"),
        ("A" * 40, "a" * 24),
    ],
)
def test_usernames_stay_readable(name, username):
    assert username_base(name) == username


def test_a_name_in_another_alphabet_can_sign_in(world):
    client, _ = world
    made = add(client, ["王小明", "王小明"])
    assert [p["username"] for p in made] == ["王小明", "王小明2"]
    body = {"sub": "王小明", "password": made[0]["password"]}
    assert client.post("/api/v1/auth/login", json=body).status_code == 200


def test_capitals_do_not_make_a_second_account_with_the_same_name(world):
    client, in_db = world

    async def work(db):
        db.add(User(sub="Ana.Smith", password_hash="x", role="red"))

    in_db(work)
    assert add(client, ["Ana Smith"])[0]["username"] == "ana.smith2"


def test_the_full_message_gives_the_real_number(world):
    client, in_db = world
    add(client, [f"P {n}" for n in range(6)])
    extra = add(client, ["Late"], drill=2)[0]["username"]
    body = {"user_id": user_id(in_db, extra), "role": "red"}
    refused = client.post("/api/v2/drills/1/participants", json=body)
    assert refused.status_code == 400 and refused.json()["detail"] == "All 6 seats are taken."
    refused = client.post("/api/v2/drills/1/participants/test")
    assert "6 of 6 seats are taken" in refused.json()["detail"]


def test_new_teams_come_with_a_schedule_and_can_be_undone(world):
    client, _ = world
    teams = teams_of(client, 4)
    rounds = client.get("/api/v2/drills/1/rounds").json()["rounds"]
    assert len(rounds) == 2
    first = str(teams[0]["id"])
    assert [r["assignments"][first]["side"] for r in rounds] == ["red", "blue"]
    # More teams join the schedule; the number of rounds stays.
    teams = teams_of(client, 6)
    rounds = client.get("/api/v2/drills/1/rounds").json()["rounds"]
    assert len(rounds) == 2 and len(rounds[0]["assignments"]) == 6

    add(client, ["Ana"], team=teams[0]["id"])
    assert client.delete("/api/v2/drills/1/teams").status_code == 200
    assert teams_of(client, 0) == []
    assert client.get("/api/v2/drills/1/rounds").json()["rounds"] == []
    people = client.get("/api/v2/drills/1/participants").json()["participants"]
    assert [p["username"] for p in people] == ["ana"]


def test_teams_stay_once_the_exercise_started(world):
    client, in_db = world
    teams_of(client, 2)

    async def work(db):
        (await db.get(Drill, 1)).status = DrillStatus.ACTIVE

    in_db(work)
    assert client.delete("/api/v2/drills/1/teams").status_code == 409
    assert len(teams_of(client, 0)) == 2


def test_test_players_join_the_smallest_teams_of_one_match(world):
    client, _ = world
    teams = teams_of(client, 4)
    add(client, ["Ana"], team=teams[0]["id"])
    made = client.post("/api/v2/drills/1/participants/test").json()["players"]
    # Alpha has a player already, so Bravo; Bravo plays Delta.
    assert [(p["role"], p["team_id"]) for p in made] == [
        ("red", teams[1]["id"]),
        ("blue", teams[3]["id"]),
    ]


def test_removing_the_captain_elects_another(world):
    client, in_db = world
    team = teams_of(client, 2)[0]["id"]
    add(client, ["Ana", "Ben"], team=team)
    ana, ben = user_id(in_db, "ana"), user_id(in_db, "ben")
    assert teams_of(client, 0)[0]["captain_user_id"] == ana
    assert client.delete(f"/api/v2/drills/1/participants/{ana}").status_code == 200
    assert teams_of(client, 0)[0]["captain_user_id"] == ben
    assert client.delete(f"/api/v2/drills/1/participants/{ben}").status_code == 200
    assert teams_of(client, 0)[0]["captain_user_id"] is None

    async def work(db):
        rows = await db.execute(select(DrillEvent).where(DrillEvent.title.like("%removed%")))
        return [e.detail for e in rows.scalars()]

    assert in_db(work) == ["ana", "ben"]


def test_team_names_are_short_and_differ_by_more_than_capitals(world):
    client, _ = world
    team = teams_of(client, 2)[0]
    rename = f"/api/v2/drills/1/teams/{team['id']}"
    assert client.put(rename, json={"name": "BRAVO"}).status_code == 409
    long = client.put(rename, json={"name": "x" * 90})
    assert long.status_code == 409 and "40 characters" in long.json()["detail"]
    assert client.put(rename, json={"name": "alpha"}).status_code == 200  # its own name
    assert client.put(rename, json={"name": " Red   Foxes "}).json()["name"] == "Red Foxes"


def test_an_operator_gives_a_player_a_new_password(world):
    client, in_db = world
    made = add(client, ["Ana"])[0]
    ana = user_id(in_db, "ana")
    login = {"sub": "ana", "password": "forgotten"}
    codes = [client.post("/api/v1/auth/login", json=login).status_code for _ in range(6)]
    assert codes[-1] == 429  # locked out by trying

    new = client.post(f"/api/v2/players/{ana}/password")
    assert new.status_code == 200 and new.json()["username"] == "ana"
    old = client.post("/api/v1/auth/login", json={"sub": "ana", "password": made["password"]})
    assert old.status_code == 401
    fresh = {"sub": "ana", "password": new.json()["password"]}
    signed_in = client.post("/api/v1/auth/login", json=fresh)
    assert signed_in.status_code == 200 and signed_in.json()["must_change_password"] is True

    async def work(db):
        rows = await db.execute(select(AuditLog))
        return [(r.action, r.actor, r.details) for r in rows.scalars()]

    # Who did it for whom, and never the password itself.
    assert in_db(work) == [
        (AuditAction.PASSWORD_RESET_ISSUED, "referee", {"target_sub": "ana"}),
    ]


def test_new_passwords_are_only_for_players_and_only_from_operators(world):
    client, in_db = world

    async def work(db):
        rows = [
            User(sub="root", password_hash="x", role="admin"),
            User(sub="other", password_hash="x", role="leader"),
            User(sub="gone", password_hash="x", role="red", disabled=True),
            User(sub="ana", password_hash="x", role="red"),
        ]
        db.add_all(rows)
        await db.flush()
        return {r.sub: r.id for r in rows}

    ids = in_db(work)
    reset = "/api/v2/players/{}/password"
    assert client.post(reset.format(ids["root"])).status_code == 404
    assert client.post(reset.format(ids["other"])).status_code == 404
    assert client.post(reset.format(ids["gone"])).status_code == 409
    player = {"X-Oxblood-Token": sign_token("ana", "red", 3600)}
    assert client.post(reset.format(ids["ana"]), headers=player).status_code == 403

    async def hashes(db):
        return {u.sub: u.password_hash for u in (await db.execute(select(User))).scalars()}

    assert set(in_db(hashes).values()) == {"x"}


def _borrow(client, in_db, first: DrillStatus, second: DrillStatus) -> int:
    """Ana's account is made for exercise One, and she also scores 300 in Two."""
    add(client, ["Ana"])
    ana = user_id(in_db, "ana")
    offered = client.get("/api/v2/drills/2/roster-candidates").json()["candidates"]
    assert [(c["sub"], c["temporary"]) for c in offered] == [("ana", True)]
    body = {"user_id": ana, "role": "red"}
    assert client.post("/api/v2/drills/2/participants", json=body).status_code == 200

    async def work(db):
        db.add(Score(drill_id=2, user_id=ana, total_points=300, flags_captured=3))
        (await db.get(Drill, 1)).status = first
        (await db.get(Drill, 2)).status = second

    in_db(work)
    return ana


async def _state(db):
    left = (await db.execute(select(User.sub))).scalars().all()
    places = (await db.execute(select(DrillParticipant.drill_id))).scalars().all()
    roster = {
        d.title: [(r["username"], r["points"], r["flags"]) for r in final_roster(d)]
        for d in (await db.execute(select(Drill))).scalars()
    }
    return left, places, roster


def test_results_in_another_exercise_outlive_the_account(world):
    client, in_db = world
    _borrow(client, in_db, DrillStatus.COMPLETED, DrillStatus.COMPLETED)

    async def purge(db):
        return await purge_exercise_accounts(db, await db.get(Drill, 1))

    assert in_db(purge) == 1
    assert in_db(_state) == ([], [], {"One": [("ana", 0, 0)], "Two": [("ana", 300, 3)]})


def test_a_borrowed_account_goes_with_the_last_exercise_that_needs_it(world):
    client, in_db = world
    _borrow(client, in_db, DrillStatus.COMPLETED, DrillStatus.ACTIVE)

    def purge(drill_id):
        async def work(db):
            return await purge_exercise_accounts(db, await db.get(Drill, drill_id))

        return in_db(work)

    assert purge(1) == 0  # still playing in Two

    async def finish(db):
        (await db.get(Drill, 2)).status = DrillStatus.COMPLETED

    in_db(finish)
    assert purge(2) == 1
    assert in_db(_state) == ([], [], {"One": [("ana", 0, 0)], "Two": [("ana", 300, 3)]})


def test_an_account_whose_own_exercise_keeps_it_is_not_deleted_elsewhere(world):
    client, in_db = world
    _borrow(client, in_db, DrillStatus.COMPLETED, DrillStatus.COMPLETED)
    assert client.put("/api/v2/drills/1/accounts", json={"keep": True}).status_code == 200

    async def purge(db):
        return await purge_exercise_accounts(db, await db.get(Drill, 2))

    assert in_db(purge) == 0
    assert in_db(_state)[0] == ["ana"]
