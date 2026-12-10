"""Mississippi Code chapters: one section per `§ 25-65-9. Heading` line."""
import re

from library_build.parsers.common import Doc, Mark, Meta, build, cut, record_for, short_heading

SECTION = re.compile(r"^§ (\d+-\d+-\d+(?:\.\d+)?)\. ?(.*)$")
CHAPTER = re.compile(r"^(?:Chapter|Article) \d+\.")


def source_id(doc: Doc) -> str:
    match = re.match(r"title-(\d+)-ch-(\d+)", doc.stem)
    return f"ms-code-{match.group(1)}-{match.group(2)}"


def parse(doc: Doc):
    marks = []
    for i, line in enumerate(doc.lines):
        if match := SECTION.match(line):
            number = match.group(1)
            marks.append(Mark(i, Meta(number, f"Mississippi Code § {number}", short_heading(match.group(2)))))
        elif CHAPTER.match(line):
            marks.append(Mark(i, None))
    record = record_for(doc, source_id(doc), doc.header["Source"], "law", "mississippi")
    return build(record, cut(doc.lines, [Mark(0, None)] + marks, loose="next"))
