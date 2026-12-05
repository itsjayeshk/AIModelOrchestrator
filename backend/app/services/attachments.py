"""Chat attachments: validation, text extraction, per-user storage.

Images are sent to vision-capable models as they are. Documents (text, PDF, Word) are turned into text on the
server and placed in the prompt, so any model can read them. File type is decided from the bytes, never from
the name or the browser's content type. SVG is refused (it can carry script)."""
from __future__ import annotations

import contextlib
import hashlib
import html
import io
import os
import re
import zipfile
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.experiments.datasets import user_data_dir
from app.providers.base import ImageInput

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_DOC_BYTES = 10 * 1024 * 1024
MAX_PER_MESSAGE = 5
MAX_DOC_CHARS = 60_000          # per file; longer text is cut and flagged
MAX_DOC_CHARS_TOTAL = 120_000   # per message
USER_QUOTA_BYTES = 200 * 1024 * 1024
MAX_PDF_PAGES = 200
MAX_DOCX_UNCOMPRESSED = 50 * 1024 * 1024

TEXT_EXT = {".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl", ".xml", ".html", ".htm", ".css",
            ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".c", ".h", ".cpp", ".cs", ".go", ".rs", ".rb", ".php",
            ".sql", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".log", ".sh", ".tex", ".rtf"}


class AttachmentError(ValueError):
    """The upload is not acceptable. The message is safe to show to the user."""


def _sniff_image(b: bytes) -> str | None:
    if b.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if b.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    return None


def classify(filename: str, data: bytes) -> tuple[str, str]:
    """Return (kind, mime) from the content, or raise AttachmentError."""
    if not data:
        raise AttachmentError("The file is empty.")
    if (mime := _sniff_image(data)):
        if len(data) > MAX_IMAGE_BYTES:
            raise AttachmentError(f"Images can be at most {MAX_IMAGE_BYTES // 1024 // 1024} MB.")
        return "image", mime
    if len(data) > MAX_DOC_BYTES:
        raise AttachmentError(f"Files can be at most {MAX_DOC_BYTES // 1024 // 1024} MB.")
    if data.startswith(b"%PDF-"):
        return "document", "application/pdf"
    if data.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if "word/document.xml" in z.namelist():
                    return "document", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        except zipfile.BadZipFile:
            pass
        raise AttachmentError("Only Word (.docx) documents are supported among zip-based files.")
    ext = os.path.splitext(filename.lower())[1]
    head = data[:8192]
    if b"\x00" in head:
        raise AttachmentError("This looks like a binary file. Supported: images (PNG, JPEG, GIF, WebP), "
                              "PDF, Word (.docx) and text files.")
    if ext in TEXT_EXT or ext == "":
        return "document", "text/plain"
    raise AttachmentError(f"Files of type '{ext}' are not supported. Supported: images (PNG, JPEG, GIF, WebP), "
                          "PDF, Word (.docx) and text or code files.")


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise AttachmentError("This PDF is password protected.")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise AttachmentError(f"PDFs can have at most {MAX_PDF_PAGES} pages.")
        text = "\n\n".join((p.extract_text() or "") for p in reader.pages)
    except AttachmentError:
        raise
    except Exception as e:  # noqa: BLE001 - malformed PDFs raise many kinds of errors
        raise AttachmentError("This PDF could not be read.") from e
    if not text.strip():
        raise AttachmentError("No text found in this PDF. It may be scanned images; scanned PDFs are not "
                              "supported (try attaching the pages as images).")
    return text


def _docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            info = z.getinfo("word/document.xml")
            if sum(i.file_size for i in z.infolist()) > MAX_DOCX_UNCOMPRESSED or info.file_size > 20 * 1024 * 1024:
                raise AttachmentError("This Word document is too large once unpacked.")
            xml = z.read("word/document.xml").decode("utf-8", errors="replace")
    except AttachmentError:
        raise
    except Exception as e:  # noqa: BLE001
        raise AttachmentError("This Word document could not be read.") from e
    xml = re.sub(r"</w:p>", "\n", xml)
    xml = re.sub(r"<w:tab[^>]*/>", "\t", xml)
    xml = re.sub(r"<w:br[^>]*/>", "\n", xml)
    text = html.unescape(re.sub(r"<[^>]+>", "", xml))
    if not text.strip():
        raise AttachmentError("No text found in this Word document.")
    return text


def extract_text(mime: str, data: bytes) -> tuple[str, bool]:
    if mime == "application/pdf":
        text = _pdf_text(data)
    elif mime.endswith("wordprocessingml.document"):
        text = _docx_text(data)
    else:
        text = data.decode("utf-8", errors="replace")
    text = text.replace("\r\n", "\n").strip()
    if len(text) > MAX_DOC_CHARS:
        return text[:MAX_DOC_CHARS], True
    return text, False


def clean_filename(name: str) -> str:
    base = os.path.basename((name or "file").replace("\\", "/"))
    base = re.sub(r"[\x00-\x1f]", "", base).strip() or "file"
    return base[:120]


def _path(user_id: str, att_id: str) -> Path:
    return Path(user_data_dir(user_id)) / "attachments" / att_id


async def save_upload(db: AsyncSession, user_id: str, filename: str, data: bytes) -> m.Attachment:
    kind, mime = classify(filename, data)
    used = (await db.execute(select(func.coalesce(func.sum(m.Attachment.size), 0))
                             .where(m.Attachment.user_id == user_id))).scalar_one()
    if used + len(data) > USER_QUOTA_BYTES:
        raise AttachmentError("Your attachment storage is full. Delete old conversations to free space.")
    text, truncated = (None, False)
    if kind == "document":
        text, truncated = extract_text(mime, data)
    att = m.Attachment(user_id=user_id, filename=clean_filename(filename), mime=mime, kind=kind, size=len(data),
                       sha256=hashlib.sha256(data).hexdigest(), extracted_text=text, truncated=truncated)
    db.add(att)
    await db.flush()
    p = _path(user_id, att.id)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    await db.commit()
    return att


def read_bytes(att: m.Attachment) -> bytes | None:
    try:
        return _path(att.user_id, att.id).read_bytes()
    except OSError:
        return None


def delete_file(att: m.Attachment) -> None:
    with contextlib.suppress(OSError):
        _path(att.user_id, att.id).unlink(missing_ok=True)


async def claim(db: AsyncSession, user_id: str, ids: list[str]) -> list[m.Attachment]:
    """The caller's own, not-yet-sent attachments, in the order given."""
    if len(ids) > MAX_PER_MESSAGE:
        raise AttachmentError(f"At most {MAX_PER_MESSAGE} files per message.")
    if len(set(ids)) != len(ids):
        raise AttachmentError("A file was attached twice.")
    out = []
    for i in ids:
        att = await db.get(m.Attachment, i)
        if att is None or att.user_id != user_id or att.message_id is not None:
            raise AttachmentError("An attached file is no longer available. Attach it again.")
        out.append(att)
    return out


def document_block(atts: list[m.Attachment]) -> str:
    """Text placed in front of the user's message. Marked as file content so the model can tell it apart."""
    parts, budget = [], MAX_DOC_CHARS_TOTAL
    for a in atts:
        if a.kind != "document" or not a.extracted_text:
            continue
        body = a.extracted_text[:budget]
        budget -= len(body)
        note = " [cut: the file is longer than this]" if (a.truncated or len(body) < len(a.extracted_text)) else ""
        parts.append(f"[Attached file: {a.filename}]{note}\n{body}\n[End of attached file: {a.filename}]")
        if budget <= 0:
            break
    return "\n\n".join(parts)


def images_for(atts: list[m.Attachment]) -> list[ImageInput]:
    import base64
    out = []
    for a in atts:
        if a.kind == "image":
            data = read_bytes(a)
            if data is None:
                raise AttachmentError(f"The image '{a.filename}' could not be read from storage.")
            out.append(ImageInput(a.mime, base64.b64encode(data).decode()))
    return out


async def cleanup_stale(db: AsyncSession, user_id: str, hours: int = 24) -> None:
    """Files uploaded but never sent (or detached by edit/regenerate and never re-sent) are removed after a day."""
    from datetime import UTC, datetime, timedelta
    cutoff = datetime.now(UTC) - timedelta(hours=hours)
    rows = (await db.execute(select(m.Attachment).where(
        m.Attachment.user_id == user_id, m.Attachment.message_id.is_(None),
        m.Attachment.created_at < cutoff))).scalars().all()
    for a in rows:
        delete_file(a)
        await db.delete(a)
    if rows:
        await db.commit()
