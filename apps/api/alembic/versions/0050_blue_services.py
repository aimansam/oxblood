"""Blue services: the scenario copy and the per-minute uptime readings.

The watched bank services are copied onto the drill (``drill_services``), and each minute of a
running round is recorded once in ``drill_service_samples`` so the uptime penalty is charged at
most once a minute. Points still ride on the existing ledger with the kind ``service``. Exercises
that already exist get no services.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0050_blue_services"
down_revision = "0049_blue_fixes"
branch_labels = None
depends_on = None

empty_list = sa.text("'[]'")
empty_obj = sa.text("'{}'")


def upgrade() -> None:
    op.create_table(
        "drill_services",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "drill_id", sa.Integer(), sa.ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("service_key", sa.String(64), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("check_kind", sa.String(32), nullable=False),
        sa.Column("check_params", sa.JSON(), nullable=False, server_default=empty_obj),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("drill_id", "service_key", name="uq_drill_services"),
    )
    op.create_index("ix_drill_services_drill", "drill_services", ["drill_id"])

    op.create_table(
        "drill_service_samples",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "drill_id", sa.Integer(), sa.ForeignKey("drills.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("round_id", sa.Integer(), sa.ForeignKey("drill_rounds.id", ondelete="CASCADE")),
        sa.Column("minute", sa.Integer(), nullable=False),
        sa.Column(
            "checked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("baseline", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("down", sa.JSON(), nullable=False, server_default=empty_list),
        sa.Column("any_down", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "uq_drill_service_samples",
        "drill_service_samples",
        ["drill_id", "round_id", "minute"],
        unique=True,
        postgresql_nulls_not_distinct=True,
    )


def downgrade() -> None:
    op.drop_table("drill_service_samples")
    op.drop_table("drill_services")
