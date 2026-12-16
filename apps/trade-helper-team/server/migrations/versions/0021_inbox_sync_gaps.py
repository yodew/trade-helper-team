"""Persist message-level sync failures so a bad UID need not stall a mailbox."""

from typing import Final

import sqlalchemy as sa
from alembic import op

revision: Final = "0021_inbox_sync_gaps"
down_revision: Final = "0020_customer_tags"


def upgrade() -> None:
    op.create_table(
        "inbox_sync_gaps",
        sa.Column("account_id", sa.Uuid(), sa.ForeignKey("accounts.id"), primary_key=True),
        sa.Column("mailbox_key", sa.String(64), primary_key=True),
        sa.Column("uid_validity", sa.BigInteger(), primary_key=True),
        sa.Column("uid", sa.BigInteger(), primary_key=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_attempt", sa.DateTime(timezone=True), nullable=False),
        sa.Column("excluded_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    op.drop_table("inbox_sync_gaps")
