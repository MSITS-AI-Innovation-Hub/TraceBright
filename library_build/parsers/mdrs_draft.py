"""MDRS working drafts (Word files): one section per heading, marked as MDRS practice.

The text is read with macOS `textutil` where it exists, so bullets and list numbers appear as staff see them;
elsewhere the paragraphs come from python-docx. Headings come from the Word file itself: a paragraph in a
Heading style, or a short paragraph that is wholly bold and not a list item. Headings that follow each
other with no text between them ("Section I:" then "Introduction") make one heading.

These documents are private. They are loaded into a separate store and never into tests or the public library.
"""
import re
import shutil
import subprocess
from pathlib import Path

import docx
from docx.oxml.ns import qn

from core.sources import SourceRecord
from library_build.parsers.common import Mark, Meta, build, cut, short_heading, slug

HEADING_WORDS = 12
KNOWN_IDS: dict[str, str] = {}  # file name without .docx -> a fixed short source id, where one is wanted
BULLET = re.compile(r"^[\s•◦▪\-–*·]+")


def source_id(path: Path) -> str:
    return KNOWN_IDS.get(path.stem, "mdrs-draft-" + slug(path.stem, 60))


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", BULLET.sub("", text)).strip().casefold()


def _is_label(line: str, first: bool) -> bool:
    """A heading that names the next one: "Section I:", "Part 2", or the document title."""
    text = line.strip()
    return first or text.endswith(":") or re.fullmatch(r"(?i)(section|part|chapter)\s+[\w.]+:?", text) is not None


def heading_texts(path: Path) -> set[str]:
    headings = set()
    for paragraph in docx.Document(str(path)).paragraphs:
        text = paragraph.text.strip()
        if not text:
            continue
        style = paragraph.style.name if paragraph.style is not None else ""
        if style.startswith("Heading") or style == "Title":
            if len(text.split()) <= 15:
                headings.add(_norm(text))
            continue
        runs = [run for run in paragraph.runs if run.text.strip()]
        is_list = paragraph._p.find(".//" + qn("w:numPr")) is not None or (
            paragraph.style is not None and paragraph.style.element.find(".//" + qn("w:numPr")) is not None)
        if runs and all(run.bold for run in runs) and not is_list and len(text.split()) <= HEADING_WORDS:
            headings.add(_norm(text))
    return headings


def text_lines(path: Path) -> list[str]:
    if shutil.which("textutil"):
        result = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(path)],
                                capture_output=True, check=True)
        return result.stdout.decode("utf-8").replace("\r\n", "\n").split("\n")
    return [paragraph.text for paragraph in docx.Document(str(path)).paragraphs]


def parse(path: Path, retrieved: str = ""):
    path = Path(path)
    lines = text_lines(path)
    headings = heading_texts(path)
    title = path.stem
    marks: list[Mark] = []
    for i, line in enumerate(lines):
        if not line.strip() or line.lstrip().startswith(("•", "\t•")) or _norm(line) not in headings:
            continue
        heading = short_heading(line.strip())
        previous = marks[-1] if marks else None
        if previous and _is_label(lines[previous.line], previous is marks[0]) and \
                not any(lines[j].strip() for j in range(previous.line + 1, i)):
            joined = f"{previous.meta.heading} {heading}" if previous.meta.heading.endswith(":") \
                else f"{previous.meta.heading} — {heading}"
            previous.meta = Meta(slug(joined), f"{title}, {joined}", joined)
            continue
        marks.append(Mark(i, Meta(slug(heading), f"{title}, {heading}", heading)))
    front = Meta("opening", f"{title}, opening", "Opening")
    record = SourceRecord(
        source_id=source_id(path), title=title, url=f"private:{path.name}", retrieved=retrieved,
        status="unknown", status_note="MDRS internal working draft; MDRS practice, not law. Private: not for public use",
        kind="practice", jurisdiction="mdrs", official=True,
    )
    return build(record, cut(lines, marks, front=front, loose="next"))
