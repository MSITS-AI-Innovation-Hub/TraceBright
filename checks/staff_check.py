"""Staff edits are checked again by code before they are saved. Nothing the page sends about a check is
trusted: every block whose text or citations changed is checked against the stored source text, and the
others keep the result the agent's run gave them."""
from checks.auto_flags import add_flags, drop_settled
from checks.citation_check import CheckResult, check_quote, missing_numbers, with_results
from core.draft import Block, Citation, Draft, Lesson
from core.sources import Section, SourceStore


class EditRefused(ValueError):
    """The edit cannot be saved. The message is plain words for staff."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class _AnyRead:
    """For staff edits the "read during this run" rule does not apply: staff may cite any stored section."""

    def __contains__(self, section_ref: str) -> bool:
        return True


class _Remembered(SourceStore):
    """Reads each section once per check: a save checks many blocks that cite the same sections."""

    def __init__(self, store: SourceStore):
        super().__init__(store.files)
        self._seen: dict[str, Section | None] = {}

    def get(self, section_ref: str) -> Section | None:
        if section_ref not in self._seen:
            self._seen[section_ref] = super().get(section_ref)
        return self._seen[section_ref]


def _cited(citations: list[Citation]) -> list[tuple[str, str, str]]:
    return [(c.section_ref, c.quote, c.label) for c in citations]


def _changed(before: Block | None, after: Block) -> bool:
    return before is None or before.text != after.text or _cited(before.citations) != _cited(after.citations)


def _where(block: Block) -> str:
    return f"Step {block.block_id}" if block.kind == "step" else f"Item {block.block_id}"


def _recheck(block: Block, agent: dict[tuple[str, str], Citation], store: SourceStore,
             block_ids: tuple[str, ...]) -> Block:
    citations, results = [], []
    for citation in block.citations:
        own = agent.get((citation.section_ref, citation.quote))
        section = store.get(citation.section_ref)
        if own is None and section is None:
            raise EditRefused(f"{_where(block)} cites a source that is not in the TraceBright library "
                              f"({citation.section_ref}). Remove that citation, or cite a section from the library.")
        label = own.label if own is not None else section.citation
        citations.append(citation.model_copy(update={"label": label}))
        if own is not None and own.check != "verified" and own.reason != "number_not_in_quote":
            results.append(CheckResult(False, own.reason))  # the quote itself failed; editing the text cannot fix it
        else:
            results.append(check_quote(citation.section_ref, citation.quote, store, _AnyRead()))
    block = block.model_copy(update={"citations": citations, "edited_by_staff": True})
    return with_results(block, results, store, block_ids)


def recheck_edits(original: Draft, edited: Draft, store: SourceStore) -> Draft:
    """The draft staff sent, with every citation's check set by code and the flags code raises.

    `original` is the agent's checked draft. Raises EditRefused when a citation names a section that is not
    in the library or the run's saved captures."""
    store = _Remembered(store)
    agent_blocks = {b.block_id: b for b in original.blocks()}
    agent_citations = {(c.section_ref, c.quote): c for b in original.blocks() for c in b.citations}
    block_ids = tuple(b.block_id for b in edited.blocks())
    sections = []
    for section in edited.sections:
        blocks = []
        for block in section.blocks:
            before = agent_blocks.get(block.block_id)
            if _changed(before, block):
                block = _recheck(block, agent_citations, store, block_ids)
            else:
                # as the run left it: its check results, and not marked edited when an edit was undone
                block = block.model_copy(update={"citations": before.citations, "edited_by_staff": before.edited_by_staff})
            blocks.append(block)
        sections.append(section.model_copy(update={"blocks": blocks}))
    checked = edited.model_copy(update={"sections": sections, "model": original.model})
    return drop_settled(add_flags(checked, store, []), {f.flag_id for f in original.flags}, store)


def warn_lessons(lessons: list[Lesson], final: Draft) -> list[Lesson]:
    """A lesson is MDRS practice, never law. Each lesson records what the part staff edited cited, and when code
    doubts the part (its quote was not found word for word, or the edit states a number the quoted words do not
    hold) one plain sentence saying so. A later draft that follows the lesson raises that sentence as an open
    item on the part, so practice never silently stands where a source says otherwise."""
    blocks = {b.block_id: b for b in final.blocks()}
    block_ids = tuple(blocks)
    warned = []
    for lesson in lessons:
        block = blocks.get(lesson.block_id)
        citations = block.citations if block else []
        cited = list(dict.fromkeys(c.label for c in citations))
        unfound = list(dict.fromkeys(c.label for c in citations
                                     if c.check != "verified" and c.reason != "number_not_in_quote"))
        held = [c for c in citations if c.check == "verified" or c.reason == "number_not_in_quote"]
        number_doubt = block is not None and any(c.reason == "number_not_in_quote" for c in citations)
        numbers = missing_numbers(block.text, [c.quote for c in held], block_ids, [c.label for c in citations]) \
            if number_doubt else []
        doubts = []
        if unfound:
            doubts.append(f"The part staff edited cited {'; '.join(unfound)}, but its quoted words were not found "
                          "word for word there. Check the practice against the source.")
        if number_doubt:
            said = ", ".join(f'"{n}"' for n in numbers) or "a number the edit states"
            sources = "; ".join(dict.fromkeys(c.label for c in held))
            doubts.append(f"The part staff edited cited {sources}, whose quoted words do not hold {said}. Staff "
                          "decide whether the practice or the source applies.")
        warned.append(lesson.model_copy(update={"cited": cited, "doubt": " ".join(doubts) or None}))
    return warned
