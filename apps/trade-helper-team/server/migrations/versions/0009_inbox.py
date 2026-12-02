"""Persist IMAP cursors and received message metadata."""

from typing import Final

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: Final = "0009_inbox"
down_revision: Final = "0008_mail_drafts"


def upgrade() -> None:
    """Store connection state, deduplication keys, and private inbox records."""
    op.create_table(
        "inbox_sync",
        sa.Column(
            "account_id", sa.Uuid(), sa.ForeignKey("accounts.id"), primary_key=True
        ),
        sa.Column("mailbox_key", sa.String(64), nullable=False),
        sa.Column("uid_validity", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("last_uid", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("last_attempt", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_success", sa.DateTime(timezone=True)),
        sa.Column("reason", sa.String(100)),
    )
    op.create_table(
        "inbox_messages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "account_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False
        ),
        sa.Column("mailbox_key", sa.String(64), nullable=False),
        sa.Column("uid_validity", sa.BigInteger(), nullable=False),
        sa.Column("uid", sa.BigInteger(), nullable=False),
        sa.Column("sender", sa.String(254), nullable=False),
        sa.Column("sender_name", sa.String(150), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("message_id", sa.String(998), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attachments", JSONB(), nullable=False),
        sa.UniqueConstraint(
            "account_id", "mailbox_key", "uid_validity", "uid", name="inbox_unique_uid"
        ),
    )
    op.create_index(
        "inbox_account_time_idx", "inbox_messages", ["account_id", "received_at"]
    )
    op.add_column("mail_deliveries", sa.Column("in_reply_to", sa.String(998)))


def downgrade() -> None:
    """Remove inbox metadata and cursors."""
    op.drop_column("mail_deliveries", "in_reply_to")
    op.drop_table("inbox_messages")
    op.drop_table("inbox_sync")
