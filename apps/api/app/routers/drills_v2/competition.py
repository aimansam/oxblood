"""Competition endpoints: teams, rounds, the scoreboard and referee score changes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role, TokenData, current_token, require_role
from app.db.models import User
from app.db.models_drill import (
    DrillEvent,
    DrillParticipant,
    DrillRound,
    DrillStatus,
    DrillTeam,
)
from app.db.session import get_session
from app.modules.drills.lifecycle import provision_run_id
from app.services import matches, skills
from app.services import positions as position_service
from app.services import teams as svc
from app.services.drill_quality import build_quality_report
from app.services.drill_service import get_drill
from app.services.exercise_clock import exercise_clock, seconds_between, time_is_up
from app.services.flag_rotation import rotate_round_flags

from .access import _get_runner, _is_operator, _require_viewer
from .provisioning import _reset_range_background, _set_range_reset
from .schemas import (
    CaptainUpdate,
    FreezeUpdate,
    MatchModeUpdate,
    MyTeamOut,
    PositionsUpdate,
    QualityOut,
    RoundListOut,
    RoundPlan,
    ScoreboardOut,
    ScoreEventCreate,
    TeamCreate,
    TeamListOut,
    TeamUpdate,
    WorkersUpdate,
)

router = APIRouter()

_OPERATORS = (Role.ADMIN, Role.LEADER)
_NO_ROUND = {
    DrillStatus.SCHEDULED: "Start the exercise first, then its rounds.",
    DrillStatus.PAUSED: "The exercise is paused. Resume it first, then start the round.",
}
_OVER = "The exercise is over, so its rounds can no longer be changed."
_ROSTER_EDITABLE_STATUSES = {DrillStatus.SCHEDULED, DrillStatus.ACTIVE, DrillStatus.PAUSED}


def _require_roster_editable(drill) -> None:
    if drill.status not in _ROSTER_EDITABLE_STATUSES:
        raise HTTPException(status_code=409, detail="Roster is locked after the drill ends.")


def _require_not_over(drill) -> None:
    if drill.status not in _ROSTER_EDITABLE_STATUSES:
        raise HTTPException(status_code=409, detail=_OVER)


async def _record(db: AsyncSession, drill_id: int, title: str, token: TokenData) -> None:
    """Put a round change in the exercise's timeline, which players see too."""
    db.add(DrillEvent(drill_id=drill_id, kind="round", title=title, actor=token.sub))
    await db.commit()


async def _drill_or_404(db: AsyncSession, drill_id: int):
    drill = await get_drill(db, drill_id)
    if not drill:
        raise HTTPException(status_code=404, detail="Drill not found")
    return drill


def _adapter_for(drill):
    """The Proxmox adapter, only when the drill has a range to plant flags on."""
    return _get_runner()._adapter if provision_run_id(drill) is not None else None


def _fail(exc: svc.TeamError) -> HTTPException:
    message = str(exc)
    return HTTPException(status_code=404 if "not found" in message.lower() else 409, detail=message)


def _team_out(team: DrillTeam, members: list[dict], show_members: bool) -> dict:
    return {
        "id": team.id,
        "name": team.name,
        "color": team.color,
        "position": team.position,
        "captain_user_id": team.captain_user_id,
        "match_number": team.match_number,
        "member_count": len(members),
        "members": members if show_members else [],
    }


def _round_out(r: DrillRound) -> dict:
    def iso(value):
        return svc._utc(value).isoformat() if value else None

    return {
        "id": r.id,
        "number": r.number,
        "name": r.name,
        "status": r.status,
        "assignments": r.assignments or {},
        "started_at": iso(r.started_at),
        "ended_at": iso(r.ended_at),
        "freeze_at": iso(r.freeze_at),
    }


async def _round_with_clock(db: AsyncSession, drill, r: DrillRound) -> dict:
    """A round with how long it has run. Pauses do not count, just as they cost no points."""
    out = _round_out(r)
    if r.started_at is not None:
        end = r.ended_at or datetime.now(UTC)
        out["played_seconds"] = await seconds_between(db, drill.id, r.started_at, end)
        out["clock_running"] = r.status == "active" and drill.status == DrillStatus.ACTIVE
    return out


async def _viewer_user_id(db: AsyncSession, token: TokenData | None) -> int | None:
    if token is None:
        return None
    row = await db.execute(select(User.id).where(User.sub == token.sub))
    return row.scalar_one_or_none()


# --- teams ------------------------------------------------------------------


@router.get("/{drill_id}/teams", response_model=TeamListOut, response_model_exclude_unset=True)
async def get_teams(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    drill = await _drill_or_404(db, drill_id)
    await _require_viewer(db, drill_id, token)
    operator = _is_operator(token)
    teams = await svc.list_teams(db, drill_id)
    members = await svc.members_by_team(db, drill_id)
    own = None
    if not operator:
        uid = await _viewer_user_id(db, token)
        own = next(
            (tid for tid, rows in members.items() if any(m["user_id"] == uid for m in rows)), None
        )
    return {
        "teams": [_team_out(t, members.get(t.id, []), operator or t.id == own) for t in teams],
        "match_mode": "separate" if matches.is_separate(drill) else "shared",
    }


@router.post("/{drill_id}/teams", response_model=TeamListOut, response_model_exclude_unset=True)
async def create_teams(
    drill_id: int,
    body: TeamCreate,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    drill = await _drill_or_404(db, drill_id)
    if drill.status != DrillStatus.SCHEDULED:
        raise HTTPException(
            status_code=409, detail="Teams can only be created before the exercise starts."
        )
    try:
        teams = await svc.ensure_teams(db, drill_id, body.count)
        await svc.ensure_rounds(db, drill_id)
    except svc.TeamError as exc:
        raise _fail(exc) from exc
    drill.drill_type = "team"
    await db.commit()
    members = await svc.members_by_team(db, drill_id)
    return {"teams": [_team_out(t, members.get(t.id, []), True) for t in teams]}


@router.delete("/{drill_id}/teams")
async def delete_teams(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """Go back to plain Red against Blue. Only before the exercise starts; players stay enrolled."""
    drill = await _drill_or_404(db, drill_id)
    if drill.status != DrillStatus.SCHEDULED:
        raise HTTPException(
            status_code=409, detail="Teams can only be removed before the exercise starts."
        )
    if matches.is_separate(drill) and matches.run_ids(drill):
        raise HTTPException(
            status_code=409,
            detail="A range is already prepared for each match, so the teams have to stay.",
        )
    try:
        await svc.remove_teams(db, drill_id)
    except svc.TeamError as exc:
        raise _fail(exc) from exc
    env = dict(drill.environment_config or {})
    env.pop(matches.MODE_KEY, None)
    drill.environment_config = env
    drill.drill_type = "individual"
    await db.commit()
    return {"ok": True}


@router.put("/{drill_id}/teams/{team_id}")
async def update_team(
    drill_id: int,
    team_id: int,
    body: TeamUpdate,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    drill = await _drill_or_404(db, drill_id)
    _require_roster_editable(drill)
    try:
        team = await svc.update_team(db, drill_id, team_id, name=body.name, color=body.color)
    except svc.TeamError as exc:
        raise _fail(exc) from exc
    return _team_out(team, [], False)


@router.put("/{drill_id}/teams/{team_id}/members/{user_id}")
async def put_team_member(
    drill_id: int,
    team_id: int,
    user_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    drill = await _drill_or_404(db, drill_id)
    _require_roster_editable(drill)
    try:
        await svc.assign_member(db, drill_id, user_id, team_id)
    except svc.TeamError as exc:
        raise _fail(exc) from exc
    return {"ok": True}


@router.put("/{drill_id}/matches")
async def put_match_mode(
    drill_id: int,
    body: MatchModeUpdate,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """Choose one shared range or one range copy per match. Only before a range is prepared."""
    drill = await _drill_or_404(db, drill_id)
    if drill.status != DrillStatus.SCHEDULED:
        raise HTTPException(
            status_code=409, detail="The range layout is fixed once the exercise starts."
        )
    if body.mode not in {"shared", "separate"}:
        raise HTTPException(status_code=422, detail="mode must be 'shared' or 'separate'.")
    if matches.run_ids(drill):
        raise HTTPException(
            status_code=409, detail="A range is already prepared. Stop the drill to change this."
        )
    teams = await svc.list_teams(db, drill_id)
    if body.mode == "separate" and (len(teams) < 4 or len(teams) % 2):
        raise HTTPException(status_code=409, detail="Separate matches need 4 or 6 teams.")
    env = dict(drill.environment_config or {})
    env[matches.MODE_KEY] = body.mode
    drill.environment_config = env
    await db.commit()
    return {"mode": body.mode, "matches": matches.match_count(teams) if teams else 1}


class FormatBody(BaseModel):
    mode: Literal["free", "team"] = "free"
    teams: int = Field(default=4, ge=2, le=6)
    rounds: int = Field(default=2, ge=1, le=6)
    layout: Literal["shared", "separate"] = "shared"
    # Keep the accounts created for this exercise after its range is cleaned up (default: destroy them).
    keep_accounts: bool = False
    # Blue writes an incident report. None: as the scenario says.
    blue_report: bool | None = None


@router.put("/{drill_id}/format")
async def put_format(
    drill_id: int,
    body: FormatBody,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """Choose how the exercise is played, in one step and before the range is prepared.

    ``free``: Red against Blue on one shared range. ``team``: named teams, a round schedule and the
    range layout (one shared range, or one copy per match). Idempotent until the range exists.
    """
    drill = await _drill_or_404(db, drill_id)
    if drill.status != DrillStatus.SCHEDULED:
        raise HTTPException(
            status_code=409, detail="The format is fixed once the exercise has started."
        )
    if matches.run_ids(drill):
        raise HTTPException(
            status_code=409,
            detail="A range is already prepared. Stop the exercise to change its format.",
        )
    if body.mode == "team":
        if body.teams % 2:
            raise HTTPException(
                status_code=422,
                detail="A swap competition needs an even number of teams (2, 4 or 6).",
            )
        if body.layout == "separate" and body.teams < 4:
            raise HTTPException(status_code=422, detail="One range per match needs 4 or 6 teams.")
    elif body.layout == "separate":
        raise HTTPException(status_code=422, detail="Free play uses one shared range.")
    teams: list[DrillTeam] = []
    try:
        if body.mode == "team":
            teams = await svc.ensure_teams(db, drill_id, body.teams)
            await svc.plan_rounds(db, drill_id, body.rounds)
    except svc.TeamError as exc:
        raise _fail(exc) from exc
    drill = await _drill_or_404(db, drill_id)
    env = dict(drill.environment_config or {})
    env[matches.MODE_KEY] = body.layout
    if body.keep_accounts:
        env["keep_accounts"] = True
    else:
        env.pop("keep_accounts", None)
    if body.blue_report is not None:
        env["blue_report"] = {"enabled": body.blue_report}
    drill.environment_config = env
    drill.drill_type = "team" if body.mode == "team" else "individual"
    await db.commit()
    return {
        "mode": body.mode,
        "teams": len(teams),
        "rounds": body.rounds if body.mode == "team" else 0,
        "layout": body.layout,
        "matches": matches.match_count(teams) if teams and body.layout == "separate" else 1,
        "keep_accounts": body.keep_accounts,
    }


@router.put("/{drill_id}/teams/{team_id}/captain")
async def put_team_captain(
    drill_id: int,
    team_id: int,
    body: CaptainUpdate,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    drill = await _drill_or_404(db, drill_id)
    _require_roster_editable(drill)
    try:
        team = await svc.set_captain(db, drill_id, team_id, body.user_id)
    except svc.TeamError as exc:
        raise _fail(exc) from exc
    return {"team_id": team.id, "captain_user_id": team.captain_user_id}


@router.put("/{drill_id}/teams/{team_id}/members/{user_id}/positions")
async def put_positions(
    drill_id: int,
    team_id: int,
    user_id: int,
    body: PositionsUpdate,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """Choose a player's positions for Red and Blue. A guide only: anyone can do every step."""
    _require_roster_editable(await _drill_or_404(db, drill_id))
    try:
        chosen = await position_service.set_positions(
            db, drill_id, team_id, user_id, body.positions
        )
    except svc.TeamError as exc:
        raise _fail(exc) from exc
    return {"positions": chosen}


@router.post("/{drill_id}/positions/fill")
async def fill_positions(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """Give every team member without a position one, first what they should try next."""
    _require_roster_editable(await _drill_or_404(db, drill_id))
    members = await svc.members_by_team(db, drill_id)
    ids = [m["user_id"] for rows in members.values() for m in rows]
    prefer = await skills.suggestions(db, ids)
    return {"changed": await position_service.fill_positions(db, drill_id, prefer)}


@router.put("/{drill_id}/skills/workers")
async def put_workers(
    drill_id: int,
    body: WorkersUpdate,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*Role)),
):
    """Who worked on a captured flag. It changes the skill record, never the points."""
    await _drill_or_404(db, drill_id)
    await _require_viewer(db, drill_id, token)
    try:
        await skills.set_workers(
            db, drill_id, **body.model_dump(), by=token.sub, referee=_is_operator(token)
        )
    except skills.SkillError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    return {"ok": True}


@router.delete("/{drill_id}/teams/{team_id}/members/{user_id}")
async def delete_team_member(
    drill_id: int,
    team_id: int,
    user_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    drill = await _drill_or_404(db, drill_id)
    _require_roster_editable(drill)
    row = await db.execute(
        select(DrillParticipant).where(
            DrillParticipant.drill_id == drill_id,
            DrillParticipant.user_id == user_id,
            DrillParticipant.drill_team_id == team_id,
        )
    )
    if row.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="That player is not in this team.")
    await svc.assign_member(db, drill_id, user_id, None)
    return {"ok": True}


@router.get("/{drill_id}/my-team", response_model=MyTeamOut, response_model_exclude_unset=True)
async def my_team(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    """The caller's team and the side it plays in the running round."""
    drill = await _drill_or_404(db, drill_id)
    await _require_viewer(db, drill_id, token)
    uid = await _viewer_user_id(db, token)
    row = await db.execute(
        select(DrillParticipant.drill_team_id).where(
            DrillParticipant.drill_id == drill_id, DrillParticipant.user_id == uid
        )
    )
    team_id = row.scalar_one_or_none()
    current = await svc.active_round(db, drill_id)
    team = None
    if team_id is not None:
        found = await db.get(DrillTeam, team_id)
        if found is not None:
            mates = (await svc.members_by_team(db, drill_id)).get(team_id, [])
            team = _team_out(found, mates, True)
    return {
        "team": team,
        "round": await _round_with_clock(db, drill, current) if current else None,
        "side": svc.side_for_team(current, team_id),
    }


# --- rounds -----------------------------------------------------------------


@router.get("/{drill_id}/rounds", response_model=RoundListOut, response_model_exclude_unset=True)
async def get_rounds(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    await _require_viewer(db, drill_id, token)
    drill = await _drill_or_404(db, drill_id)
    rounds = [await _round_with_clock(db, drill, r) for r in await svc.list_rounds(db, drill_id)]
    env = drill.environment_config or {}
    operator = _is_operator(token)  # flag names and machine errors are not for players
    return {
        "rounds": rounds,
        "range_reset": env.get("range_reset") if operator else None,
        "flag_rotation": env.get("flag_rotation") if operator else None,
    }


@router.post(
    "/{drill_id}/rounds/plan", response_model=RoundListOut, response_model_exclude_unset=True
)
async def plan_rounds(
    drill_id: int,
    body: RoundPlan,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    _require_not_over(await _drill_or_404(db, drill_id))
    try:
        rounds = await svc.plan_rounds(db, drill_id, body.rounds)
    except svc.TeamError as exc:
        raise _fail(exc) from exc
    return {"rounds": [_round_out(r) for r in rounds]}


@router.post("/{drill_id}/rounds/{number}/start")
async def start_round(
    drill_id: int,
    number: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    drill = await _drill_or_404(db, drill_id)
    if drill.status != DrillStatus.ACTIVE or await time_is_up(db, drill):
        raise HTTPException(status_code=409, detail=_NO_ROUND.get(drill.status, _OVER))
    reset = (drill.environment_config or {}).get("range_reset") or {}
    if reset.get("status") == "resetting":
        raise HTTPException(status_code=409, detail="The range is still being reset.")
    if reset.get("status") == "failed":
        raise HTTPException(
            status_code=409,
            detail=f"The last range reset failed ({reset.get('error')}). Reset it again first.",
        )
    try:
        started = _round_out(await svc.start_round(db, drill_id, number))
    except svc.TeamError as exc:
        raise _fail(exc) from exc
    await _record(db, drill_id, f"{started['name']} started", token)
    await db.refresh(drill)
    started["flag_rotation"] = await rotate_round_flags(db, drill, number, _adapter_for(drill))
    return started


@router.post("/{drill_id}/rounds/{number}/rotate-flags")
async def rotate_flags(
    drill_id: int,
    number: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """Retry planting this round's flags (for example after a guest agent was slow)."""
    drill = await _drill_or_404(db, drill_id)
    current = await svc.active_round(db, drill_id)
    if current is None or current.number != number:
        raise HTTPException(
            status_code=409, detail="Only the running round's flags can be rotated."
        )
    return await rotate_round_flags(db, drill, number, _adapter_for(drill))


@router.post("/{drill_id}/rounds/{number}/finish")
async def finish_round(
    drill_id: int,
    number: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    await _drill_or_404(db, drill_id)
    try:
        finished = _round_out(await svc.finish_round(db, drill_id, number))
    except svc.TeamError as exc:
        raise _fail(exc) from exc
    await _record(db, drill_id, f"{finished['name']} finished", token)
    return finished


@router.post("/{drill_id}/range/reset", status_code=202)
async def reset_range(
    drill_id: int,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """Roll every range VM back to its clean snapshot, between rounds."""
    drill = await _drill_or_404(db, drill_id)
    env = drill.environment_config or {}
    if drill.status not in _ROSTER_EDITABLE_STATUSES or env.get("cleanup_status") == "stopping":
        raise HTTPException(
            status_code=409, detail="The exercise is over, so its range is not reset any more."
        )
    if env.get("provision_status") in {"waiting", "starting", "validating"}:
        raise HTTPException(status_code=409, detail="The range is still being prepared.")
    copies = sorted(matches.run_ids(drill).items())
    if not copies:
        raise HTTPException(status_code=409, detail="This drill has no prepared range to reset.")
    if await svc.active_round(db, drill_id) is not None:
        raise HTTPException(status_code=409, detail="Finish the running round before resetting.")
    if (env.get("range_reset") or {}).get("status") == "resetting":
        raise HTTPException(status_code=409, detail="A range reset is already running.")
    await _set_range_reset(drill_id, "resetting")
    background_tasks.add_task(_reset_range_background, drill_id, [run for _copy, run in copies])
    return {"status": "resetting"}


@router.put("/{drill_id}/rounds/{number}/freeze")
async def freeze_round(
    drill_id: int,
    number: int,
    body: FreezeUpdate,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    _require_not_over(await _drill_or_404(db, drill_id))
    freeze_at = svc._utc(body.freeze_at)
    # A little slack: "now" is a moment ago when it gets here.
    if freeze_at is not None and freeze_at < datetime.now(UTC) - timedelta(minutes=1):
        raise HTTPException(
            status_code=422, detail="That time has already passed. Choose a later one."
        )
    try:
        return _round_out(await svc.set_freeze(db, drill_id, number, freeze_at))
    except svc.TeamError as exc:
        raise _fail(exc) from exc


# --- scoreboard and referee ledger ------------------------------------------


@router.get(
    "/{drill_id}/scoreboard", response_model=ScoreboardOut, response_model_exclude_unset=True
)
async def get_scoreboard(
    drill_id: int,
    as_player: bool = False,
    db: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    """Team standings. Players see the frozen view during a freeze; referees see everything,
    or with ``as_player`` what the players see, for a screen in the room."""
    drill = await _drill_or_404(db, drill_id)
    await _require_viewer(db, drill_id, token)
    board = await svc.scoreboard(db, drill_id, privileged=_is_operator(token) and not as_player)
    return {**board, "clock": await exercise_clock(db, drill)}


@router.get("/{drill_id}/score-events")
async def get_score_events(
    drill_id: int,
    limit: int = Query(200, ge=1, le=10_000),
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """The latest score changes, newest first, and how many there are in all."""
    await _drill_or_404(db, drill_id)
    return {
        "events": await svc.list_score_events(db, drill_id, limit),
        "total": await svc.count_score_events(db, drill_id),
    }


@router.post("/{drill_id}/score-events/{event_id}/undo", status_code=201)
async def undo_score_event(
    drill_id: int,
    event_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """Cancel a referee's change with an opposite entry; both stay in the ledger."""
    await _drill_or_404(db, drill_id)
    try:
        event = await svc.undo_score_event(db, drill_id, event_id, token.sub)
    except svc.TeamError as exc:
        raise _fail(exc) from exc
    return {"id": event.id, "points": event.points}


@router.post("/{drill_id}/score-events", status_code=201)
async def post_score_event(
    drill_id: int,
    body: ScoreEventCreate,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """A referee adds or removes points. A written reason is mandatory and kept in the ledger."""
    await _drill_or_404(db, drill_id)
    reason = body.reason
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail="A reason is required for every score change.")
    if body.kind not in svc.MANUAL_KINDS:
        raise HTTPException(
            status_code=422,
            detail=f"Operators can record: {', '.join(sorted(svc.MANUAL_KINDS))}.",
        )
    if body.points == 0:
        raise HTTPException(status_code=422, detail="Points cannot be zero.")
    if body.points < 0 and body.kind != "penalty":
        raise HTTPException(status_code=422, detail="Record a penalty to take points away.")
    try:
        await svc.get_team(db, drill_id, body.team_id)
    except svc.TeamError as exc:
        raise _fail(exc) from exc
    current = await svc.active_round(db, drill_id)
    event = await svc.add_score_event(
        db,
        drill_id,
        kind=body.kind,
        points=body.points,
        reason=reason,
        team_id=body.team_id,
        round_id=current.id if current else None,
        created_by=token.sub,
    )
    return {"id": event.id, "points": event.points, "at": datetime.now(UTC).isoformat()}


@router.get("/{drill_id}/quality", response_model=QualityOut)
async def get_quality_report(
    drill_id: int,
    db: AsyncSession = Depends(get_session),
    token: TokenData = Depends(require_role(*_OPERATORS)),
):
    """The report: results, captures, key moments and how it played. Referees only, as it sees
    through a freeze."""
    return await build_quality_report(db, await _drill_or_404(db, drill_id))
