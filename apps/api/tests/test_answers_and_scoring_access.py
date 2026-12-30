"""Players must not be able to read the answers, or change anyone's score."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

import pytest
from app.core.auth import sign_token
from app.db.models import Scenario, Template, User
from app.db.models_drill import (
    Drill,
    DrillEvent,
    DrillFlag,
    DrillFlagSubmission,
    DrillObjective,
    DrillParticipant,
    DrillStatus,
    Score,
    ScoreHistory,
    Submission,
)
from app.db.session import get_sessionmaker
from app.services.submission_service import submit_flag
from sqlalchemy import select

FLAG, SEED, GUEST_PASSWORD = "FLAG{the_answer}", "round-secret", "GuestPw!2026"
SPEC = {
    "metadata": {"organization": "Bank", "summary": "Briefing."},
    "spec": {
        "flags": [{"id": "red-user", "side": "red", "value": FLAG}],
        "vulnerabilities": [{"asset": "web", "detail": "read /root/root.txt"}],
        "attack_path": [{"asset": "web", "goal": "secret route"}],
        "assets": [{"role": "web", "template": "t", "access": {"password": GUEST_PASSWORD}}],
        "play_guide": {"red": ["Red step"], "blue": ["Blue step"]},
    },
}


def run(coro):
    return asyncio.run(coro)


def auth(sub, role):
    return {"X-Oxblood-Token": sign_token(sub, role, 3600)}


@pytest.fixture
def world(client):
    """A live drill with ana, cat (red) and ben (blue) enrolled; eve (red) is an outsider."""

    async def setup():
        async with get_sessionmaker()() as db:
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
            users = {
                n: User(sub=n, password_hash="x", role=r)
                for n, r in (
                    ("ana", "red"),
                    ("ben", "blue"),
                    ("cat", "red"),
                    ("eve", "red"),
                    ("lead", "leader"),
                )
            }
            drill = Drill(
                title="Live",
                max_participants=10,
                status=DrillStatus.ACTIVE,
                environment_config={"flag_seed": SEED, "provision_status": "started"},
            )
            db.add_all([scenario, drill, *users.values()])
            await db.flush()
            flag = DrillFlag(drill_id=drill.id, name="red-user", value=FLAG, points=100)
            objective = DrillObjective(drill_id=drill.id, title="Get in", points=10)
            template = Template(
                name="tpl",
                title="T",
                scenario_id=scenario.id,
                snapshot=SPEC["spec"],
                created_by="x",
            )
            db.add_all([flag, objective, template])
            for name in ("ana", "ben", "cat"):
                db.add(
                    DrillParticipant(
                        drill_id=drill.id,
                        user_id=users[name].id,
                        role=users[name].role,
                        status="registered",
                    )
                )
            await db.commit()
            ids = {n: u.id for n, u in users.items()}
            return {
                **ids,
                "drill": drill.id,
                "flag": flag.id,
                "objective": objective.id,
                "template": template.id,
            }

    return client, run(setup())


def submit(client, ids, headers, user_id=0, **body):
    return client.post(
        f"/api/v2/submissions?user_id={user_id}",
        headers=headers,
        json={"drill_id": ids["drill"], "lab_flag_id": 0, "flag_value": FLAG, **body},
    )


# --- the answers -----------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api/v1/scenarios", "/api/v1/scenarios/bank"])
def test_scenarios_need_a_sign_in_and_players_get_no_answers(world, path):
    client, _ = world
    assert client.get(path).status_code == 401
    assert client.get(path, headers=auth("ana", "password_change")).status_code == 403

    seen = client.get(path, headers=auth("ana", "red"))
    assert seen.status_code == 200
    for secret in (
        FLAG,
        GUEST_PASSWORD,
        "secret route",
        "root.txt",
        "Red step",
        "Blue step",
        "Briefing",
    ):
        assert secret not in seen.text
    row = seen.json()["items"][0] if "items" in seen.json() else seen.json()
    assert row["title"] == "Bank" and row["organization"] == "Bank"
    assert row["spec"] == {"spec": {}}  # the guide comes with the running exercise

    assert FLAG in client.get(path, headers=auth("lead", "leader")).text


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/v1/scenarios"),
        ("DELETE", "/api/v1/scenarios/bank"),
        ("POST", "/api/v1/scenarios/bank/restore"),
    ],
)
def test_only_admins_change_the_scenario_catalog(world, method, path):
    client, _ = world
    kwargs = {"json": {}} if path.endswith("scenarios") else {}
    assert client.request(method, path, **kwargs).status_code == 401
    for sub, role in (("ana", "red"), ("lead", "leader")):
        refused = client.request(method, path, headers=auth(sub, role), **kwargs)
        assert refused.status_code == 403 and FLAG not in refused.text
    assert client.request(method, path, headers=auth("root", "admin"), **kwargs).status_code != 403


def test_drill_payloads_never_carry_the_round_flag_seed(world):
    client, ids = world
    for headers in (auth("ana", "red"), auth("lead", "leader")):
        for path in ("", f"/{ids['drill']}", f"/{ids['drill']}/status?refresh=false"):
            r = client.get(f"/api/v2/drills{path}", headers=headers)
            assert r.status_code == 200, r.text
            assert SEED not in r.text and "flag_seed" not in r.text
            assert "provision_status" in r.text  # the rest of the environment is still there


def test_template_snapshots_are_for_operators(world):
    client, ids = world
    for path in ("/api/v1/templates", f"/api/v1/templates/{ids['template']}"):
        player = client.get(path, headers=auth("ana", "red"))
        assert player.status_code == 200
        assert FLAG not in player.text and GUEST_PASSWORD not in player.text
        assert FLAG in client.get(path, headers=auth("lead", "leader")).text


# --- submitting --------------------------------------------------------------------


def test_a_submission_counts_only_for_the_signed_in_player(world):
    client, ids = world
    assert submit(client, ids, {}, user_id=ids["ana"]).status_code == 401
    assert submit(client, ids, auth("ben", "blue"), user_id=ids["ana"]).status_code == 403
    assert submit(client, ids, auth("lead", "leader"), user_id=ids["ana"]).status_code == 403
    assert submit(client, ids, auth("eve", "red")).status_code == 403  # not enrolled
    assert submit(client, ids, auth("ghost", "red")).status_code == 403  # no such account

    ok = submit(client, ids, auth("ana", "red"), user_id=ids["ana"], team_id=99)
    assert ok.status_code == 200 and ok.json()["is_correct"] is True

    async def rows():
        async with get_sessionmaker()() as db:
            subs = (await db.execute(select(Submission))).scalars().all()
            scores = (await db.execute(select(Score))).scalars().all()
            ghost = (await db.execute(select(User).where(User.sub == "ghost"))).first()
            return [(s.user_id, s.team_id) for s in subs], [s.user_id for s in scores], ghost

    assert run(rows()) == ([(ids["ana"], None)], [ids["ana"]], None)


def test_a_submission_cannot_dodge_the_drill_or_inflate_points(world):
    client, ids = world
    ana = auth("ana", "red")
    # Without a drill this told anyone whether a guess was right, unscored and unlimited.
    assert submit(client, ids, ana, drill_id=None, lab_flag_id=ids["flag"]).status_code == 400
    assert submit(client, ids, ana, hints_used=-50).status_code == 422


def totals(ids):
    async def read():
        async with get_sessionmaker()() as db:
            scores = (await db.execute(select(Score))).scalars().all()
            events = (await db.execute(select(DrillEvent.kind))).scalars().all()
            return {s.user_id: (s.total_points, s.flags_captured) for s in scores}, sorted(events)

    return run(read())


def test_the_same_flag_scores_once_per_player(world):
    client, ids = world
    ana, cat = auth("ana", "red"), auth("cat", "red")
    submit(client, ids, ana, flag_value="FLAG{nope}")  # a wrong guess must not use up the flag

    first = submit(client, ids, ana).json()
    assert first["points_earned"] > 0 and first["first_blood"] and not first["already_captured"]
    once = totals(ids)
    for body in ({}, {"lab_flag_id": ids["flag"]}, {"flag_value": f" {FLAG} "}):
        again = submit(client, ids, ana, **body).json()
        assert again["is_correct"] and again["already_captured"] and again["message"]
        assert again["points_earned"] == 0 and not again["first_blood"]
    assert totals(ids) == once  # no points, no extra capture, no second timeline entry

    other = submit(client, ids, cat).json()  # someone else's capture still counts
    assert other["points_earned"] > 0 and not other["already_captured"]


def test_simultaneous_submissions_of_one_flag_score_once(world):
    _, ids = world

    async def one():
        async with get_sessionmaker()() as db:
            return await submit_flag(db, ids["ana"], ids["drill"], None, ids["flag"], FLAG)

    async def burst():
        return await asyncio.gather(*(one() for _ in range(4)))

    results = run(burst())
    assert sorted(r["already_captured"] for r in results) == [False, True, True, True]
    points = sum(r["points_earned"] for r in results)
    assert totals(ids)[0] == {ids["ana"]: (points, 1)}


# --- changing flags, objectives and points -------------------------------------------


def test_only_operators_change_flags_and_objectives(world):
    client, ids = world
    base = f"/api/v2/drills/{ids['drill']}"
    calls = [
        ("POST", f"{base}/flags", {"value": "FLAG{mine}"}),
        ("POST", f"{base}/objectives", {"title": "Mine", "points": 5}),
        ("PATCH", f"{base}/objectives/{ids['objective']}", {"status": "completed"}),
        ("POST", f"{base}/scenarios", {"scenario_id": 1}),
        ("GET", f"{base}/scenarios", None),
        ("DELETE", f"{base}/flags/{ids['flag']}", None),
    ]
    for method, path, body in calls:
        assert client.request(method, path, json=body).status_code == 401, path
        assert (
            client.request(method, path, json=body, headers=auth("ana", "red")).status_code == 403
        )
    for method, path, body in calls:
        if path.endswith("/scenarios") and method == "POST":
            continue  # covered by test_link_scenario_endpoint_returns_catalog_identity
        r = client.request(method, path, json=body, headers=auth("lead", "leader"))
        assert r.status_code == 200, (path, r.text)


def test_the_exercise_list_details_health_and_range_views_need_a_sign_in(world):
    client, ids = world
    base = "/api/v2/drills"
    assert client.get(base).status_code == 401
    assert client.get(base, headers=auth("ana", "password_change")).status_code == 403

    def listed(headers):
        return [d["id"] for d in client.get(base, headers=headers).json()["drills"]]

    assert listed(auth("eve", "red")) == []  # signed in, enrolled in nothing
    assert listed(auth("ana", "red")) == listed(auth("lead", "leader")) == [ids["drill"]]

    viewers = ({}, auth("ana", "password_change"), auth("eve", "red"))
    viewers += (auth("ana", "red"), auth("lead", "leader"))
    for path in ("", "/range-health?refresh=false", "/threat-map", "/access"):
        codes = [client.get(f"{base}/{ids['drill']}{path}", headers=h).status_code for h in viewers]
        assert codes == [401, 403, 403, 200, 200], path


def test_status_timeline_and_announcements_need_a_sign_in(world):
    client, ids = world
    base = f"/api/v2/drills/{ids['drill']}"
    viewers = ({}, auth("eve", "red"), auth("ana", "red"), auth("lead", "leader"))
    for path in ("/status?refresh=false", "/timeline", "/announcements"):
        codes = [client.get(base + path, headers=h).status_code for h in viewers]
        assert codes == [401, 403, 200, 200], path

    writes = (
        ("/timeline", {"title": "Note"}),
        ("/announcements", {"title": "Hello", "content": "All"}),
    )
    for path, body in writes:
        codes = [client.post(base + path, json=body, headers=h).status_code for h in viewers]
        assert codes == [401, 403, 403, 200], path
    (item,) = client.get(f"{base}/announcements", headers=viewers[3]).json()["announcements"]
    codes = [
        client.delete(f"{base}/announcements/{item['id']}", headers=h).status_code for h in viewers
    ]
    assert codes == [401, 403, 403, 200]


def test_blue_cannot_self_claim_milestone_points(world):
    # The self-claimed milestone endpoint awarded points for declaring
    # "detected"/"contained" with no proof. It is gone: Blue now scores
    # through questions and fixes, so the route refuses every caller.
    client, ids = world
    path, body = f"/api/v2/drills/{ids['drill']}/milestones", {"milestone": "detection"}
    assert client.post(path, json=body, headers=auth("ben", "blue")).status_code in (404, 405)
    assert client.post(path, json=body).status_code in (404, 405)


# --- reading results -------------------------------------------------------------------


def test_players_read_their_own_results_and_their_drills_standings(world):
    client, ids = world
    ana, ben, eve, lead = (
        auth("ana", "red"),
        auth("ben", "blue"),
        auth("eve", "red"),
        auth("lead", "leader"),
    )
    sid = submit(client, ids, ana).json()["submission_id"]
    uid, drill = ids["ana"], ids["drill"]

    own = [
        f"/api/v2/submissions?user_id={uid}",
        f"/api/v2/submissions/{sid}",
        f"/api/v2/users/{uid}/scores",
        f"/api/v2/users/{uid}/first-blood",
        f"/api/v2/users/{uid}/stats",
        f"/api/v2/scores/history?user_id={uid}",
    ]
    for path in own:
        codes = [client.get(path, headers=h).status_code for h in ({}, ben, ana, lead)]
        assert codes == [401, 403, 200, 200], path

    standings = [
        f"/api/v2/leaderboard/drill/{drill}",
        f"/api/v2/drills/{drill}/scores",
        f"/api/v2/drills/{drill}/first-blood",
        f"/api/v2/drills/{drill}/stats",
        f"/api/v2/drills/{drill}/objectives",
        f"/api/v2/drills/{drill}/flags",
    ]
    for path in standings:
        codes = [client.get(path, headers=h).status_code for h in ({}, eve, ben, lead)]
        assert codes == [401, 403, 200, 200], path
        assert FLAG not in json.dumps(client.get(path, headers=ben).json())

    # Every player's guesses, correct ones included: referees only.
    codes = [
        client.get(f"/api/v2/drills/{drill}/submissions", headers=h).status_code
        for h in ({}, ben, lead)
    ]
    assert codes == [401, 403, 200]
    # Points over all exercises, also ones the player was not in: referees only.
    codes = [client.get("/api/v2/leaderboard", headers=h).status_code for h in ({}, ben, lead)]
    assert codes == [401, 403, 200]


def test_referees_see_every_player_with_a_side_and_players_see_only_the_scores(world):
    client, ids = world
    submit(client, ids, auth("ana", "red"))
    path = f"/api/v2/leaderboard/drill/{ids['drill']}"
    rows = client.get(path, headers=auth("lead", "leader")).json()["leaderboard"]
    assert [(r["rank"], r["username"], r["side"], r["flags_captured"]) for r in rows] == [
        (1, "ana", "red", 1),
        (2, "ben", "blue", 0),
        (2, "cat", "red", 0),
    ]
    (row,) = client.get(path, headers=auth("ben", "blue")).json()["leaderboard"]
    assert row["user_id"] == ids["ana"]
    assert "username" not in row and "side" not in row


def test_equal_points_go_to_whoever_reached_them_first(world):
    client, ids = world

    async def scores():
        async with get_sessionmaker()() as db:
            # ana gained her last points after cat; what gives no points does not count.
            for name, minute, points in (("ana", 20, 100), ("cat", 10, 100), ("cat", 40, 0)):
                db.add(
                    ScoreHistory(
                        user_id=ids[name],
                        drill_id=ids["drill"],
                        action="flag_capture",
                        points_change=points,
                        previous_total=0,
                        new_total=100,
                        recorded_at=datetime(2026, 12, 1, 9, minute, tzinfo=UTC),
                    )
                )
            for name in ("ana", "cat"):
                db.add(Score(user_id=ids[name], drill_id=ids["drill"], total_points=100))
            await db.commit()

    run(scores())
    rows = client.get(
        f"/api/v2/leaderboard/drill/{ids['drill']}", headers=auth("lead", "leader")
    ).json()["leaderboard"]
    assert [(r["rank"], r["username"]) for r in rows] == [(1, "cat"), (2, "ana"), (3, "ben")]


def test_wrong_guesses_are_still_recorded(world):
    client, ids = world
    r = submit(client, ids, auth("ana", "red"), flag_value="FLAG{nope}")
    assert r.status_code == 200 and r.json()["is_correct"] is False

    async def count():
        async with get_sessionmaker()() as db:
            return len((await db.execute(select(DrillFlagSubmission))).scalars().all())

    assert run(count()) == 1
