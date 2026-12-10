"""Review finding H1: staff edits are checked again by code before they are saved."""
import shutil
from pathlib import Path

import pytest

from checks.staff_check import EditRefused, recheck_edits, warn_lessons
from core.draft import Block, Citation, Lesson
from core.sources import open_store
from tests.conftest import make_draft

FIXTURES = Path(__file__).parent / "fixtures"
SIXTY = "an eligibility determination must be made within 60 days"


@pytest.fixture
def store(tmp_path):
    shutil.copytree(FIXTURES / "sections", tmp_path / "sections")
    return open_store(str(tmp_path))


def agent_draft():
    step = Block(block_id="7.1", kind="step", actor="Program Auditor", text="Decide eligibility within 60 days.",
                 basis="cited", citations=[Citation(section_ref="34-cfr-361#361.41", quote=SIXTY,
                                                    label="34 CFR 361.41 (Eligibility)", check="verified")])
    base = make_draft()
    return base.model_copy(update={"sections": [
        s.model_copy(update={"blocks": [step]}) if s.number == 7 else s for s in base.sections]})


def with_step(draft, **changes):
    copy = draft.model_copy(deep=True)
    for section in copy.sections:
        section.blocks = [b.model_copy(update=changes) if b.block_id == "7.1" else b for b in section.blocks]
    return copy


def step(draft):
    return next(b for b in draft.blocks() if b.block_id == "7.1")


def test_an_edited_number_is_checked_again_whatever_the_page_says(store):
    original = agent_draft()
    sent = with_step(original, text="Decide eligibility within 45 days.")  # the page still says "verified"
    saved = recheck_edits(original, sent, store)
    citation = step(saved).citations[0]
    assert (citation.check, citation.reason) == ("not_verified", "number_not_in_quote")
    assert step(saved).edited_by_staff
    [flag] = [f for f in saved.flags if f.type == "number_not_in_quote"]
    assert flag.block_id == "7.1" and "45" in flag.text and flag.raised_by == "code"


def test_a_spelled_number_the_quote_holds_passes(store):
    original = agent_draft()
    saved = recheck_edits(original, with_step(original, text="Decide eligibility within sixty days."), store)
    assert step(saved).citations[0].check == "verified" and step(saved).edited_by_staff


def test_an_unchanged_block_keeps_the_agents_result_not_the_pages(store):
    original = agent_draft()
    failed = step(original).citations[0].model_copy(update={"check": "not_verified", "reason": "not_read_this_run"})
    original = with_step(original, citations=[failed])
    sent = with_step(original, citations=[failed.model_copy(update={"check": "verified", "reason": None})])
    saved = recheck_edits(original, sent, store)
    assert (step(saved).citations[0].check, step(saved).citations[0].reason) == ("not_verified", "not_read_this_run")
    assert not step(saved).edited_by_staff


def test_a_citation_to_a_section_not_in_the_library_is_refused(store):
    original = agent_draft()
    invented = Citation(section_ref="made-up-source#1", quote="Destroy every case file after three days.",
                        label="45 CFR 999.1 (Invented)", check="verified")
    sent = with_step(original, text="Destroy the case file after 3 days.", citations=[invented])
    with pytest.raises(EditRefused) as refused:
        recheck_edits(original, sent, store)
    assert "7.1" in refused.value.message and "library" in refused.value.message


def test_a_new_citation_to_a_real_section_is_checked_without_the_read_rule(store):
    original = agent_draft()
    real = Citation(section_ref="34-cfr-361#361.47", label="Made up label", check="not_verified",
                    reason="quote_not_found",
                    quote="must maintain for each applicant and eligible individual a record of services")
    wrong = real.model_copy(update={"quote": "must destroy for each applicant every record of services"})
    saved = recheck_edits(original, with_step(original, text="Keep a record of services.", citations=[real, wrong]),
                          store)
    first, second = step(saved).citations
    assert (first.check, first.label) == ("verified", "34 CFR 361.47")  # the label comes from the library
    assert (second.check, second.reason) == ("not_verified", "quote_not_found")
    assert any(f.type == "citation_not_verified" and f.block_id == "7.1" for f in saved.flags)


def test_the_agents_label_is_kept_for_its_own_quote(store):
    original = agent_draft()
    relabelled = step(original).citations[0].model_copy(update={"label": "45 CFR 999.1 (Invented)"})
    saved = recheck_edits(original, with_step(original, citations=[relabelled]), store)
    assert step(saved).citations[0].label == "34 CFR 361.41 (Eligibility)"


def test_a_block_staff_add_is_checked_and_marked(store):
    original = agent_draft()
    added = Block(block_id="7.9", kind="paragraph", text="Sample 25 cases a quarter.", basis="none_identified")
    sent = original.model_copy(deep=True)
    sent.sections[6].blocks.append(added)
    saved = recheck_edits(original, sent, store)
    block = next(b for b in saved.blocks() if b.block_id == "7.9")
    assert block.edited_by_staff
    assert any(f.type == "number_not_in_quote" and f.block_id == "7.9" for f in saved.flags)


def test_a_lesson_from_an_edit_that_states_a_number_the_source_does_not_hold_carries_the_doubt(store):
    original = agent_draft()
    final = recheck_edits(original, with_step(original, text="Decide eligibility within 45 days."), store)
    lesson = Lesson(lesson_id="l1", procedure="p", block_id="7.1", before="a", after=step(final).text,
                    date="2026-11-27", run_id="run-test")
    [warned] = warn_lessons([lesson], final)
    assert warned.cited == ["34 CFR 361.41 (Eligibility)"]
    assert warned.doubt == ('The part staff edited cited 34 CFR 361.41 (Eligibility), whose quoted words do not hold '
                            '"45". Staff decide whether the practice or the source applies.')
    assert warned.staff_note is None  # staff's own notes only
    assert "verified" not in Lesson.model_fields  # a lesson never carries a check result
    good = recheck_edits(original, with_step(original, text="Decide eligibility within sixty days."), store)
    [plain] = warn_lessons([lesson], good)
    assert plain.doubt is None and plain.cited == ["34 CFR 361.41 (Eligibility)"]


def test_a_lesson_from_a_part_whose_quote_was_not_found_carries_the_doubt(store):
    original = agent_draft()
    changed = Citation(section_ref="34-cfr-361#361.41", quote="an eligibility decision is made by the counselor alone",
                       label="34 CFR 361.41 (Eligibility)", check="verified")
    final = recheck_edits(original, with_step(original, text="The counselor alone decides eligibility.",
                                              citations=[changed]), store)
    lesson = Lesson(lesson_id="l1", procedure="p", block_id="7.1", before="a", after=step(final).text,
                    date="2026-11-27", run_id="run-test")
    [warned] = warn_lessons([lesson], final)
    assert "not found word for word" in warned.doubt and "34 CFR 361.41" in warned.doubt
    assert "verified" not in warned.doubt


def test_a_warning_code_raised_on_a_staff_edit_goes_when_the_edit_is_put_right(store):
    """Found on the deployed page, 2026-11-27: a quote changed and then restored left "the quoted words were
    not found" open beside a citation marked found."""
    original = agent_draft()
    wrong = recheck_edits(original, with_step(original, text="Decide eligibility within 45 days."), store)
    assert [f.type for f in wrong.flags if f.raised_by == "code"] == ["number_not_in_quote"]
    right = recheck_edits(original, with_step(wrong, text="Decide eligibility within 60 days."), store)
    assert step(right).citations[0].check == "verified" and not step(right).edited_by_staff
    assert [f for f in right.flags if f.raised_by == "code"] == []


def test_a_changed_quote_put_back_loses_its_warning(store):
    original = agent_draft()
    bad = step(original).citations[0].model_copy(update={"quote": SIXTY.replace("made", "zebra")})
    wrong = recheck_edits(original, with_step(original, citations=[bad]), store)
    assert [f.type for f in wrong.flags if f.raised_by == "code"] == ["citation_not_verified"]
    right = recheck_edits(original, with_step(wrong, citations=step(original).citations), store)
    assert [f for f in right.flags if f.raised_by == "code"] == []


def test_a_warning_staff_already_decided_and_one_from_the_run_both_stay(store):
    original = agent_draft()
    wrong = recheck_edits(original, with_step(original, text="Decide eligibility within 45 days."), store)
    decided = wrong.model_copy(update={"flags": [f.model_copy(update={"resolved": True, "resolution_note": "Seen."})
                                                 for f in wrong.flags]})
    right = recheck_edits(original, with_step(decided, text="Decide eligibility within 60 days."), store)
    assert [f.resolution_note for f in right.flags if f.raised_by == "code"] == ["Seen."]
    # a warning the run itself raised is the run's record: it stays for staff to decide
    failed = step(original).citations[0].model_copy(update={"check": "not_verified", "reason": "quote_not_found",
                                                             "quote": "words that are not there"})
    from checks.auto_flags import add_flags
    run = add_flags(with_step(original, citations=[failed]), store, [])
    assert [f.type for f in run.flags if f.raised_by == "code"] == ["citation_not_verified"]
    fixed = recheck_edits(run, with_step(run, citations=step(original).citations), store)
    assert [f.type for f in fixed.flags if f.raised_by == "code"] == ["citation_not_verified"]
