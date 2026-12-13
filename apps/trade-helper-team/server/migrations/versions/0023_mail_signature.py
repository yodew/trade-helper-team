"""Store an optional plain-text signature on each mailbox."""

import sqlalchemy as sa
from alembic import op

revision = "0023_mail_signature"
down_revision = "0022_delivery_controls"


def upgrade() -> None:
    op.add_column("mailboxes", sa.Column("signature", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    op.drop_column("mailboxes", "signature")
