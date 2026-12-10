"""What every parser shares: reading a library file, its status, and cutting its body into sections."""
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from core.sources import Section, SourceRecord



@dataclass
class Doc:
    """One library file: its header lines and its body lines."""
    path: Path
    header: dict[str, str]
    lines: list[str]
    url: str
    retrieved: str

    @property
    def stem(self) -> str:
        return self.path.stem

    @property
    def body(self) -> str:
        return "\n".join(self.lines)


def read_doc(path: Path) -> Doc:
    """The header is the block of `Key: value` lines before the first blank line."""
    lines = path.read_text(encoding="utf-8").split("\n")
    header: dict[str, str] = {}
    i = 0
    while i < len(lines) and lines[i].strip():
        name, _, value = lines[i].partition(":")
        header[name.strip()] = (header.get(name.strip(), "") + " " + value.strip()).strip()
        i += 1
    url_match = re.search(r"https?://\S+", header.get("URL", ""))
    date_match = re.search(r"\d{4}-\d{2}-\d{2}", header.get("Retrieved", ""))
    return Doc(
        path=path, header=header, lines=lines[i:],
        url=url_match.group(0).rstrip(").,;") if url_match else "",
        retrieved=date_match.group(0) if date_match else "",
    )


OFFICIAL_HOSTS = {"attorneygenerallynnfitch.com"}  # the Mississippi Attorney General's own site


def is_official(url: str) -> bool:
    host = (urlparse(url).hostname or "").removeprefix("www.")
    return host.endswith((".gov", ".mil", ".ms.us")) or host in OFFICIAL_HOSTS


# ---------------------------------------------------------------- status

_OLD = re.compile(
    r"\bsuperseded\b|\brescinded and replaced\b|\bhistorical\b|\bhistory only\b|\bnot in force\b|\bnot current\b",
    re.IGNORECASE,
)
_UNSURE = re.compile(r"unclear|not confirmed|conflicting", re.IGNORECASE)
_CURRENT = re.compile(r"in force|in effect|current|approved|published|issued|listed|effective|official|newest|latest",
                      re.IGNORECASE)


def status_of(doc: Doc) -> tuple[str, str]:
    """Map the file's `Status:` line to a status value; its wording, less a leading "public;", is the note.

    The first clause of the line decides when it can; later clauses only qualify it ("approved ...; a later
    amendment is not confirmed" stays in force)."""
    raw = doc.header.get("Status", "").strip()
    note = re.sub(r"^public\s*[;,]\s*", "", raw).strip()
    lead = re.split(r"; |\. ", note, maxsplit=1)[0]
    if "REPEALED" in raw:
        return "repealed", note
    if "PROPOSED" in raw:
        return "proposed", note
    if re.search(r"not yet in force|not yet effective", note, re.IGNORECASE):
        return "proposed", note
    if "2013 edition" in doc.header.get("Retrieved", ""):
        return "old_edition", "2013 edition of the Mississippi Code; later amendments are not reflected. " + note
    if "partly superseded" in note:
        return "unknown", note
    if _OLD.search(lead):
        return "old_edition", note
    if _UNSURE.search(lead):
        return "unknown", note
    if _CURRENT.search(note):
        return "in_force", note
    if re.search(r"\beffective \d", doc.header.get("Source", "")):
        return "in_force", note
    return "unknown", note


# ---------------------------------------------------------------- cutting

@dataclass
class Meta:
    """What a mark says about the section that starts at its line."""
    section_id: str
    citation: str
    heading: str


@dataclass
class Mark:
    line: int
    meta: Meta | None  # None: a loose piece, such as a heading line with no text of its own


@dataclass
class Piece:
    meta: Meta
    text: str


def slice_text(lines: list[str], start: int, end: int) -> str:
    return "\n".join(line.rstrip() for line in lines[start:end]).strip()


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


_DROP = object()


def cut(lines: list[str], marks: list[Mark], front: Meta | None = None, loose: str = "next") -> list[Piece]:
    """Cut lines into pieces at the marks.

    Text before the first mark gets `front` (dropped when `front` is None). A loose piece is joined to the
    next piece (`loose="next"`), to the previous one (`"prev"`), or dropped (`"drop"`).
    """
    marks = sorted(marks, key=lambda m: m.line)
    spans: list[tuple[int, int, object]] = []
    if not marks or marks[0].line > 0:
        spans.append((0, marks[0].line if marks else len(lines), front if front else _DROP))
    for i, mark in enumerate(marks):
        end = marks[i + 1].line if i + 1 < len(marks) else len(lines)
        spans.append((mark.line, end, mark.meta))

    out: list[list] = []
    pending: int | None = None
    for start, end, meta in spans:
        if meta is _DROP:
            continue
        if meta is None:
            if loose == "drop":
                continue
            if loose == "prev" and out:
                out[-1][1] = end
            elif pending is None:
                pending = start
            continue
        if pending is not None:
            start, pending = pending, None
        out.append([start, end, meta])
    if pending is not None:
        if out:
            out[-1][1] = len(lines)
        elif front is not None:
            out.append([pending, len(lines), front])

    pieces = []
    for start, end, meta in out:
        text = slice_text(lines, start, end)
        if text:
            pieces.append(Piece(meta, text))
    return pieces


def make_unique(pieces: list[Piece]) -> list[Piece]:
    """A repeated section id gets "-2", "-3"; its citation gets " [2]", " [3]"."""
    seen: Counter = Counter()
    for piece in pieces:
        seen[piece.meta.section_id] += 1
        count = seen[piece.meta.section_id]
        if count > 1:
            piece.meta = Meta(f"{piece.meta.section_id}-{count}", f"{piece.meta.citation} [{count}]",
                              piece.meta.heading)
    return pieces


def slug(text: str, limit: int = 48) -> str:
    value = re.sub(r"[^a-z0-9]+", "-", text.casefold()).strip("-")
    return value[:limit].rstrip("-") or "part"


def short_heading(text: str, limit: int = 120) -> str:
    text = re.sub(r"\s+", " ", text).strip().rstrip(".:").strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


# ---------------------------------------------------------------- results

def build(record: SourceRecord, pieces: list[Piece]) -> tuple[SourceRecord, list[Section]]:
    pieces = make_unique(pieces)
    sections = [
        Section(
            source_id=record.source_id, section_id=p.meta.section_id, citation=p.meta.citation,
            heading=p.meta.heading, text=p.text, kind=record.kind, jurisdiction=record.jurisdiction,
            status=record.status, status_note=record.status_note, url=record.url, retrieved=record.retrieved,
        )
        for p in pieces
    ]
    return record, sections


def record_for(doc: Doc, source_id: str, title: str, kind: str, jurisdiction: str) -> SourceRecord:
    status, note = status_of(doc)
    return SourceRecord(
        source_id=source_id, title=title, url=doc.url, retrieved=doc.retrieved, status=status,
        status_note=note, kind=kind, jurisdiction=jurisdiction, official=is_official(doc.url),
    )
