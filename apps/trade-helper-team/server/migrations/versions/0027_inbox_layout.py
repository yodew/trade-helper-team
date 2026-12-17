"""Add an optional inert display version without replacing stored plain text."""

import sqlalchemy as sa
from alembic import op

revision = "0027_inbox_layout"
down_revision = "0026_assistant_models"


def upgrade() -> None:
    op.add_column("inbox_messages", sa.Column("formatted_body", sa.Text()))


def downgrade() -> None:
    op.drop_column("inbox_messages", "formatted_body")
