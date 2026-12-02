"""Persist maintenance controls and worker health."""

from typing import Final

import sqlalchemy as sa
from alembic import op

revision: Final = "0012_operations"
down_revision: Final = "0011_assistant_jobs"


def upgrade() -> None:
    """Add a durable outbound pause and per-worker heartbeat."""
    control = op.create_table(
        "operations_control",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "delivery_paused", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.CheckConstraint("id = 1", name="operations_singleton"),
    )
    op.bulk_insert(control, [{"id": 1}])
    op.create_table(
        "worker_health",
        sa.Column("name", sa.String(25), primary_key=True),
        sa.Column(
            "last_seen",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )


def downgrade() -> None:
    """Remove operations state."""
    op.drop_table("worker_health")
    op.drop_table("operations_control")
