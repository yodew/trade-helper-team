"""Keep bounded assistant activity and signal committed progress to live readers."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0029_job_activity"
down_revision = "0028_reasoning_effort"


def upgrade() -> None:
    op.add_column("assistant_jobs", sa.Column("activity", JSONB(), nullable=False, server_default="{}"))
    # Cover every terminal path, including cancellation, recovery after a crash and
    # a draft version conflict. Notifications never carry email content.
    op.execute("""
        CREATE FUNCTION assistant_progress_changed() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.status <> OLD.status THEN
                IF NEW.status = 'queued' THEN
                    NEW.activity := jsonb_build_object('queued_at', now());
                ELSIF NEW.status = 'running' THEN
                    NEW.activity := NEW.activity || jsonb_build_object('started_at', now());
                ELSE
                    NEW.activity := (NEW.activity - 'preview') || jsonb_build_object('finished_at', now());
                END IF;
            END IF;
            PERFORM pg_notify('assistant_' || replace(NEW.id::text, '-', ''), '');
            RETURN NEW;
        END
        $$
    """)
    op.execute("""
        CREATE TRIGGER assistant_progress_changed BEFORE UPDATE OF status, activity ON assistant_jobs
        FOR EACH ROW WHEN (NEW.kind IN ('leads', 'mail'))
        EXECUTE FUNCTION assistant_progress_changed()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER assistant_progress_changed ON assistant_jobs")
    op.execute("DROP FUNCTION assistant_progress_changed()")
    op.drop_column("assistant_jobs", "activity")
