"""United States Code: one section per `§ 722. Heading` line (also `§§774, 775. Repealed...`)."""
import re

from library_build.parsers.common import Doc, Mark, Meta, build, cut, record_for, short_heading

SECTION = re.compile(r"^§(§?)\s?([0-9][0-9a-z–-]*(?:(?:, | to )[0-9][0-9a-z–-]*)*)\.\s+(.*)$")
GROUPING = re.compile(r"^(?:CHAPTER|SUBCHAPTER|Part|PART|Subpart) [0-9A-Z]+[—-]")


def source_id(doc: Doc) -> str:
    stem = doc.stem.lower()
    title = stem.split("-")[0]
    if match := re.match(r"\d+-usc-ch-(\d+)-.*?(subchapter-[ivx]+|general-provisions)?$", stem):
        chapter, rest = match.group(1), match.group(2)
        tail = "" if not rest else ("-general" if rest == "general-provisions" else "-subch-" + rest.split("-")[1])
        return f"{title}-usc-ch{chapter}{tail}"
    section = re.match(r"\d+-usc-([0-9a-z]+)", stem).group(1)
    return f"{title}-usc-{section}"


def parse(doc: Doc):
    title = doc.stem.split("-")[0]
    marks = []
    for i, line in enumerate(doc.lines):
        if match := SECTION.match(line):
            number = match.group(2)
            section_id = re.sub(r"(, | to )", "-", number).replace("–", "-")
            marks.append(Mark(i, Meta(section_id, f"{title} U.S.C. {number.replace('–', '-')}", short_heading(match.group(3)))))
        elif GROUPING.match(line):
            marks.append(Mark(i, None))
    record = record_for(doc, source_id(doc), doc.header["Source"], "law", "federal")
    return build(record, cut(doc.lines, [Mark(0, None)] + marks, loose="next"))
