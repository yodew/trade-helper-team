"""Add mailbox pacing and an auditable team-wide contact preference."""

import sqlalchemy as sa
from alembic import op

revision = "0022_delivery_controls"
down_revision = "0021_mail_reconciliation"


def upgrade() -> None:
    op.add_column("inbox_sync", sa.Column("consecutive_failures", sa.Integer(), server_default="0", nullable=False))
    op.add_column("mailboxes", sa.Column("send_interval_seconds", sa.Integer(), server_default="0", nullable=False))
    op.add_column("mailboxes", sa.Column("daily_send_limit", sa.Integer(), nullable=True))
    op.add_column("mail_deliveries", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("""
        UPDATE mail_deliveries SET started_at=COALESCE(finished_at,now())
        WHERE status IN ('sending','sent')
           OR reason IN ('worker_interrupted','smtp_connection_lost','smtp_rejected','connection_failed')
    """)
    op.create_index("mail_deliveries_attempts_idx", "mail_deliveries", ["batch_id", "started_at"])
    op.create_table(
        "mail_contact_preferences",
        sa.Column("address_key", sa.String(254), primary_key=True),
        sa.Column("stopped", sa.Boolean(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("mail_contact_preferences")
    op.drop_column("inbox_sync", "consecutive_failures")
    op.drop_index("mail_deliveries_attempts_idx", table_name="mail_deliveries")
    op.drop_column("mail_deliveries", "started_at")
    op.drop_column("mailboxes", "daily_send_limit")
    op.drop_column("mailboxes", "send_interval_seconds")
