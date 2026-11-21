#!/usr/bin/env python3
"""Build a deterministic, allowlisted Trade Helper release without Git or Node."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import TypedDict
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from release_payload import PayloadFile, ReleaseInputError, collect_payload, release_version
from release_schema import schema_declaration


class BuildResult(TypedDict):
    status: str
    version: str
    archive: str
    sha256: str
    file_count: int


def build_release(root: Path, destination: Path) -> BuildResult:
    payload = collect_payload(root)
    version = release_version(payload)
    files = [{"path": item.path, "sha256": hashlib.sha256(item.content).hexdigest(), "bytes": len(item.content)} for item in payload]
    manifest = {
        "format_version": 1, "version": version,
        "database_compatibility": schema_declaration(payload),
        "files": files,
    }
    metadata = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    entries = (*payload, PayloadFile("release-manifest.json", metadata, False))
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / f"trade-helper-{version}.zip"
    descriptor, temporary = tempfile.mkstemp(prefix=".release-", suffix=".zip", dir=destination)
    staged = Path(temporary)
    os.close(descriptor)
    try:
        with ZipFile(staged, "w", compression=ZIP_DEFLATED, compresslevel=9) as package:
            for item in sorted(entries, key=lambda entry: entry.path):
                info = ZipInfo(item.path, date_time=(1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = (0o100755 if item.executable else 0o100644) << 16
                info.compress_type = ZIP_DEFLATED
                package.writestr(info, item.content)
        digest = hashlib.sha256(staged.read_bytes()).hexdigest()
        os.replace(staged, archive)
    finally:
        staged.unlink(missing_ok=True)
    (destination / f"{archive.name}.sha256").write_text(f"{digest}  {archive.name}\n", encoding="utf-8")
    return {"status": "built", "version": version, "archive": str(archive.resolve()), "sha256": digest, "file_count": len(entries)}


def main() -> int:
    parser = argparse.ArgumentParser(description="构建可重复、排除私有数据的外贸助手发布包")
    parser.add_argument("--output-dir", type=Path, default=Path("dist"))
    args = parser.parse_args()
    try:
        result = build_release(Path(__file__).resolve().parents[3], args.output_dir)
    except (ReleaseInputError, OSError, ValueError, SyntaxError) as exc:
        print(json.dumps({"status": "failed", "code": "RELEASE_INPUT_INVALID", "message": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
