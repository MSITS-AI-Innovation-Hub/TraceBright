import pytest

from tests.fakeweb import FakeWeb, load_fixture_sections, make_run
from toolsets._shared import capture
from toolsets.ecfr.tools import make_tools

TITLES = "https://www.ecfr.gov/api/versioner/v1/titles.json"
FULL = "https://www.ecfr.gov/api/versioner/v1/full/2026-11-24/title-34.xml?part=361&section=361.47"
SEARCH = "https://www.ecfr.gov/api/search/v1/results?*"

LIVE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<DIV8 N="361.47" TYPE="SECTION" hierarchy_metadata="{}">
<HEAD>§ 361.47 Record of services.</HEAD>
<P>(a) The designated State unit must maintain for each applicant and eligible individual a record of services.</P>
<P>(b) The State unit must <I>determine</I> the type of documentation.</P>
<SECAUTH TYPE="N">(Authority: Sections 12(c) of the Act)</SECAUTH>
</DIV8>"""

SAME_AS_STORED = LIVE_XML.replace("<P>(b) The State unit must <I>determine</I> the type of documentation.</P>\n", "")


@pytest.fixture
def web(monkeypatch):
    fake = FakeWeb()
    fake.add(TITLES, {"titles": [{"number": 34, "name": "Education", "up_to_date_as_of": "2026-11-24"}]})
    monkeypatch.setattr(capture, "_transport", fake)
    monkeypatch.setattr(capture, "today", lambda: "2026-11-27")
    return fake


@pytest.fixture
def run(tmp_path, section):
    return make_run(tmp_path, [section])


def tools_of(run):
    section_tool, search_tool = make_tools(run)
    return section_tool, search_tool


def test_tool_names(run):
    assert [t.tool_name for t in make_tools(run)] == ["ecfr_section", "ecfr_search"]


def test_matching_text_returns_the_stored_section(web, run):
    web.add(FULL, SAME_AS_STORED, content_type="application/xml")
    answer = tools_of(run)[0](34, "361.47")
    assert "Section ref: 34-cfr-361#361.47" in answer
    assert "matches" in answer
    assert "out of date" not in answer
    assert "34-cfr-361#361.47" in run.read_log


def test_different_text_is_saved_and_flagged_out_of_date(web, run):
    web.add(FULL, LIVE_XML, content_type="application/xml")
    answer = tools_of(run)[0](34, "§ 361.47")
    assert "stored copy may be out of date" in answer
    assert "determine the type of documentation" in answer
    assert "Authority" not in answer
    assert "Section ref: capture-2026-11-27#" in answer
    ref = next(line for line in answer.splitlines() if line.startswith("Section ref:")).split(": ")[1]
    saved = run.store.get(ref)
    assert saved.origin == "web_found" and saved.status == "in_force" and saved.retrieved == "2026-11-27"
    assert ref in run.read_log
    assert "34-cfr-361#361.47" not in run.read_log


def test_section_not_in_library_is_fetched_and_saved(web, run):
    url = FULL.replace("361.47", "361.42")
    web.add(url, LIVE_XML.replace("361.47", "361.42"), content_type="application/xml")
    answer = tools_of(run)[0](34, "361.42")
    assert "not in the library" in answer and "Citation: 34 CFR 361.42" in answer


def test_site_down_falls_back_to_the_stored_copy(web, run, monkeypatch):
    def down(url, **kwargs):
        raise OSError("down")

    monkeypatch.setattr(capture, "_transport", down)
    answer = tools_of(run)[0](34, "361.47")
    assert "did not respond" in answer and "2026-11-26" in answer
    assert "must maintain for each applicant" in answer


def test_site_down_and_nothing_stored_says_so(web, run, monkeypatch):
    def down(url, **kwargs):
        raise OSError("down")

    monkeypatch.setattr(capture, "_transport", down)
    assert "did not respond" in tools_of(run)[0](34, "361.42")


def test_missing_section_gives_a_plain_sentence(web, run):
    answer = tools_of(run)[0](34, "361.999")
    assert "no page" in answer or "no current" in answer
    assert "Traceback" not in answer


def test_bad_input_is_refused_before_any_request(web, run):
    assert "title" in tools_of(run)[0](0, "361.47")
    assert "section" in tools_of(run)[0](34, "../x")
    assert not any("title-" in call["url"] for call in web.calls)


def test_search_lists_current_sections_and_strips_markup(web, run):
    web.add(SEARCH, {"results": [
        {"starts_on": "2016-12-19", "ends_on": None, "type": "Section",
         "hierarchy": {"title": "34", "part": "361", "section": "361.47"},
         "headings": {"section": "<strong>Record</strong> of services."},
         "full_text_excerpt": "The designated State unit must maintain a <strong>record</strong> of services"},
        {"starts_on": "2010-01-01", "ends_on": "2016-12-18", "type": "Section",
         "hierarchy": {"title": "34", "part": "361", "section": "361.99"},
         "headings": {"section": "Old rule."}, "full_text_excerpt": "old"},
    ]}, content_type="application/json")
    answer = tools_of(run)[1]("record of services", title=34)
    assert "34 CFR 361.47" in answer and "Record of services" in answer
    assert "<strong>" not in answer and "361.99" not in answer
    assert "ecfr_section" in answer
    assert "hierarchy%5Btitle%5D=34" in web.calls[-1]["url"]
    assert len(run.read_log) == 0


def test_search_with_no_results(web, run):
    web.add(SEARCH, {"results": []})
    assert "No current eCFR sections" in tools_of(run)[1]("zzz")


@pytest.mark.live
def test_live_fetch_361_47(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    answer = tools_of(run)[0](34, "361.47")
    assert "§ 361.47" in answer


@pytest.mark.live
def test_live_search(tmp_path):
    run = make_run(tmp_path)
    answer = tools_of(run)[1]("vocational rehabilitation", title=34)
    assert "34 CFR" in answer


def test_a_section_is_checked_against_ecfr_once_per_run_even_from_two_researchers(web, run):
    web.add(FULL, LIVE_XML, content_type="application/xml")
    first = make_tools(run)[0](34, "361.47")
    second = make_tools(run)[0](34, "361.47")
    assert first == second and "stored copy may be out of date" in second
    assert sum("title-34.xml" in call["url"] for call in web.calls) == 1
    assert sum(call["url"] == TITLES for call in web.calls) == 1


def test_another_run_checks_the_section_again(web, run, tmp_path, section):
    web.add(FULL, SAME_AS_STORED, content_type="application/xml")
    make_tools(run)[0](34, "361.47")
    other = make_run(tmp_path / "other", [section], run_id="run-other")
    assert "34-cfr-361#361.47" in make_tools(other)[0](34, "361.47")
    assert sum("title-34.xml" in call["url"] for call in web.calls) == 2


def test_a_site_that_did_not_respond_is_not_asked_again_in_the_same_run(web, run, monkeypatch):
    calls = []

    def down(url, **kwargs):
        calls.append(url)
        raise OSError("down")

    monkeypatch.setattr(capture, "_transport", down)
    make_tools(run)[0](34, "361.47")
    asked = len(calls)
    answer = make_tools(run)[0](34, "361.47")
    assert "did not respond" in answer and "must maintain for each applicant" in answer
    assert len(calls) == asked


def test_an_error_page_instead_of_the_titles_list_falls_back_to_the_stored_copy(web, run):
    web.add(TITLES, "<html><body>Service unavailable</body></html>")
    answer = make_tools(run)[0](34, "361.47")
    assert "did not respond" in answer and "Section ref: 34-cfr-361#361.47" in answer


def test_a_title_unchanged_since_the_copy_was_saved_skips_the_section_fetch(web, run):
    web.add(TITLES, {"titles": [{"number": 34, "up_to_date_as_of": "2026-11-24", "latest_amended_on": "2026-11-16"}]})
    answer = make_tools(run)[0](34, "361.47")
    assert "no change to title 34 since 2026-11-16" in answer
    assert not any("title-34.xml" in call["url"] for call in web.calls)


def test_a_title_changed_after_the_copy_was_saved_is_fetched(web, run):
    web.add(TITLES, {"titles": [{"number": 34, "up_to_date_as_of": "2026-11-30", "latest_amended_on": "2026-11-29"}]})
    web.add(FULL.replace("2026-11-24", "2026-11-30"), LIVE_XML, content_type="application/xml")
    make_tools(run)[0](34, "361.47")
    assert any("title-34.xml" in call["url"] for call in web.calls)
