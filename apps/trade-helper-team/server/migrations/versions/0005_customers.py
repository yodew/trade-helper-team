"""Add customers, contacts, follow-ups and ownership history."""

from typing import Final

import sqlalchemy as sa
from alembic import op

revision: Final = "0005_customers"
down_revision: Final = "0004_resources"


def upgrade() -> None:
    """Create the customer tables and the company/market uniqueness constraint."""
    op.create_table(
        "customers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("company", sa.String(200), nullable=False),
        sa.Column("market", sa.String(80), nullable=False),
        sa.Column("company_key", sa.String(500), nullable=False),
        sa.Column("market_key", sa.String(200), nullable=False),
        sa.Column("stage", sa.String(20), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("next_follow_up", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.UniqueConstraint(
            "company_key", "market_key", name="customers_company_market_key"
        ),
        sa.CheckConstraint(
            "stage IN ('new','contacted','negotiating','won','closed')",
            name="customers_stage",
        ),
    )
    op.create_index(
        "customers_owner_follow_up_idx", "customers", ["owner_id", "next_follow_up"]
    )
    op.create_table(
        "customer_contacts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "customer_id",
            sa.Uuid(),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("phone", sa.String(80), nullable=False),
        sa.UniqueConstraint("customer_id", "ordinal"),
    )
    op.create_table(
        "customer_follow_ups",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "customer_id", sa.Uuid(), sa.ForeignKey("customers.id"), nullable=False
        ),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "customer_follow_ups_customer_time_idx",
        "customer_follow_ups",
        ["customer_id", "created_at"],
    )
    op.create_table(
        "customer_handoffs",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column(
            "customer_id", sa.Uuid(), sa.ForeignKey("customers.id"), nullable=False
        ),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column(
            "previous_owner_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False
        ),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    """Remove customer data and history."""
    op.drop_table("customer_handoffs")
    op.drop_table("customer_follow_ups")
    op.drop_table("customer_contacts")
    op.drop_table("customers")
