"""Team positions and the work skills (NICE) that a captured flag shows.

Flags of exercises that already exist get no labels, so those exercises show no skills.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0047_nice_skills"
down_revision = "0046_account_changes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    empty = sa.text("'[]'")
    op.add_column(
        "drill_participants",
        sa.Column("positions", sa.JSON(), nullable=False, server_default=empty),
    )
    op.add_column("drill_flags", sa.Column("nice", sa.JSON(), nullable=False, server_default=empty))
    op.add_column("drill_flags", sa.Column("position", sa.String(24)))
    op.create_table(
        "drill_skill_credits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "drill_id", sa.Integer(), sa.ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "flag_id",
            sa.Integer(),
            sa.ForeignKey("drill_flags.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("round_id", sa.Integer(), sa.ForeignKey("drill_rounds.id", ondelete="CASCADE")),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("drill_teams.id", ondelete="CASCADE")),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("worked", sa.Boolean(), nullable=False),
        sa.Column("set_by", sa.String(64)),
        sa.Column("set_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint(
            "flag_id",
            "round_id",
            "user_id",
            name="uq_drill_skill_credits",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index("ix_drill_skill_credits_drill", "drill_skill_credits", ["drill_id"])
    op.create_index("ix_drill_skill_credits_user", "drill_skill_credits", ["user_id"])


def downgrade() -> None:
    op.drop_table("drill_skill_credits")
    op.drop_column("drill_flags", "position")
    op.drop_column("drill_flags", "nice")
    op.drop_column("drill_participants", "positions")
