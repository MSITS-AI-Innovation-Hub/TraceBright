"""Code of Federal Regulations parts: one section per `§ 361.47 Heading.` line, plus appendices."""
import re

from library_build.parsers.common import Doc, Mark, Meta, build, cut, record_for, short_heading

SECTION = re.compile(r"^§ (\d+\.\d+[a-z]?) (.*)$")
RESERVED_RANGE = re.compile(r"^§§ (\d+\.\d+[a-z]?)[-–](\d+\.\d+[a-z]?) (.*)$")
SUBPART = re.compile(r"^Subparts? [A-Z]+(?:[-–][A-Z]+)?(?:—| \[Reserved\])")
APPENDIX = re.compile(r"^Appendix ([A-Z0-9]+) to (?:Subpart [A-Z]+ of )?Part \d+[—-](.*)$")


def source_id(doc: Doc) -> str:
    title = doc.path.parent.name.split("-")[0]
    match = re.match(r"part-(\d+)(?:-subpart-([A-Za-z]+))?", doc.stem)
    part, subpart = match.group(1), match.group(2)
    return f"{title}-cfr-{part}" + (f"-{subpart.lower()}" if subpart else "")


def parse(doc: Doc):
    title = doc.path.parent.name.split("-")[0]
    part = re.match(r"part-(\d+)", doc.stem).group(1)
    marks = []
    for i, line in enumerate(doc.lines):
        if match := SECTION.match(line):
            number = match.group(1)
            marks.append(Mark(i, Meta(number, f"{title} CFR {number}", short_heading(match.group(2)))))
        elif match := RESERVED_RANGE.match(line):
            first, last = match.group(1), match.group(2)
            marks.append(Mark(i, Meta(f"{first}-{last}", f"{title} CFR {first}-{last}",
                                      short_heading(match.group(3)))))
        elif match := APPENDIX.match(line):
            letter = match.group(1)
            marks.append(Mark(i, Meta(f"appendix-{letter.lower()}", f"{title} CFR Part {part}, Appendix {letter}",
                                      short_heading(match.group(2)))))
        elif SUBPART.match(line):
            marks.append(Mark(i, None))
    record = record_for(doc, source_id(doc), doc.header["Source"], "law", "federal")
    return build(record, cut(doc.lines, [Mark(0, None)] + marks, loose="next"))
