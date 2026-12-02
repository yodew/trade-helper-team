"""Persist assistant jobs and reviewed lead candidates."""

from typing import Final

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: Final = "0011_assistant_jobs"
down_revision: Final = "0010_mail_reschedule"


def upgrade() -> None:
    """Create durable assistant job and candidate tables."""
    op.create_table(
        "assistant_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "account_id", sa.Uuid(), sa.ForeignKey("accounts.id"), nullable=False
        ),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("payload", JSONB(), nullable=False),
        sa.Column("result", JSONB()),
        sa.Column("thread_id", sa.Text()),
        sa.Column("turn_id", sa.Text()),
        sa.Column("reason", sa.String(100)),
        sa.Column("prompt_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("kind IN ('mail','leads')", name="assistant_jobs_kind"),
        sa.CheckConstraint(
            "status IN ('queued','running','succeeded','failed','cancelled')",
            name="assistant_jobs_status",
        ),
    )
    op.create_index(
        "assistant_jobs_queue_idx", "assistant_jobs", ["status", "created_at"]
    )
    op.create_table(
        "lead_candidates",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "job_id", sa.Uuid(), sa.ForeignKey("assistant_jobs.id"), nullable=False
        ),
        sa.Column("company_key", sa.String(500), nullable=False),
        sa.Column("market_key", sa.String(200), nullable=False),
        sa.Column("details", JSONB(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="review"),
        sa.Column("customer_id", sa.Uuid(), sa.ForeignKey("customers.id")),
        sa.Column("assigned_by", sa.Uuid(), sa.ForeignKey("accounts.id")),
        sa.Column("assigned_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "job_id",
            "company_key",
            "market_key",
            name="candidate_job_normalized_company",
        ),
        sa.CheckConstraint(
            "status IN ('review','ready','assigned','excluded')",
            name="lead_candidates_status",
        ),
    )


def downgrade() -> None:
    """Remove assistant jobs and candidate data."""
    op.drop_table("lead_candidates")
    op.drop_table("assistant_jobs")
