"""What the Exercises page relies on: edit, duplicate, delete, list, and retrying a failed cleanup."""

from __future__ import annotations

import asyncio

import pytest
from app.core.auth import sign_token
from app.db import models as auth_models
from app.db.models_drill import Drill, DrillParticipant, DrillStatus
from app.db.session import get_session
from app.runners.runner import RunnerError
from app.services import drill_service, teams
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

BASE = "/api/v2/drills"


def run(coro):
    return asyncio.run(coro)


class FakeRunner:
    """Removes machines, unless told that Proxmox is down."""

    def __init__(self):
        self.down = False
        self.stopped: list[int] = []

    async def stop_run(self, run_id, reason, session, actor):
        if self.down:
            raise RunnerError("storage is busy")
        self.stopped.append(run_id)


@pytest.fixture
def env(monkeypatch):
    engine = isolated_engine()
    maker = async_sessionmaker(engine, expire_on_commit=False)
    runner = FakeRunner()

    from app.main import app
    from app.routers import drills_v2

    async def session():
        async with maker() as db:
            yield db

    for module in drills_v2.SUBMODULES:
        if hasattr(module, "_get_runner"):
            monkeypatch.setattr(module, "_get_runner", lambda: runner)
    app.dependency_overrides[get_session] = session
    try:
        yield TestClient(app), maker, runner
    finally:
        app.dependency_overrides.pop(get_session, None)
        run(engine.dispose())


def admin():
    return {"X-Oxblood-Token": sign_token("boss", "admin", 600)}


def leader():
    return {"X-Oxblood-Token": sign_token("operator", "leader", 600)}


def add(maker, title="Exercise", status=DrillStatus.SCHEDULED, environment=None, **fields) -> int:
    async def go():
        async with maker() as db:
            drill = Drill(
                title=title, status=status, environment_config=environment or {}, **fields
            )
            db.add(drill)
            await db.commit()
            return drill.id

    return run(go())


def test_edit_can_empty_the_description_and_duration(env):
    client, maker, _ = env
    drill = add(maker, description="Old text", duration_limit_minutes=90, max_participants=8)
    body = {"description": None, "duration_limit_minutes": None, "max_participants": None}
    assert client.put(f"{BASE}/{drill}", json=body, headers=admin()).status_code == 200
    after = client.get(f"{BASE}/{drill}", headers=admin()).json()
    assert after["description"] is None
    assert after["duration_limit_minutes"] is None
    assert after["max_participants"] == 8  # an exercise always has a seat limit

    # Fields that are not sent stay as they are.
    client.put(f"{BASE}/{drill}", json={"description": "New"}, headers=admin())
    client.put(f"{BASE}/{drill}", json={"title": "Renamed"}, headers=admin())
    after = client.get(f"{BASE}/{drill}", headers=admin()).json()
    assert (after["title"], after["description"]) == ("Renamed", "New")


def test_edit_refuses_fewer_seats_than_players_and_dropping_a_team_format(env):
    client, maker, _ = env
    drill = add(maker, max_participants=10)

    async def enroll():
        async with maker() as db:
            for n in range(3):
                user = auth_models.User(sub=f"p{n}", password_hash="x", role="red")
                db.add(user)
                await db.flush()
                db.add(
                    DrillParticipant(
                        drill_id=drill, user_id=user.id, role="red", status="registered"
                    )
                )
            await db.commit()

    run(enroll())
    refused = client.put(f"{BASE}/{drill}", json={"max_participants": 2}, headers=admin())
    assert refused.status_code == 400
    assert "3 players are already enrolled" in refused.json()["detail"]
    ok = client.put(f"{BASE}/{drill}", json={"max_participants": 3}, headers=admin())
    assert ok.status_code == 200

    # Creating teams makes it a team competition, and Edit cannot call it individual again.
    client.post(f"{BASE}/{drill}/teams", json={"count": 2}, headers=admin())
    assert client.get(f"{BASE}/{drill}", headers=admin()).json()["drill_type"] == "team"
    refused = client.put(f"{BASE}/{drill}", json={"drill_type": "individual"}, headers=admin())
    assert refused.status_code == 400
    assert "has teams" in refused.json()["detail"]


def test_duplicate_copies_the_setup_but_not_the_run(env):
    client, maker, _ = env
    drill = add(
        maker,
        title="L" * 255,
        description="Brief",
        duration_limit_minutes=45,
        max_participants=12,
        status=DrillStatus.COMPLETED,
        environment={
            "provision_status": "started",
            "provision_run_id": 7,
            "cleanup_status": "stopped",
            "match_mode": "separate",
            "keep_accounts": True,
            "flag_seed": "secret",
        },
        drill_type="team",
    )

    async def setup():
        async with maker() as db:
            made = await teams.ensure_teams(db, drill, 4)
            await teams.update_team(db, drill, made[0].id, name="Falcons", color="#123456")
            await teams.plan_rounds(db, drill, 2)
            await teams.start_round(db, drill, 1)

    run(setup())
    assert client.post(f"{BASE}/{drill}/duplicate", headers=leader()).status_code == 403
    made = client.post(f"{BASE}/{drill}/duplicate", headers=admin())
    assert made.status_code == 200, made.text
    copy = made.json()["drill_id"]
    after = client.get(f"{BASE}/{copy}", headers=admin()).json()
    assert after["title"].endswith(" (Copy)") and len(after["title"]) == 255
    assert (after["status"], after["drill_type"]) == ("scheduled", "team")
    assert (after["duration_limit_minutes"], after["max_participants"]) == (45, 12)
    # The format comes along; the range, the flag seed and the results do not.
    assert after["environment_config"] == {"match_mode": "separate", "keep_accounts": True}

    async def layout(drill_id):
        async with maker() as db:
            rows = await teams.list_teams(db, drill_id)
            rounds = await teams.list_rounds(db, drill_id)
            names = {str(t.id): t.name for t in rows}
            return (
                [(t.name, t.color, t.match_number) for t in rows],
                [{names[k]: v["side"] for k, v in r.assignments.items()} for r in rounds],
                [r.status for r in rounds],
            )

    old, new = run(layout(drill)), run(layout(copy))
    assert new[0] == old[0] and new[0][0][0] == "Falcons"
    assert new[1] == old[1]
    assert new[2] == ["pending", "pending"]
    assert client.post(f"{BASE}/9999/duplicate", headers=admin()).status_code == 404


@pytest.mark.parametrize("phase", ["starting", "waiting", "validating"])
def test_an_exercise_cannot_be_deleted_while_its_range_is_building(env, phase):
    client, maker, _ = env
    drill = add(maker, environment={"provision_status": phase})  # no run is recorded yet
    refused = client.delete(f"{BASE}/{drill}", headers=admin())
    assert refused.status_code == 409
    assert "still being built" in refused.json()["detail"]
    # Stopping it first cancels the build, and then it can go.
    assert client.post(f"{BASE}/{drill}/stop", headers=admin()).json()["status"] == "cancelled"
    assert client.delete(f"{BASE}/{drill}", headers=admin()).status_code == 200


def test_a_failed_cleanup_can_be_retried_and_then_frees_the_range(env):
    client, maker, runner = env
    drill = add(
        maker,
        title="Stuck",
        status=DrillStatus.ACTIVE,
        environment={"provision_status": "started", "provision_run_id": 7},
    )
    runner.down = True
    assert client.post(f"{BASE}/{drill}/stop", headers=leader()).json() == {
        "message": "Drill stopped",
        "status": "completed",
        "cleanup_status": "failed",
    }
    assert client.get(f"{BASE}/environment-lock", headers=admin()).json()["drill_id"] == drill

    # The exercise that is refused because of it says which one is in the way.
    other = add(maker, title="Next", scenario_id=scenario(maker))
    refused = client.post(f"{BASE}/{other}/prepare", headers=admin())
    assert refused.status_code == 409
    detail = refused.json()["detail"]
    assert detail["message"] == "The machines of “Stuck” still need to be cleaned up first."
    assert detail["drill_id"] == drill

    runner.down = False
    again = client.post(f"{BASE}/{drill}/stop", headers=leader())
    assert (again.status_code, again.json()["cleanup_status"]) == (200, "stopped")
    assert runner.stopped == [7]
    assert client.get(f"{BASE}/{drill}", headers=admin()).json()["status"] == "completed"
    assert client.get(f"{BASE}/environment-lock", headers=admin()).json()["available"] is True
    # Nothing is left to clean up: a finished exercise cannot be stopped again.
    assert client.post(f"{BASE}/{drill}/stop", headers=leader()).status_code == 400
    assert client.delete(f"{BASE}/{drill}", headers=admin()).status_code == 200


def test_a_live_exercise_is_named_when_it_blocks_another(env):
    client, maker, _ = env
    live = add(maker, title="Friday league", status=DrillStatus.ACTIVE)
    other = add(maker, title="Next", scenario_id=scenario(maker))
    detail = client.post(f"{BASE}/{other}/prepare", headers=admin()).json()["detail"]
    assert detail["message"] == "“Friday league” is using the range. Stop it first."
    assert (detail["drill_id"], detail["drill_title"]) == (live, "Friday league")


def test_a_cleanup_cut_off_by_a_restart_can_be_retried(env):
    from app.routers.drills_v2.provisioning import recover_interrupted_cleanups

    client, maker, _ = env
    drill = add(
        maker,
        status=DrillStatus.COMPLETED,
        environment={"provision_run_id": 7, "cleanup_status": "stopping"},
    )
    fine = add(maker, environment={"cleanup_status": "stopped"})
    refused = client.delete(f"{BASE}/{drill}", headers=admin())
    assert refused.status_code == 409 and "still being removed" in refused.json()["detail"]

    async def recover():
        async with maker() as db:
            return await recover_interrupted_cleanups(db)

    assert run(recover()) == 1
    env_after = client.get(f"{BASE}/{drill}", headers=admin()).json()["environment_config"]
    assert env_after["cleanup_status"] == "failed"
    assert "restarted" in env_after["cleanup_error"]
    assert (
        client.get(f"{BASE}/{fine}", headers=admin()).json()["environment_config"]["cleanup_status"]
        == "stopped"
    )
    assert (
        client.post(f"{BASE}/{drill}/stop", headers=admin()).json()["cleanup_status"] == "stopped"
    )


def test_the_list_can_be_read_page_by_page_without_gaps(env):
    _, maker, _ = env

    async def pages():
        async with maker() as db:
            # One transaction gives them all the same creation time, the hardest case for paging.
            db.add_all([Drill(title=f"Exercise {n}") for n in range(25)])
            await db.commit()
        async with maker() as db:
            return [
                [d.id for d in await drill_service.list_drills(db, skip=skip, limit=10)]
                for skip in (0, 10, 20)
            ]

    got = run(pages())
    assert [len(p) for p in got] == [10, 10, 5]
    flat = [i for p in got for i in p]
    assert flat == sorted(set(flat), reverse=True)


def scenario(maker) -> int:
    async def go():
        async with maker() as db:
            row = auth_models.Scenario(
                name="s",
                title="S",
                version=1,
                difficulty="easy",
                duration_min=60,
                spec={"spec": {}},
            )
            db.add(row)
            await db.commit()
            return row.id

    return run(go())
