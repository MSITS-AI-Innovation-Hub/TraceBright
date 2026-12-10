"""State Personnel Board manuals: one section per numbered heading such as 5.1 or 1.0.1."""
import re

from library_build.parsers.common import Doc, Mark, Meta, build, cut, record_for, short_heading
from library_build.parsers.ms_admin import fold_bare
from library_build.parsers.outline import numbered_headings

CHAPTER = re.compile(r"^CHAPTER \d+ [–-]")
NAMES = {"policy": "MSPB Policy Manual", "state": "MSPB State Employee Handbook"}


def source_id(doc: Doc) -> str:
    return "mspb-" + doc.stem.rsplit("-", 1)[0]


def parse(doc: Doc):
    lines = doc.lines
    name = NAMES[doc.stem.split("-")[0]]
    found = numbered_headings(lines)
    marks = [Mark(f.line, Meta(f.number, f"{name}, § {f.number}", short_heading(f.title))) for f in found]
    taken = {f.line for f in found}
    first = found[0].line if found else len(lines)
    marks += [Mark(i, None) for i, line in enumerate(lines) if i > first and i not in taken and CHAPTER.match(line)]
    record = record_for(doc, source_id(doc), doc.header["Source"], "standard", "mississippi")
    pieces = cut(lines, marks, front=Meta("contents", f"{name}, contents", "Contents"), loose="next")
    return build(record, fold_bare(pieces))
