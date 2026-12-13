"""Record bounded operational samples for the administrator dashboard."""

import sqlalchemy as sa
from alembic import op

revision = "0024_operational_samples"
down_revision = "0023_mail_signature"


def upgrade() -> None:
    for name in ("temporary_bytes", "log_bytes", "snapshot_bytes"):
        op.add_column("capacity_history", sa.Column(name, sa.BigInteger()))
    op.add_column("operations_control", sa.Column("memory_pressure_since", sa.DateTime(timezone=True)))
    op.add_column("operations_control", sa.Column("memory_sample_at", sa.DateTime(timezone=True)))
    op.create_table(
        "employee_resource_daily",
        sa.Column("account_id", sa.Uuid(), sa.ForeignKey("accounts.id"), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("employee_resource_daily")
    op.drop_column("operations_control", "memory_sample_at")
    op.drop_column("operations_control", "memory_pressure_since")
    for name in ("snapshot_bytes", "log_bytes", "temporary_bytes"):
        op.drop_column("capacity_history", name)
