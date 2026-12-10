"""Documents staff add to the library: read and cut into sections, kept apart from the built library, listed and
opened like any source, found by the next draft and checked word for word like any source, left out under the
outside rule like MDRS's own papers, and removed without taking words from drafts that quoted them. Every document
here is synthetic text written for the tests."""
import base64
import io
import json
from pathlib import Path
from datetime import datetime, timezone

import pytest
from docx import Document

from agents import added as draft_added, entrypoint, openrouter, researcher, runner, stores
from agents.runner import Kit
from agents.scripted_model import Call, ScriptedModel
from api import added_routes
from api.added_text import GROUP_CHARS, pieces, read_blocks
from api.services import Failure
from core import added
from core.files import LocalFiles
from core.runs import Angle, RunContext, RunFiles, RunRequest
from core.search import KeywordSearcher, SearchHit
from core.sources import SourceStore
from tests.fakeweb import load_fixture_sections
from tests.test_api import Env

TITLE = "District monitoring guide"
SAMPLING = ("Monitors draw twelve closed cases at random from each district every quarter and record each case "
            "number on the monitoring log before the review begins.")
MOMENT = datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc)


def guide_docx() -> bytes:
    """A synthetic Word file: a title, headings by style, a bold heading, a numbered heading and a table."""
    document = Document()
    document.add_paragraph(TITLE, style="Title")
    document.add_paragraph("This synthetic guide is written for testing only.")
    document.add_heading("Purpose", level=1)
    document.add_paragraph("District monitors use this guide to plan the quarterly case sample.")
    document.add_heading("Sampling", level=1)
    document.add_paragraph(SAMPLING)
    bold = document.add_paragraph()
    bold.add_run("Records kept").bold = True
    document.add_paragraph("The monitoring log is kept for three years after the quarter ends.")
    document.add_paragraph("4.2 Follow-up")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "Finding", "Due"
    table.cell(1, 0).text, table.cell(1, 1).text = "Missing signature", "Ten working days"
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


GUIDE_TXT = f"""# {TITLE}

PURPOSE
District monitors use this guide to plan the quarterly case sample.

1. Sampling
{SAMPLING}

Section 3:
RECORDS KEPT
The monitoring log is kept for three years after the quarter ends.
"""


def put(files, title=TITLE, name="district-monitoring-guide.docx", data=None, moment=MOMENT) -> added.AddedDocument:
    """Keep a document as POST /library keeps it."""
    document = added_routes.make_document(title, name, data if data is not None else guide_docx(), moment)
    assert files.create(added.key_of(document.source_id), document.model_dump(mode="json"))
    return document


def body(title=TITLE, name="district-monitoring-guide.docx", data=None) -> dict:
    return {"title": title, "file_name": name,
            "content_base64": base64.b64encode(data if data is not None else guide_docx()).decode()}


# ---- reading and cutting -----------------------------------------------------------------------------------------

def test_a_word_file_is_cut_at_its_headings_in_order_with_its_words_kept_exactly():
    document = added_routes.make_document(TITLE, "guide.docx", guide_docx(), MOMENT)
    rows = [(s.section_id, s.citation, s.heading) for s in document.sections]
    assert rows == [
        ("001", f"{TITLE}, {TITLE}", TITLE),
        ("002", f"{TITLE}, Purpose", "Purpose"),
        ("003", f"{TITLE}, Sampling", "Sampling"),
        ("004", f"{TITLE}, Records kept", "Records kept"),
        ("005", f"{TITLE}, 4.2 Follow-up", "4.2 Follow-up"),
    ]
    sampling = document.sections[2]
    assert sampling.text == f"Sampling\n{SAMPLING}"
    assert document.sections[4].text == "4.2 Follow-up\nFinding | Due\nMissing signature | Ten working days"
    assert {(s.kind, s.jurisdiction, s.status) for s in document.sections} == {("manual", "mdrs", "in_force")}
    record = document.source
    assert (record.kind, record.jurisdiction, record.status, record.url) == ("manual", "mdrs", "in_force", "added:guide.docx")
    assert record.status_note == "Added by staff on Nov 28, 2026 from guide.docx" and record.retrieved == "2026-11-28"
    assert document.source_id.startswith("added-district-monitoring-guide-") and added.is_added(document.source_id)
    assert document.added.model_dump() == {"on": "2026-11-28T15:00:00+00:00", "file_name": "guide.docx", "by": "staff"}


def test_a_text_file_is_cut_at_its_headings_and_a_label_names_the_heading_after_it():
    found = pieces(read_blocks("guide.txt", GUIDE_TXT.encode()))
    assert [(p.name, p.text.split("\n")[0]) for p in found] == [
        (TITLE, f"# {TITLE}"), ("PURPOSE", "PURPOSE"), ("1. Sampling", "1. Sampling"),
        ("Section 3 — RECORDS KEPT", "Section 3:")]
    assert found[2].text == f"1. Sampling\n{SAMPLING}"


def test_without_headings_paragraphs_are_grouped_and_a_long_section_is_cut_at_paragraphs():
    paragraphs = [f"Paragraph {n} of a synthetic note on case files, with enough words to count. " * 4 for n in range(12)]
    found = pieces(read_blocks("note.txt", "\n\n".join(paragraphs).encode()))
    assert len(found) > 2 and all(len(p.text) <= GROUP_CHARS + 400 for p in found)
    assert [p.name for p in found] == [f"part {n}" for n in range(1, len(found) + 1)]
    assert "\n".join(p.text for p in found).split() == "\n".join(paragraphs).split()
    long = "\n\n".join(["# Scope", *paragraphs * 3, "# Other", "Short."])
    cut = pieces(read_blocks("long.txt", long.encode()))
    assert cut[0].name == "Scope, part 1" and cut[1].name == "Scope, part 2" and cut[-1].name == "Other"


def test_files_that_cannot_be_added_are_refused_in_plain_words():
    with pytest.raises(Failure, match="no text"):
        read_blocks("empty.txt", b"   \n\n  ")
    with pytest.raises(Failure, match="could not be opened as a Word document"):
        read_blocks("broken.docx", b"not a zip at all")
    with pytest.raises(Failure, match="too long"):
        read_blocks("huge.txt", ("word " * 70_000).encode())


# ---- the routes --------------------------------------------------------------------------------------------------

@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("TB_LIBRARY_UPLOAD", raising=False)
    made = Env(tmp_path)
    made.clock = MOMENT
    return made


def test_an_added_document_is_listed_after_the_built_library_whose_rows_do_not_change(env):
    before = env.call("GET", "/library").body
    assert before["can_add"] is True
    answer = env.call("POST", "/library", body())
    assert answer.status == 201
    row = answer.body
    assert row["title"] == TITLE and row["section_count"] == 5 and row["kind"] == "manual" and row["jurisdiction"] == "mdrs"
    assert row["status"] == "in_force" and row["added"] == {"on": "2026-11-28T15:00:00+00:00", "file_name": "district-monitoring-guide.docx"}
    assert row["covers"] == f"{TITLE}; Purpose; Sampling; and 2 more"
    after = env.call("GET", "/library").body
    built = before["sources"]
    assert json.dumps(after["sources"][:len(built)]) == json.dumps(built)  # the built rows, byte for byte
    assert after["sources"][len(built):] == [row] and all("added" not in r for r in built)
    sections = env.call("GET", f"/library/{row['source_id']}").body["sections"]
    assert [(s["section_id"], s["label"]) for s in sections] == [
        ("001", TITLE), ("002", "Purpose"), ("003", "Sampling"), ("004", "Records kept"), ("005", "4.2 Follow-up")]
    words = env.call("GET", f"/sections/{row['source_id']}/003")
    assert words.status == 200 and words.body["text"] == f"Sampling\n{SAMPLING}" and words.body["kind"] == "manual"
    assert env.call("GET", f"/sections/{row['source_id']}/999").status == 404


def test_what_cannot_be_added_is_refused_in_a_few_plain_words(env, monkeypatch):
    def refused(sent, status, words):
        answer = env.call("POST", "/library", sent)
        assert answer.status == status and words in answer.body["message"], answer.body

    refused(body(name="scan.pdf"), 400, ".docx and .txt files only")
    refused(body(title="  "), 400, "Give the document a title")
    refused({**body(), "content_base64": "%%%"}, 400, "could not be read")
    refused(body(name="big.txt", data=b"x" * (5 * 1024 * 1024 + 1)), 413, "larger than 5 MB")
    refused(body(name="broken.docx", data=b"not a word file"), 400, "could not be opened as a Word document")
    refused(body(title="34 CFR Part 361"), 409, "already in the library")
    assert env.call("POST", "/library", body()).status == 201
    refused(body(title=f"  {TITLE.upper()} "), 409, "already in the library")
    monkeypatch.setattr(added, "MOST", 2)
    assert env.call("POST", "/library", body(title="Second guide")).status == 201
    refused(body(title="Third guide"), 409, "the most it can")
    assert len(added.documents(env.files)) == 2


def test_the_setting_switches_adding_and_removing_off_and_what_was_added_stays_in_use(env, monkeypatch):
    source_id = env.call("POST", "/library", body()).body["source_id"]
    monkeypatch.setenv("TB_LIBRARY_UPLOAD", "off")
    listed = env.call("GET", "/library").body
    assert listed["can_add"] is False and listed["sources"][-1]["source_id"] == source_id
    for method, path, sent in (("POST", "/library", body(title="Other")), ("DELETE", f"/library/{source_id}", None)):
        answer = env.call(method, path, sent)
        assert answer.status == 403 and answer.body["message"] == "Adding documents is switched off for this copy of TraceBright."
    assert env.call("GET", f"/sections/{source_id}/003").status == 200


def test_only_documents_staff_added_can_be_removed(env):
    assert env.call("DELETE", "/library/34-cfr-361").status == 403
    assert env.call("DELETE", "/library/added-nothing-here-abc123").status == 404
    assert env.call("DELETE", "/library/no-such-source").status == 404


def cite(runs, ref, quote):
    """The first procedure step of a ready draft, now citing one section."""
    from tests.test_api import edited
    sent = json.loads(edited(runs.draft(), "7.1", "Monitors draw a quarterly sample of closed cases.").model_dump_json())
    sent["sections"][6]["blocks"][0]["citations"] = [
        {"section_ref": ref, "quote": quote, "label": f"{TITLE}, Sampling", "check": "verified", "reason": None}]
    return sent


def test_a_staff_edit_quoting_an_added_document_is_checked_word_for_word_and_keeps_its_words_after_removal(env):
    source_id = env.call("POST", "/library", body()).body["source_id"]
    runs = env.ready_run()
    ref = f"{source_id}#003"
    saved = env.call("PUT", "/runs/run-a1/draft", cite(runs, ref, "draw twelve closed cases at random from each district"))
    assert saved.status == 200
    assert saved.body["draft"]["sections"][6]["blocks"][0]["citations"][0]["check"] == "verified"
    wrong = env.call("PUT", "/runs/run-a1/draft", cite(runs, ref, "draw fifteen closed cases from each district"))
    assert wrong.body["draft"]["sections"][6]["blocks"][0]["citations"][0]["check"] == "not_verified"

    assert env.call("DELETE", f"/library/{source_id}").body == {"source_id": source_id, "removed": True}
    assert all(r["source_id"] != source_id for r in env.call("GET", "/library").body["sources"])
    assert env.call("GET", f"/library/{source_id}").status == 404
    assert env.call("GET", f"/sections/{source_id}/003").status == 404
    # The draft that quoted it still reads and checks those words.
    assert env.call("GET", f"/sections/{source_id}/003?run=run-a1").body["text"] == f"Sampling\n{SAMPLING}"
    again = env.call("PUT", "/runs/run-a1/draft", cite(runs, ref, "draw twelve closed cases at random from each district"))
    assert again.body["draft"]["sections"][6]["blocks"][0]["citations"][0]["check"] == "verified"
    assert env.files.read(added.key_of(source_id, removed=True))["removed"] == "2026-11-28T15:00:00+00:00"
    assert env.files.read(added.key_of(source_id)) is None


def test_the_check_before_a_demo_counts_the_added_documents_with_the_library(env):
    from api import preflight_routes
    plain = preflight_routes.library_check(env.services)[0][0]["text"]
    env.call("POST", "/library", body())
    with_added = preflight_routes.library_check(env.services)[0][0]["text"]
    assert plain.endswith("sources are loaded.") and "added by staff" not in plain
    assert with_added.endswith("1 of them added by staff.")


# ---- the draft ---------------------------------------------------------------------------------------------------

ALL_OK = lambda settings: {"knowledge_base": "ok", "web_search": "ok", "memory": "not set"}  # noqa: E731
PAYLOAD = {"run_id": "run-d1", "request": "Draft a procedure for quarterly district monitoring.", "model": "test-model"}


@pytest.fixture
def libraries(tmp_path, monkeypatch):
    monkeypatch.setattr(entrypoint, "_started", set())
    monkeypatch.setattr(stores, "_searchers", {})
    monkeypatch.setattr(draft_added, "_keyword", {})
    openrouter.forget_papers()
    public, private = SourceStore(LocalFiles(tmp_path / "library")), SourceStore(LocalFiles(tmp_path / "private"))
    for section in load_fixture_sections():
        (private if section.source_id == "crm-synthetic" else public).put(section)
    public.rebuild_index()
    private.rebuild_index()
    return {"TB_DATA": str(tmp_path / "data"), "TB_LIBRARY": str(tmp_path / "library"),
            "TB_PRIVATE_LIBRARY": str(tmp_path / "private")}


def run_with(libraries, payload=PAYLOAD, env=None):
    got = {}

    def pipeline(request, store, runs, model, model_id, searcher, lessons=None, notices=(), **extra):
        got.update(store=store, searcher=searcher, notices=list(notices))

    settings = stores.Settings.from_env({**libraries, **(env or {})})
    entrypoint.run_in_background(RunRequest(**payload), settings, pipeline=pipeline, factory=lambda m: None,
                                 choose=lambda wanted: None, check=ALL_OK)
    return got


def test_with_no_added_documents_the_draft_gets_exactly_what_it_got_before(libraries):
    got = run_with(libraries)
    settings = stores.Settings.from_env(libraries)
    # The same searcher object the libraries alone give, and a store of the libraries alone: nothing added.
    assert got["searcher"] is stores.keyword_searcher(settings.libraries, ())
    assert got["store"].files.bases == [stores.library_mirror(place) for place in settings.libraries]
    assert draft_added.with_added(got["searcher"], settings.libraries, (), []) is got["searcher"]
    assert draft_added.store_layers([]) == ()
    # A removed document is no added document.
    data = LocalFiles(libraries["TB_DATA"])
    document = put(data)
    data.write(added.key_of(document.source_id, removed=True), data.read(added.key_of(document.source_id)))
    data.delete(added.key_of(document.source_id))
    again = run_with(libraries, {**PAYLOAD, "run_id": "run-d2"})
    assert again["searcher"] is got["searcher"] and again["store"].files.bases == got["store"].files.bases


def test_the_next_draft_finds_reads_and_lists_an_added_document_at_once(libraries):
    document = put(LocalFiles(libraries["TB_DATA"]))
    got = run_with(libraries)
    store, searcher = got["store"], got["searcher"]
    ref = f"{document.source_id}#003"
    assert store.get(ref).text == f"Sampling\n{SAMPLING}"
    assert store.find_by_citation(f"{TITLE}, Sampling").ref == ref
    assert [row[0] for row in store.list_source(document.source_id)] == ["001", "002", "003", "004", "005"]
    assert store.get_source(document.source_id).title == TITLE
    assert store.get("34-cfr-361#361.47") is not None  # the library is all still there
    hits = searcher.search("twelve closed cases sampled at random each quarter", jurisdiction="mdrs", kind="manual")
    assert hits[0].section_ref == ref
    federal = searcher.search("twelve closed cases sampled at random each quarter", jurisdiction="federal")
    assert all(not h.section_ref.startswith("added-") for h in federal)
    from agents.survey import own_documents
    own = own_documents(RunContext(RunRequest(**PAYLOAD), store, RunFiles(LocalFiles(libraries["TB_DATA"]), "x"), "m"))
    assert [row[0] for row in own if row[0].startswith("added-")] == [document.source_id]


def test_a_draft_started_by_the_local_api_reads_the_added_documents_too(libraries, monkeypatch):
    import threading
    import agents.pipeline
    from api.local import pipeline_starter
    data = LocalFiles(libraries["TB_DATA"])
    document = put(data)
    got, done = {}, threading.Event()

    def pipeline(request, store, runs, make_model, model_id, searcher, lessons=None, notices=()):
        got.update(store=store, searcher=searcher)
        done.set()

    monkeypatch.setattr(agents.pipeline, "run_pipeline", pipeline)
    places = [Path(libraries["TB_LIBRARY"]), Path(libraries["TB_PRIVATE_LIBRARY"])]
    pipeline_starter(data, places)(RunRequest(**{**PAYLOAD, "run_id": "run-local"}))
    assert done.wait(10)
    assert got["store"].get(f"{document.source_id}#003").text == f"Sampling\n{SAMPLING}"
    assert got["searcher"].search("twelve closed cases at random each quarter")[0].section_ref == f"{document.source_id}#003"


class FakeKB:
    def __init__(self, kb_id):
        self.kb_id = kb_id

    def search(self, query, jurisdiction=None, kind=None, max_results=8):
        refs = ["34-cfr-361#361.56", "34-cfr-361#361.47", "crm-synthetic#CRM-2.1"]
        return [SearchHit(section_ref=r, citation=r, heading="h", snippet="s", status="in_force", score=0.9)
                for r in refs][:max_results]


def test_with_search_by_meaning_the_added_hits_join_the_knowledge_bases_at_their_rank(libraries, monkeypatch):
    from library_build import kb
    monkeypatch.setattr(kb, "KnowledgeBaseSearcher", FakeKB)
    document = put(LocalFiles(libraries["TB_DATA"]))
    got = run_with(libraries, env={"TB_KB_ID": "KB1"})
    searcher = got["searcher"]
    assert isinstance(searcher, draft_added.WithAdded)
    hits = [h.section_ref for h in searcher.search("twelve closed cases at random each quarter monitoring log")]
    assert hits[0] == f"{document.source_id}#003" and "34-cfr-361#361.56" in hits
    # A search the added documents cannot answer (another kind of source) is the Knowledge Base's alone.
    assert [h.section_ref for h in searcher.search("anything", jurisdiction="federal", kind="law")] == \
        ["34-cfr-361#361.56", "34-cfr-361#361.47", "crm-synthetic#CRM-2.1"]
    # A question the added document has nothing to say about leaves the answer as it was.
    assert [h.section_ref for h in searcher.search("zebra")] == ["34-cfr-361#361.56", "34-cfr-361#361.47", "crm-synthetic#CRM-2.1"]


def test_a_quote_from_an_added_document_passes_the_same_check_as_any_other(libraries, monkeypatch):
    monkeypatch.setattr(runner, "MODEL_RETRY_PAUSE", 0)
    document = put(LocalFiles(libraries["TB_DATA"]))
    store = run_with(libraries)["store"]
    run = RunContext(RunRequest(**PAYLOAD), store, RunFiles(LocalFiles(libraries["TB_DATA"]), "run-q"), "test-model")
    ref = f"{document.source_id}#003"
    model = ScriptedModel([
        Call("search_library", {"query": "closed cases sampled each quarter", "jurisdiction": "mdrs", "kind": "manual"}),
        Call("read_section", {"citation_or_ref": ref}),
        Call("submit_findings", {"findings": [
            {"point": "Monitors sample twelve closed cases a quarter.", "section_ref": ref,
             "quote": "draw twelve closed cases at random from each district every quarter"},
            {"point": "Monitors sample fifteen closed cases a quarter.", "section_ref": ref,
             "quote": "draw fifteen closed cases from every district each quarter"}]}),
        Call("submit_findings", {"findings": []}),
    ])
    kit = Kit(run, lambda role, label: model)
    result = researcher.run_researcher(Angle(name="Sampling", question="How many cases?", toolsets=["library"]), kit)
    assert [f.quote for f in result.findings] == ["draw twelve closed cases at random from each district every quarter"]
    assert result.findings[0].section_ref == ref


def test_the_outside_rule_leaves_added_documents_out_exactly_as_mdrs_papers(libraries, tmp_path):
    from tests.test_outside import request_for
    data = LocalFiles(libraries["TB_DATA"])
    quoting = "\n".join([SAMPLING, "Monitors must maintain for each applicant and eligible individual a record of services."])
    document = put(data, data=quoting.encode(), name="quoting.txt")
    places = [libraries["TB_LIBRARY"], libraries["TB_PRIVATE_LIBRARY"]]
    key_file = tmp_path / "key.txt"
    key_file.write_text("synthetic-key")
    env = {"TB_OUTSIDE_MODELS": "allowed", "TB_OUTSIDE_KEY_FILE": str(key_file)}
    door = openrouter.door_for(request_for(), places, env, added=added.documents(data))
    assert document.source_id in door.hidden
    _, prints = openrouter.added_papers(places, added.documents(data))
    assert openrouter.holds(SAMPLING, prints)
    # Words it shares with a public law are not taken for it.
    assert not openrouter.holds("must maintain for each applicant and eligible individual a record of services", prints)
    sending = openrouter.door_for(request_for(), places, {**env, "TB_OUTSIDE_MDRS_DOCS": "send"}, added=added.documents(data))
    assert document.source_id not in sending.hidden
    # The draft itself: hidden from the store and from search when the rule leaves papers out.
    got = run_with(libraries, {**PAYLOAD, "model": request_for().model, "setup": request_for().setup.asked()},
                   env=env)
    assert got["store"].get(f"{document.source_id}#001") is None
    assert all(not h.section_ref.startswith("added-") for h in got["searcher"].search(SAMPLING))


def test_look_for_a_source_leaves_added_documents_out_under_the_same_rule(libraries):
    from agents import assist
    from tests.test_outside import request_for
    data = LocalFiles(libraries["TB_DATA"])
    document = put(data)
    places = [libraries["TB_LIBRARY"], libraries["TB_PRIVATE_LIBRARY"]]
    part = assist.Part.model_validate({"run_id": "run-a1", "block_id": "7.1", "text": "x", "hidden": []})
    calls = {}
    original = assist.openrouter_converse

    def converse(env, prints):
        calls["prints"] = prints
        return original(env, prints)

    import unittest.mock
    with unittest.mock.patch.object(assist, "openrouter_converse", converse):
        _, _, hidden_part = assist._for_provider([request_for().model], {"TB_OUTSIDE_MODELS": "allowed"}, places, part,
                                                 assist.bedrock_converse, added.documents(data))
    assert document.source_id in hidden_part.hidden and openrouter.holds(SAMPLING, calls["prints"])


def test_keyword_search_with_more_sections_scores_as_one_built_over_all_of_them():
    sections = load_fixture_sections()
    extra = added_routes.make_document(TITLE, "guide.docx", guide_docx(), MOMENT).sections
    grown = KeywordSearcher(sections).with_more(extra)
    whole = KeywordSearcher([*sections, *extra])
    for query in ("twelve closed cases each quarter", "record of services", "eligibility within 60 days"):
        assert grown.search(query) == whole.search(query)
