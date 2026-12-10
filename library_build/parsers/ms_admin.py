"""Mississippi Administrative Code parts, in the three layouts the library holds:

- Secretary of State PDFs of Title 23 (`Rule 1.4: Freedom of Choice`)
- Secretary of State PDFs of Title 32 manuals (`1.1.4 Case File Documentation`, numbering that may restart
  in each Subpart or Chapter)
- pages taken from a legal publisher (`===== § 32-10-1-1.0 - Mission =====`)
"""
import re

from library_build.parsers.common import Doc, Mark, Meta, Piece, build, cut, record_for, short_heading, slug
from library_build.parsers.outline import TOC_LINE, Found, increasing, number_key, numbered_headings

TITLE23_RULE = re.compile(r"^Rule (\d+\.\d+): (.+)$")
GROUPING = re.compile(r"^(?:Part \d+ Chapter \d+:|SECTION \d+|CHAPTER \d+|Chapter \d+|Subpart \d+:|TITLE|Title)")
SUBPART = re.compile(r"^Subpart (\d+):")
CHAPTER = re.compile(r"^Chapter (\d+):")
PUBLISHER_RULE = re.compile(r"^={5} (?:§ 32-\d+-\d+-|Rule 32-\d+-)(\d+\.\d+) - (.*?) ={5}$")
PUBLISHER_CHAPTER = re.compile(r"^#{8} § 32-\d+-(\d+)-\d+ - (.*?) \(.*#{8}$")
PUBLISHER_PART = re.compile(r"^={5} (?:(Subchapter|Attachment) (\w+)|(INTRODUCTION)) - (.*?) ={5}$|^={5} (INTRODUCTION) ={5}$")


def source_id(doc: Doc) -> str:
    title = re.match(r"title-(\d+)", doc.path.parent.name).group(1)
    stem = doc.stem
    part = re.match(r"part-(\d+)", stem).group(1)
    tail = "-proposed" if "PROPOSED" in stem else ""
    if match := re.match(r"part-\d+-subpart-(\d+)", stem):
        tail = "" if match.group(1) == "1" else f"-{match.group(1)}"  # the subpart-1 file holds all of Part 3
    return f"ms-admin-code-{title}-{part}{tail}"


def _base_citation(doc: Doc) -> str:
    title = re.match(r"title-(\d+)", doc.path.parent.name).group(1)
    part = re.match(r"part-(\d+)", doc.stem).group(1)
    base = f"Miss. Admin. Code, Title {title}, Part {part}" + (" (proposed)" if "PROPOSED" in doc.stem else "")
    if (match := re.match(r"part-\d+-subpart-(\d+)", doc.stem)) and match.group(1) != "1":
        base += f", Subpart {match.group(1)}"
    return base


def parse(doc: Doc):
    lines = doc.lines
    base = _base_citation(doc)
    if any(PUBLISHER_RULE.match(line) or PUBLISHER_PART.match(line) for line in lines):
        pieces = _publisher(lines, base, doc)
    elif doc.path.parent.name.startswith("title-23"):
        pieces = _title23(lines, base)
    else:
        pieces = _manual(lines, base)
    if not pieces:
        pieces = cut(lines, [], front=Meta("part", base, short_heading(doc.header["Source"].split(",")[-1])))
    record = record_for(doc, source_id(doc), doc.header["Source"], "rule", "mississippi")
    return build(record, pieces)


def _title23(lines, base):
    last = {}
    for i, line in enumerate(lines):
        if (match := TITLE23_RULE.match(line)) and "..." not in line:
            last[match.group(1)] = Found(i, match.group(1), match.group(2))
    found = increasing(sorted(last.values(), key=lambda f: f.line), lambda f: number_key(f.number))
    marks = [Mark(f.line, Meta(f.number, f"{base}, Rule {f.number}", short_heading(f.title))) for f in found]
    marks += _groupings(lines, {f.line for f in found}, after=found[0].line if found else len(lines))
    return cut(lines, marks, front=Meta("contents", f"{base}, contents", "Contents"), loose="next")


GROUP_HEADING = re.compile(r"^(?:SECTION|CHAPTER) (\d+)\b[:.]?\s*(.*)$")


def _manual(lines, base):
    blocks = _blocks(lines)
    many = len({key for key, _, _ in blocks if key}) > 1
    marks: list[Mark] = []
    for key, start, end in blocks:
        prefix_id, prefix_cite = "", ""
        if many and key:
            subpart, chapter = key
            prefix_id = f"sp{subpart}-" + (f"ch{chapter}-" if chapter else "")
            prefix_cite = f", Subpart {subpart}" + (f", Chapter {chapter}" if chapter else "")
            marks.append(Mark(start, Meta(prefix_id.rstrip("-"), base + prefix_cite, short_heading(lines[start]))))
        for f in numbered_headings(lines, start=start, end=end):
            marks.append(Mark(f.line, Meta(prefix_id + f.number, f"{base}{prefix_cite}, Rule {f.number}",
                                           short_heading(f.title))))
        groups = {}
        for i in range(start, end):
            match = GROUP_HEADING.match(lines[i])
            if match and not TOC_LINE.search(lines[i]):
                groups[match.group(1)] = (i, match.group(2))
        for number, (i, title) in groups.items():
            marks.append(Mark(i, Meta(f"{prefix_id}section-{number}", f"{base}{prefix_cite}, Section {number}",
                                      short_heading(title) or f"Section {number}")))
    taken = {m.line for m in marks}
    first = min((m.line for m in marks), default=len(lines))
    marks += _groupings(lines, taken, after=first)
    return fold_bare(cut(lines, marks, front=Meta("contents", f"{base}, contents", "Contents"), loose="next"))


def _blocks(lines):
    """(subpart, chapter) blocks; a chapter number that goes back with no new Subpart line starts the next
    subpart."""
    blocks, key, start = [], None, 0
    subpart, chapter = None, None
    for i, line in enumerate(lines):
        new = None
        if match := SUBPART.match(line):
            subpart, chapter = int(match.group(1)), None
            new = (subpart, chapter)
        elif match := CHAPTER.match(line):
            number = int(match.group(1))
            if chapter is not None and number <= chapter and (key and key[1] is not None):
                subpart = (subpart or 1) + 1
            chapter = number
            new = (subpart or 1, chapter)
        if new and new != key:
            blocks.append((key, start, i))
            key, start = new, i
    blocks.append((key, start, len(lines)))
    return [b for b in blocks if b[2] > b[1]]


def _groupings(lines, taken, after):
    return [Mark(i, None) for i, line in enumerate(lines) if i >= after and i not in taken and GROUPING.match(line)]


def _publisher(lines, base, doc):
    marks = []
    for i, line in enumerate(lines):
        if match := PUBLISHER_RULE.match(line):
            number = match.group(1)
            marks.append(Mark(i, Meta(number, f"{base}, Rule {number}", short_heading(match.group(2)))))
        elif match := PUBLISHER_CHAPTER.match(line):
            number = match.group(1)
            marks.append(Mark(i, Meta(f"ch{number}", f"{base}, Chapter {number}", short_heading(match.group(2)))))
        elif match := PUBLISHER_PART.match(line):
            kind, label, title = match.group(1), match.group(2), match.group(4)
            if kind:
                marks.append(Mark(i, Meta(slug(f"{kind} {label}"), f"{base}, Chapter 1, {kind} {label}",
                                          short_heading(title))))
            else:
                marks.append(Mark(i, Meta("introduction", f"{base}, Chapter 1, Introduction",
                                          "Introduction")))
    return cut(lines, marks, front=Meta("contents", f"{base}, contents", "Contents"), loose="next")


def fold_bare(pieces: list[Piece]) -> list[Piece]:
    """A numbered heading with no text under it joins the section after it."""
    out: list[Piece] = []
    carry = ""
    for piece in pieces:
        text = (carry + "\n\n" + piece.text) if carry else piece.text
        carry = ""
        if "\n" not in piece.text.strip() and len(piece.text.split()) <= 16 and piece.meta.section_id != "contents":
            carry = text
            continue
        out.append(Piece(piece.meta, text))
    if carry:
        if out:
            out[-1] = Piece(out[-1].meta, out[-1].text + "\n\n" + carry)
        else:
            out.append(Piece(pieces[-1].meta, carry))
    return out
