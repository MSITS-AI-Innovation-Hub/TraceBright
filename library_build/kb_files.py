"""Knowledge Base files: each section as text with a Bedrock metadata file beside it.

A section over 1,200 words is cut at paragraph breaks into pieces; each piece starts with the citation.
The exact-text section in the store is never cut.
"""
import json
import re
from pathlib import Path

from core.sources import Section

MAX_WORDS = 1200


def file_stem(section_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", section_id)


def first_line(section: Section) -> str:
    return f"{section.citation} ({section.heading})" if section.heading else section.citation


def _units(text: str) -> list[str]:
    """Paragraphs; a paragraph that is too long by itself is cut at line breaks, then between words."""
    units = []
    for paragraph in re.split(r"\n\s*\n", text):
        if len(paragraph.split()) <= MAX_WORDS // 2:
            units.append(paragraph)
            continue
        for line in paragraph.split("\n"):
            tokens = line.split(" ")
            while len(line.split()) > MAX_WORDS // 2:
                cut_at = MAX_WORDS // 2
                units.append(" ".join(tokens[:cut_at]))
                tokens = tokens[cut_at:]
                line = " ".join(tokens)
            units.append(line)
    return [unit for unit in units if unit.strip()]


def pieces(section: Section) -> list[str]:
    """The Knowledge Base texts for one section, each at most 1,200 words including its first line."""
    budget = MAX_WORDS - len(first_line(section).split()) - 6  # room for "[part 2 of 3]"
    groups: list[list[str]] = [[]]
    size = 0
    for unit in _units(section.text):
        count = len(unit.split())
        if groups[-1] and size + count > budget:
            groups.append([])
            size = 0
        groups[-1].append(unit)
        size += count
    total = len(groups)
    out = []
    for number, group in enumerate(groups, 1):
        head = first_line(section) + (f" [part {number} of {total}]" if total > 1 else "")
        out.append(head + "\n\n" + "\n\n".join(group))
    return out


def metadata(section: Section, piece: int, total: int) -> dict:
    return {"metadataAttributes": {
        "citation": section.citation,
        "source_id": section.source_id,
        "section_id": section.section_id,
        "section_ref": section.ref,
        "jurisdiction": section.jurisdiction,
        "kind": section.kind,
        "status": section.status,
        "piece": piece,
        "pieces": total,
    }}


def write_section(kb: Path, section: Section) -> int:
    """Write one section's pieces under kb/{source_id}/. Returns the number of pieces."""
    folder = kb / section.source_id
    folder.mkdir(parents=True, exist_ok=True)
    texts = pieces(section)
    stem = file_stem(section.section_id)
    for number, text in enumerate(texts, 1):
        name = f"{stem}.txt" if len(texts) == 1 else f"{stem}--{number}.txt"
        (folder / name).write_text(text + "\n", encoding="utf-8")
        (folder / f"{name}.metadata.json").write_text(
            json.dumps(metadata(section, number, len(texts)), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return len(texts)
