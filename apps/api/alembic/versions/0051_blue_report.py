"""Blue incident report: one report per Blue side, its five parts and the referee's marks.

Points ride on the existing ledger with the kind ``report`` once a referee marks it. Exercises that
already exist get no report rows; whether the report is offered is a per-drill switch in config.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0051_blue_report"
down_revision = "0050_blue_services"
branch_labels = None
depends_on = None

empty_obj = sa.text("'{}'")


def upgrade() -> None:
    op.create_table(
        "drill_reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "drill_id", sa.Integer(), sa.ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("team_id", sa.Integer(), sa.ForeignKey("drill_teams.id", ondelete="CASCADE")),
        sa.Column("round_id", sa.Integer(), sa.ForeignKey("drill_rounds.id", ondelete="SET NULL")),
        sa.Column("side", sa.String(20), nullable=False, server_default="blue"),
        sa.Column("status", sa.String(16), nullable=False, server_default="draft"),
        sa.Column("answers", sa.JSON(), nullable=False, server_default=empty_obj),
        sa.Column("marks", sa.JSON(), nullable=False, server_default=empty_obj),
        sa.Column("points", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("submitted_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("submitted_at", sa.DateTime(timezone=True)),
        sa.Column("marked_by", sa.String(64)),
        sa.Column("marked_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "uq_drill_reports",
        "drill_reports",
        ["drill_id", "team_id"],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )


def downgrade() -> None:
    op.drop_table("drill_reports")
