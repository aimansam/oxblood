"""The NICE labels in the scenarios: known, on the right side, and all of them in use."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from app.services.nice import nice, trains
from app.services.skills import REPORT_NICE, REPORT_POSITION

SCENARIOS = Path(__file__).resolve().parents[1] / "scenarios"
NAMES = ("bank-harimau", "hospital-pantai-damai")


def flags(name: str) -> list[dict]:
    return yaml.safe_load((SCENARIOS / f"{name}.scenario.yaml").read_text())["spec"]["flags"]


def questions(name: str) -> list[dict]:
    spec = yaml.safe_load((SCENARIOS / f"{name}.scenario.yaml").read_text())["spec"]
    return spec.get("blue", {}).get("questions", [])


def fixes(name: str) -> list[dict]:
    spec = yaml.safe_load((SCENARIOS / f"{name}.scenario.yaml").read_text())["spec"]
    return spec.get("blue", {}).get("fixes", [])


@pytest.mark.parametrize("name", NAMES)
def test_every_red_flag_has_a_task_a_skill_and_the_position_that_leads_it(name):
    catalog = nice()
    side_of = {job.code: job.side for job in catalog.jobs}
    for flag in flags(name):
        if flag["side"] != "red":
            # Blue's flags are files anyone can open, so they prove no skill.
            assert "nice" not in flag and "position" not in flag
            continue
        found = [catalog.statements[code] for code in flag["nice"]]
        assert {s.kind for s in found} == {"task", "skill"}, flag["id"]
        assert {side_of[s.job] for s in found} == {flag["side"]}
        position = catalog.positions[flag["position"]]
        assert position.side == flag["side"] and not position.captain
        assert {s.code for s in found if s.kind == "skill"} <= set(position.skills)


@pytest.mark.parametrize("name", NAMES)
def test_every_blue_question_has_a_task_a_skill_and_the_position_that_leads_it(name):
    catalog = nice()
    side_of = {job.code: job.side for job in catalog.jobs}
    for q in questions(name):
        found = [catalog.statements[code] for code in q["nice"]]
        assert {s.kind for s in found} == {"task", "skill"}, q["id"]
        assert {side_of[s.job] for s in found} == {"blue"}
        position = catalog.positions[q["position"]]
        assert position.side == "blue"
        assert {s.code for s in found if s.kind == "skill"} <= set(position.skills)


@pytest.mark.parametrize("name", NAMES)
def test_every_blue_fix_has_a_task_a_skill_and_the_position_that_leads_it(name):
    catalog = nice()
    side_of = {job.code: job.side for job in catalog.jobs}
    for fx in fixes(name):
        found = [catalog.statements[code] for code in fx["nice"]]
        assert {s.kind for s in found} == {"task", "skill"}, fx["id"]
        assert {side_of[s.job] for s in found} == {"blue"}
        position = catalog.positions[fx["position"]]
        assert position.side == "blue" and not position.captain
        assert {s.code for s in found if s.kind == "skill"} <= set(position.skills)


def test_the_incident_report_trains_tasks_a_skill_and_the_lead_leads_it():
    catalog = nice()
    side_of = {job.code: job.side for job in catalog.jobs}
    found = [catalog.statements[code] for code in REPORT_NICE]
    assert {s.kind for s in found} == {"task", "skill"}
    assert {side_of[s.job] for s in found} == {"blue"}
    lead = catalog.positions[REPORT_POSITION]
    assert lead.side == "blue" and lead.captain
    assert {s.code for s in found if s.kind == "skill"} <= set(lead.skills)


def test_nothing_in_the_catalogue_is_left_unused():
    used = {code for name in NAMES for flag in flags(name) for code in flag.get("nice", [])}
    used |= {code for name in NAMES for q in questions(name) for code in q.get("nice", [])}
    used |= {code for name in NAMES for fx in fixes(name) for code in fx.get("nice", [])}
    used |= set(REPORT_NICE)  # the incident report trains these, and is not scenario-authored
    assert used == set(nice().statements)
    for position in nice().positions.values():
        assert set(position.skills) <= used
    assert [p.id for p in nice().positions.values() if p.captain] == ["incident_lead"]


@pytest.mark.parametrize("name", NAMES)
def test_what_a_scenario_trains_is_counted_per_job(name):
    assert trains(flags(name)) == [
        {"job": "Vulnerability Analysis", "side": "red", "tasks": 2, "skills": 3}
    ]
    assert trains(None) == [] and trains([{"id": "x"}, "broken", {"nice": ["S9999"]}]) == []


def test_a_skill_reads_as_plain_words():
    assert nice().labels(["T1091", "S0532", "S9999"]) == ["Analyzing software configurations"]
