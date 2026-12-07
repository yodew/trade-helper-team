"""Keep the original delivery and the employee's provider evidence together."""
import sqlalchemy as sa
from alembic import op

revision = "0021_mail_reconciliation"
down_revision = "0020_customer_tags"


def upgrade() -> None:
    op.create_table(
        "mail_reconciliations",
        sa.Column("delivery_id", sa.Uuid(), sa.ForeignKey("mail_deliveries.id"), primary_key=True),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("accepted", sa.Boolean(), nullable=False),
        sa.Column("evidence", sa.String(1000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("mail_reconciliations")
