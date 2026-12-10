import threading
import time

import pytest

from agents import entrypoint, stores
from core.files import LocalFiles
from core.layers import MemoryFiles
from core.runs import RunFiles, RunRequest
from core.search import KeywordSearcher, SearchHit
from core.sources import SourceStore
from tests.fakeweb import load_fixture_sections

ALL_OK = lambda settings: {"knowledge_base": "ok", "web_search": "ok", "memory": "not set"}  # noqa: E731
PAYLOAD = {"run_id": "run-e1", "request": "Draft a procedure for routine case reviews.", "notes": None,
           "attachment_text": None, "model": "test-model"}


@pytest.fixture
def libraries(tmp_path):
    public, private = SourceStore(LocalFiles(tmp_path / "library")), SourceStore(LocalFiles(tmp_path / "private"))
    for section in load_fixture_sections():
        (private if section.source_id == "crm-synthetic" else public).put(section)
    public.rebuild_index()
    private.rebuild_index()
    return {"TB_DATA": str(tmp_path / "data"), "TB_LIBRARY": str(tmp_path / "library"),
            "TB_PRIVATE_LIBRARY": str(tmp_path / "private")}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(entrypoint, "_started", set())
    monkeypatch.setattr(stores, "_searchers", {})


def test_app_is_a_module_level_agentcore_app():
    from bedrock_agentcore.runtime import BedrockAgentCoreApp
    assert isinstance(entrypoint.app, BedrockAgentCoreApp)


def test_start_answers_at_once_and_keeps_the_session_busy_until_the_run_ends(libraries):
    release, seen = threading.Event(), []

    def slow(request, settings):
        seen.append((request, settings))
        release.wait(5)

    began = time.monotonic()
    answer = entrypoint.start(PAYLOAD, env=libraries, target=slow)
    assert answer == {"started": True, "run_id": "run-e1"} and time.monotonic() - began < 0.5
    time.sleep(0.05)
    assert entrypoint.app.get_async_task_info()["active_count"] == 1
    release.set()
    for _ in range(50):
        if entrypoint.app.get_async_task_info()["active_count"] == 0:
            break
        time.sleep(0.02)
    assert entrypoint.app.get_async_task_info()["active_count"] == 0
    request, settings = seen[0]
    assert request.model == "test-model" and settings.libraries == [libraries["TB_LIBRARY"], libraries["TB_PRIVATE_LIBRARY"]]


def test_the_same_run_is_not_started_twice(libraries):
    entrypoint.start(PAYLOAD, env=libraries, target=lambda r, s: None)
    assert entrypoint.start(PAYLOAD, env=libraries, target=lambda r, s: None)["started"] is False


def test_an_incomplete_payload_is_refused_plainly(libraries):
    answer = entrypoint.start({"run_id": "x"}, env=libraries, target=lambda r, s: None)
    assert answer["started"] is False and "not complete" in answer["message"]


def test_settings_default_to_the_data_bucket_layout():
    settings = stores.Settings.from_env({"TB_DATA_BUCKET": "b"})
    assert settings.data == "s3://b" and settings.libraries == ["s3://b/library", "s3://b/private/library"]
    assert stores.Settings.from_env({"TB_DATA": "s3://b/x/", "TB_KB_ID": "KB1"}).kb_id == "KB1"
    with pytest.raises(RuntimeError):
        stores.Settings.from_env({})


def test_the_run_gets_both_libraries_the_searcher_and_the_lessons(libraries):
    got = {}

    def pipeline(request, store, runs, model, model_id, searcher, lessons=None, **extra):
        got.update(store=store, runs=runs, model_id=model_id, searcher=searcher, lessons=lessons)

    settings = stores.Settings.from_env(libraries)
    entrypoint.run_in_background(RunRequest(**PAYLOAD), settings, pipeline=pipeline,
                                 factory=lambda model_id: "factory", choose=lambda wanted: None, check=ALL_OK)
    store = got["store"]
    assert store.get("34-cfr-361#361.47") is not None and store.get("crm-synthetic#CRM-2.1") is not None
    assert store.find_by_citation("34 CFR 361.47").section_id == "361.47"
    assert isinstance(got["searcher"], KeywordSearcher) and got["model_id"] == "test-model"
    assert got["lessons"].kind == "s3"
    assert got["runs"].files.root == LocalFiles(libraries["TB_DATA"]).child("runs/run-e1").root


def test_a_run_that_cannot_start_ends_failed_with_a_plain_reason(libraries):
    def broken(*args, **kwargs):
        raise RuntimeError("boom")

    settings = stores.Settings.from_env(libraries)
    entrypoint.run_in_background(RunRequest(**PAYLOAD), settings, pipeline=broken,
                                 factory=lambda model_id: None, choose=lambda wanted: None, check=ALL_OK)
    status = RunFiles(LocalFiles(libraries["TB_DATA"]), "run-e1").status()
    assert status.state == "failed" and status.error.code == "unexpected" and "boom" not in status.error.message


def test_with_no_model_given_and_none_answering_the_run_fails_with_model_error(libraries):
    settings = stores.Settings.from_env(libraries)
    entrypoint.run_in_background(RunRequest(**{**PAYLOAD, "model": None}), settings, pipeline=lambda *a, **k: None,
                                 factory=lambda model_id: None, choose=lambda wanted: None, check=ALL_OK)
    assert RunFiles(LocalFiles(libraries["TB_DATA"]), "run-e1").status().error.code == "model_error"


def test_keyword_search_is_built_once_per_process(libraries):
    places = [libraries["TB_LIBRARY"], libraries["TB_PRIVATE_LIBRARY"]]
    first = stores.searcher_for(places)
    assert stores.searcher_for(places) is first
    assert {h.section_ref.partition("#")[0] for h in first.search("eligibility decided record of services")} >= {
        "34-cfr-361", "crm-synthetic"}


class FakeKB:
    calls = 0

    def __init__(self, kb_id, fail=False, refs=("34-cfr-361#361.56", "crm-synthetic#CRM-2.1")):
        self.kb_id, self.fail, self.refs = kb_id, fail, refs

    def search(self, query, jurisdiction=None, kind=None, max_results=8):
        FakeKB.calls += 1
        if self.fail:
            raise RuntimeError("AccessDenied")
        return [SearchHit(section_ref=ref, citation=ref, heading="h", snippet="s", status="in_force", score=0.9)
                for ref in self.refs][:max_results]


def test_with_a_knowledge_base_id_search_uses_it_alone(libraries, monkeypatch):
    from library_build import kb
    monkeypatch.setattr(kb, "KnowledgeBaseSearcher", FakeKB)
    searcher = stores.searcher_for([libraries["TB_LIBRARY"]], kb_id="KB1")
    assert [h.section_ref for h in searcher.search("record of services")] == ["34-cfr-361#361.56", "crm-synthetic#CRM-2.1"]
    assert stores._searchers == {}  # keyword search was not built


def test_keyword_search_takes_over_when_the_knowledge_base_fails(libraries, monkeypatch):
    from library_build import kb
    monkeypatch.setattr(kb, "KnowledgeBaseSearcher", lambda kb_id: FakeKB(kb_id, fail=True))
    FakeKB.calls = 0
    searcher = stores.searcher_for([libraries["TB_LIBRARY"]], kb_id="KB1")
    first = searcher.search("record of services")
    second = searcher.search("eligibility decided")
    assert first and second and FakeKB.calls == 1
    assert "34-cfr-361#361.47" in {h.section_ref for h in first}


def test_hidden_sources_never_come_back_from_the_knowledge_base(libraries, monkeypatch):
    from library_build import kb
    monkeypatch.setattr(kb, "KnowledgeBaseSearcher", FakeKB)
    searcher = stores.searcher_for([libraries["TB_LIBRARY"]], kb_id="KB1", hidden=("crm-synthetic",))
    assert [h.section_ref for h in searcher.search("x")] == ["34-cfr-361#361.56"]


def test_without_a_reachable_knowledge_base_no_id_is_found(monkeypatch):
    from library_build import kb

    def denied(*args, **kwargs):
        raise RuntimeError("no credentials")

    monkeypatch.setattr(kb, "find_kb_id", denied)
    assert stores.find_kb_id() is None


def test_memory_files_behave_like_a_folder():
    files = MemoryFiles()
    files.child("runs/r1").write("status.json", {"a": 1})
    assert files.read("runs/r1/status.json") == {"a": 1}
    assert list(files.keys("runs")) == ["runs/r1/status.json"]
    assert list(files.child("runs").keys()) == ["r1/status.json"]


def test_search_reads_a_librarys_bundle_in_one_read_and_falls_back_to_its_files(libraries):
    public = SourceStore(LocalFiles(libraries["TB_LIBRARY"]))
    assert public.write_bundle() == len(list(public.files.keys("sections")))
    reads = []
    original = LocalFiles.read

    def counting(self, key):
        reads.append(key)
        return original(self, key)

    import unittest.mock
    with unittest.mock.patch.object(LocalFiles, "read", counting):
        sections = stores.library_sections(libraries["TB_LIBRARY"])
        assert reads == ["bundle/sections.json"] and len(sections) > 5
        reads.clear()
        private = stores.library_sections(libraries["TB_PRIVATE_LIBRARY"])
        assert len(private) == len(reads) - 1 and {s.source_id for s in private} == {"crm-synthetic"}


def test_a_hidden_source_is_left_out_of_the_store_and_of_search(libraries, tmp_path):
    places = [libraries["TB_LIBRARY"], libraries["TB_PRIVATE_LIBRARY"]]
    runs = RunFiles(LocalFiles(tmp_path / "data"), "run-h")
    store = stores.run_store(runs, places, hidden=("crm-synthetic",))
    assert store.get("crm-synthetic#CRM-2.1") is None and store.get("34-cfr-361#361.47") is not None
    hits = stores.searcher_for(places, hidden=("crm-synthetic",)).search("eligibility decided within 60 days")
    assert hits and all(not h.section_ref.startswith("crm-synthetic") for h in hits)
    assert stores.searcher_for(places) is not stores.searcher_for(places, hidden=("crm-synthetic",))


def test_a_run_request_can_hide_sources_from_the_store_and_search(libraries):
    got = {}

    def pipeline(request, store, runs, model, model_id, searcher, lessons=None, **extra):
        got.update(store=store, searcher=searcher)

    settings = stores.Settings.from_env(libraries)
    request = RunRequest(**PAYLOAD, hidden=["crm-synthetic"])
    entrypoint.run_in_background(request, settings, pipeline=pipeline, factory=lambda m: None,
                                 choose=lambda wanted: None, check=ALL_OK)
    assert got["store"].get("crm-synthetic#CRM-2.1") is None and got["store"].get("34-cfr-361#361.47") is not None
    assert all(not h.section_ref.startswith("crm-synthetic") for h in got["searcher"].search("eligibility decided"))


def test_services_the_role_cannot_use_become_notices_and_are_switched_off(libraries, monkeypatch):
    from library_build import kb
    monkeypatch.setattr(kb, "KnowledgeBaseSearcher", FakeKB)
    got = {}

    def pipeline(request, store, runs, model, model_id, searcher, lessons=None, notices=(), switched_off=()):
        got.update(searcher=searcher, notices=list(notices), switched_off=set(switched_off))

    settings = stores.Settings.from_env({**libraries, "TB_KB_ID": "KB1"})
    denied = lambda settings: {"knowledge_base": "denied", "web_search": "denied", "memory": "not set"}  # noqa: E731
    entrypoint.run_in_background(RunRequest(**PAYLOAD), settings, pipeline=pipeline, factory=lambda m: None,
                                 choose=lambda wanted: None, check=denied)
    assert isinstance(got["searcher"], KeywordSearcher)
    assert got["switched_off"] == {"web-search"}
    assert any("Knowledge Base" in n and "keyword" in n for n in got["notices"])
    assert any("Web search is not available" in n for n in got["notices"])


def test_the_access_check_names_each_service_and_never_raises():
    from agents import access

    class Refuses:
        def retrieve(self, **kwargs):
            raise RuntimeError("AccessDeniedException: explicit deny in a service control policy")

        def invoke_web_search(self, **kwargs):
            raise RuntimeError("UnauthorizedException: request is not authorized")

        def list_memories(self, **kwargs):
            raise RuntimeError("AccessDeniedException")

    class Works:
        def retrieve(self, **kwargs):
            return {"retrievalResults": []}

        def invoke_web_search(self, **kwargs):
            return {"results": []}

        def list_memories(self, **kwargs):
            return {"memories": []}

    settings = stores.Settings(data="x", libraries=[], kb_id="KB1")
    assert access.check_access(settings, Refuses(), Refuses(), Refuses()) == {
        "knowledge_base": "denied", "web_search": "denied", "memory": "denied"}
    assert access.check_access(settings, Works(), Works(), Works()) == {
        "knowledge_base": "ok", "web_search": "ok", "memory": "ok"}
    assert access.check_access(stores.Settings(data="x", libraries=[]), Works(), Works(), Works())["knowledge_base"] == "not set"


def test_the_runtime_answers_an_access_check_without_starting_a_run(libraries, monkeypatch):
    from agents import access
    monkeypatch.setattr(access, "check_access", lambda settings: {"knowledge_base": "ok"})
    assert entrypoint.start({"action": "check_access"}, env=libraries) == {"access": {"knowledge_base": "ok"}}
