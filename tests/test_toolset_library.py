import pytest

from core.search import KeywordSearcher
from tests.fakeweb import load_fixture_sections, make_run
from toolsets.library.tools import make_tools


@pytest.fixture
def run(tmp_path):
    return make_run(tmp_path, load_fixture_sections())


@pytest.fixture
def tools(run):
    search_library, read_section, list_source = make_tools(run, KeywordSearcher.from_store(run.store))
    return {"search": search_library, "read": read_section, "list": list_source}


def test_three_tools_with_plain_names(run):
    assert [t.tool_name for t in make_tools(run)] == ["search_library", "read_section", "list_source"]


def test_read_section_by_citation_returns_full_text_and_logs_it(tools, run):
    answer = tools["read"]("34 CFR 361.47")
    assert "Citation: 34 CFR 361.47" in answer
    assert "Section ref: 34-cfr-361#361.47" in answer
    assert "Status: in_force" in answer and "Retrieved: 2026-11-26" in answer
    assert "must maintain for each applicant and eligible individual a record of services" in answer
    assert "34-cfr-361#361.47" in run.read_log


def test_read_section_accepts_a_ref_and_other_spellings(tools):
    assert "34 CFR 361.47" in tools["read"]("34-cfr-361#361.47")
    assert "34 CFR 361.47" in tools["read"]("34 C.F.R. § 361.47")


def test_unknown_citation_gives_three_nearest_and_no_text(tools, run):
    answer = tools["read"]("34 CFR 361.999")
    assert "No section found" in answer
    assert answer.count("[ref ") == 3
    assert "34 CFR 361.4" in answer
    assert "Text:" not in answer
    assert len(run.read_log) == 0


def test_unknown_ref_also_gives_suggestions(tools):
    assert "No section found" in tools["read"]("34-cfr-361#999.9")


def test_long_section_is_paged(tools, run, section):
    run.store.put(section.model_copy(update={"section_id": "9.9", "citation": "34 CFR 9.9",
                                             "text": "".join(f"w{i:04d} " for i in range(3000))}))
    first = tools["read"]("34-cfr-361#9.9")
    assert "start=6000" in first
    assert "characters 6000 to" in tools["read"]("34-cfr-361#9.9", start=6000)


def test_search_shows_citation_ref_status_and_snippet_but_does_not_count_as_read(tools, run):
    answer = tools["search"]("record of services applicant")
    assert "34 CFR 361.47" in answer and "34-cfr-361#361.47" in answer
    assert "in_force" in answer
    assert "read_section" in answer
    assert len(run.read_log) == 0


def test_search_filters_and_empty_results(tools):
    assert "34 CFR" not in tools["search"]("record of services", jurisdiction="mississippi")
    assert "No stored section matched" in tools["search"]("zzzqqq")
    assert "jurisdiction" in tools["search"]("record", jurisdiction="mars")
    assert "kind" in tools["search"]("record", kind="poem")


def test_list_source_gives_headings_and_does_not_log(tools, run):
    answer = tools["list"]("34-cfr-361")
    assert "34-cfr-361#361.47: Record of services" in answer
    assert len(run.read_log) == 0


def test_list_unknown_source_suggests_known_ones(tools):
    answer = tools["list"]("34-cfr-36")
    assert "No source named" in answer and "34-cfr-361" in answer


def test_search_works_without_an_injected_searcher(run):
    search_library = make_tools(run)[0]
    assert "34 CFR 361.47" in search_library("record of services")


def test_tools_share_one_read_log_across_instances(run):
    read_a = make_tools(run)[1]
    read_b = make_tools(run)[1]
    read_a("34 CFR 361.47")
    read_b("34 CFR 361.42")
    assert "34-cfr-361#361.47" in run.read_log and "34-cfr-361#361.42" in run.read_log
