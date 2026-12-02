"""Track explicit resend and reschedule approvals."""

from typing import Final

import sqlalchemy as sa
from alembic import op

revision: Final = "0010_mail_reschedule"
down_revision: Final = "0009_inbox"


def upgrade() -> None:
    """Link replacement previews to the delivery they supersede."""
    op.add_column(
        "mail_batches",
        sa.Column("source_delivery_id", sa.Uuid(), sa.ForeignKey("mail_deliveries.id")),
    )
    op.add_column("mail_batches", sa.Column("source_status", sa.String(20)))
    op.create_index(
        "mail_batches_source_confirmed_idx",
        "mail_batches",
        ["source_delivery_id"],
        unique=True,
        postgresql_where=sa.text(
            "source_delivery_id IS NOT NULL AND confirmed_at IS NOT NULL"
        ),
    )
    op.create_unique_constraint(
        "mail_batches_draft_revision",
        "mail_batches",
        ["draft_id", "draft_version"],
    )


def downgrade() -> None:
    """Remove replacement and revision links."""
    op.drop_constraint("mail_batches_draft_revision", "mail_batches")
    op.drop_index("mail_batches_source_confirmed_idx", table_name="mail_batches")
    op.drop_column("mail_batches", "source_status")
    op.drop_column("mail_batches", "source_delivery_id")
