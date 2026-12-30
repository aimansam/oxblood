"""Step 8 "done when": the hospital scenario carries its own Blue questions, fixes, services and report.

This drives the real scenario file and the seeding, so the hospital earns Blue points the same way the
bank does. The live range and a trial with people are the remaining non-code work.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest
import yaml
from app.db.models import Run, Scenario, User
from app.db.models_drill import (
    Drill,
    DrillFix,
    DrillParticipant,
    DrillQuestion,
    DrillService,
    DrillStatus,
)
from app.services.drill_service import seed_drill_from_scenario
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from .pgutil import isolated_engine

SCENARIO = Path(__file__).resolve().parents[3] / "scenarios" / "hospital-pantai-damai.scenario.yaml"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def maker():
    engine = isolated_engine()
    yield async_sessionmaker(engine, expire_on_commit=False)
    run(engine.dispose())


async def _seed(db):
    document = yaml.safe_load(SCENARIO.read_text())
    scenario = Scenario(
        name="hospital-pantai-damai", title="Hospital Pantai Damai", version=3, difficulty="advanced",
        duration_min=120, tags=[], authors=[], spec=document,
    )
    db.add(scenario)
    await db.flush()
    db.add(Run(scenario_id=scenario.id))
    drill = Drill(
        title="Hospital trial", max_participants=20, status=DrillStatus.ACTIVE,
        scenario_id=scenario.id, actual_start_at=datetime.now(UTC),
    )
    db.add(drill)
    await db.flush()
    u = User(sub="blue1", password_hash="x", role="blue")
    db.add(u)
    await db.flush()
    db.add(DrillParticipant(drill_id=drill.id, user_id=u.id, role="blue", status="registered"))
    await db.commit()
    seeded = await seed_drill_from_scenario(db, drill, scenario)
    return drill, seeded


def test_the_hospital_seeds_its_own_blue_scoring(maker):
    async def go():
        async with maker() as db:
            drill, seeded = await _seed(db)
            assert (seeded["questions"], seeded["fixes"], seeded["services"]) == (6, 4, 7)

            questions = (
                await db.execute(select(DrillQuestion).where(DrillQuestion.drill_id == drill.id))
            ).scalars().all()
            assert sum(q.points for q in questions) == 200  # the plan's Questions, 200
            # Q2 reads the pivot account off the DC security log; clin_user WinRM'd in from WS01.
            q2 = next(q for q in questions if q.question_key == "q2-pivot-account")
            assert q2.source == "dc01_security_log" and q2.field == "account"
            assert "clin_user" in q2.accept

            fixes = (
                await db.execute(select(DrillFix).where(DrillFix.drill_id == drill.id))
            ).scalars().all()
            assert sum(f.points for f in fixes) == 200  # the plan's Fixes, 200
            f1 = next(f for f in fixes if f.fix_key == "f1-stop-svc-portal")
            assert f1.check_kind == "credential_rejected"
            assert f1.check_params["account"] == "pantai\\svc_portal"

            services = (
                await db.execute(select(DrillService).where(DrillService.drill_id == drill.id))
            ).scalars().all()
            kinds = {s.check_kind for s in services}
            assert kinds == {"http_ok", "domain_signin", "file_readable", "backup_pull"}

            # The scenario asks for the incident report, so it starts switched on.
            assert drill.environment_config["blue_report"]["enabled"] is True

    run(go())


if __name__ == "__main__":  # pragma: no cover
    pytest.main([__file__, "-q"])
