"""Add administrator setup, account sessions and account audit records."""

from typing import Final

import sqlalchemy as sa
from alembic import op

revision: Final = "0002_account_access"
down_revision: Final = "0001_accounts"


def upgrade() -> None:
    """Create persistent account access state."""
    setup = op.create_table(
        "admin_setup",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("token_hash", sa.String(64)),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("completed", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.CheckConstraint("id = 1", name="admin_setup_singleton"),
    )
    op.bulk_insert(setup, [{"id": 1}])
    op.create_table(
        "account_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("csrf_hash", sa.String(64), nullable=False),
        sa.Column(
            "account_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("account_sessions_account_id", "account_sessions", ["account_id"])
    op.create_table(
        "account_audit",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column(
            "account_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False
        ),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    """Remove account access state."""
    op.drop_table("account_audit")
    op.drop_table("account_sessions")
    op.drop_table("admin_setup")
