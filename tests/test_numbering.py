"""The numbers of quoted passages, the rule the Word file and the viewer share (export/numbering.py)."""
import json
from pathlib import Path

from core.draft import Block, Citation, Draft
from export.numbering import passage_key, passage_numbers
from tests.conftest import make_draft

FIXTURES = Path(__file__).parent / "fixtures"


def cite(ref: str, quote: str) -> Citation:
    return Citation(section_ref=ref, quote=quote, label=ref, check="verified")


def step(block_id: str, *citations: Citation) -> Block:
    return Block(block_id=block_id, kind="step", actor="Program Auditor", text="Check the file.",
                 citations=list(citations), basis="cited")


def draft_with(blocks: dict[int, list[Block]]) -> Draft:
    base = make_draft()
    return base.model_copy(update={"sections": [s.model_copy(update={"blocks": blocks.get(s.number, [])})
                                                for s in base.sections]})


def test_the_shared_fixture_is_numbered_as_the_rule_says():
    """The fixture the viewer is pinned to: the sample draft's citations and their numbers."""
    draft = Draft.model_validate(json.loads((FIXTURES / "draft-new-procedure.json").read_text(encoding="utf-8")))
    shared = json.loads((FIXTURES / "passage-numbers.json").read_text(encoding="utf-8"))
    numbers = passage_numbers(draft)
    assert [{"number": n, "section_ref": ref, "quote": quote} for (ref, quote), n in numbers.items()] == \
        shared["passages"]
    cited = [{"block_id": b.block_id, "number": numbers[passage_key(c.section_ref, c.quote)]}
             for s in draft.sections for b in s.blocks for c in b.citations]
    assert cited == shared["citations"]
    assert len(shared["passages"]) < len(shared["citations"])  # it holds passages cited more than once


def test_numbers_follow_first_appearance_through_sections_parts_and_citations():
    a, b, c, d = (cite("src#1", "the first quoted words"), cite("src#2", "the second quoted words"),
                  cite("src#1", "the third quoted words"), cite("src#3", "the fourth quoted words"))
    draft = draft_with({3: [step("3.1", b, a)], 7: [step("7.1", c, b), step("7.2", d)], 2: [step("2.1", c)]})
    numbers = passage_numbers(draft)
    assert list(numbers.values()) == [1, 2, 3, 4]
    assert numbers[passage_key("src#1", "the third quoted words")] == 1  # section 2 comes first
    assert numbers[passage_key("src#2", "the second quoted words")] == 2
    assert numbers[passage_key("src#1", "the first quoted words")] == 3
    assert numbers[passage_key("src#3", "the fourth quoted words")] == 4


def test_a_passage_is_the_same_section_and_the_same_words():
    draft = draft_with({7: [step("7.1", cite("src#1", "the same quoted words"), cite("src#2", "the same quoted words"),
                                 cite("src#1", "other quoted words here"),
                                 cite("src#1", "  the same\nquoted   words "))]})
    assert passage_numbers(draft) == {("src#1", "the same quoted words"): 1, ("src#2", "the same quoted words"): 2,
                                      ("src#1", "other quoted words here"): 3}


def test_the_numbers_read_only_the_draft():
    draft = draft_with({7: [step("7.1", cite("src#1", "the first quoted words"))]})
    before = draft.model_dump()
    assert passage_numbers(draft) == passage_numbers(draft) == {("src#1", "the first quoted words"): 1}
    assert draft.model_dump() == before
    assert passage_numbers(draft_with({})) == {}
