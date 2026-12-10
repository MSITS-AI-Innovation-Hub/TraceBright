"""The procedure template. Read by the writer, not cited: one section per numbered template section,
and one per `##` part (step format, citation format, and so on)."""
import re
from pathlib import Path

from core.sources import SourceRecord
from library_build.parsers.common import Mark, Meta, build, cut, slug

SOURCE_ID = "procedure-template"
NAME = "Procedure Template"
RETRIEVED = "2026-11-26"
ITEM = re.compile(r"^(\d{1,2})\. \*\*(.+?)\.\*\*")
PART = re.compile(r"^## (.+)$")


def parse(path: Path):
    lines = path.read_text(encoding="utf-8").split("\n")
    marks = []
    for i, line in enumerate(lines):
        if match := ITEM.match(line):
            number, title = match.groups()
            marks.append(Mark(i, Meta(number, f"{NAME}, § {number}", title)))
        elif match := PART.match(line):
            title = match.group(1).strip()
            marks.append(Mark(i, None if title == "Sections" else Meta(slug(title), f"{NAME}, {title}", title)))
    pieces = cut(lines, marks, front=Meta("introduction", f"{NAME}, introduction", "Introduction"), loose="prev")
    record = SourceRecord(
        source_id=SOURCE_ID, title=NAME, url="synthetic", retrieved=RETRIEVED, status="synthetic",
        status_note="The TraceBright procedure template, written by the team from the MDRS drafts",
        kind="template", jurisdiction="mdrs", official=False,
    )
    return build(record, pieces)
