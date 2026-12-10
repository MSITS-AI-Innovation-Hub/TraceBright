"""The numbers of quoted passages, shared by the Word file and the on-screen viewer.

The rule: each distinct quoted passage (the same section and the same quoted words) gets one number, 1, 2, 3, in the
order it first appears, walking sections 1 to 12 in order, the parts of each in order, and each part's citations in
order. The same passage cited again keeps its number. Quoted words are compared with each run of white space taken as
one space and the ends trimmed, so a line break inside a quote does not make a new passage.
"""
import re

from core.draft import Draft

_SPACE = re.compile(r"\s+")


def passage_key(section_ref: str, quote: str) -> tuple[str, str]:
    """What makes two citations the same passage: the section and the quoted words, white space evened out."""
    return section_ref, _SPACE.sub(" ", quote).strip()


def passage_numbers(draft: Draft) -> dict[tuple[str, str], int]:
    """Each distinct quoted passage of the draft, by passage_key, with its number. Pure: reads only the draft."""
    numbers: dict[tuple[str, str], int] = {}
    for section in sorted(draft.sections, key=lambda s: s.number):
        for block in section.blocks:
            for citation in block.citations:
                numbers.setdefault(passage_key(citation.section_ref, citation.quote), len(numbers) + 1)
    return numbers
