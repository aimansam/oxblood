"""Accounts: a change ends the old sign-in, nobody locks everybody out, and every change is recorded."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from app.core.auth import AuthError, check_account, sign_token, verify_token
from app.db.models import AuditLog, User
from app.db.models_drill import Drill, DrillParticipant, DrillStatus, Score
from app.db.session import get_sessionmaker
from app.services.account_cleanup import final_roster
from app.services.users import create_user
from sqlalchemy import select, update

USERS = "/api/v1/auth/users"
PASSWORD = "Long-enough-1"


def run(coro):
    return asyncio.run(coro)


async def _seed(*people: tuple[str, str]) -> dict[str, int]:
    async with get_sessionmaker()() as db:
        made = {
            sub: (await create_user(db, sub=sub, password=PASSWORD, role=role)).id
            for sub, role in people
        }
        await db.commit()
        return made


def sign_in(client, sub, password=PASSWORD):
    res = client.post("/api/v1/auth/login", json={"sub": sub, "password": password})
    assert res.status_code == 200, res.text
    return {"X-Oxblood-Token": res.json()["token"]}


@pytest.fixture
def team(client):
    """Two admins and a player, all signed in."""
    ids = run(_seed(("root", "admin"), ("second", "admin"), ("nadia", "red")))
    return ids, {sub: sign_in(client, sub) for sub in ids}


@pytest.mark.parametrize(
    "change",
    [
        {"disabled": True},
        {"role": "leader"},
        {"password": "Another-pass-2"},
        {"new_sub": "renamed"},
    ],
)
def test_a_changed_account_is_signed_out_at_once(client, team, change):
    _, tokens = team
    assert client.get(USERS, headers=tokens["second"]).status_code == 200
    assert client.patch(f"{USERS}/second", headers=tokens["root"], json=change).status_code == 200
    assert client.get(USERS, headers=tokens["second"]).status_code == 401
    assert client.get(USERS, headers=tokens["root"]).status_code == 200


def test_a_deleted_account_is_signed_out_and_a_new_one_with_its_name_does_not_help(client, team):
    _, tokens = team
    assert client.delete(f"{USERS}/second", headers=tokens["root"]).status_code == 204
    assert client.get(USERS, headers=tokens["second"]).status_code == 401
    again = {"sub": "second", "password": PASSWORD, "role": "admin"}
    assert client.post(USERS, headers=tokens["root"], json=again).status_code == 201
    assert client.get(USERS, headers=tokens["second"]).status_code == 401


def test_saving_the_same_values_signs_nobody_out(client, team):
    _, tokens = team
    same = {"new_sub": "second", "role": "admin", "disabled": False}
    assert client.patch(f"{USERS}/second", headers=tokens["root"], json=same).status_code == 200
    assert client.get(USERS, headers=tokens["second"]).status_code == 200


def test_changing_your_own_password_keeps_this_sign_in_and_ends_the_others(client, team):
    _, tokens = team
    elsewhere = sign_in(client, "nadia")
    done = client.post(
        "/api/v1/auth/change-password",
        headers=tokens["nadia"],
        json={"current_password": PASSWORD, "new_password": "My-own-choice-3"},
    )
    assert done.status_code == 200
    assert client.get("/api/v1/me", headers=elsewhere).status_code == 401
    fresh = {"X-Oxblood-Token": done.json()["token"]}
    assert client.get("/api/v1/me", headers=fresh).status_code == 200


def test_an_admin_gives_any_account_a_new_password_and_a_leader_only_players(client, team):
    ids, tokens = team
    leader = {"X-Oxblood-Token": sign_token("lee", "leader", 60)}
    url = "/api/v2/players/{}/password"
    assert client.post(url.format(ids["second"]), headers=leader).status_code == 404
    assert client.post(url.format(ids["root"]), headers=tokens["root"]).status_code == 409
    made = client.post(url.format(ids["second"]), headers=tokens["root"])
    assert made.status_code == 200
    assert client.get(USERS, headers=tokens["second"]).status_code == 401
    must = client.post(
        "/api/v1/auth/login", json={"sub": "second", "password": made.json()["password"]}
    ).json()
    assert must["role"] == "password_change"


def test_an_open_event_stream_notices_a_disabled_account(client, team):
    _, tokens = team
    token = verify_token(tokens["nadia"]["X-Oxblood-Token"])
    run(check_account(token))
    client.patch(f"{USERS}/nadia", headers=tokens["root"], json={"disabled": True})
    with pytest.raises(AuthError):
        run(check_account(token))


def test_the_last_admin_cannot_be_shut_out(client, team):
    _, tokens = team
    root = tokens["root"]
    assert client.patch(f"{USERS}/root", headers=root, json={"disabled": True}).status_code == 409
    assert client.patch(f"{USERS}/second", headers=root, json={"disabled": True}).status_code == 200
    for change in ({"disabled": True}, {"role": "leader"}):
        assert client.patch(f"{USERS}/root", headers=root, json=change).status_code == 409
    # Somebody holding the server's secret is not "root", and may not shut them out either.
    other = {"X-Oxblood-Token": sign_token("console", "admin", 60)}
    assert client.patch(f"{USERS}/root", headers=other, json={"disabled": True}).status_code == 409
    assert client.delete(f"{USERS}/root", headers=other).status_code == 409


@pytest.mark.parametrize(
    ("name", "password", "status"),
    [
        ("ROOT", PASSWORD, 409),
        ("short", "123456789", 422),
        ("samename01", "SameName01", 422),
        ("a/b", PASSWORD, 422),
        ("we ird", PASSWORD, 422),
        ("..", PASSWORD, 422),
        ("josé.núñez", PASSWORD, 201),
        ("ops@site-2", PASSWORD, 201),
    ],
)
def test_names_and_passwords_have_rules(client, team, name, password, status):
    _, tokens = team
    body = {"sub": name, "password": password, "role": "red"}
    res = client.post(USERS, headers=tokens["root"], json=body)
    assert res.status_code == status, res.text
    if status == 201:
        sign_in(client, name)
    else:
        assert isinstance(res.json()["detail"], str)


def test_a_rename_follows_the_same_rules_but_may_change_capitals(client, team):
    _, tokens = team

    def rename(to):
        return client.patch(f"{USERS}/nadia", headers=tokens["root"], json={"new_sub": to})

    assert rename("Second").status_code == 409
    assert rename("na/dia").status_code == 422
    assert rename("Nadia").json()["sub"] == "Nadia"


def test_an_old_account_with_a_slash_can_be_changed_and_deleted(client, team):
    _, tokens = team
    run(_seed(("we ird/na me", "red")))
    url = f"{USERS}/we%20ird%2Fna%20me"
    assert client.patch(url, headers=tokens["root"], json={"disabled": True}).status_code == 200
    assert client.delete(url, headers=tokens["root"]).status_code == 204


def test_every_change_names_who_did_it(client, team):
    _, tokens = team
    root = tokens["root"]
    client.post(USERS, headers=root, json={"sub": "omar", "password": PASSWORD, "role": "blue"})
    client.patch(
        f"{USERS}/omar",
        headers=root,
        json={"new_sub": "omar2", "role": "red", "password": "Secret-word-9"},
    )
    client.patch(f"{USERS}/omar2", headers=root, json={"disabled": True})
    client.patch(f"{USERS}/omar2", headers=root, json={"disabled": False})
    client.delete(f"{USERS}/omar2", headers=root)
    rows = client.get("/api/v1/audit?action=user.", headers=root).json()["items"]
    assert [(r["action"], r["actor"], r["details"]["target_sub"]) for r in reversed(rows)] == [
        ("user.created", "root", "omar"),
        ("user.changed", "root", "omar2"),
        ("user.disabled", "root", "omar2"),
        ("user.enabled", "root", "omar2"),
        ("user.deleted", "root", "omar2"),
    ]
    assert rows[3]["details"] == {
        "target_sub": "omar2",
        "name": ["omar", "omar2"],
        "role": ["blue", "red"],
        "password": True,
    }

    async def text():
        async with get_sessionmaker()() as db:
            return str([r.details for r in (await db.execute(select(AuditLog))).scalars()])

    assert "Secret-word-9" not in run(text())


async def _exercise(title, status, user_id, *, points=None):
    async with get_sessionmaker()() as db:
        started = None if status is DrillStatus.SCHEDULED else datetime.now(UTC)
        drill = Drill(title=title, max_participants=5, status=status, actual_start_at=started)
        db.add(drill)
        await db.flush()
        db.add(
            DrillParticipant(drill_id=drill.id, user_id=user_id, role="red", status="registered")
        )
        if points:
            db.add(Score(drill_id=drill.id, user_id=user_id, total_points=points, flags_captured=2))
        await db.commit()
        return drill.id


async def _set_status(drill_id, status):
    async with get_sessionmaker()() as db:
        await db.execute(update(Drill).where(Drill.id == drill_id).values(status=status))
        await db.commit()


async def _roster(drill_id):
    async with get_sessionmaker()() as db:
        return final_roster(await db.get(Drill, drill_id))


def test_deleting_a_player_keeps_their_results(client, team):
    ids, tokens = team
    done = run(_exercise("Finished", DrillStatus.COMPLETED, ids["nadia"], points=300))
    planned = run(_exercise("Planned", DrillStatus.SCHEDULED, ids["nadia"]))
    assert client.delete(f"{USERS}/nadia", headers=tokens["root"]).status_code == 204
    [kept] = run(_roster(done))
    assert (kept["username"], kept["side"], kept["points"], kept["flags"]) == (
        "nadia",
        "red",
        300,
        2,
    )
    # An exercise that never started has no results: the player just leaves its roster.
    assert run(_roster(planned)) == []


def test_somebody_who_is_playing_is_not_deleted_or_moved_to_another_side(client, team):
    ids, tokens = team
    root = tokens["root"]
    drill = run(_exercise("Bank", DrillStatus.ACTIVE, ids["nadia"]))
    refused = client.delete(f"{USERS}/nadia", headers=root)
    assert refused.status_code == 409 and "Bank" in refused.json()["detail"]
    moved = client.patch(f"{USERS}/nadia", headers=root, json={"role": "blue"})
    assert moved.status_code == 409 and "plays Red in “Bank”" in moved.json()["detail"]
    # A new name is fine, and so is the other side once the exercise is over.
    named = client.patch(f"{USERS}/nadia", headers=root, json={"new_sub": "nadia2", "role": "red"})
    assert named.status_code == 200
    run(_set_status(drill, DrillStatus.COMPLETED))
    moved = client.patch(f"{USERS}/nadia2", headers=root, json={"role": "blue"})
    assert moved.json()["role"] == "blue"


def test_the_list_says_which_accounts_are_temporary(client, team):
    ids, tokens = team
    drill = run(_exercise("Bank", DrillStatus.SCHEDULED, ids["nadia"]))

    async def mark():
        async with get_sessionmaker()() as db:
            await db.execute(
                update(User).where(User.id == ids["nadia"]).values(created_for_drill_id=drill)
            )
            await db.commit()

    run(mark())
    rows = {u["sub"]: u["temporary_for"] for u in client.get(USERS, headers=tokens["root"]).json()}
    assert rows == {"root": None, "second": None, "nadia": "Bank"}


@pytest.mark.parametrize(
    "path",
    ["forgot-password", "reset-password", "users/nadia/issue-reset", "users/nadia/toggle-disabled"],
)
def test_the_reset_links_without_a_screen_are_gone(client, team, path):
    _, tokens = team
    res = client.post(f"/api/v1/auth/{path}", headers=tokens["root"], json={"sub": "nadia"})
    assert res.status_code in (404, 405)
