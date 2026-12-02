"""Local maintenance commands to freeze or explicitly resume outbound delivery."""

import sys
from typing import Literal, assert_never

from sqlalchemy import text

from .database import database

Action = Literal["pause", "resume", "after-restore"]


def apply(action: Action) -> None:
    """Restore older queue history without replaying possibly delivered mail."""
    with database().begin() as connection:
        connection.execute(
            text(
                "UPDATE operations_control SET delivery_paused=:paused WHERE id=1 RETURNING id"
            ),
            {"paused": action != "resume"},
        ).scalar_one()
        match action:
            case "after-restore":
                connection.execute(
                    text("""
                    UPDATE mail_deliveries
                    SET status='uncertain',reason='restored_backup',finished_at=now()
                    WHERE status IN ('queued','sending','frozen')
                """)
                )
                connection.execute(
                    text("""
                    UPDATE mail_batches SET expires_at=now() WHERE confirmed_at IS NULL
                """)
                )
                connection.execute(
                    text("""
                    UPDATE assistant_jobs SET status='cancelled',reason='restored_backup',payload='{}'::jsonb
                    WHERE status IN ('queued','running')
                """)
                )
            case "pause" | "resume":
                return
            case unreachable:
                assert_never(unreachable)


def main() -> int:
    """Apply an explicit maintenance command on the deployment host."""
    match sys.argv[1:]:
        case ["status"]:
            with database().connect() as connection:
                paused = connection.execute(
                    text("SELECT delivery_paused FROM operations_control WHERE id=1")
                ).scalar_one()
            sys.stdout.write("paused\n" if paused else "running\n")
        case ["pause"]:
            apply("pause")
        case ["resume"]:
            apply("resume")
        case ["after-restore"]:
            apply("after-restore")
        case _:
            sys.stderr.write(
                "Usage: python -m trade_helper_team.queue_control pause|resume|status|after-restore\n"
            )
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
