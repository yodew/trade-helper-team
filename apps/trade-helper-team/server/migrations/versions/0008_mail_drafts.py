"""Add reusable employee drafts and bind previews to draft revisions."""

from typing import Final

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: Final = "0008_mail_drafts"
down_revision: Final = "0007_mail_queue"


def upgrade() -> None:
    """Persist draft compositions and link previews to the reviewed revision."""
    op.create_table(
        "mail_drafts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "account_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False
        ),
        sa.Column("content", JSONB(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "mail_drafts_account_time_idx", "mail_drafts", ["account_id", "updated_at"]
    )
    op.add_column(
        "mail_batches",
        sa.Column("draft_id", sa.Uuid(), sa.ForeignKey("mail_drafts.id")),
    )
    op.add_column("mail_batches", sa.Column("draft_version", sa.Integer()))


def downgrade() -> None:
    """Remove draft links and compositions."""
    op.drop_column("mail_batches", "draft_version")
    op.drop_column("mail_batches", "draft_id")
    op.drop_table("mail_drafts")
