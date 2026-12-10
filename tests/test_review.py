"""The reader's checks done by code: long sections, repeats, law called practice, a duty moved to another title,
and open items that are noise. Synthetic text and the public fixture sections only."""
import pytest

from checks import review
from core.draft import Block, Citation, DraftSection, Finding, Flag
from tests.conftest import make_draft
from tests.fakeweb import load_fixture_sections, make_run

RECORD = "must maintain for each applicant and eligible individual a record of services"


@pytest.fixture
def store(tmp_path):
    return make_run(tmp_path, load_fixture_sections()).store


def law(quote=RECORD, ref="34-cfr-361#361.47", label="34 CFR 361.47 (Record of services)") -> Citation:
    return Citation(section_ref=ref, quote=quote, label=label, check="verified")


def own(quote="Was eligibility decided within 60 days of the application?") -> Citation:
    return Citation(section_ref="crm-synthetic#CRM-2.1", quote=quote, label="Case Review Manual, CRM-2.1", check="verified")


def para(text, *citations, block_id="5.p1", kind="paragraph", **more) -> Block:
    return Block(block_id=block_id, kind=kind, text=text, citations=list(citations),
                 basis="cited" if citations else "none_identified", **more)


def flag(n, text, block_id=None, type_="open_question", raised_by="writer") -> Flag:
    return Flag(flag_id=f"flag-{n}", type=type_, block_id=block_id, text=text, raised_by=raised_by)


# a section far longer than its use

def test_a_normal_section_is_left_alone_and_a_runaway_one_is_sent_back_with_its_numbers():
    normal = DraftSection(number=5, title="Accountability and standards",
                          blocks=[para("The standard says auditors stay independent of the work they review.", block_id=f"5.b{n}")
                                  for n in range(6)])
    assert review.too_long(normal) is None
    runaway = DraftSection(number=5, title="Accountability and standards",
                           blocks=[para(f"Extract {n} of a standard, restated on its own line.", block_id=f"5.b{n}")
                                   for n in range(58)])
    told = review.too_long(runaway)
    assert told.startswith("- section 5: it has 58 blocks") and "at most 7 blocks" in told and "`remove`" in told
    wordy = DraftSection(number=8, title="Escalation", blocks=[para("word " * 500, block_id="8.p1")])
    assert "2,500 characters" in review.too_long(wordy)
    assert review.too_long(DraftSection(number=3, title="Authority", blocks=runaway.blocks)) is None  # built by code
    assert all(blocks >= 4 and chars >= 600 for blocks, chars in review.SECTION_LIMITS.values())


def test_a_block_that_says_the_same_as_an_earlier_one_is_named():
    text = "Routine reviews are done each quarter on a sample of open and closed cases drawn by the Director."
    section = DraftSection(number=6, title="Review types", blocks=[
        para(text, block_id="6.p1"), para("Specialty reviews are done on request of the program director.", block_id="6.p2"),
        para(text.replace("each quarter", "every quarter"), block_id="6.b1", kind="bullet"), para("Short.", block_id="6.b2"),
        para("Short.", block_id="6.b3")])
    assert review.repeated([section]) == [("6.b1", "6.p1")]


# law is never called practice

def test_law_called_mdrs_practice_is_caught_whether_or_not_an_mdrs_document_is_cited_beside_it(store):
    only_law = para("MDRS practice is to maintain for each applicant a record of services.", law())
    assert review.practice_named_law(only_law, store) == "34 CFR 361.47 (Record of services)"
    mixed = para("The manual asks about the decision date. MDRS practice is that the unit must maintain for each applicant "
                 "and eligible individual a record of services.", own(), law())
    assert review.practice_named_law(mixed, store) == "34 CFR 361.47 (Record of services)"
    right = para("The law requires a record of services for each applicant. MDRS practice is to ask whether eligibility was "
                 "decided within 60 days of the application.", own(), law())
    assert review.practice_named_law(right, store) is None
    assert review.practice_named_law(para("MDRS practice is to ask about the 60 days.", own()), store) is None
    assert review.practice_named_law(para("The unit must maintain a record of services.", law()), store) is None


# the source's own officer

def finding(who, ref="ms-code-25-65#25-65-9", quote="shall be appointed by the agency head", n=1) -> Finding:
    return Finding(finding_id=f"f-{n:02d}", angle="Independence", point="p", section_ref=ref, quote=quote, who=who)


def test_a_duty_moved_from_the_sources_officer_to_another_title_is_caught_outside_the_steps():
    moved = para("The Director of Program Integrity reviews and approves the annual audit plan and budget.", law())
    assert [f.who for f in review.officer_left_out(moved, [finding("agency head")])] == ["agency head"]
    kept = para("The agency head [MDRS role to be confirmed] reviews and approves the annual audit plan.", law())
    assert review.officer_left_out(kept, [finding("agency head")]) == []
    plural = para("Internal audit directors report to the Audit Committee each quarter.", law())
    assert review.officer_left_out(plural, [finding("internal audit director"), finding("audit committee")]) == []
    impersonal = para("Audit reports stay confidential until they are issued.", law())
    assert review.officer_left_out(impersonal, [finding("agency head")]) == []
    step = para("The Program Auditor checks the plan was approved.", law(), block_id="7.3", kind="step", actor="Program Auditor")
    assert review.officer_left_out(step, [finding("agency head")]) == []
    assert review.officer_left_out(moved, [finding(""), finding("designated State unit")]) == []  # no officer named
    assert review.first_role("The Director of Program Evaluation sets the sample.") == "Director of Program Evaluation"
    assert review.first_role("Program Auditors review each case.") == "Program Auditors"
    assert review.first_role("cases are reviewed in full.") is None


# the open items, tidied

def draft_with(blocks, flags):
    draft = make_draft()
    draft.sections[8].blocks = blocks
    draft.flags = flags
    return draft


def test_duplicates_pairs_and_contradicted_items_are_taken_out_and_the_rest_stay(store):
    cited = para("Under 34 CFR 361.47 the unit keeps a record of services.", law(), block_id="9.p1")
    bare = para("Results go to [to be set].", block_id="9.p2")
    flags = [
        flag(1, "Who receives the final report, and by when?", "9.p2"),
        flag(2, "Who receives the final report, and by when?", "9.p2"),
        flag(3, "No authority was found for who receives the final report; by when must it be sent?", "9.p2", "missing_reference"),
        flag(4, "Who receives the final report and by when is not set anywhere: who decides?", None),
        flag(5, "34 CFR 361.47 was not found, so record keeping has no source.", None, "missing_reference"),
        flag(6, "IIA Standard 1110 is named by the outline but no finding holds its text.", None, "missing_reference"),
        flag(7, "Mississippi Code sections cited (§§ 25-65-9, 25-65-64) are an old edition; check them.", None, "outdated_reference"),
        flag(8, "How many cases are sampled when fewer are available?", "9.p1"),
        flag(9, "No authority was found for this. Confirm none is required, or add one.", "9.p2", "missing_reference", "code"),
    ]
    tidy, gone = review.tidy_flags(draft_with([cited, bare], flags), store, superseded=[["Mississippi Code § 25-65-9", "25-65-9"]])
    assert [f.flag_id for f in tidy.flags] == ["flag-1", "flag-6", "flag-8", "flag-9"]
    reasons = " | ".join(gone)
    assert "flag-2: the same item twice" in reasons and "flag-3: says the same as flag-1" in reasons
    assert "flag-4: says the same as flag-1" in reasons and "flag-5: says a source is missing that the draft cites" in reasons
    assert "flag-7: code raises its own item" in reasons
    again, gone_again = review.tidy_flags(tidy, store)
    assert gone_again == [] and len(again.flags) == 4


def test_an_item_for_the_whole_draft_gives_way_to_the_same_item_on_a_block(store):
    flags = [flag(1, "Who receives the final report and by when is not set: who decides this?", None),
             flag(2, "Who receives the final report, and by when? Who decides this is not set.", "9.p2")]
    tidy, gone = review.tidy_flags(draft_with([para("Results go to [to be set].", block_id="9.p2")], flags), store)
    assert [f.flag_id for f in tidy.flags] == ["flag-2"] and gone == ["flag-1: says the same as flag-2"]


# questions code raises from the whole draft

def test_officers_of_a_source_and_a_role_missing_from_section_4_are_raised(store):
    section = next(s for s in load_fixture_sections() if s.source_id == "ms-code-25-65")
    code = Citation(section_ref=section.ref, quote=section.text[:60].strip(), label=section.citation, check="verified")
    found = [Finding(finding_id="f-01", angle="a", point="p", section_ref=section.ref, quote=code.quote, who="agency head"),
             Finding(finding_id="f-02", angle="a", point="p", section_ref="34-cfr-361#361.47", quote=RECORD,
                     who="designated State unit")]
    draft = make_draft()
    draft.sections[3].blocks = [para("The Director of Program Integrity approves the audit plan.", code, block_id="4.p1")]
    draft.sections[8].blocks = [para("The Director of Program Evaluation approves the audit plan each year.", code, block_id="9.p1"),
                                para("The unit keeps a record of services.", law(), block_id="9.p2")]
    draft.sections[6].blocks = [Block(block_id="7.1", kind="step", actor="Case Reviewer", basis="none_identified",
                                      text="The Case Reviewer opens the file.")]
    raised = review.questions(draft, store, found)
    texts = [text for _, text in raised]
    assert any("on the agency head: this source puts duties on officers in its own words. Which MDRS roles are these" in t
               for t in texts)
    assert not any("designated State unit" in t for t in texts)  # not an officer: nothing to place
    assert not any("different roles" in t for t in texts)  # that question saw conflicts that were not there
    assert any(t.startswith("Section 7 gives steps to Case Reviewer, which section 4") for t in texts)
    settled = make_draft()
    settled.sections[3].blocks = [para("The agency head approves the audit plan. The Program Auditor reviews cases.", code,
                                       block_id="4.p1")]
    settled.flags = [flag(1, "Which MDRS role is the agency head for this purpose?"), flag(2, "How many cases are sampled?"),
                     flag(3, "The checklist manual is synthetic: confirm the real instrument."),
                     flag(4, "Mississippi Code 25-65-9 is from an old edition and may have been amended.", None, "open_question")]
    raised = review.questions(settled, store, found)
    assert len(raised) == 1 and "the agency head" in raised[0][1]  # the question is code's, once, whatever writers asked
    tidy, gone = review.tidy_flags(settled, store, superseded=[["25-65-9"]], placed=review.officers_named(settled, store, found),
                                   made_up=True)
    assert [f.flag_id for f in tidy.flags] == ["flag-2"] and len(gone) == 3


def test_the_officer_at_the_heart_of_a_long_phrase_is_what_must_be_named():
    assert review.officer("University, community/junior college or the agency internal audit director") == "internal audit director"
    assert review.officer("Each auditor") == "auditor" and review.officer("agency head") == "agency head"
    assert review.officer("Auditors employed by government entities") == "auditor"
    long_title = para("The Director of Program Integrity [MDRS role to be confirmed] acts as the internal audit director.", law())
    assert review.officer_left_out(long_title, [finding("University, community/junior college or agency internal audit director")]) == []
    each = para("The Program Auditor stays independent of the work reviewed.", law())
    assert review.officer_left_out(each, [finding("Each auditor")]) == []


def test_an_item_about_what_a_source_does_not_cover_is_kept(store):
    cited = para("Under 34 CFR 361.47 the unit keeps a record of services.", law(), block_id="9.p1")
    flags = [flag(1, "34 CFR 361.47 does not address how long review files are kept. Who decides?", "9.p1")]
    tidy, gone = review.tidy_flags(draft_with([cited], flags), store)
    assert [f.flag_id for f in tidy.flags] == ["flag-1"] and gone == []


# one fact, one place (the second blind reading)

def test_a_long_block_that_rests_only_on_another_sections_findings_is_told_to_point_there():
    theirs = Finding(finding_id="f-01", angle="a", point="p", section_ref="34-cfr-361#361.47", quote=RECORD, sections=[9, 11])
    ours = Finding(finding_id="f-02", angle="a", point="p", section_ref="34-cfr-361#361.47", quote=RECORD, sections=[11])
    nobody = Finding(finding_id="f-03", angle="a", point="p", section_ref="34-cfr-361#361.47", quote=RECORD)
    mine = lambda f: (f.sections or [None])[0] in (10, 11)  # noqa: E731
    home = lambda f: (f.sections or [None])[0]  # noqa: E731
    long_text = "The Review Summary goes to the director, then to the unit, then to the agency head. " * 5
    assert review.restates(para(long_text, law(), block_id="11.p1"), [theirs], mine, home) == 9
    assert review.restates(para("Results are reported as section 9 sets out.", law(), block_id="11.p1"), [theirs], mine, home) is None
    assert review.restates(para(long_text, law(), block_id="11.p1"), [theirs, ours], mine, home) is None  # partly its own
    assert review.restates(para(long_text, law(), block_id="11.p1"), [nobody], mine, home) is None  # no section owns it
    step = para(long_text, law(), block_id="7.4", kind="step", actor="Program Auditor")
    assert review.restates(step, [theirs], mine, home) is None  # a step cites the authority for what it does


def test_a_block_built_on_background_alone_is_named_and_one_with_a_direct_finding_is_not():
    direct = Finding(finding_id="f-01", angle="a", point="p", section_ref="34-cfr-361#361.47", quote=RECORD)
    aside = direct.model_copy(update={"finding_id": "f-02", "bears": "background", "governs": "records of another facility"})
    assert review.only_background([aside]).finding_id == "f-02"
    assert review.only_background([aside, direct]) is None and review.only_background([]) is None
    assert Finding.model_validate(direct.model_dump(exclude={"bears"})).bears == "direct"  # findings saved before this


def chain(block_id, lead="", ref="34-cfr-361#361.47"):
    text = (lead + "The Program Auditor creates the Review Summary, the Director of Program Evaluation reviews it, and the "
            "summary goes to the district manager and the regional manager with the accuracy percentage of each case.")
    return para(text, law(ref=ref), block_id=block_id)


def test_a_block_that_only_tells_again_what_other_sections_say_is_taken_out_and_nothing_is_lost():
    draft = make_draft()
    step = para("The Program Auditor creates the Review Summary with the accuracy percentage of each case.", law(), block_id="7.1",
                kind="step", actor="Program Auditor")
    draft.sections[6].blocks = [step, chain("7.p9")]
    draft.sections[8].blocks = [chain("9.p1", "Reporting: "), para("Reports are confidential until issued.", block_id="9.p2")]
    draft.sections[10].blocks = [chain("11.p1", "Records: "), para("Review files are kept [to be set].", block_id="11.p2")]
    draft.flags = [flag(1, "Who gets the summary first?", "11.p1"), flag(2, "How long are files kept?", "11.p2")]
    tidy, notes = review.without_restatements(draft)
    left = [b.block_id for b in tidy.blocks() if not b.block_id.startswith("3.")]
    assert "9.p1" not in left and "11.p1" not in left and {"7.1", "7.p9", "9.p2", "11.p2"} <= set(left)
    assert len(notes) == 2 and all("tells again" in note for note in notes)
    assert {c.section_ref for b in tidy.blocks() for c in b.citations} == {c.section_ref for b in draft.blocks() for c in b.citations}
    moved = next(f for f in tidy.flags if f.flag_id == "flag-1")
    assert moved.block_id in left and moved.block_id != "11.p1"  # its open item moved to the block that says the same
    assert review.without_restatements(tidy)[1] == []  # nothing more to take out


def test_a_block_stays_when_it_is_a_step_the_only_one_in_its_section_at_home_or_holds_a_source_nothing_else_cites():
    base = make_draft()
    base.sections[6].blocks = [chain("7.p9")]
    alone = base.model_copy(deep=True)
    alone.sections[8].blocks = [chain("9.p1")]
    assert review.without_restatements(alone)[1] == []  # reporting would be left empty
    only_source = base.model_copy(deep=True)
    only_source.sections[8].blocks = [chain("9.p1", ref="34-cfr-361#361.41"), para("Reports are confidential.", block_id="9.p2")]
    assert review.without_restatements(only_source)[1] == []  # its source would no longer be cited
    at_home = base.model_copy(deep=True)
    at_home.sections[8].blocks = [chain("9.p1"), para("Reports are confidential.", block_id="9.p2")]
    assert review.without_restatements(at_home, home=lambda citation: 9)[1] == []  # section 9 is where the fact belongs
    assert len(review.without_restatements(at_home, home=lambda citation: 7)[1]) == 1
    different = base.model_copy(deep=True)
    different.sections[8].blocks = [para("Follow-up on corrective action is reported to the agency head each year by the "
                                         "internal audit director, who names the units that have not acted.", law(), block_id="9.p1"),
                                    para("Reports are confidential.", block_id="9.p2")]
    assert review.without_restatements(different)[1] == []  # same source, another fact


# what a draft may not say

def test_saying_no_requirement_exists_is_caught_and_saying_none_was_found_is_not():
    assert review.unscoped("The law sets no deadline for the unit's written response.")
    assert review.unscoped("There is no requirement to keep review files.")
    assert not review.unscoped("No deadline for the written response was found in the sources read.")
    assert not review.unscoped("The materials found do not set a retention period for review files.")
    assert not review.unscoped("This procedure does not cover specialty reviews.")  # what it leaves out, not what exists
    assert review.says_nothing_exists("Reports go to the agency head. The statute gives no period for the response.") == [
        "The statute gives no period for the response."]


def test_a_block_that_says_no_deadline_was_found_is_shown_the_findings_that_hold_one():
    respond = Finding(finding_id="f-07", angle="a", point="The supervisor of the audited unit must respond in writing within 45 working days.",
                      section_ref="34-cfr-361#361.47",
                      quote="who shall respond in writing to any findings of the internal audit director within forty-five (45) working days")
    other = Finding(finding_id="f-08", angle="a", point="The file must show the employment outcome was kept for 90 days.",
                    section_ref="34-cfr-361#361.47", quote="maintained the employment outcome for at least 90 days before closure")
    text = "The time limits for the unit's written response to findings are [to be set]. The materials found give no such deadlines."
    assert [f.finding_id for f in review.findings_with_periods(text, [respond, other])] == ["f-07"]
    assert review.findings_with_periods("The unit responds in writing to the findings.", [respond]) == []  # no claim of absence
    assert review.findings_with_periods("No storage location for review files was found.", [respond, other]) == []  # not about time


def test_a_quote_cut_off_at_a_condition_and_a_deadline_without_its_exception_are_caught(store):
    assert review.cut_short("an eligibility determination must be made within 60 days, unless") == "unless"
    assert review.cut_short("must be made within 60 days, except that") == "except that"
    assert review.cut_short("must maintain a record of services for each applicant.") is None
    quote = "an eligibility determination must be made within 60 days, unless exceptional circumstances preclude it"
    bare = para("The Program Auditor checks that eligibility was decided within 60 days of the application.", law(quote),
                block_id="7.5", kind="step", actor="Program Auditor")
    assert review.exception_dropped(bare).quote == quote
    whole = bare.model_copy(update={"text": bare.text[:-1] + ", unless the file shows exceptional circumstances and an agreed extension."})
    assert review.exception_dropped(whole) is None
    no_number = bare.model_copy(update={"text": "The Program Auditor checks that eligibility was decided on time."})
    assert review.exception_dropped(no_number) is None
    section = store.get("34-cfr-361#361.47")
    start = section.text[:60]
    assert review.goes_on(law(start), store) and review.goes_on(law(start), store) in " ".join(section.text.split())
    assert review.goes_on(law("words that are not in the section at all"), store) == ""


def test_a_period_the_researcher_did_not_quote_is_shown_with_the_words_around_it():
    text = ("(1) The director shall submit preliminary findings to the supervisor of the unit, who shall respond in writing "
            "within forty-five (45) working days. (2) The final report is confidential.")
    left = review.periods_unquoted(text, ["who shall respond in writing"])
    assert len(left) == 1 and "forty-five (45) working days" in left[0]
    assert review.periods_unquoted(text, ["shall respond in writing within forty-five (45) working days"]) == []
    assert review.periods_unquoted("The final report is confidential.", ["is confidential"]) == []


# steps in working order

def step(n, text):
    return para(text, block_id=f"7.{n}", kind="step", actor="Program Auditor")


def test_a_step_that_sends_a_paper_before_the_step_that_makes_it_is_named():
    steps = [step(1, "The Program Auditor reviews each sampled case against the instrument."),
             step(2, "The Program Auditor e-mails the Review Summary to the counselor and the district manager."),
             step(3, "The Program Auditor scores each case."),
             step(4, "The Program Auditor creates the Review Summary from the scored instruments.")]
    assert review.sent_before_made(steps) == [("7.2", "7.4", "Review Summary")]
    assert review.sent_before_made([steps[0], steps[2], steps[3], steps[1]]) == []
    assert review.sent_before_made([steps[0], steps[1]]) == []  # never made in the steps: nothing to compare


# open items, second round

def test_items_that_ask_the_same_thing_in_different_sections_become_one_and_internal_numbers_go():
    blocks = [para("GAGAS is the standard [to be confirmed].", block_id="5.p3"), para("Reports follow GAGAS [to be confirmed].", block_id="9.p5"),
              para("Files are kept [to be set].", block_id="11.p5"), para("Files are stored [to be set].", block_id="11.p8")]
    flags = [
        flag(1, "Whether GAGAS applies to MDRS routine OVR and OVRB case reviews is not established by the findings. Staff "
                "(Director of Program Evaluation) to confirm the authority that would require GAGAS use.", "5.p3"),
        flag(2, "Whether GAGAS applies to MDRS routine case reviews is not established. Director of Program Integrity to confirm.", "9.p5"),
        flag(3, "Disposal of review files and instruments is not set in the materials. Director of Program Evaluation to confirm.", "11.p5"),
        flag(4, "Storage location and access rules for review files are not set in the materials. Director of Program Evaluation to decide.", "11.p8"),
        flag(5, "The MDRS draft's routine section was not read by the researchers, so it was not checked.", None, "missing_reference"),
        flag(6, "The outline (f-06) names 2 CFR Part 200, which findings f-11 and f-12 do not hold. Staff should confirm it applies.", None),
    ]
    draft = make_draft()
    draft.sections[4].blocks, draft.flags = blocks, flags
    tidy, gone = review.tidy_flags(draft, store=None)
    assert [f.flag_id for f in tidy.flags] == ["flag-1", "flag-3", "flag-4", "flag-6"]
    assert any(note.startswith("flag-2: says the same as flag-1") for note in gone)
    assert any("flag-5: says what the research read" in note for note in gone)
    kept = next(f for f in tidy.flags if f.flag_id == "flag-6")
    assert "f-0" not in kept.text and "f-1" not in kept.text and kept.text.startswith("The outline names 2 CFR Part 200")


def test_a_writer_keeps_at_most_four_items_on_the_whole_draft_and_codes_own_are_not_counted():
    asked = ["How many closed cases are sampled each quarter?", "Which training do new auditors need, and how often?",
             "Where are working papers stored, and for how long?", "Who is told when a reviewer suspects fraud?",
             "Is an outside peer review required for this unit?", "Which staff may open the case system for a review?"]
    flags = [flag(n, text, None) for n, text in enumerate(asked, 1)]
    flags.append(flag(9, "A made-up manual is cited; replace it.", None, raised_by="code"))
    draft = make_draft()
    draft.flags = flags
    tidy, gone = review.tidy_flags(draft, store=None)
    assert [f.flag_id for f in tidy.flags] == ["flag-1", "flag-2", "flag-3", "flag-4", "flag-9"]
    assert sum("more than 4" in note for note in gone) == 2
    # which rule set is in force is never the one that goes, wherever the writer put it
    draft.flags = [*flags[:6], flag(7, "Part 21 and Part 10 cover the same subjects: which is in force?", None, "conflicting_reference")]
    tidy, gone = review.tidy_flags(draft, store=None)
    assert [f.flag_id for f in tidy.flags] == ["flag-1", "flag-2", "flag-3", "flag-7"]


def test_three_blocks_that_each_tell_back_one_passage_of_one_outside_source_are_named(store):
    other = law("Processing referrals and applications", ref="34-cfr-361#361.41", label="34 CFR 361.41")
    section = DraftSection(number=5, title="Accountability and standards", blocks=[
        para("The rule asks for a record of services.", law(), block_id="5.p1"),
        para("The rule also covers how applications are processed.", other, block_id="5.p2"),
        para("The rule sets what the record holds.", law(), block_id="5.p3"),
        para("The manual asks about eligibility.", own(), block_id="5.p4"), para("The manual asks again.", own(), block_id="5.p5"),
        para("And once more.", own(), block_id="5.p6"),
        para("Both the rule and the manual agree.", law(), own(), block_id="5.p7")])
    found = review.one_extract_a_block(section, store)
    assert [blocks for _, blocks in found] == [["5.p1", "5.p2", "5.p3"]]  # one source; MDRS's own manual is left alone
    steps = DraftSection(number=7, title="Procedure", blocks=[para("The auditor checks it.", law(), block_id=f"7.{n}", kind="step",
                                                                 actor="Program Auditor") for n in range(1, 5)])
    assert review.one_extract_a_block(steps, store) == []
