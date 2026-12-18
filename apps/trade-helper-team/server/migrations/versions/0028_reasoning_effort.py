"""Keep the team's optional reasoning effort and the choice submitted with each job."""

import sqlalchemy as sa
from alembic import op

revision = "0028_reasoning_effort"
down_revision = "0027_inbox_layout"


def upgrade() -> None:
    op.add_column("operations_control", sa.Column("assistant_effort", sa.String(32)))
    op.add_column("assistant_jobs", sa.Column("requested_effort", sa.String(32)))


def downgrade() -> None:
    op.drop_column("assistant_jobs", "requested_effort")
    op.drop_column("operations_control", "assistant_effort")
