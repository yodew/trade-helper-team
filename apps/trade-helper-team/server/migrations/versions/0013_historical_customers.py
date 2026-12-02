"""Retain source data and migration provenance for imported legacy customers."""

from typing import Final

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: Final = "0013_historical_customers"
down_revision: Final = "0012_operations"


def upgrade() -> None:
    """Store mapped source records without modifying the original database."""
    op.create_table(
        "legacy_customer_imports",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("legacy_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "customer_id", sa.Uuid(), sa.ForeignKey("customers.id"), nullable=False
        ),
        sa.Column("admin_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("original", JSONB(), nullable=False),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "source_hash", "legacy_id", name="legacy_customer_source_unique"
        ),
    )


def downgrade() -> None:
    """Remove migration provenance records."""
    op.drop_table("legacy_customer_imports")
