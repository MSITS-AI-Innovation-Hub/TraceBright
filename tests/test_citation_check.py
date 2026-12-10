import json
import shutil
from pathlib import Path

import pytest

from checks.citation_check import (CheckResult, check_citation, check_draft, check_finding, missing_numbers,
                                   numbers_in)
from core.draft import Citation, Draft, Finding
from core.runs import ReadLog
from core.sources import Section, open_store
from tests.conftest import make_draft

FIXTURES = Path(__file__).parent / "fixtures"
RECORD = "The designated State unit must maintain for each applicant and eligible individual a record of services"


@pytest.fixture
def store(tmp_path):
    shutil.copytree(FIXTURES / "sections", tmp_path / "sections")
    return open_store(str(tmp_path))


def read_everything(store) -> ReadLog:
    log = ReadLog()
    for source in ("34-cfr-361", "crm-synthetic", "ms-admin-code-32-21", "ms-code-25-65"):
        for section_id, _ in store.list_source(source):
            log.add(f"{source}#{section_id}")
    return log


def cite(ref="34-cfr-361#361.47", quote=RECORD, check="verified"):
    reason = None if check == "verified" else "quote_not_found"
    return Citation(section_ref=ref, quote=quote, label="label", check=check, reason=reason)


def put(store, section_id, text, source_id="test-source"):
    section = Section(source_id=source_id, section_id=section_id, citation=f"Test {section_id}", heading="h",
                      text=text, kind="law", jurisdiction="federal", status="in_force",
                      url="https://example.gov/x", retrieved="2026-11-26")
    store.put(section)
    return section.ref


# the three cases from the AWS test

def test_true_quote_passes(store):
    assert check_citation(cite(), store, read_everything(store)) == CheckResult(True)


def test_paraphrase_is_not_found(store):
    result = check_citation(cite(quote="The state agency has to keep a file of every service given"),
                            store, read_everything(store))
    assert (result.ok, result.reason) == (False, "quote_not_found")


def test_quote_from_another_section_names_it(store):
    quote = "individualized plan for employment must be developed as soon as possible"
    result = check_citation(cite(ref="34-cfr-361#361.47", quote=quote), store, read_everything(store))
    assert (result.ok, result.reason, result.detail) == (False, "quote_in_other_section", "34 CFR 361.45")
    assert "34 CFR 361.45" in result.message


# the rules, in order

def test_unknown_section(store):
    result = check_citation(cite(ref="34-cfr-361#999.99"), store, read_everything(store))
    assert result.reason == "section_not_found"


def test_malformed_reference_is_section_not_found(store):
    assert check_citation(cite(ref="no-hash"), store, read_everything(store)).reason == "section_not_found"


def test_section_not_read(store):
    assert check_citation(cite(), store, ReadLog()).reason == "not_read_this_run"


def test_missing_section_is_reported_before_unread(store):
    assert check_citation(cite(ref="34-cfr-361#999.99"), store, ReadLog()).reason == "section_not_found"


def test_short_quote(store):
    result = check_citation(cite(quote="record of services"), store, read_everything(store))
    assert result.reason == "quote_too_short"


def test_padding_does_not_make_a_quote_long_enough(store):
    assert check_citation(cite(quote="  record  "), store, read_everything(store)).reason == "quote_too_short"


def test_unread_is_reported_before_short_quote(store):
    assert check_citation(cite(quote="short"), store, ReadLog()).reason == "not_read_this_run"


def test_message_is_plain_not_a_code(store):
    result = check_citation(cite(quote="The state agency has to keep a file of every service given"),
                            store, read_everything(store))
    assert "quote_not_found" not in result.message and result.message


# normalizing

def test_list_items_joined_pass(store):
    ref = put(store, "1", "Records include:\n(1) the application;\n(2) the plan;\n(3) the closure note.")
    log = ReadLog(); log.add(ref)
    quote = "Records include: (1) the application; (2) the plan; (3) the closure note."
    assert check_citation(cite(ref=ref, quote=quote), store, log).ok


def test_quotes_dashes_case_and_spacing_do_not_matter(store):
    ref = put(store, "1", "The agency’s “determination” must be made—without delay—in writing.")
    log = ReadLog(); log.add(ref)
    quote = "THE AGENCY'S \"DETERMINATION\" must be made - without delay - in   writing."
    assert check_citation(cite(ref=ref, quote=quote), store, log).ok


def test_other_section_found_in_same_source_only(store):
    put(store, "1", "Alpha beta gamma delta epsilon zeta eta theta.", "source-a")
    ref_b = put(store, "1", "Different text entirely, nothing shared here at all.", "source-b")
    log = ReadLog(); log.add(ref_b)
    result = check_citation(cite(ref=ref_b, quote="Alpha beta gamma delta epsilon zeta"), store, log)
    assert result.reason == "quote_not_found"


# numbers

def number_case(store, text, quote):
    ref = put(store, "n", quote)
    log = ReadLog(); log.add(ref)
    return check_citation(cite(ref=ref, quote=quote), store, log, text=text)


def test_sixty_days_in_quote_passes(store):
    assert number_case(store, "Decide within 60 days.", "an eligibility decision must be made within 60 days").ok


def test_ninety_days_against_sixty_fails(store):
    result = number_case(store, "Decide within 90 days.", "an eligibility decision must be made within 60 days")
    assert (result.reason, result.detail) == ("number_not_in_quote", "90")
    assert "90" in result.message


def test_spelled_numbers_match_digits():
    assert numbers_in("within sixty days and ninety days; at least twenty") == ["60", "90", "20"]
    assert missing_numbers("within sixty days", ["not later than 60 days after"]) == []
    assert missing_numbers("within 60 days", ["not later than sixty days after"]) == []


def test_ignored_numbers():
    text = ("See 34 CFR 361.41(b)(2) and § 361.45, 361.47; Rule 1.1.4; Part 21; step 7.4 and 7.4-7.9 "
            "[to be set]; Mississippi Code § 25-65-9.")
    assert numbers_in(text, block_ids=("7.4", "7.9")) == []
    assert numbers_in("[sample size - 25 cases]") == ["25"]  # a count in brackets is still a claim


def test_one_counts_only_with_a_unit_of_time():
    assert numbers_in("No one of them; one of the staff") == []
    assert numbers_in("kept for one year") == ["1"]


def test_numbers_with_commas_and_decimals():
    assert numbers_in("a fee of 1,000 and 2.5 percent") == ["1000", "2.5"]


# the draft

def test_check_draft_overwrites_writer_claims(store):
    draft = make_draft()
    block = draft.sections[6].blocks[0]
    bad = block.citations[0].model_copy(update={"quote": "The state agency has to keep a file of every service"})
    draft = draft.model_copy(update={"sections": [
        s.model_copy(update={"blocks": [block.model_copy(update={"citations": [bad]})]}) if s.number == 7 else s
        for s in draft.sections]})
    assert draft.blocks()[0].citations[0].check == "verified"  # the writer's claim
    checked, failed = check_draft(draft, store, read_everything(store))
    citation = checked.blocks()[0].citations[0]
    assert (citation.check, citation.reason) == ("not_verified", "quote_not_found")
    assert failed == ["7.1"]
    assert draft.blocks()[0].citations[0].check == "verified"  # the original is untouched


def test_check_draft_clears_a_wrong_failure(store):
    draft = make_draft()
    block = draft.sections[6].blocks[0]
    claimed = block.citations[0].model_copy(update={"check": "not_verified", "reason": "quote_not_found"})
    draft = draft.model_copy(update={"sections": [
        s.model_copy(update={"blocks": [block.model_copy(update={"citations": [claimed]})]}) if s.number == 7 else s
        for s in draft.sections]})
    checked, failed = check_draft(draft, store, read_everything(store))
    assert checked.blocks()[0].citations[0].check == "verified" and failed == []


def test_number_is_found_in_any_of_the_blocks_quotes(store):
    log = ReadLog()
    first = put(store, "a", "Eligibility must be decided within 60 days of the application date.")
    second = put(store, "b", "The plan must be developed not later than 90 days after eligibility.")
    log.add(first); log.add(second)
    base = make_draft()
    block = base.sections[6].blocks[0].model_copy(update={
        "text": "The Program Auditor checks eligibility within 60 days and the plan within 90 days.",
        "citations": [cite(first, "Eligibility must be decided within 60 days of the application date"),
                      cite(second, "The plan must be developed not later than 90 days after eligibility")]})
    draft = base.model_copy(update={"sections": [
        s.model_copy(update={"blocks": [block]}) if s.number == 7 else s for s in base.sections]})
    checked, failed = check_draft(draft, store, log)
    assert failed == []
    wrong = block.model_copy(update={"text": block.text.replace("90", "120")})
    draft = draft.model_copy(update={"sections": [
        s.model_copy(update={"blocks": [wrong]}) if s.number == 7 else s for s in draft.sections]})
    checked, failed = check_draft(draft, store, log)
    assert failed == ["7.1"]
    assert {c.reason for c in checked.blocks()[0].citations} == {"number_not_in_quote"}


def test_sample_draft_only_the_wrong_citation_fails(store):
    draft = Draft.model_validate(json.loads((FIXTURES / "draft-new-procedure.json").read_text(encoding="utf-8")))
    checked, failed = check_draft(draft, store, read_everything(store))
    bad = [(b.block_id, c.section_ref, c.label, c.reason)
           for b in checked.blocks() for c in b.citations if c.check != "verified"]
    assert bad == [("7.6", "34-cfr-361#361.45", "34 CFR 361.45(d)(5)", "quote_not_found")]
    assert failed == ["7.6"]


# researcher submissions

def finding(**changes):
    data = dict(finding_id="f1", angle="eligibility", point="Eligibility is decided within 60 days.",
                section_ref="34-cfr-361#361.41", quote="an eligibility determination must be made within 60 days")
    data.update(changes)
    return Finding(**data)


def test_finding_true_quote(store):
    assert check_finding(finding(), store, read_everything(store)).ok


def test_finding_unread_section(store):
    assert check_finding(finding(), store, ReadLog()).reason == "not_read_this_run"


def test_finding_wrong_section(store):
    result = check_finding(finding(section_ref="34-cfr-361#361.47"), store, read_everything(store))
    assert result.reason == "quote_in_other_section"


def test_finding_point_with_invented_number(store):
    result = check_finding(finding(point="Eligibility is decided within 90 days."), store, read_everything(store))
    assert result.reason == "number_not_in_quote"


# numbers that belong to the block's own citation labels

def label_case(store, text, label, quote="Auditors should document the work performed in sufficient detail"):
    ref = put(store, "lbl", quote + " to support the findings.")
    log = ReadLog(); log.add(ref)
    base = make_draft()
    citation = Citation(section_ref=ref, quote=quote, label=label, check="verified")
    block = base.sections[6].blocks[0].model_copy(update={"text": text, "citations": [citation]})
    draft = base.model_copy(update={"sections": [
        s.model_copy(update={"blocks": [block]}) if s.number == 7 else s for s in base.sections]})
    return check_draft(draft, store, log)


@pytest.mark.parametrize("text, label", [
    ("Document the work as GAO ¶ 3.11 requires.", "GAO Government Auditing Standards, ¶ 3.11 (Documentation)"),
    ("Follow the 2018 Government Auditing Standards.", "Government Auditing Standards 2018 Revision, ¶ 8.132"),
    ("Use the checklist on p. 4 of the guide.", "RSA TAC-23-03, p. 4"),
    ("Keep to Draft 2 of the OSDP procedure.", "OSDP Quality Assurance Procedure, Draft 2 [MDRS practice]"),
    ("Report as 25-65-19 requires.", "Mississippi Code § 25-65-19 (Submission of report)"),
])
def test_numbers_from_the_blocks_own_labels_are_not_claims(store, text, label):
    checked, failed = label_case(store, text, label)
    assert failed == [] and checked.blocks()[0].citations[0].check == "verified"


def test_a_label_number_does_not_excuse_a_different_number(store):
    checked, failed = label_case(store, "Report within 19 days and 2.5 hours.", "Mississippi Code § 25-65-19, Draft 2")
    assert failed == ["7.1"]
    assert missing_numbers("Report within 19 days and 2.5 hours.", [], labels=["§ 25-65-19, Draft 2"]) == ["19", "2.5"]


def test_finding_point_may_repeat_its_sections_citation_numbers(store):
    ref = put(store, "3.11", "Auditors should document the work performed in sufficient detail.")
    log = ReadLog(); log.add(ref)
    found = Finding(finding_id="f1", angle="a", point="Paragraph 3.11 of Test 3.11 requires documentation.",
                    section_ref=ref, quote="Auditors should document the work performed")
    assert check_finding(found, store, log).ok


def test_list_markers_are_not_claims_but_counts_in_brackets_are():
    text = "The manual covers six areas: (1) File documentation, (2) Eligibility and (3) Service."
    assert numbers_in(text) == ["6"]
    assert numbers_in("1. Eligibility\n2. Service") == []
    assert numbers_in("Cases from these statuses: Eligible (2), Service (1).") == ["2", "1"]


def test_a_year_from_the_cited_sources_status_note_is_not_a_claim(store):
    log = read_everything(store)
    base = make_draft()
    quote = "shall have organizational status outside the agency's staff or line management functions"
    citation = Citation(section_ref="ms-code-25-65#25-65-9", quote=quote, label="Mississippi Code § 25-65-9",
                        check="verified")
    block = base.sections[6].blocks[0].model_copy(update={
        "text": "The audit unit is independent (Mississippi Code, 2013 edition).", "citations": [citation]})
    draft = base.model_copy(update={"sections": [
        s.model_copy(update={"blocks": [block]}) if s.number == 7 else s for s in base.sections]})
    checked, failed = check_draft(draft, store, log)
    assert failed == []
    wrong = block.model_copy(update={"text": "The audit unit reports within 2014 days."})
    draft = draft.model_copy(update={"sections": [
        s.model_copy(update={"blocks": [wrong]}) if s.number == 7 else s for s in draft.sections]})
    assert check_draft(draft, store, log)[1] == ["7.1"]


# review findings H2 and M1

SIXTY = "The designated State unit must notify the individual in writing within 60 days of the decision."


@pytest.mark.parametrize("text, expected", [
    ("within thirty days", ["30"]),
    ("Review forty cases each quarter", ["40"]),
    ("within forty-five days", ["45"]),
    ("Review one hundred cases", ["100"]),
    ("Review two hundred and fifty cases", ["250"]),
    ("fifty, seventy and eighty files", ["50", "70", "80"]),
    ("at least 95.5 percent", ["95.5"]),
    ("at least 95.5% of files", ["95.5"]),
    ("a rate of 12.5 per cent", ["12.5"]),
    ("within [45] days", ["45"]),
    ("within [within 45 days] of the decision", ["45"]),
])
def test_numbers_the_check_used_to_miss(text, expected):
    assert numbers_in(text) == expected
    assert missing_numbers(text, [SIXTY]) == expected


def test_placeholders_in_brackets_are_not_claims():
    assert numbers_in("within [to be set] days; by [date]; [to be confirmed]") == []


def test_a_number_from_the_label_alone_is_still_a_claim():
    label = ["Miss. Admin. Code, Title 15, Part 21, Rule 3.0"]
    assert missing_numbers("Review 21 cases per quarter.", [SIXTY], labels=label) == ["21"]
    assert missing_numbers("Decide within 15 days.", [SIXTY], labels=label) == ["15"]
    assert missing_numbers("Review 34 cases.", [SIXTY], labels=["34 CFR 361.47"]) == ["34"]
    assert missing_numbers("Read Part 21 and Rule 3.0 of Title 15.", [SIXTY], labels=label) == []


def test_a_bare_section_number_is_a_claim_but_a_cited_one_is_not():
    assert numbers_in("See 361.47(a) and §§ 361.42 and 361.43.") == []
    assert numbers_in("Score at least 95.5 on the review.") == ["95.5"]


def test_word_edges_are_kept(store):
    ref = put(store, "w", SIXTY)
    log = ReadLog(); log.add(ref)
    assert not check_citation(cite(ref=ref, quote="The designated State unit must not"), store, log).ok
    assert not check_citation(cite(ref=ref, quote="Stateunit mustnotify the individual"), store, log).ok
    assert not check_citation(cite(ref=ref, quote="esignated State unit must notify"), store, log).ok
    assert check_citation(cite(ref=ref, quote="The designated State unit must notify"), store, log).ok
    assert check_citation(cite(ref=ref, quote="within 60 days of the decision."), store, log).ok


def test_spaces_do_not_count_towards_the_minimum(store):
    ref = put(store, "s", SIXTY)
    log = ReadLog(); log.add(ref)
    padded = "t" + " " * 18 + "he"
    assert check_citation(cite(ref=ref, quote=padded), store, log).reason == "quote_too_short"
    with pytest.raises(ValueError):
        finding(quote=padded)


# stored text with artifacts of the document it came from (synthetic)

PAGED = ("2.3 Required Documentation\n\nEach case record will contain documentation:\n\n"
         "1. sufficient to determine eligibility for services, or supported\n   employment;\n\n\n"
         "                                                 14\n\n"
         "2. for presumptive eligibility an award letter is sufficient;\n\n"
         "Goals:\n development of corrective actions\n an annual evaluation report\n• a third goal\n")


def test_a_quote_across_a_page_break_is_found_with_or_without_the_page_number():
    from checks.citation_check import quote_in
    across = "or supported employment; 2. for presumptive eligibility an award letter is sufficient"
    assert quote_in(across, PAGED)
    assert quote_in("supported\n   employment;\n\n\n          14\n\n2. for presumptive eligibility", PAGED)
    assert quote_in("or supported employment; 14 2. for presumptive eligibility", PAGED)


def test_a_page_number_is_only_a_number_alone_on_its_line_between_blank_lines():
    from checks.citation_check import quote_in, without_page_numbers
    assert not quote_in("or supported employment; 15 2. for presumptive eligibility", PAGED)
    assert not quote_in("sufficient to determine eligibility for services employment", PAGED)
    kept = "The unit reviews\n\n45 cases each quarter\n\nand reports within\n30\ndays."
    assert without_page_numbers(kept) == kept
    assert not quote_in("The unit reviews cases each quarter", kept)
    assert without_page_numbers("a;\n\n   7\n\nb") == "a;\n\nb"


def test_a_list_bullet_is_not_a_word_of_the_source():
    from checks.citation_check import quote_in
    assert quote_in("development of corrective actions an annual evaluation report a third goal", PAGED)
    assert quote_in(" development of corrective actions", PAGED)
    assert not quote_in("development of preventive actions", PAGED)
