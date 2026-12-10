"""A block that names a law, a rule, a manual item or a numbered standard must cite it. All text here is
synthetic or from the public fixture sections."""
import pytest

from checks import named
from checks.auto_flags import add_flags
from core.draft import Block, Citation
from tests.conftest import make_draft
from tests.fakeweb import load_fixture_sections, make_run

QUOTE = "must maintain for each applicant and eligible individual a record of services"


def names(text: str) -> list[str]:
    return [item.name for item in named.named_in(text)]


def citation(ref="34-cfr-361#361.47", label="34 CFR 361.47 (Record of services)", quote=QUOTE) -> Citation:
    return Citation(section_ref=ref, quote=quote, label=label, check="verified")


def block(text: str, *citations: Citation, block_id="7.1", **more) -> Block:
    return Block(block_id=block_id, kind="step", actor="Program Auditor", text=text, citations=list(citations),
                 basis="cited" if citations else "none_identified", **more)


# what counts as naming an authority

@pytest.mark.parametrize("text, expected", [
    ("The auditor checks the record under 34 CFR 361.47(a)(7).", ["34 CFR 361.47"]),
    ("See 34 C.F.R. § 361.41(b)(1), 361.42 and 361.43.", ["34 CFR 361.41", "34 CFR 361.42", "34 CFR 361.43"]),
    ("The program runs under 34 CFR Part 361.", ["34 CFR Part 361"]),
    ("Sections §§ 361.45 and 361.46 govern the plan.", ["§ 361.45", "§ 361.46"]),
    ("Mississippi Code § 25-65-9 names the director.", ["Mississippi Code § 25-65-9"]),
    ("Miss. Code Ann. § 25-65-17(1) and Section 25-65-15 apply.", ["Mississippi Code § 25-65-17", "§ 25-65-15"]),
    ("Miss. Admin. Code, Title 32, Part 21, Rule 1.1.4 lists the forms.",
     ["Miss. Admin. Code, Title 32, Part 21, Rule 1.1.4"]),
    ("Part 10, Rules 3.3 and 3.4 cover confidentiality.", ["Part 10, Rule 3.3", "Part 10, Rule 3.4"]),
    ("Rule 2.4 treats the case folder as an official document.", ["Rule 2.4"]),
    ("Miss. Admin. Code, Title 32, Part 21 is the older rule set.", ["Miss. Admin. Code, Title 32, Part 21"]),
    ("The auditor applies items CRM-2.1 and CRM-2.2 of the manual.", ["CRM-2.1", "CRM-2.2"]),
    ("IIA Standard 1110 covers organizational independence.", ["IIA Standard 1110"]),
    ("Government Auditing Standards ¶ 3.56 and paragraphs 3.57, 3.58 cover threats.", ["¶ 3.56", "¶ 3.57", "¶ 3.58"]),
    ("POMS DI 30001.010 sets the review; 29 U.S.C. 722 the eligibility.", ["POMS DI 30001.010", "29 U.S.C. 722"]),
])
def test_names_are_read_in_the_templates_citation_formats(text, expected):
    assert names(text) == expected


@pytest.mark.parametrize("text", [
    "The Program Auditor reviews 45 cases in step 7.2 and reports within 30 days.",
    "Section 7 holds the steps; see block 7.4 and part 3 of the summary.",
    "The 2024 revision of the Government Auditing Standards 2024 applies from December 2025.",
    "Results go to the Director by March 31, 2026, with 6 files per counselor.",
    "The form RSA-911 and the report MDRS-VR-104 are attached.",
])
def test_plain_numbers_dates_block_ids_and_form_names_are_not_authorities(text):
    assert names(text) == []


def test_a_name_is_counted_once_however_often_it_is_written():
    assert names("34 CFR 361.47 says so. Under 34 CFR 361.47(a) the record holds it; see 34 C.F.R. § 361.47.") == [
        "34 CFR 361.47"]


# whether the block cites what it names

def test_a_block_that_cites_the_section_it_names_is_fine():
    assert named.uncited(block("The auditor checks the record under 34 CFR 361.47(a) and § 361.47.", citation())) == []
    assert named.uncited(block("Under 34 CFR Part 361 the unit keeps a record.", citation())) == []


def test_a_block_that_names_one_section_and_cites_another_is_caught():
    found = named.uncited(block("The auditor checks eligibility under 34 CFR 361.41 and 34 CFR 361.47.", citation()))
    assert [item.name for item in found] == ["34 CFR 361.41"]


def test_a_longer_or_shorter_number_is_not_the_same_section():
    assert [n.name for n in named.uncited(block("See 34 CFR 361.4.", citation()))] == ["34 CFR 361.4"]
    assert [n.name for n in named.uncited(block("See 34 CFR 361.470.", citation()))] == ["34 CFR 361.470"]
    other_title = citation(ref="2-cfr-361#361.47", label="2 CFR 361.47")
    assert [n.name for n in named.uncited(block("See 34 CFR 361.47.", other_title))] == ["34 CFR 361.47"]


def test_a_state_rule_must_be_cited_in_the_same_part():
    part_21 = citation(ref="ms-admin-code-32-21#1.1.4",
                       label="Miss. Admin. Code, Title 32, Part 21, Rule 1.1.4 (Case File Documentation)")
    assert named.uncited(block("Part 21, Rule 1.1.4 lists what the file holds.", part_21)) == []
    assert named.uncited(block("Rule 1.1.4 lists what the file holds.", part_21)) == []
    wrong_part = named.uncited(block("Part 10, Rule 1.1.4 lists what the file holds.", part_21))
    assert [n.name for n in wrong_part] == ["Part 10, Rule 1.1.4"]
    assert [n.name for n in named.uncited(block("Rule 1.1.40 lists it.", part_21))] == ["Rule 1.1.40"]


def test_manual_items_code_sections_and_standards_are_matched_to_their_own_citation():
    item = citation(ref="crm-synthetic#CRM-2.1", label="Program Evaluation OVR/OVRB Case Review Manual, CRM-2.1 (Eligible)")
    code = citation(ref="ms-code-25-65#25-65-9", label="Mississippi Code § 25-65-9 (Internal audit director)")
    para = citation(ref="gao-yellow-book-2024-02#3.56", label="GAO Government Auditing Standards, ¶ 3.56")
    text = "The auditor applies CRM-2.1 and CRM-2.2 under Mississippi Code § 25-65-9, ¶ 3.56 and IIA Standard 1110."
    assert [n.name for n in named.uncited(block(text, item, code, para))] == ["CRM-2.2", "IIA Standard 1110"]


def test_the_section_s_own_citation_counts_when_the_label_is_short(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    short_label = citation(label="Record of services")
    assert named.uncited(block("Under 34 CFR 361.47 the unit keeps a record.", short_label), run.store) == []
    assert named.uncited(block("Under 34 CFR 361.47 the unit keeps a record.", short_label)) != []


# what staff are told when it still stands

def test_code_flags_a_cited_block_that_names_what_it_does_not_cite(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    step = block("The Program Auditor checks the decision date under 34 CFR 361.41 and the record under 34 CFR 361.47.",
                 citation())
    draft = make_draft()
    draft.sections[6].blocks = [step]
    flagged = add_flags(draft, run.store, [])
    flags = [f for f in flagged.flags if f.type == "missing_reference" and f.block_id == "7.1"]
    assert len(flags) == 1 and flags[0].raised_by == "code"
    assert flags[0].text.startswith("This names 34 CFR 361.41 but does not cite it")
    assert "361.47" not in flags[0].text
    assert len(add_flags(flagged, run.store, []).flags) == len(flagged.flags)  # raised once


def test_the_writer_s_own_flag_on_the_block_does_not_hide_the_one_code_raises(tmp_path):
    from core.draft import Flag
    run = make_run(tmp_path, load_fixture_sections())
    draft = make_draft()
    draft.sections[6].blocks = [block("The Program Auditor checks eligibility under 34 CFR 361.41 and 361.42.", citation())]
    draft.flags = [Flag(flag_id="flag-1", type="missing_reference", block_id="7.1", text="Which form?", raised_by="writer")]
    flags = add_flags(draft, run.store, []).flags
    assert [f.raised_by for f in flags] == ["writer", "code"]
    assert "This names 34 CFR 361.41 and 34 CFR 361.42 but does not cite them" in flags[1].text


def test_a_block_with_no_citation_that_names_the_law_is_told_plainly(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    draft = make_draft()
    draft.sections[1].blocks = [Block(block_id="2.p1", kind="paragraph", basis="none_identified",
                                      text="This procedure follows 34 CFR 361.47 and item CRM-2.1.")]
    flags = [f for f in add_flags(draft, run.store, []).flags if f.block_id == "2.p1"]
    assert len(flags) == 1
    assert flags[0].text == ("No source is cited here, but it names 34 CFR 361.47 and CRM-2.1 as if it were the law. "
                             "Cite that source, or take the reference out.")


def test_the_authority_section_lists_citations_and_is_never_flagged_for_naming_them(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    draft = make_draft()
    draft.sections[2].blocks = [Block(block_id="3.b1", kind="bullet", basis="cited", citations=[citation()],
                                      text="34 CFR 361.47 (Record of services); 34 CFR 361.41")]
    assert [f for f in add_flags(draft, run.store, []).flags if f.block_id == "3.b1"] == []
