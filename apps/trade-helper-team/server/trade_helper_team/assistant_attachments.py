"""Turn selected resource snapshots into bounded Codex image and text inputs."""

import base64
import hashlib
import json
import math
from contextlib import closing
from io import BytesIO
from typing import Final, Literal
from uuid import UUID

import pypdfium2 as pdfium
from fastapi import HTTPException
from PIL import Image, ImageOps

from .database import database
from .mail_models import AttachmentSnapshot
from .mail_queue import attachments_for
from .resource_storage import resource_path

MAX_IMAGE_EDGE: Final = 1600
MAX_IMAGE_PIXELS: Final = 40_000_000
MAX_PDF_PAGES: Final = 8
MAX_IMAGES: Final = 24
MAX_ENCODED_BYTES: Final = 8 * 1024 * 1024
AttachmentFailure = Literal["attachment_unavailable", "attachment_unreadable", "attachment_limit"]
TurnInput = dict[str, str]


class MailAttachment(AttachmentSnapshot):
    """Resource snapshot plus its description at generation time."""

    description: str


class AttachmentInputError(Exception):
    """An attachment could not safely be included in the turn."""

    def __init__(self, reason: AttachmentFailure) -> None:
        super().__init__(reason)
        self.reason = reason


def image_input(image: Image.Image) -> TurnInput:
    """Make a metadata-free image for the model without changing the original file."""
    with ImageOps.exif_transpose(image) as oriented, BytesIO() as out:
        oriented.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE), Image.Resampling.LANCZOS)
        with oriented.convert("RGBA") as rgba, Image.new("RGB", oriented.size, "white") as flattened:
            flattened.paste(rgba, mask=rgba.getchannel("A"))
            flattened.save(out, "JPEG", quality=88)
        url = "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode("ascii")
    return {"type": "image", "url": url}


def pdf_pages(data: bytes) -> list[TurnInput]:
    """Pair extracted page text with a render, including scanned pages."""
    result: list[TurnInput] = []
    with closing(pdfium.PdfDocument(data)) as document:
        if len(document) == 0:
            raise AttachmentInputError("attachment_unreadable")
        if len(document) > MAX_PDF_PAGES:
            raise AttachmentInputError("attachment_limit")
        for index in range(len(document)):
            with closing(document[index]) as page, closing(page.get_textpage()) as textpage:
                width, height = page.get_size()
                if min(width, height) <= 0 or not (math.isfinite(width) and math.isfinite(height)):
                    raise AttachmentInputError("attachment_unreadable")
                page_text = textpage.get_text_range(0, min(textpage.count_chars(), 2500))
                result.append({
                    "type": "text",
                    "text": json.dumps({"page": index + 1, "extracted_text": page_text}, ensure_ascii=False),
                })
                with closing(page.render(scale=MAX_IMAGE_EDGE / max(width, height))) as bitmap:
                    with bitmap.to_pil() as image:
                        result.append(image_input(image))
    return result


def attachment_inputs(account_id: UUID, selected: tuple[MailAttachment, ...]) -> list[TurnInput]:
    """Read only selected, still authorized bytes and keep each input paired with its description."""
    if not selected:
        return []
    try:
        with database().connect() as connection:
            current = attachments_for(connection, account_id, tuple(item.id for item in selected))
    except HTTPException:
        raise AttachmentInputError("attachment_unavailable") from None
    if [(item.id, item.sha256, item.size_bytes, item.media_type) for item in current] != [
        (item.id, item.sha256, item.size_bytes, item.media_type) for item in selected
    ]:
        raise AttachmentInputError("attachment_unavailable")

    result: list[TurnInput] = []
    image_count = 0
    encoded_bytes = 0
    for index, attachment in enumerate(selected, start=1):
        try:
            with resource_path(attachment.id).open("rb") as stream:
                data = stream.read(attachment.size_bytes + 1)
        except OSError:
            raise AttachmentInputError("attachment_unavailable") from None
        if len(data) != attachment.size_bytes or hashlib.sha256(data).hexdigest() != attachment.sha256:
            raise AttachmentInputError("attachment_unavailable")
        result.append({
            "type": "text",
            "text": json.dumps({
                "attachment": index, "filename": attachment.name, "description": attachment.description,
            }, ensure_ascii=False),
        })
        try:
            if attachment.media_type == "application/pdf":
                parts = pdf_pages(data)
            else:
                with Image.open(BytesIO(data), formats=("PNG", "JPEG")) as image:
                    if image.width * image.height > MAX_IMAGE_PIXELS:
                        raise AttachmentInputError("attachment_limit")
                    parts = [image_input(image)]
        except Image.DecompressionBombError:
            raise AttachmentInputError("attachment_limit") from None
        except (OSError, ValueError, pdfium.PdfiumError):
            raise AttachmentInputError("attachment_unreadable") from None
        image_count += sum(part["type"] == "image" for part in parts)
        encoded_bytes += sum(len(part.get("url", "")) for part in parts)
        if image_count > MAX_IMAGES or encoded_bytes > MAX_ENCODED_BYTES:
            raise AttachmentInputError("attachment_limit")
        result.extend(parts)
    return result
