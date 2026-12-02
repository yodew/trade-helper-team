"""Create stored resources and public resource audit records."""

from typing import Final

import sqlalchemy as sa
from alembic import op

revision: Final = "0004_resources"
down_revision: Final = "0003_employee_password_reset"


def upgrade() -> None:
    """Install resource metadata and enforce visibility and owner consistency."""
    op.create_table(
        "resources",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("visibility", sa.String(8), nullable=False),
        sa.Column("owner_id", sa.Uuid(), sa.ForeignKey("accounts.id")),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("category", sa.String(80), nullable=False),
        sa.Column("media_type", sa.String(30), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.CheckConstraint(
            "(visibility = 'public' AND owner_id IS NULL) OR "
            "(visibility = 'private' AND owner_id IS NOT NULL)",
            name="resources_visibility_owner",
        ),
        sa.CheckConstraint("size_bytes > 0", name="resources_size"),
    )
    op.create_index(
        "resources_visibility_owner_idx", "resources", ["visibility", "owner_id"]
    )
    op.create_table(
        "resource_audit",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column(
            "resource_id", sa.Uuid(), sa.ForeignKey("resources.id"), nullable=False
        ),
        sa.Column("action", sa.String(16), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Remove resource metadata and audit tables."""
    op.drop_table("resource_audit")
    op.drop_table("resources")
