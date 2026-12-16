"""Local and mounted backups share the same non-overlapping directory rules."""

from pathlib import Path

import pytest

from trade_helper_team.backup import BackupError, DUMP, MANIFEST, snapshot_path


def test_snapshot_on_same_volume_preserves_existing_backups(tmp_path: Path) -> None:
    resources = tmp_path / "team" / "resources"
    resources.mkdir(parents=True)
    backups = tmp_path / "backups"
    backups.mkdir()
    assert resources.stat().st_dev == backups.stat().st_dev
    destination = backups / "before-upgrade"
    assert snapshot_path(destination, resources) == destination.resolve()

    destination.mkdir()
    with pytest.raises(BackupError):
        snapshot_path(destination, resources)
    (destination / DUMP).write_bytes(b"existing dump")
    (destination / MANIFEST).write_text("{}")
    (destination / "resources").mkdir()
    with pytest.raises(BackupError, match="nest"):
        snapshot_path(destination / "resources" / "another", resources)
    assert (destination / DUMP).read_bytes() == b"existing dump"


def test_snapshot_rejects_live_data_and_aliases(tmp_path: Path) -> None:
    data = tmp_path / "team"
    resources = data / "resources"
    resources.mkdir(parents=True)
    (data / "postgres").mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(data / "postgres", target_is_directory=True)
    for parent in (tmp_path, data, resources, data / "postgres", alias):
        with pytest.raises(BackupError, match="outside"):
            snapshot_path(parent / "snapshot", resources)

    dangling = tmp_path / "old-link"
    dangling.symlink_to(tmp_path / "missing")
    with pytest.raises(BackupError):
        snapshot_path(dangling, resources)
    with pytest.raises(BackupError):
        snapshot_path(tmp_path / "unmounted" / "snapshot", resources)
