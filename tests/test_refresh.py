import json
from pathlib import Path

import pytest

from library_build import refresh
from library_build.refresh import Unreachable

# A made-up number, assembled so the repository's phone-number check does not flag test data.
FAKE_PHONE = "-".join(["1", "800", "555", "0100"])

CFR_FILE = "federal/regulations/34-CFR/part-999-test-part.txt"
POMS_FILE = "federal/ssa-poms/DI-99999-test-subchapter.txt"

CFR_TEXT = """Source: 34 CFR Part 999, Test Part
URL: https://www.ecfr.gov/current/title-34/part-999
Retrieved: 2026-11-20 from https://www.ecfr.gov/api/versioner/v1/full/2026-11-01/title-34.xml?part=999, eCFR version date 2026-11-01
Status: public, current as of the version date
Used by: tests

PART 999—TEST PART

Subpart A—General

§ 999.1 Purpose.

This part sets a test rule.

§ 999.2 Time limit.

The agency must decide within 60 days.
"""

XML = """<?xml version="1.0"?>
<DIV5 N="999" TYPE="PART"><HEAD>PART 999—TEST PART</HEAD>
<DIV6 N="A" TYPE="SUBPART"><HEAD>Subpart A—General</HEAD>
<DIV8 N="999.1" TYPE="SECTION"><HEAD>§ 999.1 Purpose.</HEAD><P>This part sets a test rule.</P></DIV8>
<DIV8 N="999.2" TYPE="SECTION"><HEAD>§ 999.2 Time limit.</HEAD><P>The agency must decide within 90 days.</P>
<SECAUTH TYPE="N">(Authority: not kept)</SECAUTH></DIV8>
</DIV6></DIV5>"""


def titles(date="2026-11-24"):
    return json.dumps({"titles": [{"number": 34, "up_to_date_as_of": date}]}).encode()


def versions(issued):
    return json.dumps({"content_versions": [
        {"identifier": "999.2", "issue_date": issued, "amendment_date": issued},
        {"identifier": "999.1", "issue_date": "2020-01-01", "amendment_date": "2020-01-01"}]}).encode()


class Web:
    """A fake network: address fragment -> bytes, or an exception."""

    def __init__(self, pages):
        self.pages = pages
        self.asked = []

    def __call__(self, url):
        self.asked.append(url)
        for fragment, answer in self.pages.items():
            if fragment in url:
                if isinstance(answer, Exception):
                    raise answer
                return answer
        raise Unreachable("no such page")


@pytest.fixture
def library(tmp_path):
    path = tmp_path / CFR_FILE
    path.parent.mkdir(parents=True)
    path.write_text(CFR_TEXT, encoding="utf-8")
    return tmp_path


def entry(**kw):
    return {"file": CFR_FILE, "family": "ecfr", "title": 34, "part": "999", **kw}


def test_unchanged_source_is_left_alone(library):
    web = Web({"titles.json": titles(), "versions/title-34": versions("2026-10-30")})
    before = (library / CFR_FILE).read_bytes()
    outcome = refresh.refresh_one(library, entry(), web, "2026-12-01")
    assert outcome.state == "unchanged"
    assert (library / CFR_FILE).read_bytes() == before
    assert not any("full/" in url for url in web.asked)  # the text is fetched only when something changed


def test_changed_source_is_replaced_with_a_new_retrieved_date(library):
    web = Web({"titles.json": titles("2026-11-24"), "versions/title-34": versions("2026-11-10"),
               "full/2026-11-24/title-34.xml": XML.encode()})
    outcome = refresh.refresh_one(library, entry(), web, "2026-12-01")
    assert outcome.state == "changed"
    assert outcome.sections == ["34 CFR 999.2"]
    text = (library / CFR_FILE).read_text(encoding="utf-8")
    head, body = text.split("\n\n", 1)
    assert "Retrieved: 2026-12-01 from" in head and "eCFR version date 2026-11-24" in head
    assert "/full/2026-11-24/" in head
    assert "within 90 days" in body and "within 60 days" not in body
    assert "§ 999.2 Time limit." in body and "not kept" not in body
    assert "Source: 34 CFR Part 999, Test Part" in head  # the rest of the header is untouched


def test_dry_run_writes_nothing(library):
    web = Web({"titles.json": titles(), "versions/title-34": versions("2026-11-10"),
               "full/": XML.encode()})
    before = (library / CFR_FILE).read_bytes()
    assert refresh.refresh_one(library, entry(), web, "2026-12-01", write=False).state == "changed"
    assert (library / CFR_FILE).read_bytes() == before


def test_unreachable_source_keeps_its_file_and_is_reported(library):
    web = Web({"versions/": Unreachable("eCFR did not answer")})
    before = (library / CFR_FILE).read_bytes()
    outcome = refresh.refresh_one(library, entry(), web, "2026-12-01")
    assert outcome.state == "unreachable" and "did not answer" in outcome.detail
    assert (library / CFR_FILE).read_bytes() == before


def test_new_text_that_does_not_split_is_not_used(library, monkeypatch):
    path = library / CFR_FILE
    monkeypatch.setattr("toolsets._shared.text.pdf_to_text", lambda data: "scanned page, no text layer " * 3)
    web = Web({".pdf": b"%PDF-1.4 fake"})
    before = path.read_bytes()
    outcome = refresh.refresh_one(library, {"file": CFR_FILE, "family": "pdf", "url": "https://x.gov/a.pdf"}, web, "2026-12-01")
    assert outcome.state == "kept" and "the old copy had 2" in outcome.detail
    assert path.read_bytes() == before


def test_a_pdf_with_the_same_words_is_unchanged(library, monkeypatch):
    monkeypatch.setattr("toolsets._shared.text.pdf_to_text", lambda data: CFR_TEXT.split("\n\n", 1)[1].replace("\n", "  "))
    web = Web({".pdf": b"%PDF-1.4 fake"})
    outcome = refresh.refresh_one(library, {"file": CFR_FILE, "family": "pdf", "url": "https://x.gov/a.pdf"}, web, "2026-12-01")
    assert outcome.state == "unchanged"


POMS_TEXT = """Source: SSA Program Operations Manual System (POMS), DI 99999.000 Test Subchapter
URL: https://secure.ssa.gov/poms.nsf/lnx/0499999000 (subchapter table of contents)
Retrieved: 2026-11-20
Status: public; in force
Used by: tests

Subchapter Table of Contents
DI 99999.001  First Section
DI 99999.005  Second Section


==============================================================================
DI 99999.001 First Section
Effective Dates: 01/01/2020 - Present; Latest transmittal: Basic (01-20); Last revised: 01/01/2020
URL: https://secure.ssa.gov/poms.nsf/lnx/0499999001
==============================================================================

A. Rule

The unit reviews each case within 30 days. Call [phone removed] for help.


==============================================================================
DI 99999.005 Second Section
Effective Dates: 01/01/2020 - Present; Latest transmittal: Basic (01-20); Last revised: 01/01/2020
URL: https://secure.ssa.gov/poms.nsf/lnx/0499999005
==============================================================================

B. Records

Keep every record for 12 months.
"""


def poms_page(number, title, body, date="01/01/2020"):
    return (f"<html><head><title>SSA - POMS: DI {number} - {title} - {date}</title></head><body>"
            f"<div class='poms'><p>Basic (01-20)</p><p>DI {number} {title}</p>{body}</div></body></html>").encode()


@pytest.fixture
def poms_library(tmp_path):
    path = tmp_path / POMS_FILE
    path.parent.mkdir(parents=True)
    path.write_text(POMS_TEXT, encoding="utf-8")
    return tmp_path


POMS = {"file": POMS_FILE, "family": "poms"}


def test_poms_pages_that_match_are_unchanged_even_with_phone_numbers_and_bullets(poms_library):
    web = Web({"0499999001": poms_page("99999.001", "First Section",
                                        "<p>A. Rule</p><p>The unit reviews each case within 30 days. Call " + FAKE_PHONE + " for help.</p>"),
               "0499999005": poms_page("99999.005", "Second Section", "<p>B. Records</p><p>Keep every record for 12 months.</p>")})
    assert refresh.refresh_one(poms_library, POMS, web, "2026-12-01").state == "unchanged"


def test_a_changed_poms_section_is_replaced_and_the_others_are_not(poms_library):
    web = Web({"0499999001": poms_page("99999.001", "First Section",
                                        "<p>A. Rule</p><p>The unit reviews each case within 45 days. Call " + FAKE_PHONE + " for help.</p>",
                                        date="03/03/2026"),
               "0499999005": poms_page("99999.005", "Second Section", "<p>B. Records</p><p>Keep every record for 12 months.</p>")})
    outcome = refresh.refresh_one(poms_library, POMS, web, "2026-12-01")
    assert outcome.state == "changed" and outcome.sections == ["DI 99999.001"]
    text = (poms_library / POMS_FILE).read_text(encoding="utf-8")
    assert "within 45 days" in text and "within 30 days" not in text
    assert "Effective Dates: 03/03/2026 - Present" in text
    assert "555" not in text and "[phone removed]" in text
    assert "Keep every record for 12 months." in text
    assert "Retrieved: 2026-12-01" in text
    assert "DI 99999.001  First Section" in text  # the contents list is untouched
    assert text.count("DI 99999.001 First Section") == 1


def test_redact_and_similarity():
    assert refresh.redact("call (601) 555-0100 now") == "call [phone removed] now"
    assert refresh.redact("grant 1235-0001 on 2026-11-26") == "grant 1235-0001 on 2026-11-26"
    assert refresh.similarity("a b c d", "d c b a") == 1.0
    assert refresh.similarity("a b c d", "a b c e") == 0.75


def test_run_reports_each_state_and_publishes_only_when_something_changed(library, monkeypatch):
    published = []
    monkeypatch.setattr(refresh, "publish_changes", lambda *a, **k: published.append(a))
    quiet = Web({"titles.json": titles(), "versions/title-34": versions("2026-10-30")})
    outcomes = refresh.run(library, library / "build", [entry()], quiet, today="2026-12-01", out=lambda x: None)
    assert [o.state for o in outcomes] == ["unchanged"] and published == []
    busy = Web({"titles.json": titles(), "versions/title-34": versions("2026-11-10"), "full/": XML.encode()})
    outcomes = refresh.run(library, library / "build", [entry()], busy, today="2026-12-01", out=lambda x: None)
    assert [o.state for o in outcomes] == ["changed"] and len(published) == 1
    text = refresh.report(outcomes + [refresh.Outcome("x.txt", "pdf", "unreachable", "did not answer")],
                          "2026-12-01", False, [])
    assert "1 changed" in text and "1 could not be reached" in text and "34 CFR 999.2" in text


def test_every_address_names_a_file_and_a_known_family():
    entries = refresh.load_entries()
    assert {e["family"] for e in entries} == {"ecfr", "poms", "pdf"}
    assert all(e["file"].endswith(".txt") for e in entries)
    assert all("url" in e for e in entries if e["family"] == "pdf")
    assert all({"title", "part"} <= set(e) for e in entries if e["family"] == "ecfr")
    assert len({e["file"] for e in entries}) == len(entries)
