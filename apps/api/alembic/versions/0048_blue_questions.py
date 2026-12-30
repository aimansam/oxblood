"""Blue investigation questions: the scenario copy, what the server observed, and each try.

Also lets a skill credit point at a question instead of a flag, so a right answer shows a skill
the same way a captured flag does. Exercises that already exist get no questions.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0048_blue_questions"
down_revision = "0047_nice_skills"
branch_labels = None
depends_on = None

empty = sa.text("'[]'")


def upgrade() -> None:
    op.create_table(
        "drill_questions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "drill_id", sa.Integer(), sa.ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("question_key", sa.String(64), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("event", sa.String(48), nullable=False),
        sa.Column("field", sa.String(16), nullable=False),
        sa.Column("accept", sa.JSON(), nullable=False, server_default=empty),
        sa.Column("points", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("position", sa.String(24)),
        sa.Column("nice", sa.JSON(), nullable=False, server_default=empty),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("drill_id", "question_key", name="uq_drill_questions"),
    )
    op.create_index("ix_drill_questions_drill", "drill_questions", ["drill_id"])

    op.create_table(
        "drill_question_observations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "drill_id", sa.Integer(), sa.ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "question_id",
            sa.Integer(),
            sa.ForeignKey("drill_questions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("round_id", sa.Integer(), sa.ForeignKey("drill_rounds.id", ondelete="CASCADE")),
        sa.Column("observed_value", sa.String(255)),
        sa.Column("observed_at", sa.DateTime(timezone=True)),
        sa.Column("evidence", sa.Text()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "drill_id",
            "round_id",
            "question_id",
            name="uq_drill_question_observations",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index(
        "ix_drill_question_observations_drill_round",
        "drill_question_observations",
        ["drill_id", "round_id"],
    )

    op.create_table(
        "drill_question_answers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "drill_id", sa.Integer(), sa.ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "question_id",
            sa.Integer(),
            sa.ForeignKey("drill_questions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("round_id", sa.Integer(), sa.ForeignKey("drill_rounds.id", ondelete="SET NULL")),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("drill_teams.id", ondelete="SET NULL")),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("answer_text", sa.String(255), nullable=False),
        sa.Column("is_correct", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("points_earned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("attempt_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "ix_drill_question_answers_q",
        "drill_question_answers",
        ["drill_id", "round_id", "question_id", "team_id"],
    )

    # A skill credit may now point at a question instead of a flag.
    op.add_column(
        "drill_skill_credits",
        sa.Column(
            "question_id",
            sa.Integer(),
            sa.ForeignKey("drill_questions.id", ondelete="CASCADE"),
        ),
    )
    op.alter_column("drill_skill_credits", "flag_id", existing_type=sa.Integer(), nullable=True)
    op.drop_constraint("uq_drill_skill_credits", "drill_skill_credits", type_="unique")
    op.create_index(
        "uq_drill_skill_credits_flag",
        "drill_skill_credits",
        ["flag_id", "round_id", "user_id"],
        unique=True,
        postgresql_nulls_not_distinct=True,
        postgresql_where=sa.text("flag_id IS NOT NULL"),
    )
    op.create_index(
        "uq_drill_skill_credits_question",
        "drill_skill_credits",
        ["question_id", "round_id", "user_id"],
        unique=True,
        postgresql_nulls_not_distinct=True,
        postgresql_where=sa.text("question_id IS NOT NULL"),
    )
    op.create_check_constraint(
        "ck_drill_skill_credits_one_target",
        "drill_skill_credits",
        "(flag_id IS NULL) <> (question_id IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_drill_skill_credits_one_target", "drill_skill_credits", type_="check")
    op.drop_index("uq_drill_skill_credits_question", table_name="drill_skill_credits")
    op.drop_index("uq_drill_skill_credits_flag", table_name="drill_skill_credits")
    op.create_unique_constraint(
        "uq_drill_skill_credits",
        "drill_skill_credits",
        ["flag_id", "round_id", "user_id"],
        postgresql_nulls_not_distinct=True,
    )
    op.drop_column("drill_skill_credits", "question_id")
    op.alter_column("drill_skill_credits", "flag_id", existing_type=sa.Integer(), nullable=False)

    op.drop_table("drill_question_answers")
    op.drop_table("drill_question_observations")
    op.drop_table("drill_questions")
