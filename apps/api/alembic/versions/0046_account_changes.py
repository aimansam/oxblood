"""End sign-ins when an account changes, and record who changed it.

``token_version`` goes into every sign-in token. Raising it makes the older ones useless. The five
new audit actions name who created, changed, disabled, enabled or deleted an account.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0046_account_changes"
down_revision = "0045_score_event_undo"
branch_labels = None
depends_on = None

ACTIONS = ("user.created", "user.changed", "user.disabled", "user.enabled", "user.deleted")


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("token_version", sa.Integer(), nullable=False, server_default="0")
    )
    for action in ACTIONS:
        op.execute(f"ALTER TYPE audit_action ADD VALUE IF NOT EXISTS '{action}'")


def downgrade() -> None:
    # PostgreSQL cannot take a value out of an enum; unused ones do no harm.
    op.drop_column("users", "token_version")
