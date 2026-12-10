import base64
import io
import json
import urllib.parse
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError

import pytest
from docx import Document

from api import aws, handler as lambda_handler
from api.aws import AgentRuntime, CachedParameter, session_id
from api.blobs import LocalBlobs
from api.model_check import ModelCheck
from api.router import Api, Request
from api.services import Services, StartFailed
from core.draft import Lesson
from core.files import LocalFiles
from core.runs import RunFiles, RunRequest, RunStatus, now
from core import modes
from core.settings import AWS_MODELS, MODELS
from core.sources import SourceRecord, SourceStore
from tests.fakeweb import load_fixture_sections

KEY = "right-key"
OPUS, SONNET, HAIKU = "us.anthropic.claude-opus-4-6-v1", "us.anthropic.claude-sonnet-4-6", "us.anthropic.claude-haiku-4-5-20251001-v1:0"


class FakeLessons:
    def __init__(self):
        self.items: dict[str, Lesson] = {}

    def list_all(self):
        return list(self.items.values())

    def remember(self, lesson):
        self.items[lesson.lesson_id] = lesson

    def forget(self, lesson_id):
        del self.items[lesson_id]


class Env:
    """Services with local files and fakes for models, the runtime and lessons."""

    def __init__(self, tmp_path, answering=(OPUS, SONNET, HAIKU)):
        self.answering = set(answering)
        self.calls = []
        self.started: list[RunRequest] = []
        self.start_error: Exception | None = None
        self.clock = datetime.now(timezone.utc)
        self.lessons = FakeLessons()
        library = SourceStore(LocalFiles(tmp_path / "library"))
        for section in load_fixture_sections():
            library.put(section)
        library.put_source(SourceRecord(
            source_id="34-cfr-361", title="34 CFR Part 361", url="https://www.ecfr.gov/current/title-34/part-361",
            retrieved="2026-11-26", status="in_force", kind="law", jurisdiction="federal"))
        library.rebuild_index()
        self.files = LocalFiles(tmp_path / "data")
        self.blobs = LocalBlobs(tmp_path / "data", "http://localhost:8787")
        self.services = Services(
            files=self.files, library=library, access_key=lambda: KEY,
            models=ModelCheck(self._answers), start_run=self._start, blobs=self.blobs,
            lessons=self.lessons, gaps=[{"topic": "A gap", "text": "Text."}], now=lambda: self.clock,
            runs_per_day=100, runs_at_once=100)
        self.api = Api(self.services)

    def _answers(self, model_id):
        self.calls.append(model_id)
        return model_id in self.answering

    def _start(self, request):
        if self.start_error:
            raise self.start_error
        self.started.append(request)

    def call(self, method, path, body=None, key=KEY, raw=None):
        headers = {"x-access-key": key} if key is not None else {}
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else b"")
        path, _, query = path.partition("?")
        return self.api.handle(Request(method=method, path=path, headers=headers, body=data,
                                       query=dict(urllib.parse.parse_qsl(query))))

    def ready_run(self, draft=None):
        """A finished run, as the pipeline leaves it."""
        from tests.conftest import make_draft
        draft = draft or make_draft(run_id="run-a1")
        run_id = draft.run_id
        runs = RunFiles(self.files, run_id)
        stamp = now()
        runs.write("request", RunRequest(run_id=run_id, request="Draft a review procedure", model=OPUS))
        runs.write("draft", draft)
        runs.save_status(RunStatus(run_id=run_id, request="Draft a review procedure", state="ready", model=OPUS,
                                   started=stamp, updated=stamp))
        return runs


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def edited(draft, block_id, text):
    copy = draft.model_copy(deep=True)
    for block in copy.blocks():
        if block.block_id == block_id:
            block.text = text
            block.edited_by_staff = True
    return copy


# access

def test_no_key_and_wrong_key_get_401_and_nothing_else(env):
    for key in (None, "", "wrong-key"):
        answer = env.call("GET", "/runs", key=key)
        assert answer.status == 401
        assert answer.body == {"message": "That key was not accepted."}
    assert env.calls == []


def test_options_is_answered_without_a_key(env):
    assert env.call("OPTIONS", "/runs", key=None).status == 204


def test_unknown_address_and_wrong_method(env):
    assert env.call("GET", "/nothing").status == 404
    assert env.call("DELETE", "/runs").status == 405


def test_an_unexpected_error_shows_a_plain_message_and_no_trace(env):
    env.services.access_key = lambda: KEY
    env.services.lessons = None
    env.services.files = None  # makes the route fail
    answer = env.call("GET", "/runs")
    assert answer.status == 500
    assert "Traceback" not in answer.body["message"] and "went wrong" in answer.body["message"]


# models

def test_models_are_best_first_with_the_default_marked(env):
    answer = env.call("GET", "/models")
    assert [m["model_id"] for m in answer.body] == [SONNET, OPUS, HAIKU]  # the default first, then best first
    assert [m["default"] for m in answer.body] == [True, False, False]
    assert set(answer.body[0]) == {"model_id", "label", "rank", "default", "provider"}
    assert {m["provider"] for m in answer.body} == {"aws"}  # models outside AWS are listed only while switched on


def test_a_model_that_does_not_answer_is_left_off_and_the_next_becomes_default(tmp_path):
    env = Env(tmp_path, answering=(SONNET, HAIKU))
    answer = env.call("GET", "/models")
    assert [m["model_id"] for m in answer.body] == [SONNET, HAIKU]
    assert answer.body[0]["default"] is True


def test_models_are_tested_once_per_ten_minutes(tmp_path):
    clock = [0.0]
    calls = []
    check = ModelCheck(lambda model_id: calls.append(model_id) or True, clock=lambda: clock[0])
    check.available()
    clock[0] = 599
    check.available()
    assert len(calls) == len(AWS_MODELS)
    clock[0] = 601
    check.available()
    assert len(calls) == 2 * len(AWS_MODELS)


def test_a_model_that_hit_the_daily_limit_is_not_offered_again_that_day(env):
    assert OPUS in [m["model_id"] for m in env.call("GET", "/models").body]
    runs = env.ready_run()  # a run on Opus
    status = runs.status()
    runs.fail(status, "model_limit", "Nothing was saved.", model="Claude Opus 4.6")
    assert env.call("GET", "/runs/run-a1").body["status"]["error"]["code"] == "model_limit"
    listed = env.call("GET", "/models").body
    assert OPUS not in [m["model_id"] for m in listed] and listed[0]["default"] is True
    started = env.call("POST", "/runs", {"request": "Draft it", "model": OPUS})
    assert started.status == 200 and env.started[-1].model == OPUS  # not refused: the agent starts on the next model
    env.clock += timedelta(days=1)
    assert OPUS in [m["model_id"] for m in env.call("GET", "/models").body]


def test_the_test_call_is_a_one_word_converse_with_five_tokens():
    sent = []

    class Bedrock:
        def converse(self, **kwargs):
            sent.append(kwargs)

    from api.model_check import bedrock_answers
    assert bedrock_answers(Bedrock())(HAIKU) is True
    assert sent[0]["inferenceConfig"] == {"maxTokens": 5} and sent[0]["modelId"] == HAIKU

    class Refused:
        def converse(self, **kwargs):
            raise RuntimeError("not allowed")

    assert bedrock_answers(Refused())(HAIKU) is False


# starting runs

def test_start_a_run(env):
    answer = env.call("POST", "/runs", {"request": " Draft a case review procedure ", "notes": "Focus on OVR", "model": None})
    assert answer.status == 200
    run_id = answer.body["run_id"]
    assert len(env.started) == 1 and env.started[0].run_id == run_id
    # with no model and no mode asked for, the draft is made in Professional: the model the mode's writers use
    professional = modes.setup_for("professional")
    assert env.started[0].model == professional["writer"] and env.started[0].notes == "Focus on OVR"
    assert env.started[0].mode == "professional" and env.started[0].setup.asked() == professional
    runs = RunFiles(env.files, run_id)
    assert runs.read("request")["request"] == "Draft a case review procedure"
    status = runs.status()
    assert status.state == "queued" and status.model == professional["writer"] and status.mode == "professional"
    assert status.model_names == ["Sonnet 4.5", "Opus 4.5", "Haiku 4.5"]  # the models asked for, the writers' first


def test_a_run_can_leave_out_held_sources_as_if_they_were_not_held(env):
    run_id = env.call("POST", "/runs", {"request": "Draft it", "hide": ["crm-synthetic"]}).body["run_id"]
    assert env.started[-1].hidden == ["crm-synthetic"]
    assert RunFiles(env.files, run_id).read("request")["hidden"] == ["crm-synthetic"]
    for bad in (["../x"], "crm-synthetic", ["a"] * 6):
        answer = env.call("POST", "/runs", {"request": "Draft it", "hide": bad})
        assert answer.status == 400 and "leave out" in answer.body["message"]


def test_start_a_run_with_a_chosen_model(env):
    run_id = env.call("POST", "/runs", {"request": "Draft it", "model": HAIKU}).body["run_id"]
    assert RunFiles(env.files, run_id).status().model == HAIKU


def test_a_model_that_does_not_answer_is_refused_with_a_plain_message(tmp_path):
    env = Env(tmp_path, answering=(SONNET,))
    answer = env.call("POST", "/runs", {"request": "Draft it", "model": OPUS})
    assert answer.status == 400
    assert answer.body["message"] == "Claude Opus 4.6 is not answering on this account right now. Pick another model."
    assert env.started == [] and not list(env.files.keys("runs"))


def test_no_model_answering_at_all(tmp_path):
    env = Env(tmp_path, answering=())
    answer = env.call("POST", "/runs", {"request": "Draft it"})
    assert answer.status == 503 and "did not answer" in answer.body["message"]


def test_an_empty_request_is_refused(env):
    answer = env.call("POST", "/runs", {"request": "   "})
    assert answer.status == 400 and answer.body["message"] == "Type what procedure you need first."
    assert env.call("POST", "/runs", raw=b"{not json").status == 400


def test_a_run_that_cannot_start_is_closed_as_failed(env):
    env.start_error = StartFailed("TraceBright could not start the draft just now.")
    answer = env.call("POST", "/runs", {"request": "Draft it"})
    assert answer.status == 502 and answer.body["message"] == "TraceBright could not start the draft just now."
    (row,) = env.call("GET", "/runs").body
    assert row["state"] == "failed"


# review finding M5: limits on runs

def test_the_run_limits_default_to_40_a_day_and_3_at_once():
    services = Services(files=None, library=None, access_key=lambda: KEY, models=None, start_run=None, blobs=None,
                        lessons=None)
    assert (services.runs_per_day, services.runs_at_once) == (40, 3)


def test_no_more_than_the_limit_of_runs_at_once(env):
    env.services.runs_at_once = 2
    first = env.call("POST", "/runs", {"request": "Draft it"}).body["run_id"]
    env.call("POST", "/runs", {"request": "Draft it"})
    answer = env.call("POST", "/runs", {"request": "Draft it"})
    assert answer.status == 429 and "2 drafts are already being written" in answer.body["message"]
    assert len(env.started) == 2
    runs = RunFiles(env.files, first)
    status = runs.status()
    status.state = "ready"
    runs.save_status(status)
    assert env.call("POST", "/runs", {"request": "Draft it"}).status == 200


def test_no_more_than_the_limit_of_runs_a_day(env):
    env.services.runs_per_day = 2
    for _ in range(2):
        run_id = env.call("POST", "/runs", {"request": "Draft it"}).body["run_id"]
        runs = RunFiles(env.files, run_id)
        runs.fail(runs.status(), "model_error", "Nothing was saved.")
    answer = env.call("POST", "/runs", {"request": "Draft it"})
    assert answer.status == 429 and "2 drafts today" in answer.body["message"] and "tomorrow" in answer.body["message"]
    assert len(env.started) == 2
    env.clock += timedelta(days=1)
    assert env.call("POST", "/runs", {"request": "Draft it"}).status == 200


def test_the_lambda_reads_the_run_limits_from_its_settings():
    assert lambda_handler.run_limits({"TB_RUNS_PER_DAY": "12", "TB_RUNS_AT_ONCE": "1"}) == (12, 1)
    assert lambda_handler.run_limits({}) == (40, 3)


def test_pasted_text_txt_and_docx_attachments(env):
    env.call("POST", "/runs", {"request": "Draft it", "attachment_text": "  Pasted rules  "})
    assert env.started[-1].attachment_text == "Pasted rules"

    encoded = base64.b64encode("Line one\nLine two".encode()).decode()
    env.call("POST", "/runs", {"request": "Draft it", "attachment_name": "notes.TXT", "attachment_base64": encoded})
    assert env.started[-1].attachment_text == "Line one\nLine two"

    document = Document()
    document.add_paragraph("Case review steps")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Sample", "6 files"
    buffer = io.BytesIO()
    document.save(buffer)
    encoded = base64.b64encode(buffer.getvalue()).decode()
    env.call("POST", "/runs", {"request": "Draft it", "attachment_name": "manual.docx", "attachment_base64": encoded})
    assert env.started[-1].attachment_text == "Case review steps\nSample | 6 files"


def test_bad_attachments_are_refused_in_plain_words(env):
    def start(**fields):
        return env.call("POST", "/runs", {"request": "Draft it", **fields})

    big = base64.b64encode(b"a" * (5 * 1024 * 1024 + 1)).decode()
    assert start(attachment_name="a.txt", attachment_base64=big).status == 413
    assert "5 MB" in start(attachment_name="a.txt", attachment_base64=big).body["message"]
    assert start(attachment_name="a.pdf", attachment_base64="QQ==").status == 400
    assert start(attachment_name="a.docx", attachment_base64=base64.b64encode(b"not a zip").decode()).status == 400
    assert start(attachment_name="a.txt", attachment_base64="!!!").status == 400
    assert start(attachment_name="a.txt", attachment_base64=base64.b64encode(b"   ").decode()).status == 400
    assert env.started == []


def docx_with(extra: dict[str, bytes]) -> str:
    """A real .docx with parts replaced or added, base64-encoded."""
    import zipfile
    document = Document()
    document.add_paragraph("Case review steps")
    plain = io.BytesIO()
    document.save(plain)
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(plain.getvalue())) as source, \
            zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            if item.filename not in extra:
                target.writestr(item, source.read(item.filename))
        for name, data in extra.items():
            target.writestr(name, data)
    return base64.b64encode(out.getvalue()).decode()


def test_a_docx_that_unpacks_too_large_is_refused_before_it_is_parsed(env, monkeypatch):
    # review finding L1: a small file of millions of empty paragraphs once took 1.6 GB to parse
    import docx
    monkeypatch.setattr(docx, "Document", lambda *a: pytest.fail("python-docx was called"))
    body = b'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' \
           + b"<w:p/>" * 5_000_000 + b"</w:body></w:document>"
    encoded = docx_with({"word/document.xml": body})
    assert len(encoded) < 200_000
    answer = env.call("POST", "/runs", {"request": "Draft it", "attachment_name": "a.docx", "attachment_base64": encoded})
    assert answer.status == 400 and "too large" in answer.body["message"]
    many = docx_with({f"customXml/item{n}.xml": b"<x/>" for n in range(2000)})
    answer = env.call("POST", "/runs", {"request": "Draft it", "attachment_name": "a.docx", "attachment_base64": many})
    assert answer.status == 400 and "too many parts" in answer.body["message"]
    assert env.started == []


# reading runs

def test_get_runs_lists_recent_runs_with_flag_counts(env):
    from tests.conftest import make_draft
    from core.draft import Flag
    flags = [Flag(flag_id="f1", type="open_question", text="Q?", raised_by="writer"),
             Flag(flag_id="f2", type="open_question", text="Q2?", raised_by="writer", resolved=True)]
    env.ready_run(make_draft(run_id="run-a1", flags=flags))
    queued = env.call("POST", "/runs", {"request": "Second request"}).body["run_id"]
    rows = env.call("GET", "/runs").body
    assert {row["run_id"] for row in rows} == {"run-a1", queued}
    ready = next(row for row in rows if row["run_id"] == "run-a1")
    assert ready == {"run_id": "run-a1", "request": "Draft a review procedure", "title": "Routine case review",
                     "state": "ready", "open_flags": 1, "model": OPUS, "mode": None, "procedure_id": None,
                     "archived": False, "started": ready["started"], "updated": ready["updated"]}
    waiting = next(row for row in rows if row["run_id"] == queued)
    assert waiting["title"] is None and waiting["open_flags"] == 0 and waiting["state"] == "queued"


def test_get_run_returns_status_and_the_draft_once_ready(env):
    env.ready_run()
    body = env.call("GET", "/runs/run-a1").body
    assert body["status"]["state"] == "ready" and body["draft"]["title"] == "Routine case review"
    queued = env.call("POST", "/runs", {"request": "Draft it"}).body["run_id"]
    body = env.call("GET", f"/runs/{queued}").body
    assert body["status"]["state"] == "queued" and body["draft"] is None


def test_unknown_run_and_odd_ids(env):
    assert env.call("GET", "/runs/run-none").status == 404
    assert env.call("GET", "/runs/..%2Fx").status == 404
    assert env.call("GET", "/runs/run-none").body["message"] == "This draft was not found. It may have been removed."


def test_a_stalled_run_is_returned_as_failed_and_written_back(env):
    runs = RunFiles(env.files, "run-slow")
    old = (env.clock - timedelta(minutes=31)).isoformat(timespec="seconds")
    runs.write("status", RunStatus(run_id="run-slow", request="Draft it", state="researching", model=OPUS,
                                   started=old, updated=old))
    age_files(runs, 31, env.clock)
    body = env.call("GET", "/runs/run-slow").body
    assert body["status"]["state"] == "failed"
    assert body["status"]["error"]["code"] == "stalled"
    assert "stopped making progress" in body["status"]["error"]["message"]
    assert runs.status().state == "failed"


def test_a_run_changed_recently_is_not_stalled_and_a_finished_one_is_left_alone(env):
    runs = RunFiles(env.files, "run-fresh")
    fresh = (env.clock - timedelta(minutes=9)).isoformat(timespec="seconds")
    runs.write("status", RunStatus(run_id="run-fresh", request="x", state="writing", started=fresh, updated=fresh))
    assert env.call("GET", "/runs/run-fresh").body["status"]["state"] == "writing"
    env.clock += timedelta(hours=3)
    env.ready_run()
    env.clock += timedelta(hours=3)
    assert env.call("GET", "/runs/run-a1").body["status"]["state"] == "ready"


def age_files(runs, minutes_ago, clock):
    import os
    stamp = (clock - timedelta(minutes=minutes_ago)).timestamp()
    for path in runs.files.root.rglob("*"):
        os.utime(path, (stamp, stamp))


def test_a_writer_still_inside_its_time_limits_is_not_closed(env):
    # review finding M3: the writer may take 10 minutes, a revision 4 more and a slow model answer 5 more
    runs = RunFiles(env.files, "run-writing")
    then = (env.clock - timedelta(minutes=25)).isoformat(timespec="seconds")
    runs.write("status", RunStatus(run_id="run-writing", request="x", state="writing", started=then, updated=then))
    age_files(runs, 25, env.clock)
    assert env.call("GET", "/runs/run-writing").body["status"]["state"] == "writing"
    assert runs.status().state == "writing"


def test_any_file_the_run_writes_counts_as_progress(env):
    runs = RunFiles(env.files, "run-busy")
    old = (env.clock - timedelta(minutes=50)).isoformat(timespec="seconds")
    runs.write("status", RunStatus(run_id="run-busy", request="x", state="researching", started=old, updated=old))
    runs.files.write("store/sections/web-gov/a.json", {"x": 1})
    age_files(runs, 50, env.clock)
    os_time = (env.clock - timedelta(minutes=2)).timestamp()
    import os
    os.utime(runs.files.root / "store/sections/web-gov/a.json", (os_time, os_time))
    assert env.call("GET", "/runs/run-busy").body["status"]["state"] == "researching"
    age_files(runs, 50, env.clock)
    assert env.call("GET", "/runs/run-busy").body["status"]["state"] == "failed"


def test_the_list_also_closes_stalled_runs(env):
    runs = RunFiles(env.files, "run-slow")
    old = (env.clock - timedelta(minutes=45)).isoformat(timespec="seconds")
    runs.write("status", RunStatus(run_id="run-slow", request="x", state="planning", started=old, updated=old))
    age_files(runs, 45, env.clock)
    assert env.call("GET", "/runs").body[0]["state"] == "failed"


# drafts

def test_save_edits_and_read_them_back(env):
    runs = env.ready_run()
    draft = runs.draft()
    changed = edited(draft, "7.1", "The Program Auditor checks six case files per counselor.")
    answer = env.call("PUT", "/runs/run-a1/draft", json.loads(changed.model_dump_json()))
    assert answer.status == 200
    shown = env.call("GET", "/runs/run-a1").body["draft"]
    assert "six case files" in shown["sections"][6]["blocks"][0]["text"]
    assert "six case files" not in runs.draft().blocks()[0].text  # the agent's own draft is kept


def test_save_refuses_a_draft_for_another_run_or_in_the_wrong_format(env):
    env.ready_run()
    other = json.loads(env.ready_run().draft().model_dump_json())
    other["run_id"] = "run-b2"
    assert env.call("PUT", "/runs/run-a1/draft", other).status == 400
    assert env.call("PUT", "/runs/run-a1/draft", {"title": "x"}).status == 400


def test_save_is_refused_until_the_draft_is_ready(env):
    queued = env.call("POST", "/runs", {"request": "Draft it"}).body["run_id"]
    answer = env.call("PUT", f"/runs/{queued}/draft", {"run_id": queued})
    assert answer.status == 409 and answer.body["message"] == "The draft is not ready yet."


def test_finalize_locks_the_draft_records_edits_and_remembers_lessons(env):
    runs = env.ready_run()
    original = runs.draft()
    final = edited(original, "7.1", "The Program Auditor checks six case files per counselor each quarter.")
    answer = env.call("POST", "/runs/run-a1/finalize", json.loads(final.model_dump_json()))
    assert answer.status == 200
    body = answer.body
    assert body["draft"]["state"] == "finalized" and body["finalized"]
    assert len(body["lessons"]) == 1
    assert body["lessons"][0]["block_id"] == "7.1" and body["lessons"][0]["run_id"] == "run-a1"
    assert list(env.lessons.items) == [body["lessons"][0]["lesson_id"]]
    assert "notice" not in body

    assert runs.read("final")["state"] == "finalized"
    edits = runs.read("edits")
    assert edits["blocks"] == [{"block_id": "7.1", "change": "changed", "before": original.blocks()[0].text,
                                "after": final.blocks()[0].text}]
    assert runs.status().state == "finalized"
    assert runs.read("draft")["state"] == "draft"
    assert env.call("GET", "/runs/run-a1").body["draft"]["state"] == "finalized"
    assert env.call("GET", "/runs").body[0]["state"] == "finalized"


def test_a_finalized_draft_refuses_edits_and_a_second_finalize(env):
    runs = env.ready_run()
    final = json.loads(runs.draft().model_dump_json())
    assert env.call("POST", "/runs/run-a1/finalize", final).status == 200
    refused = env.call("PUT", "/runs/run-a1/draft", final)
    assert refused.status == 409
    assert refused.body["message"] == "This procedure is finalized and can no longer be changed."
    again = env.call("POST", "/runs/run-a1/finalize", final)
    assert again.status == 409 and again.body["message"] == "This procedure is already finalized."


def test_finalize_with_no_edits_learns_nothing(env):
    runs = env.ready_run()
    body = env.call("POST", "/runs/run-a1/finalize", json.loads(runs.draft().model_dump_json())).body
    assert body["lessons"] == [] and env.lessons.items == {}


def test_finalize_still_works_when_lessons_cannot_be_saved(env):
    runs = env.ready_run()
    env.lessons.remember = lambda lesson: (_ for _ in ()).throw(RuntimeError("blocked"))
    final = edited(runs.draft(), "7.1", "The Program Auditor checks six case files per counselor each quarter.")
    answer = env.call("POST", "/runs/run-a1/finalize", json.loads(final.model_dump_json()))
    assert answer.status == 200 and answer.body["lessons"] == []
    assert "could not save what it learned" in answer.body["notice"]
    assert runs.status().state == "finalized"


# review finding H1: the server checks staff edits again

INVENTED = {"section_ref": "made-up-source#1", "quote": "Destroy every case file after three days.",
            "label": "45 CFR 999.1 (Invented)", "check": "verified", "reason": None}


def sent_with(runs, text, citations=None):
    body = json.loads(edited(runs.draft(), "7.1", text).model_dump_json())
    step = body["sections"][6]["blocks"][0]
    if citations is not None:
        step["citations"] = citations
    return body


def test_save_checks_an_edited_number_again_and_ignores_the_pages_check(env):
    runs = env.ready_run()
    body = sent_with(runs, "The Program Auditor confirms the file holds a record of services within 45 days.")
    assert body["sections"][6]["blocks"][0]["citations"][0]["check"] == "verified"
    answer = env.call("PUT", "/runs/run-a1/draft", body)
    assert answer.status == 200
    step = answer.body["draft"]["sections"][6]["blocks"][0]
    assert (step["citations"][0]["check"], step["citations"][0]["reason"]) == ("not_verified", "number_not_in_quote")
    assert step["edited_by_staff"] is True
    saved = runs.read("edited")["sections"][6]["blocks"][0]
    assert saved["citations"][0]["check"] == "not_verified"
    assert any(f["type"] == "number_not_in_quote" and "45" in f["text"] for f in runs.read("edited")["flags"])


def test_save_and_finalize_refuse_a_citation_to_a_source_not_in_the_library(env):
    runs = env.ready_run()
    body = sent_with(runs, "Review 250 cases within 3 days and destroy the case file afterwards.", [INVENTED])
    for method, path in (("PUT", "/runs/run-a1/draft"), ("POST", "/runs/run-a1/finalize")):
        answer = env.call(method, path, body)
        assert answer.status == 400 and "not in the TraceBright library" in answer.body["message"]
    assert runs.read("edited") is None and runs.read("final") is None and env.lessons.items == {}


def test_finalize_checks_again_and_learns_only_from_the_checked_draft(env):
    runs = env.ready_run()
    body = sent_with(runs, "The Program Auditor confirms the file holds a record of services within 45 days, "
                           "signed by two supervisors.")
    answer = env.call("POST", "/runs/run-a1/finalize", body)
    assert answer.status == 200
    final = runs.read("final")["sections"][6]["blocks"][0]
    assert final["citations"][0]["check"] == "not_verified" and final["edited_by_staff"]
    [lesson] = answer.body["lessons"]
    assert '"45"' in lesson["doubt"] and "34 CFR 361.47" in lesson["doubt"]
    assert lesson["cited"] == ["34 CFR 361.47 (Record of services)"] and lesson["where"] == "Step 7.1"
    assert env.lessons.items[lesson["lesson_id"]].doubt == lesson["doubt"]


def test_the_word_file_marks_an_edited_step_and_its_failed_citation(env):
    runs = env.ready_run()
    env.call("PUT", "/runs/run-a1/draft", sent_with(runs, "Confirm the record of services within 45 days."))
    env.call("GET", "/runs/run-a1/word")
    text = "\n".join(p.text for p in Document(str(env.blobs.path("run-a1", "word.docx"))).paragraphs)
    plain = text.replace("\xa0", " ")  # a mark's words are kept on one line
    assert "Needs review" in plain and "Edited by staff" in plain


# the Word file

def test_word_link_builds_the_file_and_returns_a_link(env):
    runs = env.ready_run()
    answer = env.call("GET", "/runs/run-a1/word")
    assert answer.status == 200
    assert answer.body["url"].startswith("http://localhost:8787/download/run-a1/word.docx")
    path = env.blobs.path("run-a1", "word.docx")
    headings = [p.text for p in Document(str(path)).paragraphs if p.style.name == "Heading 1"]
    assert len(headings) == 12


def test_word_link_uses_the_saved_edits(env):
    runs = env.ready_run()
    changed = edited(runs.draft(), "7.1", "The Program Auditor checks six case files per counselor.")
    env.call("PUT", "/runs/run-a1/draft", json.loads(changed.model_dump_json()))
    env.call("GET", "/runs/run-a1/word")
    text = "\n".join(p.text for p in Document(str(env.blobs.path("run-a1", "word.docx"))).paragraphs)
    assert "six case files" in text


def test_the_word_file_of_a_finalized_draft_says_when_it_was_finalized(env):
    from export.marks import pretty_date
    runs = env.ready_run()
    env.call("POST", "/runs/run-a1/finalize", json.loads(runs.draft().model_dump_json()))
    env.call("GET", "/runs/run-a1/word")
    first = Document(str(env.blobs.path("run-a1", "word.docx"))).paragraphs[0].text
    assert first.startswith(f"Finalized on {pretty_date(runs.read('edits')['finalized'])} by staff review · no items "
                            "were still open.")


def test_the_word_file_names_the_mode_and_the_models_and_never_the_provider(env):
    runs = env.ready_run()
    haiku = "anthropic/claude-haiku-5.5"
    usage = {"mode": "professional", "by_role": {role: {"models": {haiku: {"label": "Claude Haiku 5.5", "provider": "openrouter"}}}
                                                 for role in ("lead", "researcher", "writer")}}
    runs.save_status(runs.status().model_copy(update={"usage": usage}))
    draft = runs.read("draft")
    runs.write("draft", {**draft, "mode": "professional", "model_names": ["Haiku 5.5"]})
    env.call("GET", "/runs/run-a1/word")
    document = Document(str(env.blobs.path("run-a1", "word.docx")))
    texts = [paragraph.text for paragraph in document.paragraphs]
    assert " · Professional · Model: Haiku 5.5 · " in texts[2]  # the line of facts under the title
    assert not any("OpenRouter" in text or "How this draft was made" in text for text in texts)


def test_a_run_saved_before_the_names_were_kept_is_given_them_when_read(env):
    runs = env.ready_run()
    data = runs.read("status")
    data.pop("model_names", None)
    runs.files.write("status.json", {**data, "model": OPUS, "models": [SONNET, OPUS], "mode": "quality"})
    draft = runs.read("draft")
    draft.pop("model_names", None)
    runs.write("draft", {**draft, "model": OPUS, "models": [SONNET, OPUS], "mode": "quality"})
    body = env.call("GET", "/runs/run-a1").body
    assert body["status"]["model_names"] == ["Opus 4.6", "Sonnet 4.6"] and body["status"]["mode"] == "quality"
    assert body["draft"]["model_names"] == ["Opus 4.6", "Sonnet 4.6"] and body["draft"]["mode"] == "quality"
    assert env.call("GET", "/runs/run-a1", raw=None).status == 200
    assert env.call("GET", "/runs/run-a1/word").status == 200


def test_word_link_for_a_run_that_is_not_ready(env):
    queued = env.call("POST", "/runs", {"request": "Draft it"}).body["run_id"]
    answer = env.call("GET", f"/runs/{queued}/word")
    assert answer.status == 409 and answer.body["message"] == "The draft is not ready yet."


def test_s3_blobs_presign_for_ten_minutes():
    from api.blobs import S3Blobs

    class S3:
        def __init__(self):
            self.put, self.signed = [], []

        def put_object(self, **kwargs):
            self.put.append(kwargs)

        def generate_presigned_url(self, operation, **kwargs):
            self.signed.append((operation, kwargs))
            return "https://signed.example/file"

    client = S3()
    blobs = S3Blobs("bucket", client=client)
    blobs.put("run-a1", "word.docx", b"data", "application/x")
    assert client.put[0]["Key"] == "runs/run-a1/word.docx"
    assert blobs.link("run-a1", "word.docx", "Review.docx", 600) == "https://signed.example/file"
    operation, kwargs = client.signed[0]
    assert operation == "get_object" and kwargs["ExpiresIn"] == 600
    assert kwargs["Params"]["Key"] == "runs/run-a1/word.docx"


# library and sections

def test_get_section(env):
    answer = env.call("GET", "/sections/34-cfr-361/361.47")
    assert answer.status == 200
    assert answer.body["citation"] == "34 CFR 361.47" and "record of services" in answer.body["text"]
    missing = env.call("GET", "/sections/34-cfr-361/999")
    assert missing.status == 404 and missing.body["message"] == "This section is not in the TraceBright library."


def test_get_section_decodes_the_address(env):
    from core.sources import Section
    section = Section(source_id="crm-synthetic", section_id="CRM 2.1", citation="CRM 2.1", heading="H", text="T",
                      kind="manual", jurisdiction="mdrs", status="synthetic", url="https://example.org", retrieved="2026-11-26")
    env.services.library.put(section)
    assert env.call("GET", "/sections/crm-synthetic/CRM%202.1").status == 200


def test_get_section_of_a_run_finds_what_that_run_saved_from_the_web(env):
    from core.sources import Section
    from core.runs import RunFiles
    env.ready_run()
    captured = Section(source_id="web-ssa-gov", section_id="abc", citation="SSA page (ssa.gov)", heading="H", text="T",
                       kind="guidance", jurisdiction="federal", status="unknown", url="https://www.ssa.gov/x",
                       retrieved="2026-11-27", origin="web_found")
    run_store = SourceStore(RunFiles(env.services.files, "run-a1").files.child("store"))
    run_store.put(captured)
    assert env.api.handle(Request(method="GET", path="/sections/web-ssa-gov/abc", headers={"x-access-key": KEY})).status == 404
    answer = env.api.handle(Request(method="GET", path="/sections/web-ssa-gov/abc", headers={"x-access-key": KEY},
                                    query={"run": "run-a1"}))
    assert answer.status == 200 and answer.body["origin"] == "web_found"
    library = env.api.handle(Request(method="GET", path="/sections/34-cfr-361/361.47", headers={"x-access-key": KEY},
                                     query={"run": "run-a1"}))
    assert library.status == 200
    bad = env.api.handle(Request(method="GET", path="/sections/web-ssa-gov/abc", headers={"x-access-key": KEY},
                                 query={"run": "../x"}))
    assert bad.status == 404


def test_get_library_has_sources_with_counts_and_the_gaps(env):
    body = env.call("GET", "/library").body
    assert body["gaps"] == [{"topic": "A gap", "text": "Text."}]
    (source,) = body["sources"]
    assert source["source_id"] == "34-cfr-361" and source["status"] == "in_force"
    assert source["section_count"] >= 2 and source["covers"]
    assert set(source) >= {"source_id", "title", "url", "retrieved", "status", "status_note", "kind",
                           "jurisdiction", "official", "covers", "section_count"}


def test_get_library_source_lists_its_sections_in_order_without_their_text(env):
    answer = env.call("GET", "/library/34-cfr-361")
    assert answer.status == 200 and answer.body["source_id"] == "34-cfr-361"
    sections = answer.body["sections"]
    assert [item["section_id"] for item in sections] == ["361.12", "361.41", "361.42", "361.43", "361.45", "361.47",
                                                         "361.56"]
    assert sections[5] == {"section_id": "361.47", "label": "361.47", "heading": "Record of services"}
    assert all(set(item) == {"section_id", "label", "heading"} for item in sections)
    missing = env.call("GET", "/library/crm-synthetic")  # its sections are held, but it has no source record
    assert missing.status == 404 and missing.body == {"message": "This source is not in the TraceBright library."}
    assert env.call("POST", "/library/34-cfr-361").status == 405


def test_the_gaps_file_is_a_list_of_topics_and_texts():
    from pathlib import Path
    gaps = json.loads((Path(lambda_handler.__file__).with_name("gaps.json")).read_text(encoding="utf-8"))
    assert len(gaps) >= 5 and all(set(g) == {"topic", "text"} and g["topic"] and g["text"] for g in gaps)


# lessons

def test_lessons_list_with_the_runs_that_used_them_and_remove(env):
    from tests.conftest import make_draft
    lesson = Lesson(lesson_id="lesson-1", procedure="Case review", block_id="7.1", before="a b c", after="d e f",
                    staff_note=None, date="2026-11-26", run_id="run-old")
    env.lessons.remember(lesson)
    env.ready_run(make_draft(run_id="run-a1", lessons_applied=["lesson-1"]))
    (row,) = env.call("GET", "/lessons").body
    assert row["lesson_id"] == "lesson-1" and row["used_by"] == [{"run_id": "run-a1", "title": "Routine case review"}]

    assert env.call("DELETE", "/lessons/lesson-1").status == 200
    assert env.call("GET", "/lessons").body == []
    assert env.call("DELETE", "/lessons/lesson-1").status == 404


def test_a_lesson_of_a_board_procedure_is_kept_with_its_procedure_and_a_later_edit_replaces_it(env):
    runs = env.ready_run()
    runs.write("request", RunRequest(run_id="run-a1", request="Draft a review procedure", model=OPUS,
                                     procedure_id="sample-routine-case-review"))
    final = edited(runs.draft(), "7.1", "The Program Auditor checks six case files per counselor each quarter.")
    [first] = env.call("POST", "/runs/run-a1/finalize", json.loads(final.model_dump_json())).body["lessons"]
    assert first["procedure_id"] == "sample-routine-case-review" and first["where"] == "Step 7.1"

    # the next draft of the procedure followed it as practice, and staff changed that part again
    from tests.conftest import make_draft
    second = make_draft(run_id="run-a2")
    step = second.sections[6].blocks[0].model_copy(update={
        "text": first["after"], "citations": [], "basis": "practice_lesson", "lesson_id": first["lesson_id"],
        "lesson_date": first["date"]})
    second.sections[6].blocks[0] = step
    runs2 = env.ready_run(second.model_copy(update={"lessons_applied": [first["lesson_id"]]}))
    runs2.write("request", RunRequest(run_id="run-a2", request="Draft a review procedure", model=OPUS,
                                      procedure_id="sample-routine-case-review"))
    again = edited(runs2.draft(), "7.1", "The Program Auditor checks eight open case files per counselor every month.")
    [later] = env.call("POST", "/runs/run-a2/finalize", json.loads(again.model_dump_json())).body["lessons"]
    assert later["replaces"] == [first["lesson_id"]]

    rows = {row["lesson_id"]: row for row in env.call("GET", "/lessons").body}
    assert rows[first["lesson_id"]]["procedure_name"] == "Routine case review (sample)"
    assert rows[first["lesson_id"]]["replaced_by"] == {"lesson_id": later["lesson_id"], "date": later["date"]}
    assert rows[first["lesson_id"]]["used_by"] == [{"run_id": "run-a2", "title": "Routine case review"}]
    assert rows[later["lesson_id"]]["replaced_by"] is None


def test_a_typed_request_makes_a_lesson_with_no_procedure(env):
    runs = env.ready_run()
    final = edited(runs.draft(), "7.1", "The Program Auditor checks six case files per counselor each quarter.")
    [lesson] = env.call("POST", "/runs/run-a1/finalize", json.loads(final.model_dump_json())).body["lessons"]
    assert lesson["procedure_id"] is None
    assert env.call("GET", "/lessons").body[0]["procedure_name"] is None


def test_lessons_are_empty_when_the_memory_store_is_not_there(env):
    env.services.lessons = None
    assert env.call("GET", "/lessons").body == []
    assert env.call("DELETE", "/lessons/x").status == 404


# AWS pieces

def test_the_access_key_is_read_from_parameter_store_and_kept_five_minutes():
    reads = []

    class Ssm:
        def get_parameter(self, **kwargs):
            reads.append(kwargs)
            return {"Parameter": {"Value": "secret"}}

    clock = [0.0]
    key = CachedParameter(Ssm(), "/tracebright/access-key", clock=lambda: clock[0])
    assert key() == "secret" and key() == "secret"
    assert len(reads) == 1 and reads[0] == {"Name": "/tracebright/access-key", "WithDecryption": True}
    clock[0] = 301
    key()
    assert len(reads) == 2


class FakeSsm:
    def get_parameter(self, Name, WithDecryption):
        return {"Parameter": {"Value": "pw-" + Name}}


class FakeCognito:
    def __init__(self):
        self.calls = []

    def initiate_auth(self, **kwargs):
        self.calls.append(kwargs)
        return {"AuthenticationResult": {"AccessToken": "access-token", "ExpiresIn": 3600}}


class FakeAnswer:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return b"{}"


ENV = {"TB_RUNTIME_ARN": "arn:aws:bedrock-agentcore:us-east-1:111122223333:runtime/tracebright_agent-abc",
       "TB_CLIENT_ID": "client", "TB_SERVICE_USER": "svc", "TB_PASSWORD_PARAM": "/tracebright/service-password",
       "TB_REGION": "us-east-1"}


def test_a_run_is_started_with_a_cognito_token_and_a_post_to_the_runtime():
    sent = []
    cognito = FakeCognito()

    def urlopen(call, timeout):
        sent.append(call)
        return FakeAnswer()

    runtime = AgentRuntime(ENV, FakeSsm(), cognito=cognito, urlopen=urlopen)
    request = RunRequest(run_id="run-20261126-101500-ab12cd", request="Draft it", notes="n", model=OPUS)
    runtime(request)
    runtime(request)
    (first, _) = sent
    assert first.full_url == ("https://bedrock-agentcore.us-east-1.amazonaws.com/runtimes/"
                              "arn%3Aaws%3Abedrock-agentcore%3Aus-east-1%3A111122223333%3Aruntime%2Ftracebright_agent-abc"
                              "/invocations?qualifier=DEFAULT")
    headers = {name.lower(): value for name, value in first.header_items()}
    assert headers["authorization"] == "Bearer access-token"
    assert headers["x-amzn-bedrock-agentcore-runtime-session-id"] == session_id(request.run_id)
    assert len(headers["x-amzn-bedrock-agentcore-runtime-session-id"]) >= 33
    payload = json.loads(first.data)
    assert payload["run_id"] == request.run_id and payload["request"] == "Draft it" and payload["model"] == OPUS
    assert set(payload) == {"run_id", "request", "notes", "attachment_text", "model", "hidden", "requested",
                            "procedure_id", "setup", "mode"}
    assert len(cognito.calls) == 1  # the token is reused
    assert cognito.calls[0]["AuthParameters"] == {"USERNAME": "svc", "PASSWORD": "pw-/tracebright/service-password"}


def test_a_failed_start_becomes_a_plain_message():
    def urlopen(call, timeout):
        raise HTTPError(call.full_url, 500, "boom", {}, io.BytesIO(b"secret detail"))

    runtime = AgentRuntime(ENV, FakeSsm(), cognito=FakeCognito(), urlopen=urlopen)
    with pytest.raises(StartFailed) as raised:
        runtime(RunRequest(run_id="run-1", request="Draft it"))
    assert "secret detail" not in str(raised.value) and "Try again" in str(raised.value)


def test_signed_start_for_accounts_without_the_organisation_policy():
    calls = []

    class AgentCore:
        def invoke_agent_runtime(self, **kwargs):
            calls.append(kwargs)

    runtime = AgentRuntime({**ENV, "TB_RUNTIME_AUTH": "iam"}, FakeSsm(), agentcore=AgentCore())
    runtime(RunRequest(run_id="run-1", request="Draft it"))
    assert calls[0]["agentRuntimeArn"] == ENV["TB_RUNTIME_ARN"] and calls[0]["runtimeSessionId"] == session_id("run-1")


# the Lambda event

def test_lambda_event_in_and_out(env, monkeypatch):
    monkeypatch.setattr(lambda_handler, "_api", env.api)
    event = {"version": "2.0", "rawPath": "/models", "headers": {"X-Access-Key": KEY},
             "requestContext": {"http": {"method": "GET", "path": "/models"}}, "isBase64Encoded": False}
    answer = lambda_handler.handler(event, None)
    assert answer["statusCode"] == 200 and json.loads(answer["body"])[0]["default"] is True

    event = {"rawPath": "/runs", "headers": {"x-access-key": KEY}, "isBase64Encoded": True,
             "body": base64.b64encode(json.dumps({"request": "Draft it"}).encode()).decode(),
             "requestContext": {"http": {"method": "POST"}}}
    assert "run_id" in json.loads(lambda_handler.handler(event, None)["body"])

    event = {"rawPath": "/runs", "headers": {}, "requestContext": {"http": {"method": "GET"}}}
    assert lambda_handler.handler(event, None)["statusCode"] == 401
    event["requestContext"]["http"]["method"] = "OPTIONS"
    assert lambda_handler.handler(event, None) == {"statusCode": 204, "headers": {"content-type": "application/json"}, "body": ""}


# the local server

def serve(env):
    import threading
    from api.local import make_server
    server = make_server(env.services, port=0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def fetch(url, method="GET", key=KEY, body=None, origin=None):
    import urllib.request
    data = json.dumps(body).encode() if body is not None else None
    headers = {"content-type": "application/json", **({"x-access-key": key} if key is not None else {}),
               **({"Origin": origin} if origin else {})}
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=5) as answer:
            return answer.status, answer.read(), dict(answer.headers)
    except HTTPError as error:
        return error.code, error.read(), dict(error.headers)


def test_local_server_serves_the_routes_with_cors_and_downloads(env):
    server, base = serve(env)
    try:
        env.ready_run()
        status, body, headers = fetch(base + "/models", origin="http://localhost:5173")
        assert status == 200 and json.loads(body)[0]["default"] is True
        assert headers["Access-Control-Allow-Origin"] == "http://localhost:5173"
        assert fetch(base + "/models", key="wrong")[0] == 401
        assert fetch(base + "/runs", method="OPTIONS")[0] == 204
        url = json.loads(fetch(base + "/runs/run-a1/word")[1])["url"]
        status, data, headers = fetch(url.replace("http://localhost:8787", base), key="none-needed")
        assert status == 200 and data[:2] == b"PK" and "attachment" in headers["Content-Disposition"]
        assert fetch(base + "/download/run-a1/nothing.docx")[0] == 403
        missing = env.blobs.link("run-a1", "nothing.docx", "x.docx", 60).replace("http://localhost:8787", base)
        assert fetch(missing)[0] == 404
        assert fetch(base + "/download/..%2F/x")[0] == 404
    finally:
        server.shutdown()


# review finding M7: the local server

def test_the_local_server_answers_only_the_local_web_page(env):
    server, base = serve(env)
    try:
        for origin in ("https://example.com", "http://localhost:3000"):
            status, _, headers = fetch(base + "/models", origin=origin)
            assert "Access-Control-Allow-Origin" not in headers
            _, _, headers = fetch(base + "/runs", method="OPTIONS", key=None, origin=origin)
            assert "Access-Control-Allow-Origin" not in headers
        _, _, headers = fetch(base + "/models", origin="http://127.0.0.1:5173")
        assert headers["Access-Control-Allow-Origin"] == "http://127.0.0.1:5173"
    finally:
        server.shutdown()


def test_a_word_download_needs_a_signed_link_that_has_not_expired(env):
    from urllib.parse import parse_qs, urlsplit
    server, base = serve(env)
    try:
        env.ready_run()
        url = json.loads(fetch(base + "/runs/run-a1/word")[1])["url"].replace("http://localhost:8787", base)
        assert fetch(url)[0] == 200
        bare = url.split("?")[0]
        assert fetch(bare)[0] == 403 and fetch(bare + "?filename=x.docx")[0] == 403
        query = parse_qs(urlsplit(url).query)
        tampered = url.replace(query["signature"][0], "0" * len(query["signature"][0]))
        assert fetch(tampered)[0] == 403
        later = url.replace(f"expires={query['expires'][0]}", f"expires={int(query['expires'][0]) + 3600}")
        assert fetch(later)[0] == 403
        old = env.blobs.link("run-a1", "word.docx", "x.docx", -5).replace("http://localhost:8787", base)
        assert fetch(old)[0] == 403
    finally:
        server.shutdown()


def test_the_local_key_is_random_unless_one_is_given():
    from api.local import choose_key
    first, second = choose_key(None), choose_key(None)
    assert first != second and len(first) >= 20 and first != "local"
    assert choose_key("mine") == "mine"


def test_local_lessons_are_files_kept_by_the_memory_store(tmp_path, monkeypatch):
    from api import local
    from memory import store as memory_store

    def no_embeddings(client=None):
        def embed(text, kind="document"):
            raise RuntimeError("embeddings are off in tests")
        return embed

    monkeypatch.setattr(memory_store, "nova_embedder", no_embeddings)
    lessons = local.local_lessons(LocalFiles(tmp_path))
    assert lessons.kind == "s3"
    lesson = Lesson(lesson_id="l-1", procedure="P", block_id="1.1", before="a", after="b c d", date="2026-11-26", run_id="r")
    lessons.remember(lesson)
    assert lessons.list_all() == [lesson] and (tmp_path / "lessons" / "l-1.json").is_file()
    lessons.forget("l-1")
    assert lessons.list_all() == []


def test_local_start_says_clearly_when_the_agent_code_is_missing(tmp_path, monkeypatch):
    import sys
    from api.local import pipeline_starter, pipeline_status
    monkeypatch.setitem(sys.modules, "agents.pipeline", None)
    assert pipeline_status() is not None
    start = pipeline_starter(LocalFiles(tmp_path), tmp_path)
    with pytest.raises(StartFailed) as raised:
        start(RunRequest(run_id="run-1", request="Draft it", model=OPUS))
    assert "agents.pipeline" in str(raised.value)
