"""Store single-use employee password reset credentials."""

from typing import Final

import sqlalchemy as sa
from alembic import op

revision: Final = "0003_employee_password_reset"
down_revision: Final = "0002_account_access"


def upgrade() -> None:
    """Add the reset token digest and its expiry."""
    op.add_column("accounts", sa.Column("reset_token_hash", sa.String(64), unique=True))
    op.add_column("accounts", sa.Column("reset_expires_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    """Remove pending reset credentials."""
    op.drop_column("accounts", "reset_expires_at")
    op.drop_column("accounts", "reset_token_hash")
