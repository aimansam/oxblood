"""Pydantic request models shared by the drill endpoints."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.services.teams import MAX_POINTS

log = logging.getLogger("app.routers.drills_v2")


# ============================================================================
# Pydantic Models
# ============================================================================


class DrillCreate(BaseModel):
    title: str
    description: str | None = None
    lab_id: int | None = None  # read-only Learn ref (no FK)
    scenario_id: int | None = None  # Drill catalog (scenarios table)
    drill_type: str = "individual"
    scheduled_start_at: datetime | None = None
    scheduled_end_at: datetime | None = None
    duration_limit_minutes: int | None = None
    max_participants: int | None = 10
    rules: dict | None = None
    environment_config: dict | None = None


class DrillUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    drill_type: str | None = None
    scenario_id: int | None = None
    scheduled_start_at: datetime | None = None
    scheduled_end_at: datetime | None = None
    duration_limit_minutes: int | None = None
    max_participants: int | None = None
    rules: dict | None = None
    environment_config: dict | None = None


class ParticipantAdd(BaseModel):
    user_id: int
    team_id: int | None = None
    role: str = "participant"


class AnnouncementCreate(BaseModel):
    title: str
    content: str
    priority: str = "normal"


class ObjectiveCreate(BaseModel):
    title: str
    description: str | None = None
    points: int = 0
    side: str | None = None
    sort_order: int = 0


class ScenarioLink(BaseModel):
    lab_id: int | None = None  # read-only Learn ref (no FK)
    scenario_id: int | None = None  # Drill catalog (scenarios table)
    scenario_config: dict | None = None


class ConsoleRequest(BaseModel):
    resize: str = "scale"


class ScenarioStartRequest(BaseModel):
    scenario_id: int
    duration_limit_minutes: int | None = None
    max_participants: int | None = 10


# ============================================================================
# Response models (documented in OpenAPI so the web client can be generated).
# ``extra="allow"`` keeps any additional fields, so serialization is unchanged.
# ============================================================================


class DrillOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: int
    title: str
    description: str | None = None
    lab_id: int | None = None
    scenario_id: int | None = None
    drill_type: str
    status: str
    scheduled_start_at: str | None = None
    scheduled_end_at: str | None = None
    actual_start_at: str | None = None
    actual_end_at: str | None = None
    duration_limit_minutes: int | None = None
    max_participants: int | None = None
    rules: Any = None
    environment_config: dict[str, Any] | None = None
    run_owner: str | None = None
    lifecycle: dict[str, Any] | None = None
    created_by: int | None = None
    created_at: str | None = None
    updated_at: str | None = None


class DrillListOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    drills: list[DrillOut]


class ParticipantOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: int | None = None
    user_id: int
    sub: str | None = None
    username: str | None = None
    team_id: int | None = None
    role: str
    status: str | None = None
    joined_at: str | None = None
    last_login_at: str | None = None


class ParticipantListOut(BaseModel):
    participants: list[ParticipantOut]


class CandidateOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: int
    sub: str
    role: str
    last_login_at: str | None = None
    # Made for another exercise, so it is deleted when that one is cleaned up.
    temporary: bool = False


class CandidateListOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    drill_id: int | None = None
    drill_status: str | None = None
    candidates: list[CandidateOut]


class ProvisionAssetOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: int | None = None
    role: str
    status: str
    pve_vmid: int | None = None
    pve_node: str | None = None
    ip: str | None = None
    error: str | None = None


class ProvisionOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    run_id: int | None = None
    provision_phase: str | None = None
    lifecycle: dict[str, Any] | None = None
    assets: list[ProvisionAssetOut] = []
    errors: list[Any] = []


class DrillStatusOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    drill_id: int
    status: str
    lifecycle: dict[str, Any] | None = None
    environment_config: dict[str, Any] | None = None
    provision: ProvisionOut | None = None


class RangeCheckOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str | None = None
    label: str
    state: str
    detail: str | None = None
    side: str | None = None
    required: bool = True


class RangeHealthOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    drill_id: int | None = None
    run_id: int | None = None
    scenario: dict[str, Any] | None = None
    mood: str | None = None
    summary: str | None = None
    counts: dict[str, Any] | None = None
    checks: list[RangeCheckOut] = []
    checked_at: str | None = None


class PreflightCheckOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    ready: bool
    detail: str


class ScenarioPreflightOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    ready: bool
    node: str | None = None
    checks: list[PreflightCheckOut] = []
    checked_at: str | None = None
    # Can a second copy of this range run beside the first (needed for one range per match)?
    copies_supported: bool | None = None
    copies_note: str | None = None


class EnvironmentLockOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    lock_key: str | None = None
    available: bool
    status: str | None = None
    drill_id: int | None = None
    owner_sub: str | None = None
    owner_role: str | None = None
    acquired_at: str | None = None
    released_at: str | None = None


class RangeStatusOut(BaseModel):
    """Whether Proxmox answers, and how many of the range machines run (unknown when it does not)."""

    proxmox: Literal["connected", "not_set_up", "unreachable"]
    machines_running: int | None = None
    machines_total: int | None = None


class ActivityLine(BaseModel):
    """One line of the Overview's recent activity: what happened, in which exercise, by whom."""

    id: int
    at: str | None = None
    drill_id: int
    drill_title: str
    text: str
    problem: str | None = None
    actor: str | None = None


class ActivityOut(BaseModel):
    items: list[ActivityLine]


# ============================================================================
# Competition: teams, rounds, scoreboard
# ============================================================================


class TeamMemberOut(BaseModel):
    user_id: int
    sub: str | None = None
    #: Chosen position ids, for both sides. The incident lead is the captain and not listed.
    positions: list[str] = []


class TeamOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: int
    name: str
    color: str | None = None
    position: int
    captain_user_id: int | None = None
    match_number: int = 1
    members: list[TeamMemberOut] = []
    member_count: int = 0


class TeamListOut(BaseModel):
    teams: list[TeamOut]
    match_mode: str | None = None


class RoundOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: int
    number: int
    name: str
    status: str
    assignments: dict[str, Any] = {}
    started_at: str | None = None
    ended_at: str | None = None
    freeze_at: str | None = None
    # How long it has run, without the pauses, and whether that is counting now. Not before it starts.
    played_seconds: int | None = None
    clock_running: bool | None = None


class RoundListOut(BaseModel):
    rounds: list[RoundOut]
    range_reset: dict | None = None
    flag_rotation: dict | None = None


class ScoreboardTeamOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    team_id: int
    name: str
    color: str | None = None
    rank: int
    total: int
    members: int = 0
    by_round: dict[str, int] = {}
    last_scored_at: str | None = None


class ScoreboardPlayerOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    user_id: int
    name: str | None = None
    team_id: int | None = None
    total: int


class ExerciseClockOut(BaseModel):
    played_seconds: int  # without the pauses
    limit_seconds: int | None = None
    running: bool


class ScoreboardOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    frozen: bool
    clock: ExerciseClockOut | None = None  # None: not started
    rounds: list[dict[str, Any]] = []
    teams: list[ScoreboardTeamOut]
    players: list[ScoreboardPlayerOut] = []


class ReportResultOut(BaseModel):
    kind: Literal["team", "side", "player"]
    winner: str | None = None  # None: they finished level
    points: int
    second: str | None = None
    second_points: int | None = None


class ReportOut(BaseModel):
    """One finished exercise in the list of reports."""

    id: int
    title: str
    status: str
    type: str
    organization: str | None = None
    started_at: datetime
    ended_at: datetime | None = None
    players: int
    result: ReportResultOut | None = None  # None: nobody scored


class ReportListOut(BaseModel):
    reports: list[ReportOut]


class QualityDrillOut(BaseModel):
    id: int
    title: str
    status: str
    type: str
    organization: str | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    duration_s: int | None = None  # without the pauses, as every time in this report
    paused_s: int = 0
    planned_minutes: int | None = None


class QualitySideOut(BaseModel):
    side: Literal["red", "blue"]
    players: int
    points: int


class QualityTeamOut(BaseModel):
    team_id: int
    name: str
    red_points: int
    blue_points: int
    flags: int
    first_bloods: int
    detections: int
    penalties: int
    wrong_attempts: int
    accuracy: float | None = None
    median_capture_s: int | None = None


class QualityPlayerOut(BaseModel):
    rank: int | None = None  # only in free play; a competition ranks teams
    user: str
    team: str | None = None
    side: str | None = None
    points: int
    flags: int
    first_bloods: int
    wrong_attempts: int
    accuracy: float | None = None
    submitted_anything: bool


class QualityCaptureOut(BaseModel):
    who: str | None = None
    team: str | None = None
    round: int | None = None
    after_s: int | None = None
    first: bool


class QualityFlagOut(BaseModel):
    flag_id: int
    name: str
    side: str | None = None
    points: int
    captures: list[QualityCaptureOut]


class QualityMomentOut(BaseModel):
    at: datetime | None = None
    played_s: int | None = None
    kind: str
    text: str
    detail: str | None = None
    who: str | None = None
    team: str | None = None
    side: str | None = None
    points: int | None = None
    first: bool = False


class QualityRoundTeamOut(BaseModel):
    team_id: int
    name: str
    side: str | None = None
    points: int
    flags: int
    first_capture_s: int | None = None


class QualityRoundFlagOut(BaseModel):
    flag_id: int
    name: str
    captured_by: int
    first_s: int | None = None
    median_s: int | None = None


class QualityRoundOut(BaseModel):
    number: int
    name: str
    status: str
    duration_s: int | None = None
    time_to_first_capture_s: int | None = None
    longest_quiet_s: int | None = None
    score_margin: float | None = None
    teams: list[QualityRoundTeamOut]
    flags: list[QualityRoundFlagOut]
    never_captured: list[str]


class TrainedOut(BaseModel):
    code: str
    label: str
    kind: Literal["skill", "task"]


class NextPositionOut(BaseModel):
    side: Literal["red", "blue"]
    position: str
    reason: str


class PlayerSkillsRowOut(BaseModel):
    user_id: int | None = None  # None: the account is gone
    user: str
    team: str | None = None
    positions: list[str]
    skills: dict[str, Literal["shown", "team", "open"]]
    next: list[NextPositionOut]


class WorkerOut(BaseModel):
    user_id: int
    name: str
    ticked: bool


class SkillCaptureOut(BaseModel):
    flag_id: int
    flag: str
    round_id: int
    round: int
    team_id: int
    team: str
    set_by: str | None = None  # None: nobody said, so the submitter is assumed
    members: list[WorkerOut]


class ExerciseSkillsOut(BaseModel):
    version: str
    trained: list[TrainedOut]
    players: list[PlayerSkillsRowOut]
    missing: list[str]
    captures: list[SkillCaptureOut]


class QualityBluePointsOut(BaseModel):
    questions: int = 0
    fixes: int = 0
    bonus: int = 0  # the first team to answer or fix
    services: int = 0  # zero or less
    report: int = 0


class QualityBlueQuestionOut(BaseModel):
    prompt: str
    #: "not_reached": Red never did it, so Blue got half the points.
    state: Literal["right", "wrong", "open", "not_reached"]
    answer: str | None = None
    tries: int
    worth: int


class QualityBlueFixOut(BaseModel):
    prompt: str
    #: "undone": it held, but no longer when the round ended.
    state: Literal["fixed", "undone", "open"]
    worth: int


class QualityBlueMarkOut(BaseModel):
    part: str
    score: int
    reason: str = ""


class QualityBlueReportOut(BaseModel):
    status: Literal["missing", "draft", "submitted", "marked"]
    marks: list[QualityBlueMarkOut] = []


class QualityBlueOut(BaseModel):
    """What one Blue side did in one round."""

    round: str | None = None
    team: str | None = None
    points: QualityBluePointsOut
    questions: list[QualityBlueQuestionOut]
    fixes: list[QualityBlueFixOut] = []
    report: QualityBlueReportOut | None = None  # None: switched off


class QualityOut(BaseModel):
    """The report of one exercise."""

    drill: QualityDrillOut
    result: ReportResultOut | None = None
    board: ScoreboardOut | None = None  # a competition
    sides: list[QualitySideOut] | None = None  # free play
    team_scorecards: list[QualityTeamOut]
    players: list[QualityPlayerOut]
    rounds: list[QualityRoundOut]
    flags: list[QualityFlagOut]
    moments: list[QualityMomentOut]
    blue: list[QualityBlueOut] = []
    referee_actions: dict[str, int]
    range_resets: int
    objectives: dict[str, dict[str, int]]
    observations: list[str]
    skills: ExerciseSkillsOut | None = None  # None: made before skills were recorded, or no labels


class MyTeamOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    team: TeamOut | None = None
    round: RoundOut | None = None
    side: str | None = None


class MatchModeUpdate(BaseModel):
    mode: str  # "shared" (one range for all teams) or "separate" (one range copy per match)


class PositionsUpdate(BaseModel):
    positions: list[str] = Field(max_length=8)


class WorkersUpdate(BaseModel):
    flag_id: int
    team_id: int
    round_id: int
    user_ids: list[int] = Field(max_length=200)


class CaptainUpdate(BaseModel):
    user_id: int


class TeamCreate(BaseModel):
    count: int = 4


class TeamUpdate(BaseModel):
    name: str | None = None
    color: str | None = None


class RoundPlan(BaseModel):
    rounds: int = 2


# What a pasted text can hold but the database cannot.
_NUL = "\x00"


class FreezeUpdate(BaseModel):
    freeze_at: datetime | None = None


class ScoreEventCreate(BaseModel):
    team_id: int
    points: int = Field(ge=-MAX_POINTS, le=MAX_POINTS)
    reason: str = Field(max_length=500)
    kind: str = "award"

    @field_validator("reason")
    @classmethod
    def _clean(cls, value: str) -> str:
        return " ".join(value.replace(_NUL, "").split())
