"""Link successful deliveries to customer follow-up history."""

from typing import Final

import sqlalchemy as sa
from alembic import op

revision: Final = "0017_mail_follow_ups"
down_revision: Final = "0016_lead_review"


def upgrade() -> None:
    op.add_column("customer_follow_ups", sa.Column("mail_delivery_id", sa.Uuid()))
    op.create_foreign_key(
        "customer_follow_ups_mail_delivery_fk", "customer_follow_ups", "mail_deliveries",
        ["mail_delivery_id"], ["id"],
    )
    op.create_unique_constraint(
        "customer_follow_ups_mail_delivery_key", "customer_follow_ups", ["mail_delivery_id"],
    )
    op.execute("""
        INSERT INTO customer_follow_ups(id,customer_id,actor_id,body,created_at,mail_delivery_id)
        SELECT gen_random_uuid(),d.customer_id,b.account_id,'已发送邮件至 ' || d.recipient,
            d.finished_at,d.id
        FROM mail_deliveries AS d JOIN mail_batches AS b ON b.id=d.batch_id
        WHERE d.status='sent' AND d.finished_at IS NOT NULL
        ON CONFLICT (mail_delivery_id) DO NOTHING
    """)


def downgrade() -> None:
    op.execute("DELETE FROM customer_follow_ups WHERE mail_delivery_id IS NOT NULL")
    op.drop_constraint("customer_follow_ups_mail_delivery_key", "customer_follow_ups", type_="unique")
    op.drop_constraint("customer_follow_ups_mail_delivery_fk", "customer_follow_ups", type_="foreignkey")
    op.drop_column("customer_follow_ups", "mail_delivery_id")
