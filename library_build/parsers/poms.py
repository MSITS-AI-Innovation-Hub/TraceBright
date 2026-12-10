"""SSA POMS chapters: one section per `DI 30001.001 Heading` line (the body copy, not the contents list)."""
import re

from library_build.parsers.common import Doc, Mark, Meta, build, cut, record_for, short_heading
from library_build.parsers.outline import Found, increasing

HEADING = re.compile(r"^(DI|GN|QR|SI|RS) (\d{5}\.\d{3})(?: (?!\s)(.*))?$")


def source_id(doc: Doc) -> str:
    return "poms-" + doc.stem.lower().split("-", 2)[0] + "-" + re.match(r"[A-Z]+-([\d-]+?)(?:-[a-z]|$)",
                                                                       doc.stem).group(1)


def parse(doc: Doc):
    lines = doc.lines
    last: dict[str, Found] = {}
    for i, line in enumerate(lines):
        match = HEADING.match(line)
        if match and " | " not in line:
            last[f"{match.group(1)} {match.group(2)}"] = Found(i, match.group(2), match.group(3) or "")
    found = increasing(sorted(last.values(), key=lambda f: f.line), lambda f: tuple(map(int, f.number.split("."))))
    marks = []
    for item in found:
        prefix = HEADING.match(lines[item.line]).group(1)
        start = item.line - 1 if item.line > 0 and re.fullmatch(r"=+", lines[item.line - 1].strip()) else item.line
        marks.append(Mark(start, Meta(item.number, f"POMS {prefix} {item.number}", short_heading(item.title))))
    name = doc.header["Source"]
    record = record_for(doc, source_id(doc), name, "guidance", "federal")
    front = Meta("contents", f"POMS {doc.stem.split('-')[0]} {doc.stem.split('-')[1]}, contents", "Contents")
    return build(record, cut(lines, marks, front=front, loose="next"))
