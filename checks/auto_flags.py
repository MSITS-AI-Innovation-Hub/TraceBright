"""Flags that code raises, so they do not depend on the writer remembering to."""
import re

from checks import named
from checks.citation_check import about_sources, find_other_section, missing_numbers, numbers_in
from core.draft import Block, Draft, Flag
from core.errors import message_for
from core.sources import SourceStore, split_ref

OUTDATED = ("proposed", "repealed", "old_edition")
STATUS_WORDS = {"proposed": "only proposed", "repealed": "repealed", "old_edition": "from an old edition"}
# Descriptive prose (title, purpose, roles) needs no authority. Steps and the Authority section do.
AUTHORITY_SECTION = 3


def _asked_about_sampling(flags: list[Flag], block: Block) -> bool:
    """A flag already asks about the sample: on this block, or anywhere in words (the writer's own, or staff's)."""
    return any(flag.block_id == block.block_id and flag.type == "open_question" and flag.raised_by == "writer"
               or re.search(r"\bsampl\w* (?:size|parameters)|\bsample size\b", flag.text, re.I) for flag in flags)


def _next_id(flags: list[Flag]) -> int:
    numbers = [int(m.group(1)) for f in flags if (m := re.fullmatch(r"flag-(\d+)", f.flag_id))]
    return max(numbers, default=0) + 1


def _join(parts: list[str]) -> str:
    return "; ".join(dict.fromkeys(parts))


def _outdated_sources(draft: Draft, store: SourceStore) -> list[tuple[str, str]]:
    """One (first block id, flag text) per outdated source the draft cites, in draft order.

    The flag sits on the first block that cites the source and names every other block that does."""
    found: dict[str, dict] = {}
    for block in draft.blocks():
        for citation in block.citations:
            section = store.get(citation.section_ref)
            if section is None or section.status not in OUTDATED:
                continue
            row = found.setdefault(section.source_id, {"blocks": [], "citations": [], "notes": [], "section_ids": []})
            row["section_ids"].append(section.section_id)
            row["blocks"].append(block.block_id)
            row["citations"].append(section.citation)
            row["notes"].append(section.status_note or f"this source is {STATUS_WORDS[section.status]}")
    result = []
    for row in found.values():
        blocks = list(dict.fromkeys(row["blocks"]))
        where = blocks[0]
        cited_in = [b for b in blocks if not b.startswith(f"{AUTHORITY_SECTION}.")] or blocks
        text = (f"{', '.join(dict.fromkeys(row['citations']))}: {_join(row['notes']).rstrip('.')}. "
                f"Cited in {_series(cited_in)}. Check the current wording before relying on it.")
        names = [*row["citations"], *row["section_ids"]]
        result.append((where, text, names))
    return result


def _synthetic_sources(draft: Draft, store: SourceStore) -> list[tuple[str, str]]:
    """(first block that cites it, text) for each cited source that is a made-up example, not a real document.
    Staff must not take a procedure built on a stand-in for one built on their own instrument."""
    found: dict[str, tuple[str, str]] = {}
    for section in draft.sections:
        if section.number == AUTHORITY_SECTION:
            continue
        for block in section.blocks:
            for citation in block.citations:
                source = store.get(citation.section_ref)
                if source is not None and source.status == "synthetic" and source.source_id not in found:
                    title = source.citation.split(",")[0]
                    found[source.source_id] = (block.block_id, (
                        f"{title} is a made-up example used for testing, not an MDRS document. Every part of this "
                        "draft that rests on it must be checked against the instrument MDRS really uses, and the "
                        "citations replaced, before the procedure is relied on."))
    return list(found.values())


def _already_flagged(flags: list[Flag], names: list[str]) -> bool:
    """The writer already raised an outdated flag naming this source (by citation or section number)."""
    for flag in flags:
        if flag.type != "outdated_reference" or flag.raised_by != "writer":
            continue
        for name in names:
            if len(name) >= 4 and re.search(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-]|\.\d)", flag.text):
                return True
    return False


def _series(items: list[str]) -> str:
    if len(items) == 1:
        return f"block {items[0]}"
    return "blocks " + ", ".join(items[:-1]) + f" and {items[-1]}"


def _web_texts(block: Block, store: SourceStore) -> list[str]:
    texts = []
    for citation in block.citations:
        section = store.get(citation.section_ref)
        if section is not None and section.origin == "web_found":
            texts.append(f"{section.citation} was found on the web on {section.retrieved} at {section.url}. "
                         "It is not part of the saved library. Confirm it is current before relying on it.")
    return list(dict.fromkeys(texts))


def _not_verified_text(block: Block, store: SourceStore) -> str | None:
    parts = []
    for citation in block.citations:
        if citation.check == "verified" or citation.reason == "number_not_in_quote":
            continue
        detail = ""
        if citation.reason == "quote_in_other_section":
            source_id, section_id = split_ref(citation.section_ref)
            other = find_other_section(source_id, section_id, citation.quote, store) if store.get(citation.section_ref) else None
            detail = other.citation if other else ""
        parts.append(f"{citation.label}: {message_for(citation.reason, section=detail)}")
    return " ".join(parts) or None


def _number_text(block: Block, draft_block_ids: tuple[str, ...], store: SourceStore) -> str | None:
    if not any(c.reason == "number_not_in_quote" for c in block.citations):
        return None
    quotes = [c.quote for c in block.citations if c.check == "verified" or c.reason == "number_not_in_quote"]
    missing = missing_numbers(block.text, quotes, draft_block_ids, about_sources(block, store)) or ["a number"]
    return " ".join(message_for("number_not_in_quote", number=n) for n in missing)


def _unsourced_number_text(block: Block, draft_block_ids: tuple[str, ...]) -> str | None:
    """A block with no citation that states numbers: one the writer gave no authority, or a lesson block staff
    changed."""
    if block.citations or not (block.basis == "none_identified" or block.edited_by_staff):
        return None
    numbers = list(dict.fromkeys(numbers_in(block.text, draft_block_ids)))
    if not numbers:
        return None
    said = ", ".join(f'"{n}"' for n in numbers)
    return f"This says {said}, but no source is given for it. Add an authority, or confirm the number."


def _uncited_names_text(block: Block, store: SourceStore) -> str | None:
    """A block that names a law, a rule, a manual item or a numbered standard and carries no citation to it.
    The writer is sent such a block once (agents/writer.py); what still stands is told to staff here."""
    names = named.uncited(block, store)
    return named.flag_text(block, names) if names else None


SAMPLING = "sampling process"
SAMPLING_TEXT = ("The sample size, the cases sampled and how they are picked rest on MDRS practice or on nothing found: no "
                 "law, rule or standard cited here sets them. Who sets the sample size, and what happens when fewer cases "
                 "are available?")


def _sampling_text(block: Block, store: SourceStore) -> str | None:
    """The Sampling process paragraph of section 7 when nothing but MDRS's own documents stands behind it. Every
    procedure has that paragraph, and whether the writer remembers to raise the question varied with the model.
    A paragraph that follows a staff lesson is settled: staff decided it."""
    if not (block.heading or "").casefold().startswith(SAMPLING) or block.basis == "practice_lesson":
        return None
    for citation in block.citations:
        section = store.get(citation.section_ref)
        if section is not None and section.jurisdiction != "mdrs":
            return None  # a law, rule or standard is cited for it
    return SAMPLING_TEXT


def add_flags(draft: Draft, store: SourceStore, thin_angles: list[str]) -> Draft:
    """Return the draft with the flags code raises. Running it again adds nothing new."""
    flags = list(draft.flags)
    counter = _next_id(flags)
    block_ids = tuple(b.block_id for b in draft.blocks())

    def raise_flag(type_: str, block_id: str | None, text: str, same_text: bool = False,
                   same_source: str | None = None) -> None:
        nonlocal counter
        for flag in flags:
            if flag.type != type_ or flag.block_id != block_id:
                continue
            if flag.resolved and flag.raised_by == "code" and flag.text != text:
                continue  # resolved for another problem; this one is new
            if same_source is not None and flag.raised_by == "code" and not flag.text.startswith(same_source + ":"):
                continue
            if not same_text or flag.text == text:
                return
        flags.append(Flag(flag_id=f"flag-{counter}", type=type_, block_id=block_id, text=text, raised_by="code"))
        counter += 1

    for block_id, text, names in _outdated_sources(draft, store):
        if not _already_flagged(draft.flags, names):
            raise_flag("outdated_reference", block_id, text, same_source=text.partition(":")[0])

    for block_id, text in _synthetic_sources(draft, store):
        raise_flag("open_question", block_id, text, same_text=True)

    for section in draft.sections:
        for block in section.blocks:
            for text in _web_texts(block, store):
                raise_flag("open_question", block.block_id, text, same_text=True)
            if block.basis == "none_identified" and (block.kind == "step" or section.number == AUTHORITY_SECTION):
                raise_flag("missing_reference", block.block_id,
                           "No authority was found for this. Confirm none is required, or add one.")
            if section.number != AUTHORITY_SECTION and (text := _uncited_names_text(block, store)):
                raise_flag("missing_reference", block.block_id, text, same_text=bool(block.citations))
            if (text := _unsourced_number_text(block, block_ids)):
                raise_flag("number_not_in_quote", block.block_id, text)
            if section.number == 7 and (text := _sampling_text(block, store)) and not _asked_about_sampling(flags, block):
                raise_flag("open_question", block.block_id, text, same_text=True)
            if section.number == AUTHORITY_SECTION:
                continue  # its bullets list citations used elsewhere; the flags sit on the blocks that use them
            if (text := _not_verified_text(block, store)):
                raise_flag("citation_not_verified", block.block_id, text)
            if (text := _number_text(block, block_ids, store)):
                raise_flag("number_not_in_quote", block.block_id, text)

    for angle in thin_angles:
        raise_flag("thin_coverage", None, message_for("thin_coverage", angle=angle), same_text=True)

    return draft.model_copy(update={"flags": flags})


SETTLED_BY_AN_EDIT = ("citation_not_verified", "number_not_in_quote")


def drop_settled(draft: Draft, from_the_run: set[str], store: SourceStore) -> Draft:
    """The draft without the warnings code raised on a staff edit that a later edit put right.

    Only an open warning that code raised after the run goes, and only when its block no longer has the
    problem. A warning the run raised is the run's record, and one staff decided is staff's: both stay."""
    block_ids = tuple(b.block_id for b in draft.blocks())
    blocks = {b.block_id: b for b in draft.blocks()}

    def still_true(flag: Flag) -> bool:
        block = blocks.get(flag.block_id)
        if block is None:
            return False
        if flag.type == "citation_not_verified":
            return _not_verified_text(block, store) is not None
        return _number_text(block, block_ids, store) is not None or _unsourced_number_text(block, block_ids) is not None

    kept = [flag for flag in draft.flags
            if flag.raised_by != "code" or flag.resolved or flag.flag_id in from_the_run
            or flag.type not in SETTLED_BY_AN_EDIT or still_true(flag)]
    return draft if len(kept) == len(draft.flags) else draft.model_copy(update={"flags": kept})
