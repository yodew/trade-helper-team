"""Bounded backup selection and expiring one-use restore proposals."""

from __future__ import annotations

import re
import secrets
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .database_backup import create_backup
from .database_restore import preview_restore, restore_database
from .maintenance_models import MaintenanceError, RestorePreview, RestoreRequest
from .workbench_settings import SettingsService
from .workbench_settings_models import BackupItem, BackupPage, CountItem, RestoreCompleted, RestoreConfirmation, RestoreProposal


_BACKUP_NAME = re.compile(r"customers-[0-9]{8}T[0-9]{6}Z-[a-f0-9]{32}\.sqlite")


def backup_path(service: SettingsService, backup_id: str) -> Path:
    selected = service.backups_dir / backup_id
    if not _BACKUP_NAME.fullmatch(backup_id) or selected.is_symlink() or selected.with_name(selected.name + ".sha256").is_symlink():
        raise MaintenanceError("BACKUP_SELECTION_INVALID", "请选择当前备份目录内的完整备份。")
    return selected


def _item(path: Path) -> BackupItem:
    info = path.stat()
    return BackupItem(id=path.name, created_at=datetime.fromtimestamp(info.st_mtime, timezone.utc).isoformat(), byte_count=info.st_size)


def list_backups(service: SettingsService) -> BackupPage:
    if not service.backups_dir.exists():
        return BackupPage(items=())
    paths = [path for path in service.backups_dir.glob("customers-*.sqlite") if _BACKUP_NAME.fullmatch(path.name) and not path.is_symlink() and path.with_name(path.name + ".sha256").is_file()]
    paths.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    return BackupPage(items=tuple(_item(path) for path in paths[:100]))


def make_backup(service: SettingsService) -> BackupItem:
    record = create_backup(service.record.customer_db, service.backups_dir)
    return _item(record.path)


def prepare_restore(service: SettingsService, backup_id: str) -> RestorePreview:
    return preview_restore(service.record.customer_db, backup_path(service, backup_id))


@dataclass(frozen=True, slots=True)
class PendingRestore:
    proposal: RestorePreview = field(repr=False)
    expires_at: float


class RestoreProposals:
    """Mutable capability cache used only on the single HTTP event loop."""
    def __init__(self) -> None:
        self._items: dict[str, PendingRestore] = {}

    def issue(self, preview: RestorePreview) -> RestoreProposal:
        now = time.monotonic()
        self._items = {key: item for key, item in self._items.items() if item.expires_at > now}
        if len(self._items) >= 16:
            self._items.pop(next(iter(self._items)))
        nonce = secrets.token_urlsafe(32)
        self._items[nonce] = PendingRestore(preview, now + 300)
        return RestoreProposal(backup_id=preview.backup.path.name, preview_id=nonce, current_counts=tuple(CountItem(table=item.table, rows=item.rows) for item in preview.current_counts), backup_counts=tuple(CountItem(table=item.table, rows=item.rows) for item in preview.backup.counts))

    def consume(self, confirmation: RestoreConfirmation) -> RestorePreview:
        item = self._items.pop(confirmation.preview_id, None)
        if item is None or item.expires_at <= time.monotonic() or item.proposal.backup.path.name != confirmation.backup_id:
            raise MaintenanceError("RESTORE_PROPOSAL_EXPIRED", "恢复预览已失效，请重新预览后确认。")
        return item.proposal


def confirm_restore(service: SettingsService, proposal: RestorePreview) -> RestoreCompleted:
    request = RestoreRequest(service.record.customer_db, proposal.backup.path, proposal.confirmation_token, service.backups_dir)
    result = restore_database(request)
    return RestoreCompleted(restored_backup_id=result.restored.path.name, safety_backup_id=result.safety_backup.path.name)
