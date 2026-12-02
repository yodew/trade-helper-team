"""Add editable descriptions to public and private resources."""

from typing import Final

import sqlalchemy as sa
from alembic import op

revision: Final = "0019_resource_description"
down_revision: Final = "0018_follow_up_events"


def upgrade() -> None:
    op.add_column(
        "resources", sa.Column("description", sa.String(1000), nullable=False, server_default="")
    )


def downgrade() -> None:
    op.drop_column("resources", "description")
