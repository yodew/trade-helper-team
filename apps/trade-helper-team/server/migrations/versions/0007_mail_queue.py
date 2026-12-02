"""Add mailbox configuration, confirmed batches and durable delivery jobs."""

from typing import Final

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: Final = "0007_mail_queue"
down_revision: Final = "0006_customer_imports"


def upgrade() -> None:
    """Create the mail settings and transactional queue tables."""
    op.create_table(
        "mailboxes",
        sa.Column(
            "account_id", sa.Uuid(), sa.ForeignKey("accounts.id"), primary_key=True
        ),
        sa.Column("address", sa.String(254), nullable=False),
        sa.Column("display_name", sa.String(150), nullable=False),
        sa.Column("username", sa.String(254), nullable=False),
        sa.Column("encrypted_password", sa.LargeBinary(), nullable=False),
        sa.Column("smtp_host", sa.String(253), nullable=False),
        sa.Column("smtp_port", sa.Integer(), nullable=False),
        sa.Column("imap_host", sa.String(253), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.CheckConstraint("smtp_port IN (465, 587)", name="mailboxes_smtp_port"),
    )
    op.create_table(
        "mail_batches",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "account_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False
        ),
        sa.Column("mailbox_version", sa.Integer(), nullable=False),
        sa.Column("sender", sa.String(254), nullable=False),
        sa.Column("sender_name", sa.String(150), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("time_zone", sa.String(80), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
    )
    op.create_index(
        "mail_batches_account_idx", "mail_batches", ["account_id", "scheduled_at"]
    )
    op.create_table(
        "mail_deliveries",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "batch_id", sa.Uuid(), sa.ForeignKey("mail_batches.id"), nullable=False
        ),
        sa.Column(
            "customer_id", sa.Uuid(), sa.ForeignKey("customers.id"), nullable=False
        ),
        sa.Column("recipient", sa.String(254), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("attachments", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(100)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "batch_id", "recipient", name="mail_deliveries_batch_recipient"
        ),
        sa.CheckConstraint(
            "status IN ('preview','queued','sending','sent','failed','uncertain','cancelled','frozen')",
            name="mail_deliveries_status",
        ),
    )
    op.create_index(
        "mail_deliveries_status_idx", "mail_deliveries", ["status", "batch_id"]
    )


def downgrade() -> None:
    """Remove mail settings and queue state."""
    op.drop_table("mail_deliveries")
    op.drop_table("mail_batches")
    op.drop_table("mailboxes")
