"""Blue fixes: the scenario copy and each "Check my fix" run.

Also lets a skill credit point at a fix, so a passed fix shows a skill the same way a captured flag
or a right answer does. The one-target check on drill_skill_credits grows from two options to three.
Exercises that already exist get no fixes.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0049_blue_fixes"
down_revision = "0048_blue_questions"
branch_labels = None
depends_on = None

empty_list = sa.text("'[]'")
empty_obj = sa.text("'{}'")


def upgrade() -> None:
    op.create_table(
        "drill_fixes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "drill_id", sa.Integer(), sa.ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("fix_key", sa.String(64), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("check_kind", sa.String(32), nullable=False),
        sa.Column("check_params", sa.JSON(), nullable=False, server_default=empty_obj),
        sa.Column("points", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("position", sa.String(24)),
        sa.Column("nice", sa.JSON(), nullable=False, server_default=empty_list),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("drill_id", "fix_key", name="uq_drill_fixes"),
    )
    op.create_index("ix_drill_fixes_drill", "drill_fixes", ["drill_id"])

    op.create_table(
        "drill_fix_checks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "drill_id", sa.Integer(), sa.ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "fix_id",
            sa.Integer(),
            sa.ForeignKey("drill_fixes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("round_id", sa.Integer(), sa.ForeignKey("drill_rounds.id", ondelete="SET NULL")),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("drill_teams.id", ondelete="SET NULL")),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("passed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("detail", sa.Text()),
        sa.Column("points_earned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("final", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "ix_drill_fix_checks_q",
        "drill_fix_checks",
        ["drill_id", "round_id", "fix_id", "team_id"],
    )

    # A skill credit may now point at a fix. Grow the one-target rule from two options to three.
    op.add_column(
        "drill_skill_credits",
        sa.Column(
            "fix_id", sa.Integer(), sa.ForeignKey("drill_fixes.id", ondelete="CASCADE")
        ),
    )
    op.create_index(
        "uq_drill_skill_credits_fix",
        "drill_skill_credits",
        ["fix_id", "round_id", "user_id"],
        unique=True,
        postgresql_nulls_not_distinct=True,
        postgresql_where=sa.text("fix_id IS NOT NULL"),
    )
    op.drop_constraint("ck_drill_skill_credits_one_target", "drill_skill_credits", type_="check")
    op.create_check_constraint(
        "ck_drill_skill_credits_one_target",
        "drill_skill_credits",
        "(flag_id IS NOT NULL)::int + (question_id IS NOT NULL)::int "
        "+ (fix_id IS NOT NULL)::int = 1",
    )


def downgrade() -> None:
    op.drop_constraint("ck_drill_skill_credits_one_target", "drill_skill_credits", type_="check")
    op.create_check_constraint(
        "ck_drill_skill_credits_one_target",
        "drill_skill_credits",
        "(flag_id IS NULL) <> (question_id IS NULL)",
    )
    op.drop_index("uq_drill_skill_credits_fix", table_name="drill_skill_credits")
    op.drop_column("drill_skill_credits", "fix_id")

    op.drop_table("drill_fix_checks")
    op.drop_table("drill_fixes")
