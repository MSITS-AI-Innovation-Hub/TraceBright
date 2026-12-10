import pytest

from tests.fakeweb import FakeWeb, make_run, tiny_pdf
from toolsets import tools_module
from toolsets._shared import aws, capture

module = tools_module("web-search")


class FakeAgentCore:
    def __init__(self, results=None, fail=False):
        self.results, self.fail, self.calls = results or [], fail, []

    def invoke_web_search(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise RuntimeError("throttled")
        return {"results": self.results, "ResponseMetadata": {}}


def result(url, text="x" * 1300, title="A title"):
    return {"title": title, "url": url, "text": text}


@pytest.fixture(autouse=True)
def reset_clients():
    yield
    aws.use_clients()


@pytest.fixture
def web(monkeypatch):
    fake = FakeWeb()
    monkeypatch.setattr(capture, "_transport", fake)
    monkeypatch.setattr(capture, "today", lambda: "2026-11-27")
    return fake


@pytest.fixture
def run(tmp_path):
    return make_run(tmp_path)


def tools_of(run):
    return module.make_tools(run)


def test_tool_names(run):
    assert [t.tool_name for t in tools_of(run)] == ["web_search", "open_official_page"]


def test_search_calls_agentcore_with_the_gov_filter_and_cuts_text(run):
    client = FakeAgentCore([result("https://www.ssa.gov/a", title="Rule  A\n")])
    aws.use_clients(agentcore=client)
    answer = tools_of(run)[0]("five step evaluation")
    call = client.calls[0]
    assert call["webSearchId"] == "web-search.v1" and call["searchQuery"] == "five step evaluation"
    assert call["filters"]["domainFilter"]["include"][0] == "gov"
    assert "https://www.ssa.gov/a" in answer and "Rule A" in answer
    assert "x" * 501 not in answer and "x" * 500 in answer
    assert "not citable yet" in answer and "open_official_page" in answer
    assert len(run.read_log) == 0


def test_results_off_the_official_list_never_reach_the_agent(run):
    aws.use_clients(agentcore=FakeAgentCore([
        result("https://www.example.com/page", title="Bad"), result("https://ecfr.gov.evil.com/x", title="Worse"),
        result("https://www.ecfr.gov/ok", title="Good")]))
    answer = tools_of(run)[0]("anything")
    assert "example.com" not in answer and "evil.com" not in answer and "Bad" not in answer
    assert "https://www.ecfr.gov/ok" in answer


def test_only_off_list_results_gives_a_plain_sentence(run):
    aws.use_clients(agentcore=FakeAgentCore([result("https://www.example.com/page")]))
    assert "found no official pages" in tools_of(run)[0]("anything")


def test_sites_narrow_the_filter_and_must_be_official(run):
    client = FakeAgentCore([result("https://www.ssa.gov/a")])
    aws.use_clients(agentcore=client)
    search = tools_of(run)[0]
    search("x", sites=["ssa.gov"])
    assert client.calls[0]["filters"]["domainFilter"]["include"] == ["ssa.gov"]
    refused = search("x", sites=["example.com"])
    assert "example.com is not on the list of official sites" in refused
    assert len(client.calls) == 1
    assert run.search_budget.used == 1


def test_the_thirteenth_search_is_refused(run):
    client = FakeAgentCore([result("https://www.ssa.gov/a")])
    aws.use_clients(agentcore=client)
    search = tools_of(run)[0]
    for _ in range(12):
        assert "official pages found" in search("x")
    assert "search budget" in search("x")
    assert len(client.calls) == 12


def test_budget_is_shared_by_every_tool_set_of_the_same_run(run):
    aws.use_clients(agentcore=FakeAgentCore([]))
    first, second = tools_of(run)[0], tools_of(run)[0]
    for _ in range(6):
        first("x")
        second("x")
    assert "search budget" in first("x")


def test_search_service_failure_is_a_plain_sentence(run):
    aws.use_clients(agentcore=FakeAgentCore(fail=True))
    answer = tools_of(run)[0]("x")
    assert "did not respond" in answer and "throttled" not in answer


def test_open_page_saves_it_so_it_can_be_cited(web, run):
    web.add("https://www.ssa.gov/a", "<html><head><title>Evaluation of disability</title></head>"
                                     "<body><nav>menu</nav><p>Five steps are used.</p></body></html>")
    answer = tools_of(run)[1]("https://www.ssa.gov/a")
    assert "Citation: Evaluation of disability (www.ssa.gov)" in answer and "Five steps are used." in answer
    assert "menu" not in answer and "Status: unknown" in answer and "not part of the reviewed library" in answer
    ref = next(line for line in answer.splitlines() if line.startswith("Section ref:")).split(": ")[1]
    saved = run.store.get(ref)
    assert saved.origin == "web_found" and saved.jurisdiction == "federal" and ref in run.read_log


def test_open_page_reads_a_pdf_and_marks_state_pages(web, run):
    web.add("https://www.sos.ms.gov/docs/rule.pdf", tiny_pdf(["Rule text here."]), content_type="application/pdf")
    answer = tools_of(run)[1]("https://www.sos.ms.gov/docs/rule.pdf")
    assert "Rule text here." in answer and "rule.pdf" in answer
    ref = next(line for line in answer.splitlines() if line.startswith("Section ref:")).split(": ")[1]
    assert run.store.get(ref).jurisdiction == "mississippi"


def test_open_page_refuses_unofficial_sites_without_a_request(web, run):
    answer = tools_of(run)[1]("https://www.example.com/a")
    assert "example.com is not on the list of official sites" in answer
    assert web.calls == []


def test_open_page_refuses_a_redirect_off_the_list(web, run):
    web.redirect("https://www.ssa.gov/r", "https://tracker.example.com/x")
    answer = tools_of(run)[1]("https://www.ssa.gov/r")
    assert "tracker.example.com is not on the list" in answer


@pytest.mark.live
def test_live_search_returns_only_official_pages(tmp_path):
    run = make_run(tmp_path)
    search, open_page = tools_of(run)
    answer = search("29 U.S.C. 794 nondiscrimination under federal grants and programs", sites=["govinfo.gov"])
    assert "official pages found" in answer
    urls = [line.strip() for line in answer.splitlines() if line.strip().startswith("https://")]
    assert urls and all(capture.url_allowed(url) for url in urls)
    assert "Section ref: capture-" in open_page(urls[0])


class DeniedAgentCore(FakeAgentCore):
    def invoke_web_search(self, **kwargs):
        from botocore.exceptions import ClientError
        self.calls.append(kwargs)
        raise ClientError({"Error": {"Code": "AccessDeniedException",
                                     "Message": "The request is not authorized"}}, "InvokeWebSearch")


def test_a_denied_web_search_says_so_once_adds_one_notice_and_stops_calling(run):
    client = DeniedAgentCore()
    aws.use_clients(agentcore=client)
    notices = []
    run.on_notice = notices.append
    first = tools_of(run)[0]("five step evaluation")
    second = tools_of(run)[0]("another query")
    assert first == second == "Web search is not available on this account; use the library and the official sources."
    assert len(client.calls) == 1 and len(notices) == 1 and "library" in notices[0]
    assert run.search_budget.used == 1


def test_a_service_failure_is_not_taken_as_denied(run):
    aws.use_clients(agentcore=FakeAgentCore(fail=True))
    answer = tools_of(run)[0]("five step evaluation")
    assert "not available on this account" not in answer and "did not respond" in answer
    assert run.switched_off == set()
