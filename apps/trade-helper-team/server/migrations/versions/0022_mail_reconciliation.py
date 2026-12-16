"""Record immutable evidence for resolving an uncertain outbound delivery."""

from typing import Final

import sqlalchemy as sa
from alembic import op

revision: Final = "0022_mail_reconciliation"
down_revision: Final = "0021_inbox_sync_gaps"


def upgrade() -> None:
    op.create_table(
        "mail_delivery_reconciliations",
        sa.Column("delivery_id", sa.Uuid(), sa.ForeignKey("mail_deliveries.id"), primary_key=True),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("evidence_kind", sa.String(16), nullable=False),
        sa.Column("evidence_reference", sa.String(500), nullable=False),
        sa.Column("original_reason", sa.String(100)),
        sa.Column("reconciled_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "(outcome='accepted' AND evidence_kind IN ('provider_log','sent_copy')) "
            "OR (outcome='not_accepted' AND evidence_kind='provider_log')",
            name="mail_reconciliation_evidence_matches_outcome",
        ),
        sa.CheckConstraint(
            "length(btrim(evidence_reference)) >= 3", name="mail_reconciliation_nonempty_reference"
        ),
    )


def downgrade() -> None:
    op.drop_table("mail_delivery_reconciliations")
