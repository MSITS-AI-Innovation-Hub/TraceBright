"""Follow the trail: sections that the sources read name as their authority, but nobody has read or cited yet.

A checklist item often ends "Authority: 34 CFR 361.41(b)(1)". Code finds such sections in the text read for the
researchers and gives them to follow-up researchers that start with the others. A researcher that reads more
with its tools may turn up further ones in its quotes; those go to one more short follow-up.
"""
import re

from core.draft import Finding
from core.runs import Angle
from core.sources import Section, SourceStore

ANGLE_NAME = "Sections the sources point to"
MAX_SECTIONS = 12
PER_ANGLE = 5  # more than this go to another follow-up researcher, working at the same time

_PATTERNS = [
    (re.compile(r"Miss\.?\s*Admin\.?\s*Code,?\s*Title\s*(\d+),?\s*Part\s*(\d+),?\s*Rule\s*(\d+(?:\.\d+)*)", re.I),
     lambda m: f"Miss. Admin. Code, Title {m[1]}, Part {m[2]}, Rule {m[3]}"),
    (re.compile(r"(\d+)\s*C\.?\s*F\.?\s*R\.?\s*(?:§+\s*)?(\d+\.\d+)"), lambda m: f"{m[1]} CFR {m[2]}"),
    (re.compile(r"(?:Mississippi Code|Miss\.?\s*Code(?:\s*Ann\.?)?)\s*(?:§+\s*)?(\d+-\d+-\d+)", re.I),
     lambda m: f"Mississippi Code § {m[1]}"),
]


def citations_in(text: str) -> list[str]:
    """Citations written in a quote, in the order they appear."""
    found = []
    for pattern, cite in _PATTERNS:
        found += [(m.start(), cite(m)) for m in pattern.finditer(text)]
    return [citation for _, citation in sorted(found)]


def pointed_to(findings: list[Finding], store: SourceStore, limit: int = MAX_SECTIONS,
               known: set[str] | frozenset[str] = frozenset()) -> list[Section]:
    """Held sections the quotes name that no finding cites and nobody is reading (`known`), first named first."""
    cited = {f.section_ref for f in findings} | set(known)
    result: dict[str, Section] = {}
    for finding in findings:
        for citation in citations_in(finding.quote):
            section = store.find_by_citation(citation)
            if section and section.ref not in cited and section.ref not in result:
                result[section.ref] = section
    return list(result.values())[:limit]


def pointed_from(sections: list[Section], store: SourceStore, known: set[str],
                 limit: int = MAX_SECTIONS) -> list[tuple[Section, Section]]:
    """(held section, the section that names it) for each section the texts name that is not in `known`,
    first named first."""
    result: dict[str, tuple[Section, Section]] = {}
    for citing in sections:
        for citation in citations_in(citing.text):
            section = store.find_by_citation(citation)
            if section and section.ref not in known and section.ref not in result:
                result[section.ref] = (section, citing)
    return list(result.values())[:limit]


def follow_up_angles(pointed: list, start: int = 0) -> list[tuple[Angle, list[Section]]]:
    """One follow-up angle per five sections or fewer, shared out evenly, each with the sections it reads.
    `pointed` holds sections, or (section, the section that names it) pairs. `start` numbers the angles after
    follow-ups already made."""
    pairs = [item if isinstance(item, tuple) else (item, None) for item in pointed]
    count = -(-len(pairs) // PER_ANGLE)
    size = -(-len(pairs) // count) if count else 0
    chunks = [pairs[i:i + size] for i in range(0, len(pairs), size)] if size else []
    return [(follow_up_angle(chunk, "" if start + n == 0 else f" ({start + n + 1})"), [section for section, _ in chunk])
            for n, chunk in enumerate(chunks)]


def follow_up_angle(pointed: list, suffix: str = "") -> Angle:
    pairs = [item if isinstance(item, tuple) else (item, None) for item in pointed]
    names = "; ".join(f"{section.citation} (ref {section.ref}" + (f", named by {citing.citation})" if citing else ")")
                      for section, citing in pairs)
    return Angle(name=ANGLE_NAME + suffix, toolsets=["library"], question=(
        "The sources read for this request name these sections as their authority, but no finding cites them yet: "
        f"{names}. Make one finding from each, every one of them, that states what it requires on the point the "
        "source naming it raises. Read with read_section any that is not already in front of you (all in one "
        "turn). Do not search for anything else."))
