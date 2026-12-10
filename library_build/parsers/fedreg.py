"""Federal Register documents: the preamble by printed page, the regulation text by `§` line.

Cited as "89 FR 40550" for a page and "89 FR 40874, § 441.302" for a section of the regulation text.
Social Security Rulings share pages, so their citations start with the ruling: "SSR 22-1p, 87 FR 29996".
"""
import re

from library_build.parsers.common import Doc, Mark, Meta, build, cut, record_for, short_heading
from library_build.parsers.outline import PAGE_BRACKET

SECTION = re.compile(r"^§ (\d+\.\d+[a-z]?) (.*)$")
PART = re.compile(r"^PART \d+[—-]")
PREAMBLE_HEADING = re.compile(r"^(?:[IVX]+|[A-Z])\. [A-Z][^.]{2,150}$")
FEED_PAGE = re.compile(r"^\f\s*(\d{3,6})\b")


def source_id(doc: Doc) -> str:
    stem = doc.stem.lower()
    if stem.startswith("ssr-"):
        return "-".join(stem.split("-")[:3])
    if stem.startswith("green-book"):
        return "gao-green-book-2025-fr-notice"
    return "-".join(stem.split("-")[:3])


def prefix(doc: Doc) -> str:
    match = re.match(r"ssr-(\d+)-(\d+p)", doc.stem)
    return f"SSR {match.group(1)}-{match.group(2)}, " if match else ""


def first_page(doc: Doc) -> tuple[int, int]:
    source = doc.header["Source"]
    volume = int(re.search(r"Vol\. (\d+)", source).group(1))
    page = int(re.search(r"(?:pages|p\.) (\d+)", source).group(1))
    return volume, page


def _page_at(lines: list[str], start_page: int) -> list[int]:
    """The printed page each line is on."""
    pages, page = [], start_page
    for line in lines:
        if (match := PAGE_BRACKET.match(line)) or (match := FEED_PAGE.match(line)):
            page = int(match.group(1))
        elif line.startswith("\f"):
            page += 1
        pages.append(page)
    return pages


def parse(doc: Doc):
    lines = doc.lines
    volume, start_page = first_page(doc)
    lead = prefix(doc)
    pages = _page_at(lines, start_page)
    regulation = next((i for i, line in enumerate(lines) if PART.match(line)), None)
    if regulation is None:
        regulation = next((i for i, line in enumerate(lines) if SECTION.match(line)), len(lines))

    marks, heading = [], ""
    for i in range(regulation):
        line = lines[i]
        if PREAMBLE_HEADING.match(line.strip()):
            heading = line.strip()
        starts_page = i == 0 or pages[i] != pages[i - 1]
        if starts_page:
            page = pages[i]
            marks.append(Mark(i, Meta(f"p{page}", f"{lead}{volume} FR {page}", short_heading(heading) or "Preamble")))
    for i in range(regulation, len(lines)):
        if match := SECTION.match(lines[i]):
            number = match.group(1)
            marks.append(Mark(i, Meta(number, f"{lead}{volume} FR {pages[i]}, § {number}",
                                      short_heading(match.group(2)))))
        elif PART.match(lines[i]):
            marks.append(Mark(i, None))
    kind = "rule" if doc.stem.startswith("fr-") else "standard" if doc.stem.startswith("green-book") else "guidance"
    record = record_for(doc, source_id(doc), doc.header["Source"], kind, "federal")
    return build(record, cut(lines, marks, front=None, loose="next"))
