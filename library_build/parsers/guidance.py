"""Agency guidance, reports, web pages and other documents without legal section numbers.

Split by the document's own numbered headings, else by printed page, else by heading lines. Short
documents stay whole. Waiver applications and the CMS technical guide are split by appendix (G-1, G-2...).
"""
import re
import statistics

from library_build.parsers.common import (
    Doc, Mark, Meta, Piece, build, cut, record_for, short_heading, slug, words,
)
from library_build.parsers.names import id_for, name_for
from library_build.parsers.outline import (
    TOC_LINE, Found, heading_lines, markdown_headings, numbered_headings, page_starts,
)

WHOLE_BELOW = 1500
WAIVER_PART = re.compile(r"^\s*(?:Appendix )?([A-J])-(\d+)(?:-[a-z])?: (.+?)\s*$")
OMB_FOOTER = re.compile(r"^\s*Compliance Supplement 2025\s+(\d[\w.-]*)\s*$")
OMB_HEADING = re.compile(r"^(?:[IVX]+|[A-N])\.\s+([A-Z][^.]{2,90})$")

KINDS = {
    "cms": ("guidance", "federal"), "omb": ("guidance", "federal"), "rsa-guidance": ("guidance", "federal"),
    "ssa-poms": ("guidance", "federal"), "mdrs-public": ("guidance", "mdrs"),
}


def parse(doc: Doc):
    folder = doc.path.parent.name
    name = name_for(doc.stem, doc.header["Source"])
    kind, jurisdiction = KINDS.get(folder, ("guidance", "mississippi"))
    record = record_for(doc, id_for(doc.stem, folder), doc.header["Source"], kind, jurisdiction)
    return build(record, split(doc, name))


def split(doc: Doc, name: str) -> list[Piece]:
    lines = doc.lines
    whole = Meta("document", name, short_heading(doc.header["Source"].split(",")[0]))
    if len(words(doc.body)) < WHOLE_BELOW:
        return cut(lines, [], front=whole)
    if doc.stem.startswith(("il-waiver", "tbi-sci-waiver", "1915c-technical-guide")):
        return by_waiver_part(lines, name)
    if doc.stem.startswith("compliance-supplement-2025"):
        return by_labelled_page(lines, "OMB 2025 Compliance Supplement")
    return best_split(lines, name, whole)


def best_split(lines: list[str], name: str, whole: Meta) -> list[Piece]:
    numbered = numbered_headings(lines)
    pages = page_starts(lines)
    dense = len(numbered) >= 4 and len(numbered) * 2 >= len(pages)
    if dense and _average_words(lines, [f.line for f in numbered]) <= 4000:
        return by_numbered(lines, name, numbered)
    if len(pages) >= 2:
        return by_page(lines, name, pages)
    if len(numbered) >= 2:
        return by_numbered(lines, name, numbered)
    markdown = markdown_headings(lines)
    if len(markdown) >= 2:
        return by_heading(lines, name, markdown)
    plain = heading_lines(lines)
    if len(plain) >= 3:
        return by_heading(lines, name, plain)
    return cut(lines, [], front=whole)


def _average_words(lines: list[str], starts: list[int]) -> float:
    bounds = [0] + starts + [len(lines)]
    sizes = [len(words("\n".join(lines[a:b]))) for a, b in zip(bounds, bounds[1:]) if b > a]
    return statistics.mean(sizes) if sizes else 0


def by_numbered(lines, name, found: list[Found]) -> list[Piece]:
    marks = [Mark(f.line, Meta(f.number, f"{name}, § {f.number}", short_heading(f.title))) for f in found]
    return cut(lines, marks, front=Meta("front", f"{name}, opening pages", "Opening pages"))


def by_page(lines, name, pages: list[tuple[int, int]]) -> list[Piece]:
    first = pages[0][1] - 1 if pages else 1
    marks = [Mark(line, Meta(f"p{number}", f"{name}, p. {number}", f"Page {number}")) for line, number in pages]
    return cut(lines, marks, front=Meta(f"p{first}", f"{name}, p. {first}", f"Page {first}"))


def by_heading(lines, name, found: list[Found]) -> list[Piece]:
    marks = [Mark(f.line, Meta(slug(f.title), f"{name}, {short_heading(f.title, 80)}", short_heading(f.title)))
             for f in found]
    return cut(lines, marks, front=Meta("opening", f"{name}, opening text", "Opening text"))


WAIVER_APPENDIX = re.compile(r"^\s*Appendix ([A-J]): (.+?)\s*$")
WAIVER_QUALITY = re.compile(r"^\s*Quality Improvement: (.+?)\s*$")


def by_waiver_part(lines, name) -> list[Piece]:
    """Appendix parts such as B-1 or G-2, an appendix with no parts (A), and each appendix's Quality
    Improvement part. A part that runs over several pages stays one section. The application before
    Appendix A is split by page."""
    marks, current, letter = [], None, None
    for i, line in enumerate(lines):
        part = title = None
        if TOC_LINE.search(line) or line.rstrip().endswith("…"):
            continue
        if match := WAIVER_PART.match(line):
            part, title = f"{match.group(1)}-{match.group(2)}", match.group(3)
            letter = match.group(1)
            if i > 0 and WAIVER_APPENDIX.match(lines[i - 1]):
                i -= 1
            if marks and marks[-1].meta.section_id == letter and i - marks[-1].line <= 3:
                marks.pop()
        elif (match := WAIVER_APPENDIX.match(line)) and match.group(1) != letter:
            letter = match.group(1)
            part, title = letter, match.group(2)
        elif (match := WAIVER_QUALITY.match(line)) and letter:
            part, title = f"{letter}-QI", f"Quality Improvement: {match.group(1)}"
            if i > 0 and WAIVER_APPENDIX.match(lines[i - 1]):
                i -= 1
        if part is None or part == current:
            continue
        current = part
        title = re.sub(r"\s*\(\d+ of \d*\)?$", "", title)
        label = f"Appendix {letter}, Quality Improvement" if part.endswith("-QI") else f"Appendix {part}"
        marks.append(Mark(i, Meta(part, f"{name}, {label}", short_heading(title))))
    first = marks[0].line if marks else len(lines)
    page_marks = [Mark(line, Meta(f"p{number}", f"{name}, p. {number}", f"Page {number}"))
                  for line, number in page_starts(lines[:first])]
    return cut(lines, page_marks + marks, front=Meta("p1", f"{name}, p. 1", "Page 1"))


def by_labelled_page(lines, name) -> list[Piece]:
    """Pages that end in a printed label such as "Compliance Supplement 2025 3.2-B-16"."""
    marks, start, heading = [], 0, ""
    for i, line in enumerate(lines):
        if match := OMB_HEADING.match(line.strip()):
            heading = match.group(0)
        if match := OMB_FOOTER.match(line):
            label = match.group(1)
            marks.append(Mark(start, Meta(f"p{label}", f"{name}, p. {label}", short_heading(heading) or f"Page {label}")))
            start = i + 1
    if start < len(lines):
        marks.append(Mark(start, None))
    return cut(lines, marks, loose="prev")
