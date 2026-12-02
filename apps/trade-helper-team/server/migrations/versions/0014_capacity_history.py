"""Store daily capacity measurements and successful backup events."""

from typing import Final

import sqlalchemy as sa
from alembic import op

revision: Final = "0014_capacity_history"
down_revision: Final = "0013_historical_customers"


def upgrade() -> None:
    """Install capacity history and backup operation markers."""
    op.create_table(
        "capacity_history",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("data_bytes", sa.BigInteger(), nullable=False),
        sa.Column("data_free", sa.BigInteger(), nullable=False),
        sa.Column("backup_bytes", sa.BigInteger()),
        sa.Column("backup_free", sa.BigInteger()),
        sa.Column(
            "sampled_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_table(
        "backup_events",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column("snapshot", sa.String(200), nullable=False),
        sa.Column(
            "completed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    """Remove capacity history and backup operation markers."""
    op.drop_table("backup_events")
    op.drop_table("capacity_history")
