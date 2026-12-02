"""Add searchable tags and recover labels retained by legacy imports."""

import unicodedata
from typing import Final

import sqlalchemy as sa
from alembic import op

revision: Final = "0020_customer_tags"
down_revision: Final = "0019_resource_description"


def upgrade() -> None:
    op.create_table(
        "customer_tags",
        sa.Column("customer_id", sa.Uuid(), sa.ForeignKey("customers.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("tag_key", sa.String(120), primary_key=True),
        sa.Column("label", sa.String(40), nullable=False),
    )
    op.create_index("customer_tags_search_idx", "customer_tags", ["tag_key", "customer_id"])
    connection = op.get_bind()
    rows = connection.execute(sa.text("""
        SELECT customer_id, original->'tags' AS tags FROM legacy_customer_imports ORDER BY id
    """)).mappings()
    for row in rows:
        if not isinstance(row["tags"], list):
            continue
        labels: dict[str, str] = {}
        for value in row["tags"]:
            if isinstance(value, str):
                label = unicodedata.normalize("NFKC", value).strip()
                if 1 <= len(label) <= 40 and not any(ch == ";" or ord(ch) < 32 or ord(ch) == 127 for ch in label):
                    labels.setdefault(label.casefold(), label)
        if labels:
            connection.execute(
                sa.text("INSERT INTO customer_tags(customer_id,tag_key,label) VALUES (:id,:key,:label) ON CONFLICT DO NOTHING"),
                [{"id": row["customer_id"], "key": key, "label": label}
                 for key, label in list(labels.items())[:20]],
            )


def downgrade() -> None:
    op.drop_table("customer_tags")
