"""Drill ORM models — Drill product only (Learn lives in its own repo/DB).

Tables: drills, drill_scenarios, drill_participants, drill_events (unified exercise timeline),
drill_objectives (with status), drill_flags, drill_announcements, drill_environment_locks, drill_teams,
drill_team_flags, drill_rounds, drill_score_events (the team ledger), drill_skill_credits, submissions,
drill_flag_submissions, scores, score_history, first_bloods.
lab_id / team_id columns are plain-integer history refs (Learn tables removed).
"""

from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

# ============================================================================
# ENUM TYPES
# ============================================================================


class DrillStatus(str, enum.Enum):
    SCHEDULED = "scheduled"
    ACTIVE = "active"
    PAUSED = "paused"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class SubmissionStatus(str, enum.Enum):
    PENDING = "pending"
    CORRECT = "correct"
    INCORRECT = "incorrect"
    PARTIAL = "partial"
    REVIEWED = "reviewed"


class Drill(Base):
    """Cyber drill exercise instances."""

    __tablename__ = "drills"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    # Read-only reference to the Learn catalog (Learn DB owns labs).
    # No FK constraint so Learn tables can live in a separate database.
    # New code should use scenario_id (Drill catalog, scenarios table).
    lab_id: Mapped[int | None] = mapped_column(Integer)
    scenario_id: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[DrillStatus] = mapped_column(
        Enum(DrillStatus, name="drill_status", values_callable=lambda x: [e.value for e in x]),
        nullable=False,
        default=DrillStatus.SCHEDULED,
    )
    drill_type: Mapped[str] = mapped_column(String(50), nullable=False, default="individual")
    scheduled_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scheduled_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actual_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    actual_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_limit_minutes: Mapped[int | None] = mapped_column(Integer)
    max_participants: Mapped[int | None] = mapped_column(Integer)
    rules: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    environment_config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("idx_drills_status", "status"),
        Index("idx_drills_lab", "lab_id"),
        Index("idx_drills_scheduled", "scheduled_start_at"),
    )


class DrillEnvironmentLock(Base):
    """Persistent owner for the single shared cyber-drill environment.

    The lock is deliberately a row rather than an in-process mutex. The API
    can restart without losing ownership, and two API workers cannot both
    start a VLAN/IP-conflicting range.
    """

    __tablename__ = "drill_environment_locks"
    __table_args__ = (
        UniqueConstraint("lock_key", name="uq_drill_environment_locks_key"),
        Index("idx_drill_environment_locks_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    lock_key: Mapped[str] = mapped_column(String(32), nullable=False, default="default")
    drill_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    owner_sub: Mapped[str | None] = mapped_column(String(64), nullable=True)
    owner_role: Mapped[str | None] = mapped_column(String(32), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="released")
    acquired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class DrillScenario(Base):
    """Link drills to scenarios with overrides.

    lab_id is a read-only Learn-catalog reference (no FK — Learn DB owns
    labs). scenario_id points at the Drill catalog (scenarios table);
    new links should use scenario_id.
    """

    __tablename__ = "drill_scenarios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    lab_id: Mapped[int | None] = mapped_column(Integer)
    scenario_id: Mapped[int | None] = mapped_column(Integer)
    scenario_config: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (Index("idx_drill_scenarios_drill", "drill_id"),)


class DrillParticipant(Base):
    """Track users participating in drills."""

    __tablename__ = "drill_participants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    team_id: Mapped[int | None] = mapped_column(Integer)  # history ref; teams table removed
    role: Mapped[str] = mapped_column(String(50), nullable=False, default="participant")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="registered")
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Competition team (drill_teams). ``team_id`` above is a legacy history reference.
    drill_team_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_teams.id", ondelete="SET NULL")
    )
    # Position ids from schemas/nice.json, for both sides. The incident lead is the team's captain.
    positions: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )

    __table_args__ = (UniqueConstraint("drill_id", "user_id", name="uq_drill_participants"),)


class DrillTeam(Base):
    """A named team inside one drill. Its side is decided per round (drill_rounds)."""

    __tablename__ = "drill_teams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    color: Mapped[str | None] = mapped_column(String(16))
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    # The one member who submits Blue evidence answers. Elected automatically, changed by a referee.
    captain_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL")
    )
    # Teams that share a match number play each other on the same range copy (see services/matches).
    match_number: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("drill_id", "name", name="uq_drill_teams_name"),
        UniqueConstraint("drill_id", "position", name="uq_drill_teams_position"),
    )


class DrillTeamFlag(Base):
    """A flag value that belongs to one team in one round (separate-match competitions)."""

    __tablename__ = "drill_team_flags"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    round_number: Mapped[int] = mapped_column(Integer, nullable=False)
    team_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drill_teams.id", ondelete="CASCADE"), nullable=False
    )
    flag_name: Mapped[str] = mapped_column(String(255), nullable=False)
    value: Mapped[str] = mapped_column(String(255), nullable=False)

    __table_args__ = (
        UniqueConstraint(
            "drill_id", "round_number", "team_id", "flag_name", name="uq_drill_team_flags_key"
        ),
        Index("idx_drill_team_flags_value", "drill_id", "round_number", "value"),
    )


class DrillRound(Base):
    """One round of a competitive drill. ``assignments`` maps team id -> {"side": "red"|"blue"}."""

    __tablename__ = "drill_rounds"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    assignments: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # After this moment the public scoreboard stops showing new points; referees still see them.
    freeze_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (UniqueConstraint("drill_id", "number", name="uq_drill_rounds_number"),)


class DrillScoreEvent(Base):
    """Append-only points ledger. Team and player scores are sums over these rows.

    Keeping every change (flag, first blood, referee award or penalty) with a reason makes
    results auditable, which a competition needs when a result is disputed.
    """

    __tablename__ = "drill_score_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    round_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_rounds.id", ondelete="SET NULL")
    )
    team_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_teams.id", ondelete="SET NULL")
    )
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="")
    flag_id: Mapped[int | None] = mapped_column(Integer)
    created_by: Mapped[str | None] = mapped_column(String(64))
    # Set on a row that cancels an earlier one (a referee's mistake): the id of that row.
    undoes_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("undoes_id", name="uq_drill_score_events_undoes"),
        Index("ix_drill_score_events_drill_round", "drill_id", "round_id"),
        Index("ix_drill_score_events_team", "drill_id", "team_id"),
    )


class DrillSkillCredit(Base):
    """Who has a captured flag to show for their skills: one row per player of the team that took it.

    Written at the capture, so it holds the team as it was then. Points never depend on it.
    """

    __tablename__ = "drill_skill_credits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    # Exactly one target is set: a red flag, a blue question, a blue fix, or a blue incident report.
    flag_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_flags.id", ondelete="CASCADE")
    )
    question_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_questions.id", ondelete="CASCADE")
    )
    fix_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_fixes.id", ondelete="CASCADE")
    )
    report_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_reports.id", ondelete="CASCADE")
    )
    round_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_rounds.id", ondelete="CASCADE")
    )
    team_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_teams.id", ondelete="CASCADE")
    )
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    # True: worked on it. False: was in the team that did.
    worked: Mapped[bool] = mapped_column(Boolean, nullable=False)
    # Who last said who worked on it, and when. Empty: nobody did, so the submitter is assumed.
    set_by: Mapped[str | None] = mapped_column(String(64))
    set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("ix_drill_skill_credits_drill", "drill_id"),
        Index("ix_drill_skill_credits_user", "user_id"),
        Index(
            "uq_drill_skill_credits_flag",
            "flag_id",
            "round_id",
            "user_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("flag_id IS NOT NULL"),
        ),
        Index(
            "uq_drill_skill_credits_question",
            "question_id",
            "round_id",
            "user_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("question_id IS NOT NULL"),
        ),
        Index(
            "uq_drill_skill_credits_fix",
            "fix_id",
            "round_id",
            "user_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("fix_id IS NOT NULL"),
        ),
        Index(
            "uq_drill_skill_credits_report",
            "report_id",
            "round_id",
            "user_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("report_id IS NOT NULL"),
        ),
        CheckConstraint(
            "(flag_id IS NOT NULL)::int + (question_id IS NOT NULL)::int "
            "+ (fix_id IS NOT NULL)::int + (report_id IS NOT NULL)::int = 1",
            name="ck_drill_skill_credits_one_target",
        ),
    )


class DrillQuestion(Base):
    """A scenario Blue question, copied onto the drill so a later scenario edit leaves old results alone.

    The server reads the answer from a log (source + event + field); players never receive it.
    """

    __tablename__ = "drill_questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    question_key: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    event: Mapped[str] = mapped_column(String(48), nullable=False)
    field: Mapped[str] = mapped_column(String(16), nullable=False)
    accept: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    points: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    position: Mapped[str | None] = mapped_column(String(24))
    nice: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("drill_id", "question_key", name="uq_drill_questions"),
        Index("ix_drill_questions_drill", "drill_id"),
    )


class DrillQuestionObservation(Base):
    """The first time the server saw a question's event in a round: the value, the time, the proof line.

    One row per (drill, round, question). Keeping the earliest means wiping a log later cannot move
    the answer.
    """

    __tablename__ = "drill_question_observations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    question_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drill_questions.id", ondelete="CASCADE"), nullable=False
    )
    round_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_rounds.id", ondelete="CASCADE")
    )
    # The value the log showed (a source address or an account); None for a pure time question.
    observed_value: Mapped[str | None] = mapped_column(String(255))
    # The event's own time, by the machine's clock.
    observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # The log line that proves it, for the incident report's timeline.
    evidence: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint(
            "drill_id",
            "round_id",
            "question_id",
            name="uq_drill_question_observations",
            postgresql_nulls_not_distinct=True,
        ),
        Index("ix_drill_question_observations_drill_round", "drill_id", "round_id"),
    )


class DrillQuestionAnswer(Base):
    """One try at a question by a team (or a lone player). Three tries are allowed; the cap is in code."""

    __tablename__ = "drill_question_answers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    question_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drill_questions.id", ondelete="CASCADE"), nullable=False
    )
    round_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_rounds.id", ondelete="SET NULL")
    )
    team_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_teams.id", ondelete="SET NULL")
    )
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL")
    )
    answer_text: Mapped[str] = mapped_column(String(255), nullable=False)
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    points_earned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("ix_drill_question_answers_q", "drill_id", "round_id", "question_id", "team_id"),
    )


class DrillFix(Base):
    """A scenario Blue fix, copied onto the drill so a later scenario edit leaves old results alone.

    ``check_kind`` picks how the server tests the fix; ``check_params`` holds the test's arguments
    (the target machine, the account and the known password, the share or backup module).
    """

    __tablename__ = "drill_fixes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    fix_key: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    check_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    check_params: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    points: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    position: Mapped[str | None] = mapped_column(String(24))
    nice: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("drill_id", "fix_key", name="uq_drill_fixes"),
        Index("ix_drill_fixes_drill", "drill_id"),
    )


class DrillFixCheck(Base):
    """One run of "Check my fix": did the test pass, and what the team earned at that moment.

    The round-end re-check writes another row; a fix undone before the round ends then fails and
    loses its points. The latest row per (drill, round, team, fix) is the current state.
    """

    __tablename__ = "drill_fix_checks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    fix_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drill_fixes.id", ondelete="CASCADE"), nullable=False
    )
    round_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_rounds.id", ondelete="SET NULL")
    )
    team_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_teams.id", ondelete="SET NULL")
    )
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL")
    )
    passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # What the server saw, for the player and the audit (never a secret).
    detail: Mapped[str | None] = mapped_column(Text)
    points_earned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # True when the round-end sweep ran this check, not a player.
    final: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("ix_drill_fix_checks_q", "drill_id", "round_id", "fix_id", "team_id"),
    )


class DrillService(Base):
    """A bank service the server keeps watch on, copied onto the drill from the scenario.

    ``check_kind`` picks how a user-like check confirms it works; ``check_params`` holds the test's
    arguments (the target machine, a URL, or an account and its known password).
    """

    __tablename__ = "drill_services"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    service_key: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    check_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    check_params: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("drill_id", "service_key", name="uq_drill_services"),
        Index("ix_drill_services_drill", "drill_id"),
    )


class DrillServiceSample(Base):
    """One minute's reading of the watched services in a round, for the uptime penalty.

    The first sample of a round is the ``baseline``: services already down then are excluded for
    the rest of the round. Each later minute in which a service that was up at the start is now down
    costs Blue points (the loss rides on ``drill_score_events`` as kind ``service``). One sample per
    ``(drill, round, minute)`` keeps the penalty to once a minute even if the job runs twice.
    """

    __tablename__ = "drill_service_samples"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    round_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_rounds.id", ondelete="CASCADE")
    )
    # The minute bucket this sample is for: Unix time // 60.
    minute: Mapped[int] = mapped_column(Integer, nullable=False)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # True for the round-start reading, whose down set is excluded from the penalty.
    baseline: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Service keys down this minute, and whether any of those count toward the penalty.
    down: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    any_down: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    __table_args__ = (
        Index(
            "uq_drill_service_samples",
            "drill_id",
            "round_id",
            "minute",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )


class DrillReport(Base):
    """One Blue team's incident report: the five parts they wrote, and the referee's marks.

    One report per team and round it defended in (both null for a drill without teams). The
    five parts each carry a mark of 0, 10 or 20 with a reason; the total rides on the ledger as kind
    ``report`` once a referee marks it. ``answers`` and ``marks`` are keyed by the part name.
    """

    __tablename__ = "drill_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    team_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_teams.id", ondelete="CASCADE")
    )
    round_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_rounds.id", ondelete="SET NULL")
    )
    side: Mapped[str] = mapped_column(String(20), nullable=False, default="blue")
    # draft -> submitted -> marked
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    # Part name -> the text the team wrote.
    answers: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    # Part name -> {"score": int, "reason": str}.
    marks: Mapped[dict] = mapped_column(
        JSON, nullable=False, default=dict, server_default=text("'{}'")
    )
    points: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    submitted_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL")
    )
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    marked_by: Mapped[str | None] = mapped_column(String(64))
    marked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index(
            "uq_drill_reports",
            "drill_id",
            "team_id",
            "round_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
    )


class DrillEvent(Base):
    """Unified per-drill exercise timeline.

    One chronological feed for the active view: lifecycle transitions,
    correct flag captures, announcements, and leader notes. Stored
    Drill-side so the portal never stitches audit + announcements
    client-side.
    """

    __tablename__ = "drill_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    detail: Mapped[str | None] = mapped_column(Text)
    side: Mapped[str | None] = mapped_column(String(20))
    actor: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        Index("idx_drill_events_drill", "drill_id"),
        Index("idx_drill_events_kind", "kind"),
    )


class DrillObjective(Base):
    """Objectives specific to drill instances.

    lab_objective_id is a read-only Learn-catalog reference (no FK — Learn
    DB owns lab_objectives). New objectives are Drill-native.
    """

    __tablename__ = "drill_objectives"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    lab_objective_id: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    points: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    side: Mapped[str | None] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DrillFlag(Base):
    """Drill-native flags (owned by the Drill DB).

    Replaces the Learn LabFlag dependency for flag submit: a DrillFlag
    belongs to a drill (+ optional objective) and carries the secret value,
    points, and decay window. Learn lab_flags stay in the Learn DB.
    """

    __tablename__ = "drill_flags"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    objective_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drill_objectives.id", ondelete="SET NULL")
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False, default="flag")
    value: Mapped[str] = mapped_column(String(255), nullable=False)
    points: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    decay_window_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=1800)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # What capturing it shows, copied from the scenario so a later change leaves old results alone.
    nice: Mapped[list] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    position: Mapped[str | None] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (Index("idx_drill_flags_drill", "drill_id"),)


class DrillAnnouncement(Base):
    """Announcements for drills."""

    __tablename__ = "drill_announcements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(String(20), nullable=False, default="normal")
    published_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL")
    )
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


# ============================================================================
# MODULE 5: SUBMISSION SYSTEM
# ============================================================================


class Submission(Base):
    """Parent table for all submission types."""

    __tablename__ = "submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    drill_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE")
    )
    lab_id: Mapped[int | None] = mapped_column(Integer)  # history ref; labs table removed
    team_id: Mapped[int | None] = mapped_column(Integer)  # history ref; teams table removed
    submission_type: Mapped[str] = mapped_column(String(50), nullable=False)
    status: Mapped[SubmissionStatus] = mapped_column(
        Enum(
            SubmissionStatus,
            name="submission_status",
            values_callable=lambda x: [e.value for e in x],
        ),
        nullable=False,
        default=SubmissionStatus.PENDING,
    )
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL")
    )
    review_notes: Mapped[str | None] = mapped_column(Text)


class DrillFlagSubmission(Base):
    """Flag capture attempts (Drill v2; v1 runs use models.flag_submissions)."""

    __tablename__ = "drill_flag_submissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    submission_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("submissions.id", ondelete="CASCADE"), nullable=False
    )
    lab_flag_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drill_flags.id", ondelete="CASCADE"), nullable=False
    )
    flag_value: Mapped[str] = mapped_column(String(255), nullable=False)
    is_correct: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    points_earned: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    time_decay_factor: Mapped[float] = mapped_column(Numeric(3, 2), nullable=False, default=1.00)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    hints_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (UniqueConstraint("submission_id", "lab_flag_id", name="uq_flag_submissions"),)


# ============================================================================
# MODULE 6: SCORING SYSTEM
# ============================================================================


class Score(Base):
    """Current scores for users/teams in drills."""

    __tablename__ = "scores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    drill_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE")
    )
    team_id: Mapped[int | None] = mapped_column(Integer)  # history ref; teams table removed
    total_points: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    flags_captured: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    objectives_completed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    hints_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    penalty_points: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    time_bonus_points: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_blood_bonus: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_time_seconds: Mapped[int | None] = mapped_column(Integer)
    rank_position: Mapped[int | None] = mapped_column(Integer)
    last_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (
        UniqueConstraint("user_id", "drill_id", name="uq_scores_user_drill"),
        UniqueConstraint("team_id", "drill_id", name="uq_scores_team_drill"),
    )


class ScoreHistory(Base):
    """Detailed score changes over time."""

    __tablename__ = "score_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    drill_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE")
    )
    team_id: Mapped[int | None] = mapped_column(Integer)  # history ref; teams table removed
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    points_change: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_total: Mapped[int] = mapped_column(Integer, nullable=False)
    new_total: Mapped[int] = mapped_column(Integer, nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FirstBlood(Base):
    """Track first capture of each flag per drill."""

    __tablename__ = "first_bloods"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    drill_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
    )
    lab_flag_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("drill_flags.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    team_id: Mapped[int | None] = mapped_column(Integer)  # history ref; teams table removed
    captured_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    __table_args__ = (UniqueConstraint("drill_id", "lab_flag_id", name="uq_first_bloods"),)
