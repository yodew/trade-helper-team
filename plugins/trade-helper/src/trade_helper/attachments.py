from __future__ import annotations

import hashlib
import json
import mimetypes
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic", ".heif"}


class AttachmentError(ValueError):
    pass


@dataclass(frozen=True)
class AttachmentBundle:
    manifest_path: Path
    sha256: str
    file_count: int
    source_bytes: int
    files: tuple[str, ...]
    attachments: tuple[dict[str, str | int], ...]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect_sample_attachments(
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
    for candidate in sorted(root.rglob("*")):
        relative_candidate = candidate.relative_to(root)
        if any(part.startswith(".") for part in relative_candidate.parts):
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
    attachment_items_list: list[dict[str, str | int]] = []
    used_names: set[str] = set()
    for path, relative, size in files:
        attachment_name = relative.as_posix().replace("/", "__")
        if attachment_name.casefold() in used_names:
            suffix = path.suffix
            stem = attachment_name[:-len(suffix)] if suffix else attachment_name
            counter = 2
            while f"{stem}-{counter}{suffix}".casefold() in used_names:
                counter += 1
            attachment_name = f"{stem}-{counter}{suffix}"
        used_names.add(attachment_name.casefold())
        attachment_items_list.append({
            "path": str(path),
            "name": attachment_name,
            "relative_path": relative.as_posix(),
            "sha256": sha256_file(path),
            "bytes": size,
            "content_type": mimetypes.guess_type(path.name)[0] or "application/octet-stream",
        })
    attachment_items = tuple(attachment_items_list)
    manifest = out_dir / f"{root.name}-samples-{timestamp}.json"
    manifest.write_text(json.dumps(attachment_items, ensure_ascii=False, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    return AttachmentBundle(
        manifest_path=manifest,
        sha256=sha256_file(manifest),
        file_count=len(files),
        source_bytes=total,
        files=tuple(relative.as_posix() for _, relative, _ in files),
        attachments=attachment_items,
    )


# Compatibility alias for callers migrating from the ZIP-based implementation.
create_sample_zip = collect_sample_attachments
