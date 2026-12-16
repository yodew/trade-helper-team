"""Join the two release histories and expose earlier delivery evidence."""

from alembic import op

revision = "0025_merge_mail_history"
down_revision = ("0024_operational_samples", "0022_mail_reconciliation")


def upgrade() -> None:
    """Keep the original audit rows and preserve any existing delivery verdict."""
    op.execute("""
        INSERT INTO mail_reconciliations
            (delivery_id, actor_id, accepted, evidence, created_at)
        SELECT delivery_id, actor_id, outcome = 'accepted',
               concat_ws(' · ', evidence_kind, evidence_reference, original_reason),
               reconciled_at
        FROM mail_delivery_reconciliations
        ON CONFLICT (delivery_id) DO NOTHING
    """)


def downgrade() -> None:
    """Both parent schemas own their evidence. Splitting the heads retains all rows."""
