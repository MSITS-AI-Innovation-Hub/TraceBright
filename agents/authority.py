"""Section 3 (Authority) is built by code from the citations the draft uses, so it always matches them."""
from core.draft import Block, Citation, Draft, DraftSection
from core.sources import SourceStore

AUTHORITY = 3
ORDER = {"federal": 0, "mississippi": 1, "professional": 2, "mdrs": 3}
STATUS_WORDS = {
    "old_edition": "old edition", "proposed": "proposed, not in force", "repealed": "repealed",
    "unknown": "currency not confirmed",
}


def _marker(section) -> str:
    if section.kind == "practice":
        return ""  # the label already says so
    if section.status == "synthetic":
        return " (synthetic)"
    if section.status in STATUS_WORDS:
        return f" ({STATUS_WORDS[section.status]})"
    return ""


def authority_blocks(sections: list[DraftSection], store: SourceStore) -> list[Block]:
    """One bullet per source cited outside section 3, listing the sections used, each cited once."""
    by_source: dict[str, dict[str, Citation]] = {}
    found = {}
    for draft_section in sections:
        if draft_section.number == AUTHORITY:
            continue
        for block in draft_section.blocks:
            for citation in block.citations:
                source_id = citation.section_ref.partition("#")[0]
                by_source.setdefault(source_id, {}).setdefault(citation.section_ref, citation)
                found.setdefault(citation.section_ref, store.get(citation.section_ref))

    def sort_key(source_id: str):
        first = next(iter(by_source[source_id]))
        section = found[first]
        return (ORDER.get(section.jurisdiction, 9) if section else 9, source_id)

    blocks = []
    for number, source_id in enumerate(sorted(by_source, key=sort_key), 1):
        citations = sorted(by_source[source_id].values(), key=lambda c: c.section_ref)
        first = found[citations[0].section_ref]
        text = "; ".join(c.label for c in citations) + (_marker(first) if first else "")
        blocks.append(Block(block_id=f"3.b{number}", kind="bullet", text=text, citations=citations, basis="cited"))
    return blocks


def with_authority(draft: Draft, store: SourceStore) -> Draft:
    """The draft with section 3 rebuilt from the citations of the other sections."""
    sections = [s.model_copy(update={"blocks": authority_blocks(draft.sections, store)}) if s.number == AUTHORITY else s
                for s in draft.sections]
    return draft.model_copy(update={"sections": sections})
