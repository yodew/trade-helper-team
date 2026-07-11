from __future__ import annotations

import hashlib
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic", ".heif"}


class AttachmentError(ValueError):
    pass


@dataclass(frozen=True)
class AttachmentBundle:
    path: Path
    sha256: str
    file_count: int
    source_bytes: int
    archive_bytes: int
    files: tuple[str, ...]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_sample_zip(
    sample_dir: Path,
    out_dir: Path,
    *,
    include_all: bool = False,
    max_files: int = 200,
    max_bytes: int = 20 * 1024 * 1024,
) -> AttachmentBundle:
    root = sample_dir.expanduser().resolve(strict=True)
    if not root.is_dir():
        raise AttachmentError(f"Sample path is not a directory: {sample_dir}")
    files: list[tuple[Path, Path, int]] = []
    total = 0
    for candidate in sorted(sample_dir.expanduser().rglob("*")):
        if candidate.name.startswith("."):
            continue
        if candidate.is_symlink():
            raise AttachmentError(f"Symbolic links are not allowed in sample directories: {candidate}")
        if not candidate.is_file():
            continue
        resolved = candidate.resolve(strict=True)
        try:
            relative = resolved.relative_to(root)
        except ValueError as exc:
            raise AttachmentError(f"Sample file resolves outside the selected directory: {candidate}") from exc
        if not include_all and resolved.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        size = resolved.stat().st_size
        total += size
        files.append((resolved, relative, size))
        if len(files) > max_files:
            raise AttachmentError(f"Sample directory exceeds the {max_files}-file limit.")
        if total > max_bytes:
            raise AttachmentError(f"Sample files exceed the {max_bytes}-byte attachment limit.")
    if not files:
        raise AttachmentError(f"No eligible sample files found in: {sample_dir}")
    out_dir = out_dir.expanduser().resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    archive = out_dir / f"{root.name}-samples-{timestamp}.zip"
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path, relative, _ in files:
            bundle.write(path, relative.as_posix())
    archive_size = archive.stat().st_size
    if archive_size > max_bytes:
        archive.unlink(missing_ok=True)
        raise AttachmentError(f"ZIP archive exceeds the {max_bytes}-byte attachment limit.")
    return AttachmentBundle(
        path=archive,
        sha256=sha256_file(archive),
        file_count=len(files),
        source_bytes=total,
        archive_bytes=archive_size,
        files=tuple(relative.as_posix() for _, relative, _ in files),
    )
