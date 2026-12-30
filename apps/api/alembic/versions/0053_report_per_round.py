"""One incident report per team and round: with four rounds a team defends twice."""

from __future__ import annotations

from alembic import op

revision = "0053_report_per_round"
down_revision = "0052_report_skill_credit"
branch_labels = None
depends_on = None


def _index(*columns: str) -> None:
    op.drop_index("uq_drill_reports", table_name="drill_reports")
    op.create_index(
        "uq_drill_reports",
        "drill_reports",
        list(columns),
        unique=True,
        postgresql_nulls_not_distinct=True,
    )


def upgrade() -> None:
    _index("drill_id", "team_id", "round_id")


def downgrade() -> None:
    _index("drill_id", "team_id")
