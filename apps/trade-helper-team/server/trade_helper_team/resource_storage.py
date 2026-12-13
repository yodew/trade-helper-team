"""Store immutable resource files outside the web root."""

import errno
import hashlib
import os
from pathlib import Path
from typing import Final, Literal
from uuid import UUID

import anyio
from fastapi import HTTPException, Request

MAX_SIZE: Final = 20 * 1024 * 1024
MediaType = Literal["image/jpeg", "image/png", "application/pdf"]


def resource_path(resource_id: UUID) -> Path:
    """Derive a storage path using only an application-issued UUID."""
    return Path(os.environ["TRADE_HELPER_RESOURCE_DIR"]).resolve() / resource_id.hex


def identify(header: bytes) -> MediaType:
    """Recognize supported file signatures."""
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith(b"%PDF-"):
        return "application/pdf"
    raise HTTPException(415, "Upload a PNG, JPEG or PDF file")


async def store_upload(request: Request, path: Path) -> tuple[MediaType, int, str]:
    """Stream a bounded upload while computing its immutable content digest."""
    size = 0
    signature = b""
    digest = hashlib.sha256()
    temp_path = anyio.Path(path.with_suffix(".upload"))
    try:
        await anyio.Path(path.parent).mkdir(mode=0o700, parents=True, exist_ok=True)
        async with await anyio.open_file(temp_path, "xb") as stream:
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_SIZE:
                    raise HTTPException(413, "Resource exceeds 20 MiB")
                signature += chunk[: max(0, 8 - len(signature))]
                digest.update(chunk)
                await stream.write(chunk)
        media_type = identify(signature)
        await temp_path.rename(path)
    except OSError as error:
        if error.errno in (errno.ENOSPC, errno.EDQUOT):
            raise HTTPException(507, "Resource storage is full") from None
        raise
    finally:
        with anyio.CancelScope(shield=True):
            await temp_path.unlink(missing_ok=True)
    return media_type, size, digest.hexdigest()
