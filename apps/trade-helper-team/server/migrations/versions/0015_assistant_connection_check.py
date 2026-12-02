"""Permit administrator App Server connectivity checks."""

from typing import Final

from alembic import op

revision: Final = "0015_assistant_connection_check"
down_revision: Final = "0014_capacity_history"


def upgrade() -> None:
    """Admit a non-business assistant job type."""
    op.drop_constraint("assistant_jobs_kind", "assistant_jobs", type_="check")
    op.create_check_constraint(
        "assistant_jobs_kind",
        "assistant_jobs",
        "kind IN ('mail','leads','connection_check')",
    )


def downgrade() -> None:
    """Remove connectivity checks before restoring the old constraint."""
    op.execute("DELETE FROM assistant_jobs WHERE kind='connection_check'")
    op.drop_constraint("assistant_jobs_kind", "assistant_jobs", type_="check")
    op.create_check_constraint(
        "assistant_jobs_kind", "assistant_jobs", "kind IN ('mail','leads')"
    )
