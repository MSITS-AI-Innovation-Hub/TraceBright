import pytest

from tests.fakeweb import FakeWeb, make_run
from toolsets import tools_module
from toolsets._shared import capture

SEARCH = "https://www.federalregister.gov/api/v1/documents.json?*"
DOC = "https://www.federalregister.gov/api/v1/documents/2026-23987.json"
TEXT = "https://www.federalregister.gov/documents/full_text/text/2026/11/25/2026-23987.txt"

INFO = {
    "title": "Agency Information Collection Activities: Comment Request", "type": "Notice",
    "document_number": "2026-23987", "citation": "91 FR 76295", "publication_date": "2026-11-25",
    "html_url": "https://www.federalregister.gov/documents/2026/11/25/2026-23987/agency-information",
    "raw_text_url": TEXT, "agencies": [{"name": "Social Security Administration"}],
}
PAGE = ("<html><head><title>Federal Register</title></head><body><pre>\n[Pages 76295-76302]\n\n"
        "SOCIAL SECURITY ADMINISTRATION\n\n    SSA publishes a list of information\ncollection packages "
        "requiring clearance.\n</pre></body></html>")


@pytest.fixture
def web(monkeypatch):
    fake = FakeWeb()
    monkeypatch.setattr(capture, "_transport", fake)
    monkeypatch.setattr(capture, "today", lambda: "2026-11-27")
    return fake


@pytest.fixture
def tools(tmp_path):
    run = make_run(tmp_path)
    search, document = tools_module("federal-register").make_tools(run)
    return run, search, document


def test_tool_names(tools):
    _, search, document = tools
    assert (search.tool_name, document.tool_name) == ("federal_register_search", "federal_register_document")


def test_search_lists_documents_with_numbers_and_does_not_log(web, tools):
    run, search, _ = tools
    web.add(SEARCH, {"count": 97, "results": [
        {"title": "Final Waivers", "document_number": "2026-00001", "type": "Notice",
         "publication_date": "2026-01-05", "abstract": "A  short\nabstract.", "agency_names": ["Department of Education"]}]})
    answer = search("vocational rehabilitation", since="2026-01-01")
    assert "2026-00001" in answer and "Final Waivers" in answer and "Department of Education" in answer
    assert "federal_register_document" in answer
    url = web.calls[0]["url"]
    assert "conditions%5Bpublication_date%5D%5Bgte%5D=2026-01-01" in url
    assert len(run.read_log) == 0


def test_search_rejects_a_bad_date_and_handles_no_results(web, tools):
    _, search, _ = tools
    assert "date" in search("x", since="last week")
    web.add(SEARCH, {"count": 0, "results": []})
    assert "No Federal Register documents matched" in search("zzz")


def test_document_is_saved_and_read(web, tools):
    run, _, document = tools
    web.add(DOC, INFO)
    web.add(TEXT, PAGE)
    answer = document("2026-23987")
    assert "Citation: 91 FR 76295" in answer
    assert "SSA publishes a list of information" in answer
    assert "<pre>" not in answer
    assert "Status: unknown" in answer and "FR Doc. 2026-23987" in answer and "Notice" in answer
    ref = next(line for line in answer.splitlines() if line.startswith("Section ref:")).split(": ")[1]
    assert run.store.get(ref).origin == "web_found" and ref in run.read_log


def test_proposed_and_final_rules_get_their_status(web, tools):
    run, _, document = tools
    web.add(TEXT, PAGE)
    web.add(DOC, {**INFO, "type": "Proposed Rule"})
    assert "Status: proposed" in document("2026-23987")
    web.add(DOC, {**INFO, "type": "Rule", "effective_on": "2026-01-01"})
    assert "Status: in_force" in document("2026-23987")
    web.add(DOC, {**INFO, "type": "Rule", "effective_on": "2027-07-01"})
    answer = document("2026-23987")
    assert "Status: unknown" in answer and "not yet effective" in answer


def test_bad_number_and_missing_text(web, tools):
    _, _, document = tools
    assert "document number" in document("not a number")
    web.add(DOC, {k: v for k, v in INFO.items() if k != "raw_text_url"})
    assert "no published text" in document("2026-23987")


def test_unknown_document_is_a_plain_sentence(web, tools):
    _, _, document = tools
    assert "no page" in document("2026-99999")


@pytest.mark.live
def test_live_search_finds_federal_register_results(tmp_path):
    run = make_run(tmp_path)
    search, document = tools_module("federal-register").make_tools(run)
    answer = search("vocational rehabilitation")
    assert "Federal Register documents shown" in answer
    number = next(line.split(". ", 1)[1].split(" |")[0] for line in answer.splitlines() if line[:2] == "1.")
    assert "Section ref: capture-" in document(number)
