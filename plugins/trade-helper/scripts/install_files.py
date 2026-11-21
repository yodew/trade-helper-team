"""Atomic installer writes and reversible registration snapshots."""

from __future__ import annotations

import filecmp
import os
import shutil
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from uuid import uuid4


def atomic_write(path: Path, content: bytes) -> None:
    """Replace a file only after its complete contents reach disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    staged = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        staged.chmod(mode)
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def backup_file(path: Path) -> Path | None:
    """Retain a uniquely named, private copy before changing configuration."""
    if not path.exists():
        return None
    backup = path.with_name(f"{path.name}.trade-helper-backup-{uuid4().hex}")
    atomic_write(backup, path.read_bytes())
    return backup


def same_tree(source: Path, target: Path) -> bool:
    if not target.is_dir() or target.is_symlink():
        return False
    comparison = filecmp.dircmp(source, target)
    if comparison.left_only or comparison.right_only or comparison.funny_files:
        return False
    _, different, errors = filecmp.cmpfiles(source, target, comparison.common_files, shallow=False)
    return not different and not errors and all(
        same_tree(source / name, target / name) for name in comparison.common_dirs
    )


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def install_skills(source_root: Path, destination: Path, *, missing_only: bool = False) -> None:
    """Stage each skill before swapping it into the client directory."""
    destination.mkdir(parents=True, exist_ok=True)
    for source in source_root.iterdir():
        if not source.is_dir() or not (source / "SKILL.md").is_file():
            continue
        target = destination / source.name
        if missing_only and target.exists():
            for item in source.rglob("*"):
                if not item.is_file() or "__pycache__" in item.parts:
                    continue
                copy = target / item.relative_to(source)
                if copy.exists():
                    continue
                if target.is_symlink() or any(parent.is_symlink() for parent in copy.parents if parent != destination and destination in parent.parents):
                    raise OSError("Skill repair cannot follow symbolic links.")
                atomic_write(copy, item.read_bytes())
            continue
        if same_tree(source, target):
            continue
        staged = destination / f".{source.name}.staging-{uuid4().hex}"
        backup = destination / f"{source.name}.trade-helper-backup-{uuid4().hex}"
        moved = False
        try:
            shutil.copytree(source, staged)
            if target.exists() or target.is_symlink():
                target.rename(backup)
                moved = True
            try:
                staged.rename(target)
            except OSError:
                if moved:
                    backup.rename(target)
                raise
        finally:
            _remove(staged)


@contextmanager
def registration_transaction(paths: tuple[Path, ...]) -> Iterator[None]:
    """Serialize installer registrations before taking rollback snapshots."""
    if not paths:
        yield
        return
    home = Path(os.getenv("TRADE_HELPER_HOME", "~/.trade-helper")).expanduser()
    home.mkdir(parents=True, exist_ok=True)
    with exclusive_file_lock(home / "registration.lock"), _registration_snapshot(paths):
        yield


@contextmanager
def exclusive_file_lock(path: Path) -> Iterator[None]:
    """Acquire the nonblocking installer/runtime gate without external dependencies."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock:
        lock.seek(0, os.SEEK_END)
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        if os.name == "nt":
            import msvcrt

            try:
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise InstallationBusyError() from exc
        else:
            import fcntl

            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise InstallationBusyError() from exc
        try:
            yield
        finally:
            if os.name == "nt":
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


@contextmanager
def _registration_snapshot(paths: tuple[Path, ...]) -> Iterator[None]:
    """Restore registrations on failure, retaining snapshots if recovery fails."""
    root = Path(tempfile.mkdtemp(prefix="trade-helper-registration-"))
    originals: list[tuple[Path, Path | None]] = []
    absent_parents: set[Path] = set()
    retain = False
    try:
        for index, path in enumerate(dict.fromkeys(paths)):
            parent = path.parent
            while not parent.exists():
                absent_parents.add(parent)
                parent = parent.parent
            saved = root / str(index)
            if path.is_symlink():
                saved.symlink_to(os.readlink(path), target_is_directory=path.is_dir())
            elif path.is_dir():
                shutil.copytree(path, saved, symlinks=True)
            elif path.exists():
                shutil.copy2(path, saved)
            else:
                originals.append((path, None))
                continue
            originals.append((path, saved))
        committed = False
        try:
            yield
            committed = True
        finally:
            if not committed:
                failures: list[OSError] = []
                for path, saved in reversed(originals):
                    try:
                        if saved is None:
                            _remove(path)
                        elif saved.is_symlink():
                            _remove(path)
                            path.symlink_to(os.readlink(saved), target_is_directory=saved.is_dir())
                        elif saved.is_dir():
                            _remove(path)
                            shutil.copytree(saved, path, symlinks=True)
                        elif not path.is_file() or path.read_bytes() != saved.read_bytes():
                            atomic_write(path, saved.read_bytes())
                            shutil.copystat(saved, path)
                    except OSError as exc:
                        failures.append(exc)
                for path in sorted(absent_parents, key=lambda item: len(item.parts), reverse=True):
                    if path.is_dir() and not any(path.iterdir()):
                        path.rmdir()
                if failures:
                    retain = True
                    recovery = root / "recovery.txt"
                    recovery.write_text("\n".join(f"{saved.name if saved else '-'}\t{path}" for path, saved in originals), encoding="utf-8")
                    recovery.chmod(0o600)
                    raise RegistrationRestoreError(root, len(failures)) from failures[0]
    finally:
        if not retain:
            shutil.rmtree(root)


class RegistrationRestoreError(OSError):
    """A registration snapshot could not be restored automatically."""

    def __init__(self, recovery_path: Path, failed_paths: int) -> None:
        self.recovery_path = recovery_path
        self.failed_paths = failed_paths
        super().__init__(f"无法自动恢复 {failed_paths} 项客户端配置；原始快照保留于 {recovery_path}，请按 recovery.txt 恢复。")


class InstallationBusyError(OSError):
    """Another installer owns the registration transaction."""

    def __init__(self) -> None:
        super().__init__("另一个安装进程正在修改客户端配置，请等待完成后重试。")
