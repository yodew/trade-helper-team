"""Separate lead review from customer assignment."""

from typing import Final

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: Final = "0016_lead_review"
down_revision: Final = "0015_assistant_connection_check"


def upgrade() -> None:
    op.add_column("assistant_jobs", sa.Column("lead_criteria", JSONB()))
    op.execute("""
        UPDATE assistant_jobs SET lead_criteria=payload
        WHERE kind='leads' AND payload ?& ARRAY['product','market','customer_type']
    """)
    op.create_index(
        "assistant_jobs_lead_history_idx",
        "assistant_jobs",
        ["account_id", "created_at", "id"],
        postgresql_where=sa.text("kind='leads'"),
    )
    op.alter_column("customers", "owner_id", nullable=True)
    op.alter_column("customer_handoffs", "previous_owner_id", nullable=True)
    op.drop_constraint("lead_candidates_status", "lead_candidates", type_="check")
    op.execute("""
        UPDATE lead_candidates SET status=CASE WHEN status='assigned' THEN 'recorded' ELSE 'unreviewed' END
    """)
    op.alter_column("lead_candidates", "status", server_default="unreviewed")
    op.alter_column("lead_candidates", "assigned_by", new_column_name="reviewed_by")
    op.alter_column("lead_candidates", "assigned_at", new_column_name="reviewed_at")
    op.create_check_constraint(
        "lead_candidates_status",
        "lead_candidates",
        "status IN ('unreviewed','recorded','exists','failed')",
    )


def downgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM customers WHERE owner_id IS NULL)
                OR EXISTS (SELECT 1 FROM customer_handoffs WHERE previous_owner_id IS NULL)
            THEN
                RAISE EXCEPTION 'The previous schema cannot represent unassigned customers or first assignments';
            END IF;
        END $$
    """)
    op.drop_constraint("lead_candidates_status", "lead_candidates", type_="check")
    op.execute("""
        UPDATE lead_candidates SET status=CASE WHEN status='recorded' THEN 'assigned' ELSE 'review' END
    """)
    op.alter_column("lead_candidates", "status", server_default="review")
    op.alter_column("lead_candidates", "reviewed_by", new_column_name="assigned_by")
    op.alter_column("lead_candidates", "reviewed_at", new_column_name="assigned_at")
    op.create_check_constraint(
        "lead_candidates_status",
        "lead_candidates",
        "status IN ('review','ready','assigned','excluded')",
    )
    op.alter_column("customer_handoffs", "previous_owner_id", nullable=False)
    op.alter_column("customers", "owner_id", nullable=False)
    op.drop_index("assistant_jobs_lead_history_idx", table_name="assistant_jobs")
    op.drop_column("assistant_jobs", "lead_criteria")
