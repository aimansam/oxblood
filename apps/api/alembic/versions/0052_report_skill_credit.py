"""A skill credit may point at a marked incident report, so the report shows a skill too.

The one-target rule on drill_skill_credits grows from three options to four. Exercises that already
exist keep their credits.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0052_report_skill_credit"
down_revision = "0051_blue_report"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "drill_skill_credits",
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("drill_reports.id", ondelete="CASCADE")),
    )
    op.create_index(
        "uq_drill_skill_credits_report",
        "drill_skill_credits",
        ["report_id", "round_id", "user_id"],
        unique=True,
        postgresql_nulls_not_distinct=True,
        postgresql_where=sa.text("report_id IS NOT NULL"),
    )
    op.drop_constraint("ck_drill_skill_credits_one_target", "drill_skill_credits", type_="check")
    op.create_check_constraint(
        "ck_drill_skill_credits_one_target",
        "drill_skill_credits",
        "(flag_id IS NOT NULL)::int + (question_id IS NOT NULL)::int "
        "+ (fix_id IS NOT NULL)::int + (report_id IS NOT NULL)::int = 1",
    )


def downgrade() -> None:
    op.drop_constraint("ck_drill_skill_credits_one_target", "drill_skill_credits", type_="check")
    op.create_check_constraint(
        "ck_drill_skill_credits_one_target",
        "drill_skill_credits",
        "(flag_id IS NOT NULL)::int + (question_id IS NOT NULL)::int "
        "+ (fix_id IS NOT NULL)::int = 1",
    )
    op.drop_index("uq_drill_skill_credits_report", table_name="drill_skill_credits")
    op.drop_column("drill_skill_credits", "report_id")
