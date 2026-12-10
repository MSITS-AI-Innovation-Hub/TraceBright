import json
import shutil
from pathlib import Path

import pytest

from checks.auto_flags import add_flags
from checks.citation_check import check_draft
from core.draft import Block, Citation, Draft, Flag
from core.runs import ReadLog
from core.sources import Section, open_store
from tests.conftest import make_draft

FIXTURES = Path(__file__).parent / "fixtures"
CODE_QUOTE = "shall have organizational status outside the agency's staff or line management functions"


@pytest.fixture
def store(tmp_path):
    shutil.copytree(FIXTURES / "sections", tmp_path / "sections")
    return open_store(str(tmp_path))


def with_blocks(*blocks: Block) -> Draft:
    base = make_draft()
    return base.model_copy(update={"sections": [
        s.model_copy(update={"blocks": list(blocks)}) if s.number == 7 else s for s in base.sections]})


def cited(block_id, ref, quote, text="The Program Auditor reads the rule.", reason=None):
    check = "verified" if reason is None else "not_verified"
    return Block(block_id=block_id, kind="step", actor="Program Auditor", text=text, basis="cited",
                 citations=[Citation(section_ref=ref, quote=quote, label="label", check=check, reason=reason)])


def of_type(draft, type_):
    return [f for f in draft.flags if f.type == type_]


def test_old_edition_source_raises_an_outdated_flag_with_the_note(store):
    draft = add_flags(with_blocks(cited("7.1", "ms-code-25-65#25-65-9", CODE_QUOTE)), store, [])
    [flag] = of_type(draft, "outdated_reference")
    assert flag.block_id == "7.1" and flag.raised_by == "code" and not flag.resolved
    assert "2013 edition" in flag.text


@pytest.mark.parametrize("status", ["proposed", "repealed"])
def test_proposed_and_repealed_sources_are_flagged(store, status):
    store.put(Section(source_id="rule-x", section_id="1", citation="Rule X 1", heading="h", text="t" * 50,
                      kind="rule", jurisdiction="mississippi", status=status, url="https://example.gov",
                      retrieved="2026-11-26"))
    draft = add_flags(with_blocks(cited("7.1", "rule-x#1", "t" * 30)), store, [])
    [flag] = of_type(draft, "outdated_reference")
    assert "Rule X 1" in flag.text and status.replace("_", " ") in flag.text


def test_in_force_source_is_not_flagged(store):
    draft = add_flags(with_blocks(cited("7.1", "34-cfr-361#361.47",
                                        "must maintain for each applicant and eligible individual")), store, [])
    assert draft.flags == []


def test_web_found_source_says_when_and_where(store):
    store.put(Section(source_id="web-gov", section_id="a", citation="Agency page", heading="h", text="t" * 50,
                      kind="guidance", jurisdiction="federal", status="unknown", url="https://example.gov/page",
                      retrieved="2026-11-20", origin="web_found"))
    draft = add_flags(with_blocks(cited("7.1", "web-gov#a", "t" * 30)), store, [])
    [flag] = of_type(draft, "open_question")
    assert "2026-11-20" in flag.text and "https://example.gov/page" in flag.text


def test_block_with_no_authority_gets_missing_reference(store):
    step = Block(block_id="7.1", kind="step", actor="Program Auditor", text="The auditor sets the sample.",
                 basis="none_identified")
    draft = add_flags(with_blocks(step), store, [])
    [flag] = of_type(draft, "missing_reference")
    assert flag.block_id == "7.1"


def test_descriptive_paragraph_without_authority_is_not_flagged(store):
    paragraph = Block(block_id="7.p1", kind="paragraph", text="This explains the scope.", basis="none_identified")
    assert add_flags(with_blocks(paragraph), store, []).flags == []


def test_thin_angle_flag_uses_the_plain_message(store):
    draft = add_flags(with_blocks(), store, ["records retention"])
    [flag] = of_type(draft, "thin_coverage")
    assert flag.block_id is None and "records retention" in flag.text


def test_failed_citation_gets_a_flag_with_a_plain_message(store):
    block = cited("7.1", "34-cfr-361#361.47", "x" * 30, reason="quote_not_found")
    [flag] = of_type(add_flags(with_blocks(block), store, []), "citation_not_verified")
    assert flag.block_id == "7.1" and "label" in flag.text and "quote_not_found" not in flag.text


def test_other_section_flag_names_the_section(store):
    block = cited("7.1", "34-cfr-361#361.47", "individualized plan for employment must be developed as soon as possible",
                  reason="quote_in_other_section")
    [flag] = of_type(add_flags(with_blocks(block), store, []), "citation_not_verified")
    assert "34 CFR 361.45" in flag.text


def test_number_failure_gets_its_own_flag_naming_the_number(store):
    block = cited("7.1", "34-cfr-361#361.41", "an eligibility determination must be made within 60 days",
                  text="Decide within 90 days.", reason="number_not_in_quote")
    draft = add_flags(with_blocks(block), store, [])
    [flag] = of_type(draft, "number_not_in_quote")
    assert "90" in flag.text and of_type(draft, "citation_not_verified") == []


def test_running_twice_adds_nothing(store):
    draft = Draft.model_validate(json.loads((FIXTURES / "draft-new-procedure.json").read_text(encoding="utf-8")))
    once = add_flags(draft, store, ["records retention"])
    twice = add_flags(once, store, ["records retention"])
    assert twice.flags == once.flags


def test_writer_flag_on_the_same_block_is_not_duplicated(store):
    block = cited("7.1", "34-cfr-361#361.47", "x" * 30, reason="quote_not_found")
    draft = with_blocks(block).model_copy(update={"flags": [
        Flag(flag_id="flag-1", type="citation_not_verified", block_id="7.1", text="writer note", raised_by="writer")]})
    assert len(add_flags(draft, store, []).flags) == 1


def test_resolved_flag_is_not_raised_again(store):
    draft = add_flags(with_blocks(cited("7.1", "ms-code-25-65#25-65-9", CODE_QUOTE)), store, [])
    draft.flags[0].resolved = True
    assert len(add_flags(draft, store, []).flags) == 1


def test_new_ids_continue_after_existing_ones(store):
    draft = with_blocks(cited("7.1", "ms-code-25-65#25-65-9", CODE_QUOTE)).model_copy(update={"flags": [
        Flag(flag_id="flag-7", type="open_question", text="Who signs?", raised_by="writer")]})
    assert [f.flag_id for f in add_flags(draft, store, ["x"]).flags] == ["flag-7", "flag-8", "flag-9"]


def test_does_not_change_the_input(store):
    draft = with_blocks(cited("7.1", "ms-code-25-65#25-65-9", CODE_QUOTE))
    add_flags(draft, store, ["x"])
    assert draft.flags == []


def test_check_then_flag_on_the_sample_draft(store):
    draft = Draft.model_validate(json.loads((FIXTURES / "draft-new-procedure.json").read_text(encoding="utf-8")))
    log = ReadLog()
    for source in ("34-cfr-361", "crm-synthetic", "ms-admin-code-32-21", "ms-code-25-65"):
        for section_id, _ in store.list_source(source):
            log.add(f"{source}#{section_id}")
    checked, failed = check_draft(draft, store, log)
    flagged = add_flags(checked, store, [])
    new = [f for f in flagged.flags if f not in draft.flags]
    assert failed == ["7.6"]
    assert [(f.type, f.block_id) for f in of_type(flagged, "citation_not_verified")] == [("citation_not_verified", "7.6")]
    assert all(f.raised_by == "code" for f in new)


def authority_bullet(block_id, ref, quote):
    return Block(block_id=block_id, kind="bullet", text="Mississippi Code", basis="cited",
                 citations=[Citation(section_ref=ref, quote=quote, label="label", check="verified")])


def test_an_outdated_source_is_flagged_once_on_its_first_block_naming_every_block(store):
    base = make_draft()
    sections = []
    for s in base.sections:
        if s.number == 3:
            s = s.model_copy(update={"blocks": [authority_bullet("3.b1", "ms-code-25-65#25-65-9", CODE_QUOTE)]})
        if s.number == 7:
            s = s.model_copy(update={"blocks": [cited("7.1", "ms-code-25-65#25-65-9", CODE_QUOTE),
                                                cited("7.2", "ms-code-25-65#25-65-9", CODE_QUOTE),
                                                cited("7.3", "ms-code-25-65#25-65-9", CODE_QUOTE)]})
        sections.append(s)
    draft = add_flags(base.model_copy(update={"sections": sections, "flags": []}), store, [])
    [flag] = of_type(draft, "outdated_reference")
    assert flag.block_id == "3.b1"
    assert "blocks 7.1, 7.2 and 7.3" in flag.text and "3.b1" not in flag.text.partition("Cited in")[2]
    assert flag.text.count("2013 edition") == 1


def test_two_outdated_sources_on_one_block_get_a_flag_each(store):
    store.put(Section(source_id="rule-x", section_id="1", citation="Rule X 1", heading="h", text="t" * 50,
                      kind="rule", jurisdiction="mississippi", status="proposed", url="https://example.gov",
                      retrieved="2026-11-26"))
    block = cited("7.1", "ms-code-25-65#25-65-9", CODE_QUOTE)
    block = block.model_copy(update={"citations": block.citations + [
        Citation(section_ref="rule-x#1", quote="t" * 30, label="Rule X 1", check="verified")]})
    draft = add_flags(with_blocks(block), store, [])
    flags = of_type(draft, "outdated_reference")
    assert len(flags) == 2 and {f.block_id for f in flags} == {"7.1"}
    assert len(add_flags(draft, store, []).flags) == len(draft.flags)


def test_a_failed_citation_listed_in_section_3_is_flagged_only_where_it_is_used(store):
    base = make_draft()
    failed = Citation(section_ref="34-cfr-361#361.41", quote="an eligibility determination must be made within 60 days",
                      label="34 CFR 361.41", check="not_verified", reason="number_not_in_quote")
    bullet = Block(block_id="3.b1", kind="bullet", text="34 CFR 361.41", basis="cited", citations=[failed])
    step = Block(block_id="7.1", kind="step", actor="Program Auditor", text="Decide within 90 days.", basis="cited",
                 citations=[failed])
    sections = [s.model_copy(update={"blocks": [bullet] if s.number == 3 else [step] if s.number == 7 else []})
                for s in base.sections]
    draft = add_flags(base.model_copy(update={"sections": sections, "flags": []}), store, [])
    assert [(f.type, f.block_id) for f in draft.flags] == [("number_not_in_quote", "7.1")]
    assert "90" in draft.flags[0].text


def test_a_source_the_writer_already_flagged_as_outdated_is_not_flagged_again(store):
    writer_flag = Flag(flag_id="flag-1", type="outdated_reference", block_id=None, raised_by="writer",
                       text="Mississippi Code §§ 25-65-9 and 25-65-15 are stored only in the 2013 edition.")
    draft = with_blocks(cited("7.1", "ms-code-25-65#25-65-9", CODE_QUOTE)).model_copy(update={"flags": [writer_flag]})
    assert add_flags(draft, store, []).flags == [writer_flag]
    other = writer_flag.model_copy(update={"text": "Rule 1.1.4 of Part 21 may be out of date."})
    draft = draft.model_copy(update={"flags": [other]})
    assert [f.raised_by for f in add_flags(draft, store, []).flags] == ["writer", "code"]


# review finding M2: numbers with no source behind them

@pytest.mark.parametrize("block", [
    Block(block_id="7.p2", kind="paragraph", text="The Program Auditor samples 25 cases per quarter.",
          basis="none_identified"),
    Block(block_id="7.b1", kind="bullet", text="Keep the file for three years.", basis="none_identified"),
    Block(block_id="7.2", kind="step", actor="Program Auditor", text="Review 40 cases.", basis="none_identified"),
    Block(block_id="7.3", kind="step", actor="Program Auditor", text="Review 40 cases.", basis="practice_lesson",
          edited_by_staff=True),
])
def test_a_number_with_no_source_is_flagged_whatever_the_block(store, block):
    draft = add_flags(with_blocks(block), store, [])
    [flag] = of_type(draft, "number_not_in_quote")
    assert flag.block_id == block.block_id and flag.raised_by == "code"
    assert any(n in flag.text for n in ("25", "3", "40"))


def test_numbers_outside_section_7_are_flagged_too(store):
    base = make_draft()
    paragraph = Block(block_id="11.p1", kind="paragraph", text="Records are kept for 5 years.", basis="none_identified")
    draft = base.model_copy(update={"sections": [
        s.model_copy(update={"blocks": [paragraph]}) if s.number == 11 else s for s in base.sections]})
    [flag] = of_type(add_flags(draft, store, []), "number_not_in_quote")
    assert flag.block_id == "11.p1" and "5" in flag.text


def test_a_lesson_block_the_writer_wrote_and_text_with_no_numbers_are_not_flagged(store):
    lesson = Block(block_id="7.2", kind="step", actor="Program Auditor", text="Review 40 cases.",
                   basis="practice_lesson", lesson_id="l1")
    plain = Block(block_id="7.p1", kind="paragraph", text="This explains the scope [to be set].",
                  basis="none_identified")
    assert of_type(add_flags(with_blocks(lesson, plain), store, []), "number_not_in_quote") == []


def test_a_resolved_flag_comes_back_when_the_problem_changes(store):
    block = Block(block_id="7.p2", kind="paragraph", text="Sample 25 cases.", basis="none_identified")
    draft = add_flags(with_blocks(block), store, [])
    draft.flags[0].resolved = True
    assert len(of_type(add_flags(draft, store, []), "number_not_in_quote")) == 1
    changed = with_blocks(block.model_copy(update={"text": "Sample 30 cases."})).model_copy(
        update={"flags": draft.flags})
    flags = of_type(add_flags(changed, store, []), "number_not_in_quote")
    assert [f.resolved for f in flags] == [True, False] and "30" in flags[1].text


def test_a_block_with_no_citation_that_names_the_law_is_flagged(store):
    lesson = Block(block_id="7.9", kind="step", actor="Program Auditor", basis="practice_lesson", lesson_id="l1",
                   text="Federal regulation 34 CFR 361.47 requires the Program Auditor to note missing documents.")
    paragraph = Block(block_id="5.p1", kind="paragraph", basis="none_identified",
                      text="Under Mississippi Code § 25-65-9 the unit is independent.")
    plain = Block(block_id="7.8", kind="step", actor="Program Auditor", basis="practice_lesson", lesson_id="l1",
                  text="The Program Auditor notes missing documents on the review sheet.")
    draft = add_flags(with_blocks(lesson, plain, paragraph), store, [])
    named = [f for f in draft.flags if f.type == "missing_reference" and f.block_id in ("7.9", "5.p1", "7.8")]
    assert sorted(f.block_id for f in named) == ["5.p1", "7.9"]
    assert "34 CFR 361.47" in next(f.text for f in named if f.block_id == "7.9")


# the sampling question, raised by code when the writer does not

def _sampling_draft(citations=(), basis=None, flags=(), heading="Sampling process"):
    from core.draft import Block
    from tests.conftest import make_draft
    draft = make_draft()
    block = Block(block_id="7.p2", kind="paragraph", heading=heading, citations=list(citations),
                  text="The Program Auditor selects cases from the caseload. The sample size is [to be set].",
                  basis=basis or ("cited" if citations else "none_identified"))
    draft.sections[6].blocks = [block, *draft.sections[6].blocks]
    draft.flags = list(flags)
    return draft


def test_a_sampling_paragraph_with_no_law_behind_it_gets_the_question_from_code(tmp_path):
    from checks.auto_flags import SAMPLING_TEXT, add_flags
    from core.draft import Citation, Flag
    from tests.fakeweb import load_fixture_sections, make_run
    store = make_run(tmp_path, load_fixture_sections()).store
    flagged = add_flags(_sampling_draft(), store, [])
    asked = [f for f in flagged.flags if f.block_id == "7.p2"]
    assert [(f.type, f.raised_by, f.text) for f in asked] == [("open_question", "code", SAMPLING_TEXT)]
    assert "sample size" in SAMPLING_TEXT and "fewer cases" in SAMPLING_TEXT
    assert len(add_flags(flagged, store, []).flags) == len(flagged.flags)
    manual = Citation(section_ref="crm-synthetic#CRM-2.1", quote="Was eligibility decided within 60 days of the application?",
                      label="Case Review Manual, CRM-2.1", check="verified")
    assert any(f.text == SAMPLING_TEXT for f in add_flags(_sampling_draft([manual]), store, []).flags)  # MDRS practice only
    law = Citation(section_ref="34-cfr-361#361.47", quote="must maintain for each applicant and eligible individual a record of services",
                   label="34 CFR 361.47", check="verified")
    assert not any(f.text == SAMPLING_TEXT for f in add_flags(_sampling_draft([law]), store, []).flags)
    own = Flag(flag_id="flag-1", type="open_question", block_id=None, raised_by="writer",
               text="Who sets the sample size, and what if fewer cases are available?")
    assert not any(f.text == SAMPLING_TEXT for f in add_flags(_sampling_draft(flags=[own]), store, []).flags)
    assert not any(f.text == SAMPLING_TEXT for f in add_flags(_sampling_draft(heading="Tools and instruments"), store, []).flags)


def test_a_cited_source_that_is_a_made_up_example_is_flagged_once_by_code(tmp_path):
    from checks.auto_flags import add_flags
    from core.draft import Block, Citation
    from tests.conftest import make_draft
    from tests.fakeweb import load_fixture_sections, make_run
    store = make_run(tmp_path, load_fixture_sections()).store
    item = Citation(section_ref="crm-synthetic#CRM-2.1", quote="Was eligibility decided within 60 days of the application?",
                    label="Case Review Manual, CRM-2.1", check="verified")
    draft = make_draft()
    draft.sections[6].blocks = [Block(block_id=f"7.{n}", kind="step", actor="Program Auditor", basis="cited", citations=[item],
                                      text="The Program Auditor checks the eligibility decision date.") for n in (1, 2)]
    flagged = add_flags(draft, store, [])
    made_up = [f for f in flagged.flags if "made-up example" in f.text]
    assert len(made_up) == 1 and made_up[0].block_id == "7.1" and made_up[0].raised_by == "code"
    assert "not an MDRS document" in made_up[0].text and len(add_flags(flagged, store, []).flags) == len(flagged.flags)
    assert not [f for f in add_flags(make_draft(), store, []).flags if "made-up" in f.text]  # real sources: no such flag
