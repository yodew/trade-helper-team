"""Create team accounts."""

from typing import Final

import sqlalchemy as sa
from alembic import op

revision: Final = "0001_accounts"
down_revision: Final = None


def upgrade() -> None:
    """Create the account table and enforce unique login names."""
    op.create_table(
        "accounts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("login_name", sa.String(100), nullable=False, unique=True),
        sa.Column("display_name", sa.String(150), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("role IN ('admin', 'employee')", name="accounts_role"),
    )


def downgrade() -> None:
    """Remove the initial account table."""
    op.drop_table("accounts")
