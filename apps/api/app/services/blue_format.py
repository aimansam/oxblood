"""What Blue can earn in one exercise: 500 points a round, however it is played.

The scenario's own numbers are for two teams with a report: questions, fixes and 100 for the report.
What an exercise leaves out goes to the questions, so both sides stay worth the same:

* The report is switched off: its points go to the questions.
* More than two teams: several Blue teams share the machines, so one team's fix would count for all.
  There are no fixes and no service losses then, and the fixes' points go to the questions.

Only models are imported here, so the settlement and the answers can both use it.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models_drill import Drill, DrillFix, DrillQuestion, DrillTeam

REPORT_POINTS = 100
#: With more teams than this there is more than one Blue team on the same machines.
TEAMS_WITH_FIXES = 2


def fixes_apply(teams: int) -> bool:
    return teams <= TEAMS_WITH_FIXES


@dataclass(frozen=True)
class BlueFormat:
    fixes: bool = True
    #: What the questions' points are multiplied by.
    factor: float = 1.0

    def worth(self, points: int) -> int:
        """What a question is really worth in this exercise."""
        return round(points * self.factor)


async def blue_format(db: AsyncSession, drill_id: int) -> BlueFormat:
    teams, questions, fixes = (
        await db.execute(
            select(
                select(func.count(DrillTeam.id))
                .where(DrillTeam.drill_id == drill_id)
                .scalar_subquery(),
                select(func.coalesce(func.sum(DrillQuestion.points), 0))
                .where(DrillQuestion.drill_id == drill_id)
                .scalar_subquery(),
                select(func.coalesce(func.sum(DrillFix.points), 0))
                .where(DrillFix.drill_id == drill_id)
                .scalar_subquery(),
            )
        )
    ).one()
    drill = await db.get(Drill, drill_id)
    report = (drill.environment_config or {}).get("blue_report") if drill else None
    extra = 0
    if isinstance(report, dict) and report.get("enabled") is False:
        extra += REPORT_POINTS
    if not fixes_apply(teams):
        extra += fixes
    return BlueFormat(
        fixes=fixes_apply(teams),
        factor=(questions + extra) / questions if questions else 1.0,
    )
