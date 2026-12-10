"""An attached .docx or .txt file, turned into plain text."""
import base64
import binascii
import io
import zipfile

from api.services import Failure

MAX_BYTES = 5 * 1024 * 1024
MAX_CHARS = 100_000
MAX_UNPACKED = 20 * 1024 * 1024  # all parts of a .docx together, once unpacked
MAX_PARTS = 500
MAX_RATIO = 100                  # unpacked size over packed size, for the whole file
NOT_WORD = "That file could not be opened as a Word document. Save it as .docx and try again."


def _check_unpacked(data: bytes) -> None:
    """Refuse a .docx that would take too much memory to read, before python-docx opens it. The sizes are
    the ones the zip declares; zipfile never unpacks more than that."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as packed:
            parts = packed.infolist()
    except (zipfile.BadZipFile, ValueError):
        raise Failure(400, NOT_WORD)
    if len(parts) > MAX_PARTS:
        raise Failure(400, "That Word file has too many parts to read safely. Save it again as a plain .docx, "
                           "or paste the part that matters.")
    unpacked = sum(part.file_size for part in parts)
    if unpacked > MAX_UNPACKED or unpacked > MAX_RATIO * max(len(data), 1):
        raise Failure(400, "That Word file is too large once unpacked to read safely. Paste the part that matters, "
                           "or attach a shorter file.")


def _docx_text(data: bytes) -> str:
    from docx import Document
    _check_unpacked(data)
    try:
        document = Document(io.BytesIO(data))
    except Exception:
        raise Failure(400, NOT_WORD)
    lines = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            lines.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(lines)


def _txt_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def attachment_text(name: str, encoded: str) -> str:
    extension = (name or "").rsplit(".", 1)[-1].lower() if "." in (name or "") else ""
    if extension not in ("docx", "txt"):
        raise Failure(400, "TraceBright can read .docx and .txt files. Save the file in one of those formats, or paste the text.")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError):
        raise Failure(400, "That file could not be read. Try attaching it again.")
    if len(data) > MAX_BYTES:
        raise Failure(413, "That file is larger than 5 MB. Attach a smaller file, or paste the part that matters.")
    text = (_docx_text(data) if extension == "docx" else _txt_text(data)).strip()
    return checked_text(text)


def checked_text(text: str) -> str:
    text = text.strip()
    if not text:
        raise Failure(400, "That attachment has no text in it.")
    if len(text) > MAX_CHARS:
        raise Failure(400, f"That attachment is too long ({MAX_CHARS:,} characters at most). Paste the part that matters.")
    return text
