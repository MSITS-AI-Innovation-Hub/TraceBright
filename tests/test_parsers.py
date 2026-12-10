"""Library parsers: every file parses, no text is dropped, section text is the source's own words, and
statuses and citations come out right."""
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

import pytest

from core.sources import Section
from library_build.coverage import MINIMUM, body_of, coverage
from library_build.parsers import MANUAL_FILE, TEMPLATE_FILE, family, library_files, parse
from library_build.parsers.common import read_doc, status_of
from library_build.parsers.outline import numbered_headings, page_starts

PROJECT = Path(__file__).resolve().parents[1]
LIBRARY = PROJECT / "library"  # the public library, built as docs/data-notes.md says; not in this copy
SAMPLES = PROJECT / "data" / "synthetic"
needs_library = pytest.mark.skipif(not LIBRARY.is_dir(), reason="needs the public library, which this copy "
                                   "does not include (docs/data-notes.md)")
FIXTURES = Path(__file__).parent / "fixtures" / "sections"
ALL_FILES = library_files(LIBRARY) + [SAMPLES / MANUAL_FILE, SAMPLES / TEMPLATE_FILE]


@lru_cache(maxsize=None)
def parsed(path: Path):
    return parse(path)


def by_id(relative: str) -> dict[str, Section]:
    _, sections = parsed(LIBRARY / relative)
    return {s.section_id: s for s in sections}


def squeeze(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


@needs_library
def test_the_library_is_there():
    assert len(ALL_FILES) >= 230


@pytest.mark.parametrize("path", ALL_FILES, ids=lambda p: p.name)
def test_every_file_parses_and_keeps_its_text(path):
    record, sections = parsed(path)
    assert sections, f"{path.name} gave no sections"
    assert all(s.source_id == record.source_id for s in sections)
    assert len({s.section_id for s in sections}) == len(sections), "section ids repeat"
    share = coverage(body_of(path), sections)
    assert share >= MINIMUM, f"{path.name}: sections hold only {share:.1%} of the words in the file"


@pytest.mark.parametrize("path", library_files(LIBRARY), ids=lambda p: p.name)
def test_section_text_is_the_sources_own_words(path):
    """Quotes are checked against section text, so the text must be the file's words, in order."""
    body = squeeze(read_doc(path).body)
    for section in parsed(path)[1]:
        for part in section.text.split("\n\n"):
            assert squeeze(part) in body, f"{section.ref} holds text that is not in {path.name}"


@needs_library
def test_34_cfr_361_has_133_sections_with_the_right_headings():
    sections = by_id("federal/regulations/34-CFR/part-361-state-vr-services.txt")
    assert len(sections) == 133
    assert sections["361.41"].heading == "Processing referrals and applications"
    assert sections["361.47"].heading == "Record of services"
    assert sections["361.56"].heading.startswith("Requirements for closing the record of services")
    assert sections["361.47"].citation == "34 CFR 361.47"


@needs_library
def test_361_4_and_361_41_and_361_410_are_different_sections():
    sections = by_id("federal/regulations/34-CFR/part-361-state-vr-services.txt")
    texts = [sections[n].text for n in ("361.4", "361.41", "361.410")]
    assert texts[0].startswith("§ 361.4 Applicable regulations")
    assert texts[1].startswith("§ 361.41 Processing referrals")
    assert texts[2].startswith("§ 361.410 What other entities")
    assert len(set(texts)) == 3


@pytest.mark.parametrize("relative, status, note_has", [
    ("mississippi/admin-code/title-32-rehabilitation/part-10-PROPOSED-workforce-programs-policy-manual.txt",
     "proposed", "proposed-rule filing"),
    ("mississippi/admin-code/title-32-rehabilitation/part-24-REPEALED-reach-manual.txt", "repealed", "REPEALED"),
    ("mississippi/admin-code/title-32-rehabilitation/part-11-REPEALED-vr-regulations.txt", "repealed", "REPEALED"),
    ("mississippi/code/title-25-ch-65-internal-audit-act.txt", "old_edition", "2013 edition"),
    ("federal/ssa-poms/ssr-16-1p-fraud-similar-fault-redeterminations.txt", "old_edition", "rescinded and replaced"),
    ("federal/rsa-guidance/MTAG-FFY-2026-vr-monitoring-and-technical-assistance-guide.txt", "old_edition",
     "superseded edition"),
    ("mississippi/peer/peer-report-348-accountability-assessment-mdrs-1996.txt", "old_edition", "historical"),
    ("federal/rsa-guidance/DCL-27-01-rsa-911-case-service-report-instructions.txt", "proposed", "not yet in force"),
    ("mississippi/admin-code/title-32-rehabilitation/part-21-vr-policy-and-resource-guide.txt", "unknown", "unclear"),
    ("federal/regulations/34-CFR/part-361-state-vr-services.txt", "in_force", "current as of the version date"),
    ("mississippi/medicaid/il-waiver-ms0255-r07-00-approved-2023.txt", "in_force", "approved renewal"),
])
@needs_library
def test_status_comes_from_the_status_line(relative, status, note_has):
    record, sections = parsed(LIBRARY / relative)
    assert record.status == status
    assert note_has in record.status_note
    assert {s.status for s in sections} == {status}
    assert not record.status_note.startswith("public;")


def test_the_synthetic_manual_and_template_are_marked_as_such():
    manual, _ = parsed(SAMPLES / MANUAL_FILE)
    template, sections = parsed(SAMPLES / TEMPLATE_FILE)
    assert (manual.source_id, manual.kind, manual.status) == ("crm-synthetic", "manual", "synthetic")
    assert (template.kind, template.status) == ("template", "synthetic")
    assert [s.section_id for s in sections][1:13] == [str(n) for n in range(1, 13)]


@pytest.mark.parametrize("fixture", sorted(FIXTURES.rglob("*.json")), ids=lambda p: f"{p.parent.name}/{p.stem}")
def test_the_sample_sections_match_the_library(fixture):
    """The sample files the web page is built on must agree with what the parsers produce."""
    expected = Section.model_validate(json.loads(fixture.read_text(encoding="utf-8")))
    if expected.source_id != "crm-synthetic" and not LIBRARY.is_dir():
        pytest.skip("needs the public library, which this copy does not include (docs/data-notes.md)")
    files = {
        "34-cfr-361": LIBRARY / "federal/regulations/34-CFR/part-361-state-vr-services.txt",
        "ms-admin-code-32-21": LIBRARY / "mississippi/admin-code/title-32-rehabilitation/part-21-vr-policy-and-resource-guide.txt",
        "ms-code-25-65": LIBRARY / "mississippi/code/title-25-ch-65-internal-audit-act.txt",
        "crm-synthetic": SAMPLES / MANUAL_FILE,
    }
    sections = {s.section_id: s for s in parsed(files[expected.source_id])[1]}
    got = sections[expected.section_id]
    assert (got.text, got.citation, got.heading) == (expected.text, expected.citation, expected.heading)


@pytest.mark.parametrize("relative, section_id, citation", [
    ("federal/statutes/29-USC-ch-16-rehabilitation-act-subchapter-i.txt", "722", "29 U.S.C. 722"),
    ("mississippi/admin-code/title-23-medicaid/part-208-hcbs-long-term-care.txt", "1.4",
     "Miss. Admin. Code, Title 23, Part 208, Rule 1.4"),
    ("mississippi/admin-code/title-32-rehabilitation/part-10-vr-program-policy-manual.txt", "1.3",
     "Miss. Admin. Code, Title 32, Part 10, Rule 1.3"),
    ("federal/ssa-poms/DI-30001-dds-quality-assurance.txt", "30001.001", "POMS DI 30001.001"),
    ("standards/gao/yellow-book-2024-02-ch3-ethics-independence-professional-judgment.txt", "3.18",
     "GAO Government Auditing Standards, ¶ 3.18"),
    ("standards/gao/green-book-2025-02-risk-assessment.txt", "8.01", "GAO Standards for Internal Control, ¶ 8.01"),
    ("standards/mspb/policy-and-procedures-manual-fy2027.txt", "5.1", "MSPB Policy Manual, § 5.1"),
    ("federal/cms/fr-2024-08363-ensuring-access-to-medicaid-services.txt", "441.302", "89 FR 40865, § 441.302"),
    ("federal/cms/fr-2024-08363-ensuring-access-to-medicaid-services.txt", "p40550", "89 FR 40550"),
    ("federal/ssa-poms/ssr-22-1p-fraud-similar-fault-redeterminations.txt", "p29996", "SSR 22-1p, 87 FR 29996"),
    ("federal/rsa-guidance/TAC-23-03-maximizing-services-and-funds-for-quality-employment.txt", "p4",
     "RSA TAC-23-03, p. 4"),
    ("federal/cms/1915c-technical-guide-v3-7.txt", "G-1", "CMS 1915(c) Technical Guide v3.7, Appendix G-1"),
    ("mississippi/medicaid/il-waiver-ms0255-r07-00-approved-2023.txt", "G-1", "MS.0255.R07.00 waiver, Appendix G-1"),
    ("federal/omb/compliance-supplement-2025-part-4-ed-84.126-vocational-rehabilitation.txt", "p4-84.126-3",
     "OMB 2025 Compliance Supplement, p. 4-84.126-3"),
    ("mississippi/dfa-maapp/30-70-10-fraud-waste-and-abuse.txt", "document", "DFA MAAPP 30.70.10"),
])
@needs_library
def test_citation_formats(relative, section_id, citation):
    assert by_id(relative)[section_id].citation == citation


@pytest.mark.parametrize("path, expected", [
    ("library/federal/regulations/34-CFR/part-361-state-vr-services.txt", "cfr"),
    ("library/federal/statutes/31-USC-3729-false-claims-act.txt", "usc"),
    ("library/federal/cms/fr-2024-08363-ensuring-access-to-medicaid-services.txt", "fedreg"),
    ("library/federal/ssa-poms/ssr-22-1p-fraud-similar-fault-redeterminations.txt", "fedreg"),
    ("library/federal/ssa-poms/DI-30001-dds-quality-assurance.txt", "poms"),
    ("library/federal/ssa-poms/oig-report-fraud.txt", "guidance"),
    ("library/mississippi/code/title-25-ch-65-internal-audit-act.txt", "ms_code"),
    ("library/mississippi/admin-code/title-23-medicaid/part-304-audit.txt", "ms_admin"),
    ("library/standards/gao/green-book-2025-federal-register-notice.txt", "fedreg"),
    ("library/standards/mspb/state-employee-handbook-fy2027.txt", "mspb"),
    ("sample-workflow/2-tracebright-library/procedure-template.md", "template"),
])
def test_the_parser_is_chosen_by_folder_and_name(path, expected):
    assert family(Path(path)) == expected


def _doc(tmp_path, status: str, retrieved: str = "2026-11-26"):
    path = tmp_path / "x.txt"
    path.write_text(f"Source: S\nURL: https://example.gov/x\nRetrieved: {retrieved}\nStatus: {status}\n"
                    "Used by: test\n\nBody text.\n", encoding="utf-8")
    return read_doc(path)


@pytest.mark.parametrize("status, expected", [
    ("public; in force: listed in the guidance table, not on the rescinded list", "in_force"),
    ("public; approved renewal in effect to 2028. A later amendment is not confirmed", "in_force"),
    ("public; status not confirmed (a 2014 bulletin)", "unknown"),
    ("public web page", "unknown"),
    ("superseded; rescinded and replaced by a later ruling", "old_edition"),
    ("public; issued but not yet in force on 2026-11-26", "proposed"),
    ("public; listed, but partly superseded: Question 6", "unknown"),
])
def test_status_wording(tmp_path, status, expected):
    assert status_of(_doc(tmp_path, status))[0] == expected


def test_a_contents_list_is_not_taken_for_headings():
    lines = ["Contents", "1.1 Purpose", "1.2 Scope", "1.3 Roles", "2.1 Steps", "2.2 Records", "",
             "1.1 Purpose", "This manual sets out the review.", "1.2 Scope", "It covers every case.",
             "2.1 Steps", "Pick the sample."]
    found = numbered_headings(lines)
    assert [(f.number, f.line) for f in found] == [("1.1", 7), ("1.2", 9), ("2.1", 11)]


def test_form_feeds_mark_pages():
    assert page_starts(["page one", "\fpage two", "more", "\fpage three"]) == [(1, 2), (3, 3)]
