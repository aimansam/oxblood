"""Let a referee undo a score change.

The ledger stays append-only: undoing adds a second row that cancels the first and names it here. The
unique constraint makes sure nothing is undone twice.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0045_score_event_undo"
down_revision = "0044_role_lead_to_leader"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("drill_score_events", sa.Column("undoes_id", sa.Integer(), nullable=True))
    op.create_unique_constraint("uq_drill_score_events_undoes", "drill_score_events", ["undoes_id"])


def downgrade() -> None:
    op.drop_constraint("uq_drill_score_events_undoes", "drill_score_events", type_="unique")
    op.drop_column("drill_score_events", "undoes_id")
