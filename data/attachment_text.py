"""Extract searchable snippets from bounded, supported Gmail attachments in memory."""
import base64
import hashlib
import io
import re
import shutil
import struct
import subprocess
from collections.abc import Iterator

from loguru import logger

MAX_BYTES = 4 * 1024 * 1024
MAX_CHARS = 48_000
MAX_FILES = 12
MAX_PAGES = 12
_TEXT = {"text/plain", "text/csv", "text/markdown", "text/calendar"}
_IMAGES = {"image/png", "image/jpeg"}
_HIGHLIGHT = re.compile(
    r"\b(?:amount due|total|balance payable|pay by|due date|deadline|interview|assessment|"
    r"scheduled for|departure|flight no|pnr|check.in)\b", re.I
)


def preview(text: str) -> str:
    """Surface literal billing, interview and itinerary details without inventing dates."""
    text = " ".join(text.split())
    if len(text) <= 320:
        return text
    offsets = [0]
    for match in _HIGHLIGHT.finditer(text):
        if match.start() - offsets[-1] >= 60:
            offsets.append(match.start())
            if len(offsets) == 4:
                break
    if len(offsets) == 1:
        return text[:319] + "…"
    width = 300 // len(offsets)
    return " … ".join(text[start:start + width] for start in offsets)


def _parts(root: dict) -> Iterator[dict]:
    pending = [root]
    while pending:
        part = pending.pop()
        if part.get("filename"):
            yield part
        else:
            pending.extend(reversed(part.get("parts") or []))


def _pdf(raw: bytes) -> str:
    from pypdf import PdfReader

    if not raw.startswith(b"%PDF-"):
        return ""
    reader = PdfReader(io.BytesIO(raw), strict=True)
    if reader.is_encrypted:
        return ""
    text = ""
    for page in reader.pages[:MAX_PAGES]:
        text += (page.extract_text() or "") + "\n"
        if len(text) >= MAX_CHARS:
            break
    return text


def _ocr(raw: bytes, executable: str) -> str:
    # No shell, filenames, language downloads or remote OCR. Bound raster dimensions
    # before launching a native decoder even for small compressed images.
    if raw.startswith(b"\x89PNG\r\n\x1a\n") and raw[12:16] == b"IHDR":
        width, height = struct.unpack(">II", raw[16:24])
    elif raw.startswith(b"\xff\xd8"):
        i = 2
        while i + 9 <= len(raw) and raw[i] == 0xFF:
            if raw[i + 1] in (0xC0, 0xC1, 0xC2):
                height, width = struct.unpack(">HH", raw[i + 5:i + 9])
                break
            i += 2 + int.from_bytes(raw[i + 2:i + 4], "big")
        else:
            return ""
    else:
        return ""
    if not 0 < width * height <= 9_000_000:
        return ""
    output = subprocess.run([executable, "stdin", "stdout"], input=raw,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            timeout=10, check=True)
    return output.stdout.decode(errors="replace")


def extract_files(message: dict, service=None) -> Iterator[dict]:
    """Never write binary files, open user-supplied paths, or download remote URLs."""
    remaining = 3 * MAX_BYTES
    for part_id, part in enumerate(_parts(message.get("payload") or {}), 1):
        if part_id > MAX_FILES:
            break
        body = part.get("body") or {}
        name = part["filename"].replace("\x00", "")[:255]
        mime = (part.get("mimeType") or "").split(";")[0].strip().lower()
        if mime in ("", "application/octet-stream") and name.lower().endswith(".pdf"):
            mime = "application/pdf"
        row = dict(part=part_id, filename=name, size=0, body="", digest="", status="unavailable")
        try:
            size = row["size"] = max(0, int(body.get("size") or 0))
            ocr = shutil.which("tesseract") if mime in _IMAGES else None
            if size > min(remaining, MAX_BYTES):
                row["status"] = "too_large"
            elif mime not in _TEXT and mime != "application/pdf" and not ocr:
                row["status"] = "unsupported"
            else:
                encoded = body.get("data")
                if not encoded and body.get("attachmentId") and service is not None:
                    encoded = service.users().messages().attachments().get(
                        userId="me", messageId=message["id"], id=body["attachmentId"]
                    ).execute().get("data")
                if encoded and len(encoded) > ((min(remaining, MAX_BYTES) + 2) // 3) * 4:
                    row["status"] = "too_large"
                elif encoded:
                    raw = base64.b64decode(encoded + "=" * (-len(encoded) % 4),
                                           altchars=b"-_", validate=True)
                    row["size"] = len(raw)
                    if len(raw) > min(remaining, MAX_BYTES):
                        row["status"] = "too_large"
                    else:
                        remaining -= len(raw)
                        row["digest"] = hashlib.sha256(raw).hexdigest()
                        row["status"] = "no_text"
                        if mime == "application/pdf":
                            text = _pdf(raw)
                        elif ocr:
                            text = _ocr(raw, ocr)
                        else:
                            text = raw[:MAX_CHARS * 4].decode("utf-8-sig", errors="replace")
                        row["body"] = text[:MAX_CHARS].replace("\x00", " ").strip()
                        if row["body"]:
                            row["status"] = "indexed"
        except Exception as exc:
            # Corrupt content or an expired attachment id must not abort a sync.
            logger.warning("Attachment skipped ({})", type(exc).__name__)
        yield row
