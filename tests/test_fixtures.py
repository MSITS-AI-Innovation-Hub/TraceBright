"""The sample files the web page is built against must be real: valid formats, and quotes that
are truly in the sections they cite."""
import json
import re
import unicodedata
from pathlib import Path

import pytest

from core.draft import Draft
from core.runs import RunStatus
from core.sources import Section

FIXTURES = Path(__file__).parent / "fixtures"


def squeeze(text: str) -> str:
    """The comparison the citation check will use: same letters, any spacing or quote style."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = text.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"[‐-―−]", "-", text)
    return re.sub(r"\s+", "", text)


def load_sections() -> dict[str, Section]:
    sections = {}
    for path in sorted((FIXTURES / "sections").rglob("*.json")):
        section = Section.model_validate(json.loads(path.read_text(encoding="utf-8")))
        sections[section.ref] = section
    return sections


@pytest.fixture(scope="module")
def draft() -> Draft:
    return Draft.model_validate(json.loads((FIXTURES / "draft-new-procedure.json").read_text(encoding="utf-8")))


def test_sample_draft_is_a_new_procedure_in_the_template(draft):
    assert draft.procedure_kind == "new"
    assert len(draft.sections) == 12
    steps = [b for b in draft.sections[6].blocks if b.kind == "step"]
    assert len(steps) == 11, "the Run 1 answer key has 11 procedure steps"


def test_sample_draft_shows_every_chip_state(draft):
    blocks = draft.blocks()
    checks = {c.check for b in blocks for c in b.citations}
    assert checks == {"verified", "not_verified"}, "the page needs one example of each check result"
    assert {b.basis for b in blocks} >= {"cited", "none_identified"}
    assert any(f.type == "missing_reference" for f in draft.flags)
    assert any(f.type == "open_question" for f in draft.flags)
    assert any(f.type == "outdated_reference" for f in draft.flags)
    assert any(f.type == "citation_not_verified" for f in draft.flags)


def test_every_cited_section_is_in_the_sample_library(draft):
    sections = load_sections()
    cited = {c.section_ref for b in draft.blocks() for c in b.citations}
    assert cited, "the sample draft cites nothing"
    missing = sorted(cited - set(sections))
    assert not missing, f"cited but not in fixtures/sections: {missing}"


def test_verified_quotes_are_really_in_their_sections(draft):
    sections = load_sections()
    wrong = []
    for block in draft.blocks():
        for citation in block.citations:
            found = squeeze(citation.quote) in squeeze(sections[citation.section_ref].text)
            if citation.check == "verified" and not found:
                wrong.append(f"{block.block_id}: {citation.label}: quote not in section")
            if citation.check == "not_verified" and citation.reason == "quote_not_found" and found:
                wrong.append(f"{block.block_id}: {citation.label}: marked not found, but it is there")
    assert not wrong, "\n".join(wrong)


def test_sample_uses_no_internal_mdrs_text(draft):
    kinds = {s.kind for s in load_sections().values()}
    assert "practice" not in kinds, "MDRS drafts must not be in committed test files"
    text = json.dumps(draft.model_dump())
    assert "Draft 1" not in text and "Director - Outline" not in text


@pytest.mark.parametrize("state", ["queued", "planning", "researching", "writing", "checking", "ready", "failed"])
def test_there_is_a_sample_status_for_each_state(state):
    path = FIXTURES / f"status-{state}.json"
    status = RunStatus.model_validate(json.loads(path.read_text(encoding="utf-8")))
    assert status.state == state
    if state == "researching":
        assert len(status.researchers) >= 3 and status.notices, "show parallel researchers and one notice"
    if state == "failed":
        assert status.error.message and status.error.saved and status.error.next_step
