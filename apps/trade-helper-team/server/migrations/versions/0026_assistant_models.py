"""Persist the team model choice and the model selected for each assistant job."""

import sqlalchemy as sa
from alembic import op

revision = "0026_assistant_models"
down_revision = "0025_merge_mail_history"


def upgrade() -> None:
    op.add_column("operations_control", sa.Column("assistant_model", sa.String(128)))
    op.add_column("assistant_jobs", sa.Column("requested_model", sa.String(128)))
    op.add_column("assistant_jobs", sa.Column("actual_model", sa.String(128)))


def downgrade() -> None:
    op.drop_column("assistant_jobs", "actual_model")
    op.drop_column("assistant_jobs", "requested_model")
    op.drop_column("operations_control", "assistant_model")
