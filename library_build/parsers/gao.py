"""GAO standards (Yellow Book, Green Book): one section per numbered paragraph such as 3.18 or OV2.04.

Headings between paragraphs join the paragraph after them. A heading followed by text without paragraph
numbers (letters, glossaries, appendices) becomes its own section, cited by chapter and heading.
"""
import re

from library_build.parsers.common import Doc, Mark, Meta, build, cut, record_for, short_heading, slug
from library_build.parsers.outline import Found, increasing, markdown_headings

PARAGRAPH = re.compile(r"^((?:OV)?\d{1,2}\.\d{2,3}[A-Za-z]?)\s")
NAMES = {
    "yellow": "GAO Government Auditing Standards",
    "green": "GAO Standards for Internal Control",
}
UNNUMBERED_MIN_WORDS = 25


def source_id(doc: Doc) -> str:
    return "gao-" + "-".join(doc.stem.split("-")[:4])


def _key(number: str) -> tuple:
    match = re.match(r"(OV)?(\d+)\.(\d+)([A-Za-z]?)", number)
    return (match.group(1) or "", int(match.group(2)), int(match.group(3)), match.group(4))


def _label(name: str, chapter: str, title: str) -> str:
    title, chapter = short_heading(title), short_heading(chapter)
    return f"{name}, {title}" if not chapter or title == chapter else f"{name}, {chapter}, {title}"


def parse(doc: Doc):
    lines = doc.lines
    name = NAMES[doc.stem.split("-")[0]]
    found = increasing([Found(i, m.group(1), "") for i, line in enumerate(lines) if (m := PARAGRAPH.match(line))],
                       lambda f: _key(f.number))
    paragraph_at = {f.line: f.number for f in found}
    heading_at = {h.line: h.title for h in markdown_headings(lines)}
    starts = sorted(set(paragraph_at) | set(heading_at))

    marks, chapter, current = [], "", ""
    for index, i in enumerate(starts):
        if i in paragraph_at:
            number = paragraph_at[i]
            marks.append(Mark(i, Meta(number, f"{name}, ¶ {number}", short_heading(current))))
            continue
        title = heading_at[i]
        if lines[i].startswith("# "):
            chapter = title
        current = title
        end = starts[index + 1] if index + 1 < len(starts) else len(lines)
        text_words = len(" ".join(lines[i + 1:end]).split())
        if text_words >= UNNUMBERED_MIN_WORDS or not found:
            marks.append(Mark(i, Meta(slug(f"{chapter} {title}" if chapter != title else title),
                                      _label(name, chapter, title), short_heading(title))))
        else:
            marks.append(Mark(i, None))
    opening = markdown_headings(lines)[0].title if heading_at else doc.stem
    front = Meta("opening", f"{name}, {short_heading(opening)}, opening text", "Opening text")
    record = record_for(doc, source_id(doc), doc.header["Source"], "standard", "federal")
    return build(record, cut(lines, marks, front=front, loose="next"))
