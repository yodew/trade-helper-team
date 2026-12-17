"""Render private previews without passing untrusted PDF or image bytes to the page."""

import base64
import hashlib
import json
import math
import resource
import subprocess
import sys
from contextlib import closing
from io import BytesIO
from pathlib import Path
from threading import BoundedSemaphore

SLOTS = BoundedSemaphore(2)
MAX_BYTES = 20 * 1024 * 1024
MAX_EDGE = 1660
THUMB_EDGE = 128
IMAGE_TYPES = {
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".webp": "WEBP",
    ".gif": "GIF",
}


def preview(
    path: Path, name: str, page: int, *, thumbnail: bool = False,
    expected_sha256: str | None = None,
) -> dict:
    suffix = Path(name).suffix.lower()
    if (
        suffix not in (*IMAGE_TYPES, ".pdf", ".txt", ".csv")
        or (thumbnail and (page != 1 or suffix in {".txt", ".csv"}))
        or path.stat().st_size > MAX_BYTES
    ):
        raise ValueError("Unsupported preview")
    with path.open("rb") as stream:
        if expected_sha256 is not None:
            if hashlib.file_digest(stream, "sha256").hexdigest() != expected_sha256:
                raise ValueError("Attachment does not match delivery snapshot")
            stream.seek(0)
        if suffix in {".txt", ".csv"}:
            data = stream.read(256 * 1024 + 1)
            if page != 1 or b"\x00" in data or len(data) > 256 * 1024:
                raise ValueError("Cannot preview as text")
            try:
                text = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = data.decode("gb18030")
            return {"pages": 1, "text": text}
        # PDFium is not thread-safe. Limit parallel decoders and isolate parser failures.
        if not SLOTS.acquire(timeout=6):
            raise ValueError("Preview busy")
        try:
            edge = THUMB_EDGE if thumbnail else MAX_EDGE
            result = subprocess.run(
                [sys.executable, "-I", __file__, suffix, str(page), str(edge)],
                stdin=stream,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={},
                timeout=10,
                check=True,
            )
        finally:
            SLOTS.release()
    return json.loads(result.stdout)


def preview_response(
    path: Path, name: str, page: int, thumbnail: bool, *, expected_sha256: str | None = None,
):
    # Keep the decoder subprocess independent of the web framework.
    from fastapi import HTTPException, Response
    from fastapi.responses import JSONResponse

    try:
        result = preview(path, name, page, thumbnail=thumbnail, expected_sha256=expected_sha256)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise HTTPException(415, "Preview unavailable") from None
    headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
    if thumbnail:
        return Response(base64.b64decode(result["jpeg"]), media_type="image/jpeg", headers=headers)
    return JSONResponse(result, headers=headers)


def resource_preview(
    path: Path, media_type: str, page: int, thumbnail: bool, *, expected_sha256: str | None = None,
):
    # Upload signatures are checked independently of the user-supplied filename.
    suffix = {"image/jpeg": ".jpg", "image/png": ".png", "application/pdf": ".pdf"}
    return preview_response(
        path, "resource" + suffix.get(media_type, ""), page, thumbnail,
        expected_sha256=expected_sha256,
    )


def render(suffix: str, number: int, edge: int) -> dict:
    from PIL import Image, ImageOps

    def jpeg(image: Image.Image, pages: int) -> dict:
        with (
            BytesIO() as output,
            image.convert("RGBA") as rgba,
            Image.new("RGB", image.size, "white") as rgb,
        ):
            rgb.paste(rgba, mask=rgba.getchannel("A"))
            rgb.save(output, "JPEG", quality=90)
            return {
                "pages": pages,
                "jpeg": base64.b64encode(output.getvalue()).decode("ascii"),
            }

    if suffix == ".pdf":
        import pypdfium2 as pdfium

        data = sys.stdin.buffer.read(MAX_BYTES + 1)
        if not data.startswith(b"%PDF-") or len(data) > MAX_BYTES:
            raise ValueError("Unexpected document")
        with closing(pdfium.PdfDocument(data)) as document:
            if not 1 <= number <= len(document):
                raise ValueError("No such page")
            with closing(document[number - 1]) as page:
                size = page.get_size()
                if not all(
                    0 < value < 100000 and math.isfinite(value) for value in size
                ):
                    raise ValueError("Invalid page")
                with (
                    closing(page.render(scale=edge / max(size))) as bitmap,
                    bitmap.to_pil() as image,
                ):
                    return jpeg(image, len(document))
    with Image.open(sys.stdin.buffer, formats=[IMAGE_TYPES[suffix]]) as image:
        if number != 1 or image.width * image.height > 32_000_000:
            raise ValueError("Unsupported dimensions")
        image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        with ImageOps.exif_transpose(image) as oriented:
            return jpeg(oriented, 1)


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (7, 8))
    if sys.platform == "linux":
        resource.setrlimit(resource.RLIMIT_AS, (768 * 1024 * 1024, 768 * 1024 * 1024))
    print(json.dumps(render(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]))))
