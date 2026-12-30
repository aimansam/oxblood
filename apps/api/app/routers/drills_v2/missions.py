"""What a player's own mission screen shows: the exercises they play in, and nothing about the server."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role, TokenData, require_role
from app.core.config import settings
from app.db.models import Scenario, User
from app.db.models_drill import Drill, DrillParticipant, DrillStatus, DrillTeam, Score
from app.db.session import get_session
from app.modules.drills.lifecycle import provision_phase, provision_run_id
from app.runners.blue_accounts import blue_account
from app.services import teams as team_service
from app.services.blue_fixes import fixing_is_open
from app.services.blue_format import blue_format
from app.services.drill_service import OPEN_STATUSES, enrolled_drills, timeout_overdue_drills
from app.services.exercise_clock import exercise_clock
from app.services.positions import held
from app.services.skills import practised

from .access import NO_VPN_ADDRESS, _player_side
from .content import objective_done, player_objectives
from .provisioning import _stop_drill_provision_run
from .schemas import ExerciseClockOut

router = APIRouter()

#: Finished exercises a player can look back on.
ENDED_SHOWN = 5

State = Literal["scheduled", "preparing", "ready", "live", "paused", "ended"]


class NextRoundOut(BaseModel):
    name: str
    side: str | None = None


class MissionVpnOut(BaseModel):
    #: Changes when an earlier profile stops working: another side, or a rebuilt range.
    key: str
    #: Why there is no usable profile, in words for the player.
    problem: str | None = None


class MissionAccountOut(BaseModel):
    user: str
    password: str
    #: "investigation": reads logs, from the start. "repair": makes the fixes, once fixing is open.
    use: Literal["investigation", "repair"]


class MissionPositionOut(BaseModel):
    side: str
    name: str
    about: str


class MissionSkillOut(BaseModel):
    label: str
    #: "team": a teammate worked on it.
    state: Literal["shown", "team"]


class MissionOut(BaseModel):
    id: int
    title: str
    state: State
    scenario: str | None = None
    scheduled_start_at: str | None = None
    ended_at: str | None = None
    duration_limit_minutes: int | None = None
    #: On a team. Points and sides then belong to the team and its rounds.
    team_play: bool = False
    #: The side the player is on now. None: their team does not play at the moment.
    side: str | None = None
    next_round: NextRoundOut | None = None
    clock: ExerciseClockOut | None = None
    #: The player's own points. None in team play: the scoreboard has them.
    points: int | None = None
    objectives_done: int | None = None
    objectives_total: int | None = None
    #: What the player leads in their team, for both sides.
    positions: list[MissionPositionOut] = []
    #: The work skills they have from this exercise so far.
    skills: list[MissionSkillOut] = []
    #: The steps for the player's side, only while the exercise runs.
    guide: list[str] = []
    #: What Blue signs in to the machines with. Never shown to Red.
    accounts: list[MissionAccountOut] = []
    #: None when the range has no VPN, or there is nothing to connect to yet.
    vpn: MissionVpnOut | None = None


class MissionListOut(BaseModel):
    #: The one to look at first: running, then by planned start.
    open: list[MissionOut]
    #: The latest finished ones, newest first.
    ended: list[MissionOut]


def _state(drill: Drill) -> State:
    if drill.status == DrillStatus.ACTIVE:
        return "live"
    if drill.status == DrillStatus.PAUSED:
        return "paused"
    if drill.status != DrillStatus.SCHEDULED:
        return "ended"
    phase = provision_phase(drill.environment_config)
    if phase in {"provisioning", "validating"}:
        return "preparing"
    # A failed build is for the operators to solve: the player just waits.
    return "ready" if phase == "ready" else "scheduled"


def _runtime(scenario: Scenario | None) -> dict[str, Any]:
    document = scenario.spec if scenario and isinstance(scenario.spec, dict) else {}
    inner = document.get("spec")
    return inner if isinstance(inner, dict) else document


def _guide(runtime: dict[str, Any], side: str) -> list[str]:
    guide = runtime.get("play_guide")
    steps = guide.get(side) if isinstance(guide, dict) else None
    return [str(step) for step in steps] if isinstance(steps, list) else []


async def _accounts(
    db: AsyncSession, drill: Drill, runtime: dict[str, Any]
) -> list[MissionAccountOut]:
    shown: list[Literal["investigation", "repair"]] = ["investigation"]
    round_ = await team_service.active_round(db, drill.id)
    if (await blue_format(db, drill.id)).fixes and fixing_is_open(
        drill, round_, now=datetime.now(UTC)
    ):
        shown.append("repair")
    return [
        MissionAccountOut(user=account[0], password=account[1], use=use)
        for use in shown
        if (account := blue_account(runtime, use))
    ]


async def _positions(
    db: AsyncSession, drill_id: int, team_id: int, user_id: int
) -> list[MissionPositionOut]:
    team = await db.get(DrillTeam, team_id)
    stored = await db.execute(
        select(DrillParticipant.positions).where(
            DrillParticipant.drill_id == drill_id, DrillParticipant.user_id == user_id
        )
    )
    captain = team is not None and await team_service.team_captain(db, team) == user_id
    return [
        MissionPositionOut(side=p.side, name=p.name, about=p.about)
        for p in held(stored.scalar_one_or_none(), captain=captain)
    ]


async def _mission(
    db: AsyncSession, drill: Drill, scenario: Scenario | None, team_id: int | None, token: TokenData
) -> MissionOut:
    state = _state(drill)
    playing = state in {"live", "paused"}
    out = MissionOut(
        id=drill.id,
        title=drill.title,
        state=state,
        scenario=scenario.title if scenario else None,
        scheduled_start_at=drill.scheduled_start_at.isoformat()
        if drill.scheduled_start_at
        else None,
        ended_at=drill.actual_end_at.isoformat() if drill.actual_end_at else None,
        duration_limit_minutes=drill.duration_limit_minutes,
        team_play=team_id is not None,
    )
    clock = await exercise_clock(db, drill)
    out.clock = ExerciseClockOut(**clock) if clock else None

    if team_id is None:
        out.side = await _player_side(db, drill.id, token)
    else:
        rounds = await team_service.list_rounds(db, drill.id)
        current = next((r for r in rounds if r.status == "active"), None)
        out.side = team_service.side_for_team(current, team_id)
        upcoming = next((r for r in rounds if r.status == "pending"), None)
        if upcoming is not None and state != "ended":
            out.next_round = NextRoundOut(
                name=upcoming.name, side=team_service.side_for_team(upcoming, team_id)
            )

    user = (await db.execute(select(User).where(User.sub == token.sub))).scalar_one()
    if team_id is not None:
        out.positions = await _positions(db, drill.id, team_id, user.id)
    if playing or state == "ended":
        out.skills = [
            MissionSkillOut.model_validate(row) for row in await practised(db, drill.id, user.id)
        ]

    if out.side and (playing or state == "ended"):
        objectives, progress = await player_objectives(db, drill.id, out.side, token.sub)
        out.objectives_total = len(objectives)
        out.objectives_done = sum(objective_done(o, progress) for o in objectives)
    if team_id is None and (playing or state == "ended"):
        points = await db.execute(
            select(Score.total_points)
            .join(User, User.id == Score.user_id)
            .where(User.sub == token.sub, Score.drill_id == drill.id)
        )
        out.points = points.scalars().first() or 0

    if out.side and playing:
        runtime = _runtime(scenario)
        out.guide = _guide(runtime, out.side)
        if out.side == "blue":
            out.accounts = await _accounts(db, drill, runtime)
        run_id = provision_run_id(drill)
        if run_id is not None and any(
            isinstance(asset, dict) and asset.get("role") == "vpn_gateway"
            for asset in runtime.get("assets") or []
        ):
            out.vpn = MissionVpnOut(
                key=f"{run_id}-{out.side}",
                problem=None if settings.openvpn_endpoint.strip() else NO_VPN_ADDRESS,
            )
    return out


@router.get("/mine", response_model=MissionListOut)
async def my_missions(
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*Role)),
):
    """The caller's exercises. The side is the one they play now, whatever their account says."""
    for drill in await timeout_overdue_drills(db):
        await _stop_drill_provision_run(db, drill)

    mine = (
        select(Drill, Scenario, DrillParticipant.drill_team_id)
        .join(DrillParticipant, DrillParticipant.drill_id == Drill.id)
        .join(User, User.id == DrillParticipant.user_id)
        .outerjoin(Scenario, Scenario.id == Drill.scenario_id)
        .where(
            User.sub == token.sub,
            Drill.id.in_(enrolled_drills(token.sub)),
            Drill.deleted_at.is_(None),
        )
    )
    running_first = case((Drill.status == DrillStatus.SCHEDULED, 1), else_=0)
    open_rows = await db.execute(
        mine.where(Drill.status.in_(OPEN_STATUSES)).order_by(
            running_first, Drill.scheduled_start_at.asc().nulls_last(), Drill.created_at, Drill.id
        )
    )
    ended_rows = await db.execute(
        mine.where(Drill.status == DrillStatus.COMPLETED)
        .order_by(Drill.actual_end_at.desc().nulls_last(), Drill.id.desc())
        .limit(ENDED_SHOWN)
    )
    return MissionListOut(
        open=[await _mission(db, *row, token) for row in open_rows.all()],
        ended=[await _mission(db, *row, token) for row in ended_rows.all()],
    )
