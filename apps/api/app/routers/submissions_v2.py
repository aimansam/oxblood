"""Submissions and scoring router for OxBlood v2.

Provides endpoints for flag submissions, evidence uploads, scoring, leaderboards, and statistics.

Access: a submission always counts for the signed-in account. Players read only their own submissions
and scores, and the standings of drills they are enrolled in; admins and leaders read everything.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import Role, TokenData, current_token, require_role
from app.db.models import User
from app.db.models_drill import DrillFix, DrillFlag, DrillQuestion, DrillStatus
from app.db.session import get_session
from app.routers.drills_v2.access import _is_operator, _player_side, _require_viewer
from app.services import blue_answers, blue_fixes, blue_report, blue_report_review, blue_timeline
from app.services import competition_flags as comp_flags
from app.services import teams as team_service
from app.services.blue_format import blue_format
from app.services.drill_service import get_drill, record_drill_event
from app.services.exercise_clock import require_live
from app.services.submission_service import (
    get_drill_first_bloods,
    get_drill_leaderboard,
    get_drill_scores,
    get_drill_stats,
    get_flag_submission,
    get_global_leaderboard,
    get_score_history,
    get_submission,
    get_user_first_bloods,
    get_user_scores,
    get_user_stats,
    list_user_submissions,
    submit_flag,
)

router = APIRouter(prefix="/api/v2", tags=["Submissions & Scoring v2"])

_any_role = require_role(Role.ADMIN, Role.LEADER, Role.RED, Role.BLUE)
_operator = require_role(Role.ADMIN, Role.LEADER)


# ============================================================================
# Pydantic Models
# ============================================================================


class FlagSubmissionCreate(BaseModel):
    drill_id: int | None = None
    lab_id: int | None = None
    lab_flag_id: int
    flag_value: str
    hints_used: int = Field(0, ge=0)  # a negative count would add points
    team_id: int | None = None


# ============================================================================
# Helper Functions
# ============================================================================


async def _require_self(session: AsyncSession, user_id: int, token: TokenData) -> None:
    """Players may only name their own account; admins and leaders may name anyone's."""
    if _is_operator(token):
        return
    own = (await session.execute(select(User.id).where(User.sub == token.sub))).scalar_one_or_none()
    if own is None or own != user_id:
        raise HTTPException(status_code=403, detail="You can only see your own results.")


async def _drill_viewer(
    drill_id: int,
    session: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
) -> None:
    """Dependency for a drill's standings: operators, or players enrolled in it."""
    await _require_viewer(session, drill_id, token)


def submission_to_dict(submission) -> dict:
    """Convert submission to dict."""
    return {
        "id": submission.id,
        "user_id": submission.user_id,
        "drill_id": submission.drill_id,
        "lab_id": submission.lab_id,
        "team_id": submission.team_id,
        "submission_type": submission.submission_type,
        "status": submission.status.value
        if hasattr(submission.status, "value")
        else submission.status,
        "submitted_at": submission.submitted_at.isoformat() if submission.submitted_at else None,
        "reviewed_at": submission.reviewed_at.isoformat() if submission.reviewed_at else None,
    }


def flag_submission_to_dict(fs) -> dict:
    """Convert flag submission to dict."""
    return {
        "id": fs.id,
        "submission_id": fs.submission_id,
        "lab_flag_id": fs.lab_flag_id,
        "flag_value": fs.flag_value,
        "is_correct": fs.is_correct,
        "points_earned": fs.points_earned,
        "time_decay_factor": float(fs.time_decay_factor),
        "attempt_number": fs.attempt_number,
        "hints_used": fs.hints_used,
    }


def score_to_dict(score) -> dict:
    """Convert score to dict."""
    return {
        "id": score.id,
        "user_id": score.user_id,
        "drill_id": score.drill_id,
        "team_id": score.team_id,
        "total_points": score.total_points,
        "flags_captured": score.flags_captured,
        "objectives_completed": score.objectives_completed,
        "hints_used": score.hints_used,
        "penalty_points": score.penalty_points,
        "time_bonus_points": score.time_bonus_points,
        "first_blood_bonus": score.first_blood_bonus,
        "completion_time_seconds": score.completion_time_seconds,
        "rank_position": score.rank_position,
        "last_updated_at": score.last_updated_at.isoformat() if score.last_updated_at else None,
    }


def first_blood_to_dict(fb) -> dict:
    """Convert first blood to dict."""
    return {
        "id": fb.id,
        "drill_id": fb.drill_id,
        "lab_flag_id": fb.lab_flag_id,
        "user_id": fb.user_id,
        "team_id": fb.team_id,
        "captured_at": fb.captured_at.isoformat() if fb.captured_at else None,
    }


def score_history_to_dict(sh) -> dict:
    """Convert score history to dict."""
    return {
        "id": sh.id,
        "user_id": sh.user_id,
        "drill_id": sh.drill_id,
        "team_id": sh.team_id,
        "action": sh.action,
        "points_change": sh.points_change,
        "previous_total": sh.previous_total,
        "new_total": sh.new_total,
        "recorded_at": sh.recorded_at.isoformat() if sh.recorded_at else None,
    }


# ============================================================================
# Submissions Endpoints
# ============================================================================


@router.post("/submissions")
async def post_submission(
    data: FlagSubmissionCreate,
    user_id: int = Query(0, description="Optional; must be the caller's own id (0 = the caller)"),
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """Submit a flag.

    Drill play loop sends lab_flag_id=0 + drill_id + flag_value; the server
    resolves the drill's first objective-linked flag so the portal never
    guesses flag IDs. Explicit lab_flag_id > 0 keeps working as before.
    """
    try:
        # The signed-in account is the only identity: nobody submits for someone else.
        existing = await session.execute(select(User).where(User.sub == token.sub))
        user = existing.scalar_one_or_none()
        if user_id and (user is None or user.id != user_id):
            raise HTTPException(status_code=403, detail="You can only submit for yourself.")
        if data.drill_id is None:
            raise ValueError("drill_id is required")
        drill = await get_drill(session, data.drill_id)
        if drill is None:
            raise HTTPException(status_code=404, detail="Drill not found")
        await _require_viewer(session, data.drill_id, token)
        await require_live(session, drill)
        if user is None:
            # An operator token without an account row (tools/issue_token.py). password_hash is
            # NOT NULL; this value is no valid argon2 string, so the row can never sign in.
            user = User(sub=token.sub, password_hash="token-provisioned", role="blue")
            session.add(user)
            await session.flush()
        user_id = user.id
        if data.drill_id:
            try:
                ctx = await comp_flags.team_context(session, data.drill_id, user_id)
                if ctx is not None:
                    return await comp_flags.submit_team_flag(
                        session, ctx, flag_value=data.flag_value, hints_used=data.hints_used
                    )
            except comp_flags.CompetitionError as exc:
                raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
        lab_flag_id = data.lab_flag_id
        drill_flag = None
        if not lab_flag_id and data.drill_id:
            # Drill-native flags (drill_flags table). No Learn lookup.
            r = await session.execute(
                select(DrillFlag)
                .where(DrillFlag.drill_id == data.drill_id)
                .order_by(DrillFlag.sort_order, DrillFlag.id)
            )
            all_flags = list(r.scalars().all())
            if not all_flags:
                raise ValueError("Drill has no flags yet — add one via POST /drills/{id}/flags")
            # The player does not say which flag it is: match the value against all of them,
            # and record a wrong guess against the first flag.
            submitted = data.flag_value.strip()
            drill_flag = next((f for f in all_flags if f.value.strip() == submitted), all_flags[0])
            lab_flag_id = drill_flag.id
        elif lab_flag_id and data.drill_id:
            drill_flag = await session.get(DrillFlag, lab_flag_id)
            if drill_flag is not None and drill_flag.drill_id != data.drill_id:
                raise ValueError("Flag does not belong to this drill")
        flag_side = comp_flags.flag_side(drill_flag) if drill_flag else None
        side = await _player_side(session, data.drill_id, token)
        result = await submit_flag(
            session,
            user_id=user_id,
            drill_id=data.drill_id,
            lab_id=data.lab_id,
            lab_flag_id=lab_flag_id,
            flag_value=data.flag_value,
            hints_used=data.hints_used,
            drill_flag=drill_flag,
            team_id=data.team_id if _is_operator(token) else None,
            refusal=(
                f"That is a {flag_side} flag; you play {side}."
                if side and flag_side and flag_side != side
                else None
            ),
        )
        if result.get("is_correct") and data.drill_id and not result.get("already_captured"):
            actor = token.sub
            try:
                if result.get("first_blood"):
                    await record_drill_event(
                        session,
                        data.drill_id,
                        "first-blood",
                        "First blood: %s (+%s pts)"
                        % (
                            (drill_flag.name if drill_flag else "flag"),
                            result.get("points_earned", 0),
                        ),
                        side=flag_side,
                        actor=actor,
                    )
                else:
                    await record_drill_event(
                        session,
                        data.drill_id,
                        "flag",
                        "Flag captured: %s (+%s pts)"
                        % (
                            (drill_flag.name if drill_flag else "flag"),
                            result.get("points_earned", 0),
                        ),
                        side=flag_side,
                        actor=actor,
                    )
                if result.get("objective_completed"):
                    await record_drill_event(
                        session,
                        data.drill_id,
                        "objective",
                        "Objective completed: %s"
                        % (drill_flag.name if drill_flag else "linked objective"),
                        detail="Completed automatically from a correct flag capture.",
                        side=flag_side,
                        actor=actor,
                    )
            except ValueError:
                pass
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


class QuestionAnswerCreate(BaseModel):
    answer: str = Field(min_length=1, max_length=255)


class QuestionOut(BaseModel):
    id: int
    key: str
    prompt: str
    field: str
    points: int
    tries_left: int
    answered: bool
    correct: bool
    #: The team's own submitted text once they answered correctly; never the log's own value.
    your_answer: str | None = None


async def _answering_user(session: AsyncSession, token: TokenData) -> User:
    """The signed-in account, creating a row for a bare operator token as the flag path does."""
    user = (await session.execute(select(User).where(User.sub == token.sub))).scalar_one_or_none()
    if user is None:
        user = User(sub=token.sub, password_hash="token-provisioned", role="blue")
        session.add(user)
        await session.flush()
    return user


@router.post("/drills/{drill_id}/questions/{question_id}/answer")
async def answer_question(
    drill_id: int,
    question_id: int,
    body: QuestionAnswerCreate,
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """Submit one try at a Blue investigation question. Scores against what the server saw in the log."""
    drill = await get_drill(session, drill_id)
    if drill is None:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(session, drill_id, token)
    await require_live(session, drill)
    user = await _answering_user(session, token)
    side = await _player_side(session, drill_id, token)
    try:
        ctx = await blue_answers.answer_context(
            session, drill_id, user.id, fallback_side=side
        )
        return await blue_answers.submit_answer(
            session, ctx, question_id=question_id, answer_text=body.answer
        )
    except comp_flags.CompetitionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.get("/drills/{drill_id}/questions", response_model=list[QuestionOut])
async def list_questions(
    drill_id: int,
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """The drill's Blue questions with this team's tries left and whether they are answered.

    Answers are never revealed: a correct question shows only the team's own submitted text. A
    player who is not Blue in a running round sees an empty list.
    """
    drill = await get_drill(session, drill_id)
    if drill is None:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(session, drill_id, token)
    questions = list(
        (
            await session.execute(
                select(DrillQuestion)
                .where(DrillQuestion.drill_id == drill_id)
                .order_by(DrillQuestion.sort_order, DrillQuestion.id)
            )
        )
        .scalars()
        .all()
    )
    if not questions:
        return []
    user = await _answering_user(session, token)
    side = await _player_side(session, drill_id, token)
    try:
        ctx = await blue_answers.answer_context(session, drill_id, user.id, fallback_side=side)
    except comp_flags.CompetitionError:
        return []
    if ctx.side != "blue":
        return []
    fmt = await blue_format(session, drill_id)
    out: list[QuestionOut] = []
    for question in questions:
        tries = await blue_answers._attempts(session, ctx, question.id)
        correct = next((a for a in tries if a.is_correct), None)
        out.append(
            QuestionOut(
                id=question.id,
                key=question.question_key,
                prompt=question.prompt,
                field=question.field,
                points=fmt.worth(question.points),
                tries_left=max(0, blue_answers.MAX_TRIES - len(tries)),
                answered=correct is not None,
                correct=correct is not None,
                your_answer=correct.answer_text if correct else None,
            )
        )
    return out


# ============================================================================
# Blue fixes
# ============================================================================


class FixOut(BaseModel):
    id: int
    key: str
    prompt: str
    points: int
    position: str | None = None
    #: Has this team made the fix hold this round (the points are theirs).
    passed: bool
    #: The latest check's plain-words note (never a secret), or None if never checked.
    detail: str | None = None
    #: Is Blue allowed to run the checks yet (opens thirty minutes in, or when a referee opens it).
    open: bool


class FixingStateOut(BaseModel):
    #: False: nothing to fix here, or more than one Blue team.
    applies: bool
    open: bool = False
    #: When it opens by itself; None while no round runs.
    opens_at: datetime | None = None


class OpenFixingOut(BaseModel):
    opened_rounds: list[int] = []
    opened_drill: bool = False


def _fixing_adapter_and_run(drill):
    """The adapter and provisioned run id to check a fix against the live range."""
    from app.modules.drills.lifecycle import provision_run_id
    from app.runners.runner import _default_adapter

    return _default_adapter(), provision_run_id(drill)


@router.post("/drills/{drill_id}/fixes/{fix_id}/check")
async def check_fix(
    drill_id: int,
    fix_id: int,
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """Run one Blue fix's check against the range. Scores it the first time it holds."""
    drill = await get_drill(session, drill_id)
    if drill is None:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(session, drill_id, token)
    await require_live(session, drill)
    user = await _answering_user(session, token)
    side = await _player_side(session, drill_id, token)
    adapter, run_id = _fixing_adapter_and_run(drill)
    try:
        ctx = await blue_fixes.answer_context(session, drill_id, user.id, fallback_side=side)
        return await blue_fixes.check_fix(
            session, ctx, fix_id=fix_id, run_id=run_id, adapter=adapter
        )
    except comp_flags.CompetitionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.get("/drills/{drill_id}/fixes", response_model=list[FixOut])
async def list_fixes(
    drill_id: int,
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """The drill's Blue fixes with this team's status and whether fixing is open.

    A player who is not Blue in a running round sees an empty list.
    """
    drill = await get_drill(session, drill_id)
    if drill is None:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(session, drill_id, token)
    fixes = list(
        (
            await session.execute(
                select(DrillFix)
                .where(DrillFix.drill_id == drill_id)
                .order_by(DrillFix.sort_order, DrillFix.id)
            )
        )
        .scalars()
        .all()
    )
    if not fixes:
        return []
    user = await _answering_user(session, token)
    side = await _player_side(session, drill_id, token)
    try:
        ctx = await blue_fixes.answer_context(session, drill_id, user.id, fallback_side=side)
    except comp_flags.CompetitionError:
        return []
    if ctx.side != "blue" or not (await blue_format(session, drill_id)).fixes:
        return []
    is_open = blue_fixes.fixing_is_open(drill, ctx.round, now=datetime.now(UTC))
    status = await blue_fixes.team_fix_status(session, ctx)
    return [
        FixOut(
            id=fix.id,
            key=fix.fix_key,
            prompt=fix.prompt,
            points=fix.points,
            position=fix.position,
            passed=bool(status.get(fix.id, {}).get("passed")),
            detail=status.get(fix.id, {}).get("detail"),
            open=is_open,
        )
        for fix in fixes
    ]


@router.get(
    "/drills/{drill_id}/fixes/opening",
    response_model=FixingStateOut,
    dependencies=[Depends(_operator)],
)
async def fixing_state(drill_id: int, session: AsyncSession = Depends(get_session)):
    """For the operator: can Blue fix things now, and when does it open by itself."""
    drill = await get_drill(session, drill_id)
    if drill is None:
        raise HTTPException(status_code=404, detail="Drill not found")
    has_fixes = await session.scalar(
        select(DrillFix.id).where(DrillFix.drill_id == drill_id).limit(1)
    )
    live = drill.status in {DrillStatus.ACTIVE, DrillStatus.PAUSED}
    if not live or has_fixes is None or not (await blue_format(session, drill_id)).fixes:
        return FixingStateOut(applies=False)
    round_ = await team_service.active_round(session, drill_id)
    if round_ is None and await team_service.list_rounds(session, drill_id):
        return FixingStateOut(applies=True)
    return FixingStateOut(
        applies=True,
        open=blue_fixes.fixing_is_open(drill, round_, now=datetime.now(UTC)),
        opens_at=blue_fixes.fixing_opens_at(drill, round_),
    )


@router.post(
    "/drills/{drill_id}/fixes/open",
    response_model=OpenFixingOut,
    dependencies=[Depends(_operator)],
)
async def open_fixing(
    drill_id: int,
    session: AsyncSession = Depends(get_session),
):
    """Operator action: open Blue fixing now, before the usual thirty-minute mark of the round."""
    round_ = await team_service.active_round(session, drill_id)
    if round_ is None and await team_service.list_rounds(session, drill_id):
        raise HTTPException(status_code=409, detail="No round is running.")
    round_id = round_.id if round_ else None
    try:
        cfg = await blue_fixes.open_fixing(session, drill_id, round_id=round_id)
    except comp_flags.CompetitionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    return OpenFixingOut(
        opened_rounds=cfg.get("opened_rounds", []), opened_drill=bool(cfg.get("opened_drill"))
    )


# ============================================================================
# Blue incident report
# ============================================================================


class ReportPart(BaseModel):
    key: str
    title: str
    help: str


class ReportPrefill(BaseModel):
    prompt: str
    answer: str


class BlueReportOut(BaseModel):
    enabled: bool
    #: The round this report is about; None in an exercise without rounds.
    round: str | None = None
    #: When writing stops; None while play goes on.
    closes_at: datetime | None = None
    status: str
    parts: list[ReportPart]
    answers: dict[str, str]
    prefill: list[ReportPrefill]
    marks: dict[str, Any]
    points: int
    is_captain: bool
    can_edit: bool
    can_submit: bool


class ReportSave(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict)


class ReportEnable(BaseModel):
    enabled: bool


async def _report_ctx(session: AsyncSession, drill_id: int, token: TokenData):
    user = await _answering_user(session, token)
    side = await _player_side(session, drill_id, token)
    return await blue_report.report_context(session, drill_id, user.id, fallback_side=side)


@router.get("/drills/{drill_id}/report", response_model=BlueReportOut)
async def get_report(
    drill_id: int,
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """This Blue team's incident report: its parts, saved text, prefilled times and marks so far."""
    drill = await get_drill(session, drill_id)
    if drill is None:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(session, drill_id, token)
    try:
        ctx = await _report_ctx(session, drill_id, token)
        return await blue_report.get_report(session, ctx)
    except comp_flags.CompetitionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.put("/drills/{drill_id}/report", response_model=BlueReportOut)
async def save_report(
    drill_id: int,
    body: ReportSave,
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """Save the team's draft report. Any Blue player may write."""
    drill = await get_drill(session, drill_id)
    if drill is None:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(session, drill_id, token)
    try:
        ctx = await _report_ctx(session, drill_id, token)
        return await blue_report.save_report(session, ctx, answers=body.answers)
    except comp_flags.CompetitionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.post("/drills/{drill_id}/report/submit", response_model=BlueReportOut)
async def submit_report(
    drill_id: int,
    body: ReportSave,
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """Submit the report for marking. In a team only the captain may."""
    drill = await get_drill(session, drill_id)
    if drill is None:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(session, drill_id, token)
    try:
        ctx = await _report_ctx(session, drill_id, token)
        return await blue_report.submit_report(session, ctx, answers=body.answers or None)
    except comp_flags.CompetitionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


@router.post(
    "/drills/{drill_id}/report/enable",
    response_model=ReportEnable,
    dependencies=[Depends(_operator)],
)
async def enable_report(
    drill_id: int,
    body: ReportEnable,
    session: AsyncSession = Depends(get_session),
):
    """Referee action: switch the incident report on or off for this exercise."""
    try:
        enabled = await blue_report.set_enabled(session, drill_id, enabled=body.enabled)
    except comp_flags.CompetitionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc
    return ReportEnable(enabled=enabled)


class ReportMark(BaseModel):
    """One part's mark: a score of 0, 10 or 20 and a short reason."""

    score: int
    reason: str = ""


class ReportMarkRequest(BaseModel):
    marks: dict[str, ReportMark]


@router.get("/drills/{drill_id}/reports", dependencies=[Depends(_operator)])
async def list_reports(
    drill_id: int,
    session: AsyncSession = Depends(get_session),
):
    """Every Blue incident report in the exercise, for the referee to read and mark."""
    drill = await get_drill(session, drill_id)
    if drill is None:
        raise HTTPException(status_code=404, detail="Drill not found")
    return await blue_report_review.list_reports(session, drill_id)


@router.post("/drills/{drill_id}/reports/{report_id}/mark")
async def mark_report(
    drill_id: int,
    report_id: int,
    body: ReportMarkRequest,
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_operator),
):
    """Referee action: mark each part 0/10/20; the total goes to the scoreboard as report points."""
    try:
        return await blue_report_review.mark_report(
            session,
            drill_id,
            report_id=report_id,
            marks={k: v.model_dump() for k, v in body.marks.items()},
            referee=token.sub,
        )
    except comp_flags.CompetitionError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.detail) from exc


class AttackTimelineStep(BaseModel):
    step: str
    at: datetime | None = None
    value: str | None = None
    evidence: str | None = None
    #: What the asking player's team answered, when it defended in this round.
    your_answer: str | None = None
    correct: bool | None = None


class AttackTimelineRound(BaseModel):
    #: None in an exercise without rounds.
    round: str | None = None
    steps: list[AttackTimelineStep]


class AttackTimelineOut(BaseModel):
    #: Held back until play is over, unless an operator is asking.
    available: bool
    rounds: list[AttackTimelineRound]


# Not ``/timeline``: that is the exercise's activity feed (``drills_v2/timeline.py``).
@router.get("/drills/{drill_id}/attack-timeline", response_model=AttackTimelineOut)
async def get_attack_timeline(
    drill_id: int,
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """How each round's attack unfolded, from the logs. After the last round; operators anytime."""
    drill = await get_drill(session, drill_id)
    if drill is None:
        raise HTTPException(status_code=404, detail="Drill not found")
    await _require_viewer(session, drill_id, token)
    if _is_operator(token):
        return {"available": True, "rounds": await blue_timeline.attack_timeline(session, drill_id)}
    over = drill.status in {DrillStatus.COMPLETED, DrillStatus.CANCELLED}
    if not over:
        rounds = await team_service.list_rounds(session, drill_id)
        over = bool(rounds) and all(r.status == "finished" for r in rounds)
    if not over:
        return {"available": False, "rounds": []}
    user = await _answering_user(session, token)
    return {
        "available": True,
        "rounds": await blue_timeline.attack_timeline(session, drill_id, user.id),
    }


@router.get("/submissions")
async def get_submissions(
    user_id: int = Query(..., description="User ID"),
    drill_id: int | None = Query(None, description="Filter by drill"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """List user's submissions."""
    await _require_self(session, user_id, token)
    submissions = await list_user_submissions(session, user_id, drill_id, skip, limit)
    return {
        "submissions": [submission_to_dict(s) for s in submissions],
        "count": len(submissions),
    }


@router.get("/submissions/{submission_id}")
async def get_submission_details(
    submission_id: int,
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """Get submission details."""
    submission = await get_submission(session, submission_id)
    if not submission:
        raise HTTPException(status_code=404, detail="Submission not found")
    await _require_self(session, submission.user_id, token)

    result = submission_to_dict(submission)

    # Add flag submission details if applicable
    if submission.submission_type == "flag":
        flag_sub = await get_flag_submission(session, submission_id)
        if flag_sub:
            result["flag_details"] = flag_submission_to_dict(flag_sub)

    return result


@router.get("/drills/{drill_id}/submissions", dependencies=[Depends(_operator)])
async def get_drill_submissions(
    drill_id: int,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
):
    """List all submissions for a drill."""
    from sqlalchemy import select

    from app.db.models_drill import Submission

    query = select(Submission).where(Submission.drill_id == drill_id)
    query = query.order_by(Submission.submitted_at.desc()).offset(skip).limit(limit)
    result = await session.execute(query)
    submissions = result.scalars().all()

    return {
        "submissions": [submission_to_dict(s) for s in submissions],
        "count": len(submissions),
    }


# ============================================================================
# Scoring Endpoints
# ============================================================================


@router.get("/drills/{drill_id}/scores", dependencies=[Depends(_drill_viewer)])
async def get_drill_scores_endpoint(
    drill_id: int,
    session: AsyncSession = Depends(get_session),
):
    """Get all scores for a drill."""
    scores = await get_drill_scores(session, drill_id)
    return {
        "scores": [score_to_dict(s) for s in scores],
        "count": len(scores),
    }


@router.get("/users/{user_id}/scores")
async def get_user_scores_endpoint(
    user_id: int,
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """Get all scores for a user."""
    await _require_self(session, user_id, token)
    scores = await get_user_scores(session, user_id)
    return {
        "scores": [score_to_dict(s) for s in scores],
        "count": len(scores),
    }


@router.get("/leaderboard", dependencies=[Depends(_operator)])
async def get_global_leaderboard_endpoint(
    limit: int = Query(100, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
):
    """Points over all exercises. Not for players: it covers exercises they were not in."""
    leaderboard = await get_global_leaderboard(session, limit)
    return {
        "leaderboard": leaderboard,
        "count": len(leaderboard),
    }


class LeaderboardEntryOut(BaseModel):
    model_config = ConfigDict(extra="allow")

    rank: int | None = None
    user_id: int
    # For referees, and for a player whose account was destroyed after the exercise.
    username: str | None = None
    # For referees: "red" or "blue".
    side: str | None = None
    total_points: int
    flags_captured: int
    completion_time_seconds: int | None = None


class LeaderboardOut(BaseModel):
    leaderboard: list[LeaderboardEntryOut]
    count: int


@router.get(
    "/leaderboard/drill/{drill_id}",
    dependencies=[Depends(_drill_viewer)],
    response_model=LeaderboardOut,
    response_model_exclude_unset=True,
)
async def get_drill_leaderboard_endpoint(
    drill_id: int,
    limit: int = Query(100, ge=1, le=500),
    session: AsyncSession = Depends(get_session),
    token: TokenData | None = Depends(current_token),
):
    """The players of one exercise by points. Referees also get names, sides and who has none yet."""
    leaderboard = await get_drill_leaderboard(
        session, drill_id, limit, everyone=_is_operator(token)
    )
    return {
        "leaderboard": leaderboard,
        "count": len(leaderboard),
    }


@router.get("/scores/history")
async def get_score_history_endpoint(
    user_id: int = Query(..., description="User ID"),
    drill_id: int | None = Query(None, description="Filter by drill"),
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """Get score change history."""
    await _require_self(session, user_id, token)
    history = await get_score_history(session, user_id, drill_id)
    return {
        "history": [score_history_to_dict(h) for h in history],
        "count": len(history),
    }


# ============================================================================
# First Blood Endpoints
# ============================================================================


@router.get("/drills/{drill_id}/first-blood", dependencies=[Depends(_drill_viewer)])
async def get_drill_first_bloods_endpoint(
    drill_id: int,
    session: AsyncSession = Depends(get_session),
):
    """Get first blood records for a drill."""
    first_bloods = await get_drill_first_bloods(session, drill_id)
    return {
        "first_bloods": [first_blood_to_dict(fb) for fb in first_bloods],
        "count": len(first_bloods),
    }


@router.get("/users/{user_id}/first-blood")
async def get_user_first_bloods_endpoint(
    user_id: int,
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """Get first bloods achieved by a user."""
    await _require_self(session, user_id, token)
    first_bloods = await get_user_first_bloods(session, user_id)
    return {
        "first_bloods": [first_blood_to_dict(fb) for fb in first_bloods],
        "count": len(first_bloods),
    }


# ============================================================================
# Statistics Endpoints
# ============================================================================


@router.get("/drills/{drill_id}/stats", dependencies=[Depends(_drill_viewer)])
async def get_drill_stats_endpoint(
    drill_id: int,
    session: AsyncSession = Depends(get_session),
):
    """Get statistics for a drill."""
    stats = await get_drill_stats(session, drill_id)
    return stats


@router.get("/users/{user_id}/stats")
async def get_user_stats_endpoint(
    user_id: int,
    session: AsyncSession = Depends(get_session),
    token: TokenData = Depends(_any_role),
):
    """Get statistics for a user."""
    await _require_self(session, user_id, token)
    stats = await get_user_stats(session, user_id)
    return stats
