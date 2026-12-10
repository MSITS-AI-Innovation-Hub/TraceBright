"""The live contract: what the status says while a run works, how often it is written, and what the API
answers before the draft is finished."""
import json
import threading
import time

import pytest

from agents import entrypoint, stores
from agents.progress import Live, Progress
from api import handler as lambda_handler
from api.router import Request
from core import modes
from core.draft import DraftSection, partial_draft
from core.files import LocalFiles
from core.runs import (ACTIVITY_KEPT, Notice, RunFiles, RunRequest, RunStatus, now, quote_start, record_seconds, short,
                       typical_seconds)
from tests.conftest import make_draft
from tests.test_api import KEY, SONNET, Env


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


class CountingRuns(RunFiles):
    def __init__(self, files, run_id):
        super().__init__(files, run_id)
        self.writes: list[tuple[float, str, int]] = []

    def save_status(self, status):
        self.writes.append((time.monotonic(), status.state, len(status.activity)))
        super().save_status(status)


def new_progress(tmp_path, **settings) -> tuple[Progress, CountingRuns]:
    runs = CountingRuns(LocalFiles(tmp_path), "run-1")
    stamp = now()
    status = RunStatus(run_id="run-1", request="Draft it", state="planning", started=stamp, updated=stamp)
    return Progress(runs, status, **settings), runs


# the status file

def test_many_events_are_written_about_once_a_second_and_none_is_lost(tmp_path):
    progress, runs = new_progress(tmp_path, write_every=0.3)
    progress.save()
    began = time.monotonic()
    while time.monotonic() - began < 1.0:
        progress.say("read", "Case records", "Read 34 CFR 361.47 (Record of services)")
        time.sleep(0.01)
    progress.close()
    assert 3 <= len(runs.writes) <= 6
    gaps = [b[0] - a[0] for a, b in zip(runs.writes[1:], runs.writes[2:-1])]
    assert all(gap >= 0.25 for gap in gaps)
    assert len(runs.status().activity) == runs.writes[-1][2] > 30


def test_a_change_of_state_is_written_at_once(tmp_path):
    progress, runs = new_progress(tmp_path, write_every=5)
    progress.say("plan", "Lead", "Planned the research")
    progress.save(state="researching")
    assert runs.status().state == "researching" and runs.status().activity[0].text == "Planned the research"
    progress.close()


def test_the_status_keeps_the_latest_sixty_events_in_order(tmp_path):
    progress, runs = new_progress(tmp_path)
    for number in range(ACTIVITY_KEPT + 15):
        progress.say("read", "Case records", f"Read section {number}")
    progress.close()
    texts = [a.text for a in runs.status().activity]
    assert len(texts) == ACTIVITY_KEPT and texts[0] == "Read section 15" and texts[-1] == f"Read section {ACTIVITY_KEPT + 14}"
    times = [a.time for a in runs.status().activity]
    assert times == sorted(times)


def test_an_event_is_one_short_sentence_and_its_quote_is_cut_without_changing_a_word(tmp_path):
    progress, runs = new_progress(tmp_path)
    quote = "The record of services must include " + "documentation supporting the determination " * 10
    progress.say("finding", "Case records", "34 CFR 361.47: " + "the unit must keep a record " * 12,
                 section_ref="34-cfr-361#361.47", citation="34 CFR 361.47", quote=quote)
    progress.close()
    event = runs.status().activity[0]
    assert len(event.text) <= 140 and event.text.endswith("...")
    assert len(event.quote) <= 200 and quote.startswith(event.quote) and not event.quote.endswith(" ")
    assert quote[len(event.quote)] == " "  # cut between words
    assert event.section_ref == "34-cfr-361#361.47" and event.citation == "34 CFR 361.47"


def test_short_and_quote_start_leave_short_text_alone():
    assert short("  Read  34 CFR\n361.47 ", 140) == "Read 34 CFR 361.47"
    assert quote_start("must maintain a record") == "must maintain a record"


def test_a_notice_is_kept_and_also_shown_as_it_happens(tmp_path):
    progress, runs = new_progress(tmp_path)
    progress.notice(Notice(time=now(), message="eCFR did not respond during this run."))
    progress.close()
    status = runs.status()
    assert [n.message for n in status.notices] == ["eCFR did not respond during this run."]
    assert [(a.kind, a.who) for a in status.activity] == [("notice", "TraceBright")]


def test_sections_ready_are_kept_in_the_order_they_finished(tmp_path):
    progress, runs = new_progress(tmp_path, write_every=5)
    progress.sections_ready([4, 5])
    progress.sections_ready([1, 5, 2])
    assert runs.status().sections_ready == [4, 5, 1, 2] and runs.status().sections_total == 12
    progress.close()


def test_after_the_run_ends_late_updates_change_nothing(tmp_path):
    progress, runs = new_progress(tmp_path)
    progress.save(state="ready")
    progress.close()
    count = len(runs.writes)
    progress.say("read", "Late", "Read something late")
    progress.sections_ready([9])
    progress.flush()
    time.sleep(0.3)
    assert len(runs.writes) == count and runs.status().activity == [] and runs.status().sections_ready == []


def test_a_storage_failure_while_adding_events_never_reaches_the_caller(tmp_path):
    progress, runs = new_progress(tmp_path, write_every=0.05)
    runs.save_status = lambda status: (_ for _ in ()).throw(OSError("bucket down"))
    progress.say("read", "Case records", "Read a section")
    time.sleep(0.4)
    progress.say("read", "Case records", "Read another section")
    progress.close()


def zeroed_progress(tmp_path, **settings):
    """A Progress on a new run, whose quote totals start at 0 (a run saved before them has None)."""
    progress, runs = new_progress(tmp_path, **settings)
    progress.status.quotes_found = progress.status.quotes_refused = 0
    return progress, runs


def test_the_quote_totals_are_the_rows_added_up_with_the_writers_own_quotes(tmp_path):
    from core.runs import ResearcherStatus
    progress, runs = zeroed_progress(tmp_path, write_every=5)
    progress.researcher(ResearcherStatus.fresh("Case records", state="working", findings=4, refused=1))
    progress.researcher(ResearcherStatus.fresh("Manual", state="working", findings=2, refused=0))
    progress.researcher(ResearcherStatus.fresh("Case records", state="done", findings=5, refused=2))
    assert (progress.status.quotes_found, progress.status.quotes_refused) == (7, 2)
    progress.say("finding", "Writer", "34 CFR 361.47: kept by the writer", section_ref="34-cfr-361#361.47",
                 quote="must maintain for each applicant")
    progress.say("finding", "Manual", "a researcher's quote is counted on its row, not here")
    progress.writer_refused("34-cfr-361#361.47", "words  not in the section")
    progress.writer_refused("34-cfr-361#361.47", "Words not in the section")  # the same quote checked again
    assert (progress.status.quotes_found, progress.status.quotes_refused) == (8, 3)
    progress.researcher_failed("Manual", "This research stopped unexpectedly.")
    manual = next(r for r in progress.status.researchers if r.angle == "Manual")
    assert (manual.state, manual.findings, manual.ended is not None) == ("failed", 2, True)  # its counts kept
    assert progress.status.quotes_found == 8
    progress.researcher_failed("Never started", "This research stopped unexpectedly.")
    assert progress.status.researchers[-1].refused == 0 and progress.status.researchers[-1].state == "failed"
    progress.close()
    assert runs.status().quotes_found == 8 and runs.status().quotes_refused == 3


def test_a_status_saved_before_the_quote_totals_is_left_without_them(tmp_path):
    from core.runs import ResearcherStatus
    progress, runs = new_progress(tmp_path)
    progress.researcher(ResearcherStatus(angle="Case records", findings=3))
    progress.close()
    status = runs.status()
    assert status.quotes_found is None and status.quotes_refused is None
    assert (status.researchers[0].refused, status.researchers[0].read_refs, status.researchers[0].found_refs) == (None, None, None)


def test_the_last_check_is_reported_as_each_part_of_it_happens(tmp_path):
    progress, runs = new_progress(tmp_path, write_every=5)
    assert progress.status.review is None
    progress.review(parts=40, editor="reading")
    progress.review(checked=16)
    progress.review(checked=16)
    progress.review(editor="done")
    review = progress.status.review
    assert (review.parts, review.parts_checked, review.editor, review.parts_taken_out) == (40, 32, "done", None)
    progress.review(parts_taken_out=5, citations_taken_off=1, items_raised=2, items_dropped=2)
    progress.review(nonsense=1)  # a mistake in the report never reaches the check it describes
    progress.close()
    saved = runs.status().review
    assert (saved.parts_checked, saved.parts_taken_out, saved.citations_taken_off, saved.items_raised) == (32, 5, 1, 2)


def test_what_a_stopped_run_kept_is_said_in_plain_words(tmp_path):
    runs = RunFiles(LocalFiles(tmp_path), "run-1")
    assert runs.kept() == "Nothing was saved."
    runs.write("plan", {"procedure_kind": "new"})
    runs.write("findings", [])
    assert runs.kept() == "Saved: the research plan."
    runs.write("findings", [{"finding_id": "f-01"}])
    assert runs.kept() == "Saved: the research plan and the checked findings."
    draft = make_draft(run_id="run-1")
    runs.write("partial", partial_draft("run-1", draft.title, draft.procedure_kind, [draft.sections[6]]))
    assert runs.kept() == ("Saved: the research plan and the checked findings. Section 7 was written and checked "
                           "before the draft stopped, and can still be opened.")
    runs.write("partial", partial_draft("run-1", draft.title, draft.procedure_kind, draft.sections[:2]))
    assert runs.kept().endswith("Sections 1 and 2 were written and checked before the draft stopped, and can still be opened.")


# what tools did, as activity

class Collected:
    def __init__(self):
        self.events = []

    def say(self, kind, who, text, **about):
        self.events.append((kind, who, text, about))


def test_a_section_a_tool_returned_is_shown_as_read_once_with_its_citation():
    seen = Collected()
    live = Live(seen, "Case records")
    result = ("Citation: 34 CFR 361.47 (Record of services)\nSection ref: 34-cfr-361#361.47\nStatus: in_force\n"
              "Retrieved: 2026-11-26\nText:\nThe designated State unit must maintain a record.")
    live.report("read_section", {"citation_or_ref": "34 CFR 361.47"}, result)
    live.report("read_section", {"citation_or_ref": "34 CFR 361.47"}, result)
    assert seen.events == [("read", "Case records", "Read 34 CFR 361.47 (Record of services)",
                            {"section_ref": "34-cfr-361#361.47", "citation": "34 CFR 361.47"})]


def test_a_library_search_is_shown_with_its_words_and_how_many_matched():
    seen = Collected()
    live = Live(seen, "Manual")
    live.report("search_library", {"query": "How many days to decide eligibility?"},
                "3 stored sections matched. Read one with read_section before citing it.\n1. ...")
    live.report("search_library", {"query": "nothing like this"}, "No stored section matched. Try different words.")
    assert [e[2] for e in seen.events] == [
        'Searched the library for "How many days to decide eligibility?": 3 sections matched',
        'Searched the library for "nothing like this": nothing matched']
    assert all(e[0] == "search" for e in seen.events)


def test_a_tool_that_fails_or_says_nothing_adds_no_event():
    seen = Collected()
    Live(seen, "Manual").report("read_section", {"citation_or_ref": "x"}, "No section found for 'x'.")
    Live(None, "Manual")._after(None)
    assert seen.events == []


# how long a draft usually takes

def test_typical_seconds_is_the_median_of_the_latest_drafts_for_that_model(tmp_path):
    files = LocalFiles(tmp_path)
    assert typical_seconds(files, SONNET) == 85
    for seconds in (90, 300, 80, 85):
        record_seconds(files, SONNET, seconds)
    assert typical_seconds(files, SONNET) == 88
    assert typical_seconds(files, "another-model") == 85
    for seconds in range(20):
        record_seconds(files, SONNET, 70)
    assert typical_seconds(files, SONNET) == 70


def test_a_storage_problem_gives_the_default_time(tmp_path):
    class Broken:
        def read(self, key):
            raise OSError("down")

    assert typical_seconds(Broken(), SONNET) == 85


# the API

def writing_run(env, sections_ready, state="writing"):
    runs = RunFiles(env.files, "run-live")
    stamp = now()
    draft = make_draft(run_id="run-live")
    ready = [s for s in draft.sections if s.number in sections_ready]
    if ready:
        runs.write("partial", partial_draft("run-live", draft.title, draft.procedure_kind, ready, draft.flags, SONNET))
    runs.save_status(RunStatus(run_id="run-live", request="Draft it", state=state, model=SONNET, started=stamp,
                               updated=stamp, typical_seconds=95, sections_ready=sections_ready))
    return draft


def test_a_new_run_is_queued_with_how_long_a_draft_usually_takes(env):
    record_seconds(env.files, SONNET, 84)
    run_id = env.call("POST", "/runs", {"request": "Draft it", "model": SONNET}).body["run_id"]
    status = env.call("GET", f"/runs/{run_id}").body["status"]
    assert status["state"] == "queued" and status["typical_seconds"] == 84
    assert status["sections_total"] == 12 and status["sections_ready"] == []
    first = status["activity"]
    assert len(first) == 1 and first[0]["text"] == "Received the request: \u201cDraft it\u201d"
    assert first[0]["time"] == status["started"] and (first[0]["kind"], first[0]["who"]) == ("plan", "TraceBright")
    long = env.call("POST", "/runs", {"request": "Draft a procedure " + "for routine case reviews " * 20, "model": SONNET})
    text = env.call("GET", f"/runs/{long.body['run_id']}").body["status"]["activity"][0]["text"]
    assert len(text) <= 140 and text.endswith("...\u201d")
    assert env.started[0].requested == status["started"]
    assert RunFiles(env.files, run_id).read("request")["request"] == "Draft it"


def test_the_draft_appears_with_the_first_ready_section_while_the_run_still_writes(env):
    draft = writing_run(env, [7, 2])
    body = env.call("GET", "/runs/run-live").body
    assert body["status"]["state"] == "writing" and body["status"]["sections_ready"] == [7, 2]
    assert [s["number"] for s in body["draft"]["sections"]] == [2, 7]
    step = body["draft"]["sections"][1]["blocks"][0]
    assert step["citations"][0]["check"] in ("verified", "not_verified")
    assert body["draft"]["title"] == draft.title and body["draft"]["state"] == "draft"
    known = {b["block_id"] for s in body["draft"]["sections"] for b in s["blocks"]}
    assert all(f["block_id"] is None or f["block_id"] in known for f in body["draft"]["flags"])


def test_there_is_no_draft_before_a_section_is_ready(env):
    writing_run(env, [])
    assert env.call("GET", "/runs/run-live").body["draft"] is None
    writing_run(env, [7], state="researching")
    assert env.call("GET", "/runs/run-live").body["draft"] is None


def test_the_status_part_is_answered_without_reading_the_draft(env):
    writing_run(env, [7])
    reads = []
    original = env.files.read

    class Watching:
        def __getattr__(self, name):
            return getattr(env.files, name)

        def child(self, prefix):
            inner = env.files.child(prefix)

            class Child:
                def __getattr__(self, name):
                    return getattr(inner, name)

                def read(self, key):
                    reads.append(key)
                    return inner.read(key)
            return Child()

    env.services.files = Watching()
    answer = env.api.handle(Request(method="GET", path="/runs/run-live", headers={"x-access-key": KEY},
                                    query={"part": "status"}))
    assert answer.body["draft"] is None and answer.body["status"]["sections_ready"] == [7]
    assert reads == ["status.json"]
    assert original is not None


def test_a_partial_draft_cannot_be_edited_or_finalized(env):
    draft = writing_run(env, [7])
    assert env.call("PUT", "/runs/run-live/draft", draft.model_dump()).status == 409
    assert env.call("POST", "/runs/run-live/finalize").status == 409
    assert env.call("GET", "/runs/run-live/word").status == 409


def test_a_status_saved_before_the_live_fields_still_reads(env):
    runs = RunFiles(env.files, "run-old")
    runs.files.write("status.json", {"run_id": "run-old", "request": "Draft it", "state": "ready", "model": SONNET,
                                     "procedure_kind": "new", "researchers": [], "notices": [], "error": None,
                                     "citations_checked": 3, "citations_verified": 3,
                                     "started": now(), "updated": now()})
    status = env.call("GET", "/runs/run-old").body["status"]
    assert status["typical_seconds"] is None and status["activity"] == [] and status["sections_ready"] == []


def test_a_status_saved_before_the_quote_counts_reads_with_them_absent(env):
    runs = RunFiles(env.files, "run-old")
    runs.files.write("status.json", {"run_id": "run-old", "request": "Draft it", "state": "ready", "model": SONNET,
                                     "researchers": [{"angle": "Case records", "state": "done", "sections_read": 4,
                                                      "findings": 3}],
                                     "writers": [{"name": "Procedure", "sections": [7], "state": "done"}],
                                     "started": now(), "updated": now()})
    for query in ({}, {"part": "status"}):
        answer = env.api.handle(Request(method="GET", path="/runs/run-old", headers={"x-access-key": KEY}, query=query))
        status = answer.body["status"]
        assert answer.status == 200
        assert [status[k] for k in ("quotes_found", "quotes_refused", "search_hits", "review")] == [None] * 4
        row = status["researchers"][0]
        assert (row["findings"], row["refused"], row["read_refs"], row["found_refs"]) == (3, None, None, None)
        assert status["writers"][0]["returned"] is None


def test_a_new_run_starts_its_quote_counts_at_zero_and_the_status_part_carries_the_new_fields(env):
    run_id = env.call("POST", "/runs", {"request": "Draft it", "model": SONNET}).body["run_id"]
    status = env.call("GET", f"/runs/{run_id}").body["status"]
    assert (status["quotes_found"], status["quotes_refused"], status["search_hits"], status["review"]) == (0, 0, None, None)
    runs = RunFiles(env.files, "run-live")
    from core.runs import ResearcherStatus, Review
    runs.save_status(RunStatus(run_id="run-live", request="Draft it", state="checking", started=now(), updated=now(),
                               quotes_found=12, quotes_refused=2, search_hits=["34-cfr-361#361.47"],
                               researchers=[ResearcherStatus.fresh("Case records", findings=12, refused=2,
                                                                   read_refs=["34-cfr-361#361.47"],
                                                                   found_refs=["34-cfr-361#361.47"])],
                               review=Review(parts=40, parts_checked=16, editor="reading")))
    answer = env.api.handle(Request(method="GET", path="/runs/run-live", headers={"x-access-key": KEY},
                                    query={"part": "status"}))
    status = answer.body["status"]
    assert (status["quotes_found"], status["quotes_refused"], status["search_hits"]) == (12, 2, ["34-cfr-361#361.47"])
    assert status["researchers"][0]["found_refs"] == ["34-cfr-361#361.47"] and status["review"]["parts_checked"] == 16


def test_a_stopped_draft_still_opens_with_the_sections_it_had_shown(env):
    draft = writing_run(env, [7, 2], state="writing")
    runs = RunFiles(env.files, "run-live")
    runs.fail(runs.status(), "model_failed", runs.kept(), model="Haiku 5.5")
    body = env.call("GET", "/runs/run-live").body
    assert body["status"]["state"] == "failed" and body["status"]["sections_ready"] == [7, 2]
    assert [s["number"] for s in body["draft"]["sections"]] == [2, 7] and body["draft"]["state"] == "draft"
    assert "Sections 2 and 7 were written and checked" in body["status"]["error"]["saved"]
    polled = env.api.handle(Request(method="GET", path="/runs/run-live", headers={"x-access-key": KEY},
                                    query={"part": "status"}))
    assert polled.body["draft"] is None and polled.body["status"]["state"] == "failed"
    assert env.call("PUT", "/runs/run-live/draft", draft.model_dump()).status == 409  # read-only, as before
    assert env.call("POST", "/runs/run-live/finalize").status == 409
    assert env.call("GET", "/runs/run-live/word").status == 409
    writing_run(env, [], state="writing")
    runs.fail(runs.status(), "model_failed", runs.kept(), model="Haiku 5.5")
    assert env.call("GET", "/runs/run-live").body["draft"] is None  # nothing was shown, so nothing opens


def test_only_runs_young_enough_to_be_working_count_as_in_progress(env):
    env.services.runs_at_once = 1
    old = RunFiles(env.files, "run-20200101-000000-aaaaaa")
    old.save_status(RunStatus(run_id=old.run_id, request="x", state="researching", started=now(), updated=now()))
    assert env.call("POST", "/runs", {"request": "Draft it"}).status == 200
    assert env.call("POST", "/runs", {"request": "Draft it"}).status == 429


# the shared runtime session

ENV = {"TB_RUNTIME_ARN": "arn:aws:bedrock-agentcore:us-east-1:111122223333:runtime/tracebright_agent-abc",
       "TB_CLIENT_ID": "client", "TB_SERVICE_USER": "svc", "TB_PASSWORD_PARAM": "/tracebright/service-password",
       "TB_CODE_VERSION": "abcd1234v7"}


class FakeSsm:
    def get_parameter(self, Name, WithDecryption):
        return {"Parameter": {"Value": "pw"}}


class FakeCognito:
    def initiate_auth(self, **kwargs):
        return {"AuthenticationResult": {"AccessToken": "token", "ExpiresIn": 3600}}


class FakeAnswer:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return b"{}"


def shared_runtime(sent, clock, fail=False):
    def urlopen(call, timeout):
        if fail:
            raise OSError("no route")
        sent.append((dict((k.lower(), v) for k, v in call.header_items()), json.loads(call.data)))
        return FakeAnswer()

    return lambda_handler.SharedRuntime(ENV, FakeSsm(), cognito=FakeCognito(), urlopen=urlopen, clock=clock)


def session_of(item) -> str:
    return item[0]["x-amzn-bedrock-agentcore-runtime-session-id"]


def test_runs_in_the_same_hours_share_one_session_named_after_the_code():
    sent, moment = [], [4 * 3600 * 10 + 5.0]
    runtime = shared_runtime(sent, lambda: moment[0])
    runtime(RunRequest(run_id="run-1", request="Draft it"))
    moment[0] += 3000
    runtime(RunRequest(run_id="run-2", request="Draft it"))
    moment[0] += 4 * 3600
    runtime(RunRequest(run_id="run-3", request="Draft it"))
    first, second, third = (session_of(item) for item in sent)
    assert first == second != third
    assert "abcd1234v7" in first and len(first) >= 33
    assert [item[1]["run_id"] for item in sent] == ["run-1", "run-2", "run-3"]


def test_new_agent_code_gets_a_new_session():
    sent = []
    runtime = shared_runtime(sent, lambda: 1000.0)
    runtime(RunRequest(run_id="run-1", request="Draft it"))
    runtime.env = {**ENV, "TB_CODE_VERSION": "ffff0000v8"}
    runtime(RunRequest(run_id="run-2", request="Draft it"))
    assert session_of(sent[0]) != session_of(sent[1])


def test_the_session_is_reminded_at_most_every_few_minutes_and_never_blocks():
    sent, moment = [], [50000.0]
    runtime = shared_runtime(sent, lambda: moment[0])

    def reminded():
        runtime.remind()
        for _ in range(100):
            if runtime._reminding.acquire(blocking=False):
                runtime._reminding.release()
                return
            time.sleep(0.01)

    reminded()
    reminded()
    assert [item[1] for item in sent] == [{"action": "warm"}]
    moment[0] += lambda_handler.WARM_EVERY + 1
    reminded()
    assert len(sent) == 2 and session_of(sent[0]) == session_of(sent[1])


def test_a_reminder_that_fails_is_tried_again_and_a_failed_start_is_plain():
    from api.services import StartFailed
    sent, moment = [], [50000.0]
    runtime = shared_runtime(sent, lambda: moment[0], fail=True)
    runtime.remind()
    for _ in range(100):
        if runtime._reminded == 0.0:
            break
        time.sleep(0.01)
    assert runtime._reminded == 0.0
    with pytest.raises(StartFailed) as raised:
        runtime(RunRequest(run_id="run-1", request="Draft it"))
    assert "Try again" in str(raised.value) and "no route" not in str(raised.value)


def test_any_request_to_the_function_reminds_the_session(env, monkeypatch):
    calls = []
    env.services.start_run = type("Runtime", (), {"remind": lambda self: calls.append(1),
                                                  "__call__": lambda self, request: None})()
    monkeypatch.setattr(lambda_handler, "_api", env.api)
    event = {"rawPath": "/models", "headers": {"x-access-key": KEY}, "requestContext": {"http": {"method": "GET"}}}
    assert lambda_handler.handler(event, None)["statusCode"] == 200
    assert calls == [1]


# the agent's start-up

@pytest.fixture
def fresh(monkeypatch):
    monkeypatch.setattr(entrypoint, "_started", set())
    monkeypatch.setattr(entrypoint, "_access", {})
    monkeypatch.setattr(stores, "_searchers", {})
    monkeypatch.setattr(stores, "_mirrors", {})


def library_env(tmp_path):
    from core.sources import SourceStore
    from tests.fakeweb import load_fixture_sections
    store = SourceStore(LocalFiles(tmp_path / "library"))
    for section in load_fixture_sections():
        store.put(section)
    store.rebuild_index()
    store.write_bundle()
    SourceStore(LocalFiles(tmp_path / "private")).rebuild_index()
    return {"TB_DATA": str(tmp_path / "data"), "TB_LIBRARY": str(tmp_path / "library"),
            "TB_PRIVATE_LIBRARY": str(tmp_path / "private")}


def test_the_access_check_is_made_once_and_remembered(tmp_path, fresh):
    settings = stores.Settings.from_env(library_env(tmp_path))
    calls = []

    def check(settings):
        calls.append(1)
        return {"knowledge_base": "not set", "web_search": "denied", "memory": "denied"}

    first = entrypoint.prepare(settings, check=check)
    second = entrypoint.prepare(settings, check=check)
    assert len(calls) == 1 and first[0] == second[0] and first[1] is second[1]


def test_warming_up_loads_the_library_and_a_warm_request_answers_at_once(tmp_path, fresh, monkeypatch):
    env = library_env(tmp_path)
    monkeypatch.setattr("agents.access.check_access", lambda settings: {"knowledge_base": "not set"})
    began = time.monotonic()
    assert entrypoint.start({"action": "warm"}, env=env) == {"warm": True}
    assert time.monotonic() - began < 0.5
    for _ in range(200):
        if env["TB_LIBRARY"] in stores._mirrors and entrypoint._access:
            break
        time.sleep(0.02)
    assert len(stores._mirrors[env["TB_LIBRARY"]].sections) > 5
    assert entrypoint._access


def test_warming_up_never_raises(fresh):
    entrypoint.warm(env={})


def test_the_library_index_is_read_from_storage_once(tmp_path, fresh):
    env = library_env(tmp_path)
    mirror = stores.library_mirror(env["TB_LIBRARY"])
    reads = []
    original = mirror.base.read
    mirror.base.read = lambda key: reads.append(key) or original(key)
    assert mirror.read("index/citations.json") == mirror.read("index/citations.json")
    assert reads == ["index/citations.json"]


def test_the_pipeline_counts_time_from_the_request_and_records_how_long_the_draft_took(tmp_path):
    from agents import pipeline
    from tests.test_pipeline import ANGLES, Models, lead_turns, researcher_turns, writer_turn
    from core.sources import SourceStore
    from tests.fakeweb import load_fixture_sections
    store = SourceStore(LocalFiles(tmp_path / "library"))
    for section in load_fixture_sections():
        store.put(section)
    store.rebuild_index()
    data = LocalFiles(tmp_path / "out")
    runs = RunFiles(data, "run-1")
    asked = "2026-11-27T10:00:00+00:00"
    request = RunRequest(run_id="run-1", request="Draft a procedure for routine case reviews.", requested=asked)
    models = Models(lead_turns(), {a["name"]: researcher_turns(a["name"]) for a in ANGLES}, [writer_turn()])
    draft = pipeline.run_pipeline(request, store, runs, models, "test-model")
    status = runs.status()
    assert draft is not None and status.started == asked and status.typical_seconds == 85
    kinds = [a.kind for a in status.activity]
    assert kinds[0] == "plan" and {"read", "finding", "wrote", "checked"} <= set(kinds)
    finding = next(a for a in status.activity if a.kind == "finding")
    assert finding.quote and finding.section_ref and finding.citation and finding.who in {a["name"] for a in ANGLES}
    assert sorted(status.sections_ready) == list(range(1, 13))
    assert [s["number"] for s in runs.read("partial")["sections"]] == list(range(1, 13))
    assert data.read("stats/run-times.json")["by_model"]["test-model"]
    assert runs.read("usage")["seconds_from_request"] > 0
    assert threading.active_count() < 50


# the timeline of a run, for playing it back

def rebuilt(timeline: dict, n: int) -> dict:
    """The status at snapshot n, as the page rebuilds it: snapshots 0 to n merged, then its activity."""
    status = {}
    for snapshot in timeline["snapshots"][:n + 1]:
        status.update(snapshot["status"])
    status["activity"] = [a for a in timeline["activity"] if a["time"][:19] <= status["updated"][:19]][-ACTIVITY_KEPT:]
    return status


def test_the_timeline_holds_every_activity_and_only_what_changed_at_each_write(tmp_path):
    progress, runs = new_progress(tmp_path, write_every=5)
    progress.save()
    for number in range(ACTIVITY_KEPT + 20):
        progress.say("read", "Case records", f"Read section {number}")
    progress.save(state="researching")
    progress.sections_ready([7])
    progress.save(state="ready")
    progress.close()
    timeline = progress.timeline()
    assert len(timeline["activity"]) == ACTIVITY_KEPT + 20 and len(runs.status().activity) == ACTIVITY_KEPT
    first, second, third, last = timeline["snapshots"]
    assert first["status"]["state"] == "planning" and "activity" not in first["status"] and "run_id" in first["status"]
    assert set(second["status"]) == {"state", "updated"} or set(second["status"]) == {"state"}
    assert third["status"]["sections_ready"] == [7] and "state" not in third["status"]
    assert [s["t"] for s in timeline["snapshots"]] == sorted(s["t"] for s in timeline["snapshots"])
    whole = rebuilt(timeline, 3)
    saved = runs.status().model_dump(mode="json")
    assert {k: v for k, v in whole.items() if k != "activity"} == {k: v for k, v in saved.items() if k != "activity"}
    assert rebuilt(timeline, 1)["state"] == "researching" and rebuilt(timeline, 1)["sections_ready"] == []
    assert timeline["run_id"] == "run-1" and timeline["finished"] == saved["updated"]


def test_a_run_saves_its_timeline_and_the_api_answers_it_or_says_plainly_there_is_none(env, tmp_path):
    from agents import pipeline
    from core.sources import SourceStore
    from tests.fakeweb import load_fixture_sections
    from tests.test_pipeline import ANGLES, Models, lead_turns, researcher_turns, writer_turn
    store = SourceStore(LocalFiles(tmp_path / "library2"))
    for section in load_fixture_sections():
        store.put(section)
    store.rebuild_index()
    runs = RunFiles(env.files, "run-t1")
    request = RunRequest(run_id="run-t1", request="Draft a procedure for routine case reviews.")
    models = Models(lead_turns(), {a["name"]: researcher_turns(a["name"]) for a in ANGLES}, [writer_turn()])
    assert pipeline.run_pipeline(request, store, runs, models, "test-model") is not None
    answer = env.call("GET", "/runs/run-t1/timeline")
    assert answer.status == 200
    assert set(answer.body) == {"run_id", "started", "finished", "activity", "snapshots", "draft"}
    assert answer.body["draft"] == runs.read("draft") and len(answer.body["draft"]["sections"]) == 12
    statuses = [rebuilt(answer.body, n) for n in range(len(answer.body["snapshots"]))]
    counts = [(st["citations_checked"], st["sections_ready"]) for st in statuses]
    assert counts[0] == (0, []) and counts[-1][0] == 2
    assert any(checked == 1 and 3 not in ready for checked, ready in counts)  # counted as each group passes
    source = runs.status().sources[0]
    assert len(source.read_refs) == len(source.read) and len(source.found_refs) == len(source.found) > 0
    assert all(ref.startswith(source.source_id + "#") for ref in source.read_refs + source.found_refs)
    states = [s["status"]["state"] for s in answer.body["snapshots"] if "state" in s["status"]]
    assert states == ["planning", "researching", "writing", "checking", "ready"]
    assert len(answer.body["activity"]) >= len(runs.status().activity)
    assert rebuilt(answer.body, len(answer.body["snapshots"]) - 1)["sections_ready"] == runs.status().sections_ready
    env.ready_run()
    missing = env.call("GET", "/runs/run-a1/timeline")
    assert missing.status == 404 and "has no timeline" in missing.body["message"]
    assert env.call("GET", "/runs/no-such-run/timeline").status == 404


def test_a_stopped_run_plays_back_with_the_sections_it_had_shown(env, tmp_path, monkeypatch):
    from agents import pipeline
    from core.sources import SourceStore
    from tests.fakeweb import load_fixture_sections
    from tests.test_pipeline import ANGLES, Models, lead_turns, researcher_turns, writer_turn
    store = SourceStore(LocalFiles(tmp_path / "library3"))
    for section in load_fixture_sections():
        store.put(section)
    store.rebuild_index()
    monkeypatch.setattr(pipeline, "_said_once", lambda draft, kit, tally=None: (_ for _ in ()).throw(RuntimeError("x")))
    runs = RunFiles(env.files, "run-s1")
    request = RunRequest(run_id="run-s1", request="Draft a procedure for routine case reviews.")
    models = Models(lead_turns(), {a["name"]: researcher_turns(a["name"]) for a in ANGLES}, [writer_turn()])
    assert pipeline.run_pipeline(request, store, runs, models, "test-model") is None
    answer = env.call("GET", "/runs/run-s1/timeline").body
    shown = rebuilt(answer, len(answer["snapshots"]) - 1)["sections_ready"]
    assert shown and sorted(s["number"] for s in answer["draft"]["sections"]) == sorted(shown)
    assert env.call("GET", "/runs/run-s1").body["draft"]["sections"] == answer["draft"]["sections"]


def test_a_timeline_saved_before_the_new_fields_still_plays_back(env):
    runs = RunFiles(env.files, "run-o1")
    stamp = now()
    runs.save_status(RunStatus(run_id="run-o1", request="Draft it", state="ready", started=stamp, updated=stamp))
    old = {"run_id": "run-o1", "started": stamp, "finished": stamp, "activity": [],
           "snapshots": [{"t": 0.5, "status": {"run_id": "run-o1", "state": "planning", "researchers": []}},
                         {"t": 9.0, "status": {"state": "researching",
                                               "researchers": [{"angle": "Case records", "findings": 2}]}}]}
    runs.write("timeline", old)
    answer = env.call("GET", "/runs/run-o1/timeline")
    assert answer.status == 200 and answer.body["snapshots"] == old["snapshots"] and answer.body["draft"] is None


def test_a_failed_run_keeps_its_timeline_too(tmp_path):
    from agents import pipeline
    from core.sources import SourceStore
    from tests.test_pipeline import Models
    store = SourceStore(LocalFiles(tmp_path / "empty"))
    store.rebuild_index()
    runs = RunFiles(LocalFiles(tmp_path / "out"), "run-f1")
    request = RunRequest(run_id="run-f1", request="Xyzzy plugh.")
    assert pipeline.run_pipeline(request, store, runs, Models([RuntimeError("down")] * 3, {}, []), "test-model") is None
    timeline = runs.read("timeline")
    last = rebuilt(timeline, len(timeline["snapshots"]) - 1)
    assert last["state"] == "failed" and last["error"] and last["usage"]["cost_basis"] == "list prices"
    assert runs.status().usage["seconds"] is not None and runs.read("usage")["cost_basis"] == "list prices"


# a draft's own setup

def test_a_setup_is_checked_in_plain_words_and_kept_on_the_request(env):
    from tests.test_api import HAIKU, OPUS
    good = {"lead": HAIKU, "researcher": HAIKU, "writer": OPUS, "researcher_sections": 8, "researcher_parts": 5, "writers": 4}
    started = env.call("POST", "/runs", {"request": "Draft it", "model": SONNET, "setup": good})
    assert started.status == 200 and env.started[-1].setup.asked() == good and env.started[-1].model == SONNET
    assert RunFiles(env.files, started.body["run_id"]).read("request")["setup"]["writer"] == OPUS
    # with no model named, the mode's own models fill the roles the setup leaves out (Professional when none is asked)
    professional = modes.setup_for("professional")
    assert env.call("POST", "/runs", {"request": "Draft it", "setup": {"researcher_sections": 0}}).status == 200
    assert env.started[-1].setup.asked() == {**professional, "researcher_sections": 0} and env.started[-1].mode == "professional"
    assert env.call("POST", "/runs", {"request": "Draft it", "setup": {}}).status == 200
    assert env.started[-1].setup.asked() == professional
    assert env.call("POST", "/runs", {"request": "Draft it", "model": SONNET, "setup": {}}).status == 200
    assert env.started[-1].setup is None and env.started[-1].mode is None  # a model named by hand: no mode
    for bad, words in (({"writer": "gpt-9"}, "a model TraceBright does not know for the writer"),
                       ({"lead": 7}, "does not know for the lead"),
                       ({"researcher_sections": 41}, "researcher_sections is a whole number from 0 to 40"),
                       ({"researcher_sections": "8"}, "researcher_sections is a whole number"),
                       ({"researcher_parts": 0}, "researcher_parts is a whole number from 1 to 8"),
                       ({"writers": 5}, "writers is 4 or 6"), ({"writers": True}, "writers is 4 or 6"),
                       ({"readers": 3}, "a part TraceBright does not know (readers)"), (7, "a list of named parts"),
                       ("fast", "not a recipe TraceBright knows by name"),
                       ({"editor": "yes"}, "editor is true or false"), ({"one_home": 1}, "one_home is true or false"),
                       ({"scope_check": True}, "scope_check needs the editor"),
                       ({"writers_first": 7}, "writers_first is a whole number from 0 to 6"),
                       ({"writers": 4, "writers_first": 5}, "writers_first cannot be more than the number of writers"),
                       ({"writer_effort": "max"}, "writer_effort is one of: low, medium, high"),
                       ({"writer_effort": "low"}, "writer_effort cannot be set")):
        answer = env.call("POST", "/runs", {"request": "Draft it", "setup": bad})
        assert answer.status == 400 and words in answer.body["message"], (bad, answer.body)
    # `recipe` is the name for the same thing; a draft is given one or the other
    both = env.call("POST", "/runs", {"request": "Draft it", "recipe": {"writers": 4}, "setup": {"writers": 6}})
    assert both.status == 400 and "not both" in both.body["message"]
    assert env.call("POST", "/runs", {"request": "Draft it", "recipe": {"writers": 4, "said_once": False, "budgets": False}}).status == 200
    assert env.started[-1].setup.writers == 4 and env.started[-1].setup.said_once is False and env.started[-1].mode == "professional"
    count = len(env.started)
    env.answering.discard(OPUS)
    env.services.models.check_again()
    refused = env.call("POST", "/runs", {"request": "Draft it", "setup": {"writer": OPUS}})
    assert refused.status == 400 and "not answering" in refused.body["message"] and len(env.started) == count


def test_a_runs_own_setup_decides_its_fan_out_and_the_settings_decide_the_rest(monkeypatch):
    from core.runs import Setup
    from core.settings import fan_out_for
    monkeypatch.setenv("TB_RESEARCHER_SECTIONS", "7")
    monkeypatch.setenv("TB_WRITERS_FIRST", "2")
    usual = fan_out_for(None)
    assert (usual.researcher_sections, usual.writers, usual.writers_first) == (7, 6, 2)
    own = fan_out_for(Setup(researcher_sections=0, researcher_parts=5, writers=4))
    assert (own.researcher_sections, own.researcher_parts, own.writers, own.writers_first) == (0, 5, 4, 2)
    assert fan_out_for(Setup(writer="x")).researcher_sections == 7
