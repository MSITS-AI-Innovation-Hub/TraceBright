"""Help on open items: looking for a source for a part, and how staff add what it suggests.

The sections are the public fixture sections (34 CFR Part 361, the Mississippi Code) and the synthetic case
review manual. The model is a fake that hands in chosen quotes; no model is called."""
import json
import re
import time

import pytest

from agents import assist
from agents.assist import NONE_FOUND, NO_MODEL, Part, find_source
from api import assist_routes
from api.limits import remember_limit
from core.draft import Block, Citation, Draft, DraftSection, Flag, TEMPLATE_SECTIONS
from core.files import LocalFiles
from core.layers import MemoryFiles
from core.runs import RunFiles, RunRequest, RunStatus, now
from core.search import KeywordSearcher
from core.sources import Section, SourceStore
from tests.fakeweb import load_fixture_sections
from tests.test_api import HAIKU, OPUS, SONNET, Env

TIMELY = "an eligibility determination must be made within 60 days"
SIGNED = "Agreed to and signed by the eligible individual or, as appropriate, the individual's representative"
STEP = ("The Program Auditor confirms that the eligibility determination was made within 60 days of the "
        "application.")


def library() -> SourceStore:
    store = SourceStore(MemoryFiles())
    for section in load_fixture_sections():
        store.put(section)
    store.rebuild_index()
    return store


def searcher(store: SourceStore) -> KeywordSearcher:
    return KeywordSearcher([Section.model_validate(store.files.read(key)) for key in store.files.keys("sections")])


def answer(items, tool_id="t1", tokens=(1200, 60)):
    return {"output": {"message": {"role": "assistant", "content": [
        {"toolUse": {"toolUseId": tool_id, "name": "suggest", "input": {"suggestions": items}}}]}},
        "usage": {"inputTokens": tokens[0], "outputTokens": tokens[1]}}


def shown_numbers(text: str) -> dict[str, int]:
    """The number the prompt gave each section, by citation."""
    return {citation: int(n) for n, citation in re.findall(r"^\[(\d+)\] (.+?) \(", text, re.M)}


class Model:
    """A fake model: for each turn, a list of (citation, quote, why) it hands in for the sections shown."""

    def __init__(self, *turns, errors=None):
        self.turns = list(turns)
        self.errors = dict(errors or {})
        self.calls = []

    def __call__(self, model_id, system, messages, seconds):
        self.calls.append({"model": model_id, "messages": messages, "seconds": seconds})
        if model_id in self.errors:
            raise self.errors[model_id]
        prompt = messages[0]["content"][0]["text"]
        numbers = shown_numbers(prompt)
        picks = self.turns.pop(0) if self.turns else []
        return answer([{"section": numbers.get(citation, 99), "quote": quote, "why": why}
                       for citation, quote, why in picks if citation in numbers])


def part(**changes) -> Part:
    data = dict(run_id="run-a1", block_id="7.1", kind="step", actor="Program Auditor", section="Procedure",
                title="Routine case review", text=STEP, block_ids=["7.1", "7.2"])
    data.update(changes)
    return Part(**data)


class DailyLimit(Exception):
    def __str__(self):
        return "ThrottlingException: Too many tokens per day, please wait before trying again."


# -- the search and the model turn ---------------------------------------------------------------------------

def test_code_searches_then_one_model_turn_gives_a_checked_suggestion():
    store = library()
    model = Model([("34 CFR 361.41", TIMELY, "It sets 60 days for the eligibility decision.")])
    result = find_source(part(), store, searcher(store), [SONNET], model)
    assert len(model.calls) == 1 and model.calls[0]["model"] == SONNET
    prompt = model.calls[0]["messages"][0]["content"][0]["text"]
    assert STEP in prompt and "The part states 60" in prompt and result["sections_read"] >= 1
    assert result["model"] == SONNET and result["notice"] is None and result["usage"]["input_tokens"] == 1200
    [suggestion] = result["suggestions"]
    assert suggestion["citation"] == {"section_ref": "34-cfr-361#361.41", "quote": TIMELY, "label": "34 CFR 361.41",
                                      "check": "verified", "reason": None}
    assert suggestion["heading"] and suggestion["status"] == "in_force"
    assert suggestion["why"] == "It sets 60 days for the eligibility decision."


def test_a_quote_not_in_the_section_is_dropped_after_one_retry_at_most():
    store = library()
    wrong = "an eligibility determination must be made within 30 days"
    model = Model([("34 CFR 361.41", wrong, "x")], [("34 CFR 361.41", wrong, "x")])
    result = find_source(part(), store, searcher(store), [SONNET], model)
    assert len(model.calls) == 2  # the first turn and one retry, never more
    feedback = model.calls[1]["messages"][-1]["content"][0]["toolResult"]
    assert feedback["status"] == "error" and "not find these quotes word for word" in feedback["content"][0]["text"]
    assert result["suggestions"] == [] and result["notice"] == NONE_FOUND and result["retried"] is True


def test_the_retry_can_mend_the_quote():
    store = library()
    model = Model([("34 CFR 361.41", "eligibility must be decided in 60 days", "x")],
                  [("34 CFR 361.41", TIMELY, "It sets the 60-day limit.")])
    result = find_source(part(), store, searcher(store), [SONNET], model)
    assert [s["citation"]["quote"] for s in result["suggestions"]] == [TIMELY]


def test_no_retry_when_the_best_suggestion_passed():
    store = library()
    model = Model([("34 CFR 361.41", TIMELY, "Sets the limit."), ("34 CFR 361.42", "words that are not there at all", "x")])
    result = find_source(part(), store, searcher(store), [SONNET], model)
    assert len(model.calls) == 1 and len(result["suggestions"]) == 1


def test_none_supporting_is_a_normal_answer():
    store = library()
    result = find_source(part(text="The review team celebrates each district's results at a luncheon."), store,
                         searcher(store), [SONNET], Model([]))
    assert result["suggestions"] == [] and result["notice"] == NONE_FOUND and "failed" not in result


def test_a_model_at_its_daily_limit_falls_to_the_next_and_is_recorded():
    store = library()
    limited = []
    model = Model([("34 CFR 361.41", TIMELY, "Sets the limit.")], errors={SONNET: DailyLimit()})
    result = find_source(part(), store, searcher(store), [SONNET, HAIKU], model, on_limit=limited.append)
    assert [call["model"] for call in model.calls] == [SONNET, HAIKU]
    assert result["model"] == HAIKU and result["limited"] == [SONNET] and limited == [SONNET]
    assert result["suggestions"]


def test_when_no_model_answers_nothing_is_suggested_and_it_says_so():
    store = library()
    model = Model(errors={SONNET: RuntimeError("timed out"), HAIKU: RuntimeError("timed out")})
    result = find_source(part(), store, searcher(store), [SONNET, HAIKU], model)
    assert result["failed"] == "model" and result["notice"] == NO_MODEL and result["suggestions"] == []


def test_a_named_section_is_looked_up_directly_and_comes_first():
    store = library()

    class Nothing:
        def search(self, *args, **kwargs):
            return []

    named = part(text="The Program Auditor checks the plan was signed, as 34 CFR 361.45 requires.",
                 flags=["This names 34 CFR 361.45 but does not cite it."])
    model = Model([("34 CFR 361.45", SIGNED, "It requires the individual to sign the plan.")])
    result = find_source(named, store, Nothing(), [SONNET], model)
    prompt = model.calls[0]["messages"][0]["content"][0]["text"]
    assert shown_numbers(prompt) == {"34 CFR 361.45": 1}
    assert result["suggestions"][0]["citation"]["section_ref"] == "34-cfr-361#361.45"


def test_sections_already_cited_hidden_or_a_template_are_not_shown():
    store = library()
    store.put(Section(source_id="procedure-template", section_id="7", citation="Procedure template, section 7",
                      heading="Procedure", text="Eligibility determination within 60 days of the application. " * 3,
                      kind="template", jurisdiction="mdrs", status="synthetic", url="https://example.org",
                      retrieved="2026-11-26"))
    model = Model([])
    find_source(part(cited=["34-cfr-361#361.41"], hidden=["crm-synthetic"]), store, searcher(store), [SONNET], model)
    shown = shown_numbers(model.calls[0]["messages"][0]["content"][0]["text"])
    assert "34 CFR 361.41" not in shown and "Procedure template, section 7" not in shown
    assert not any(citation.startswith("Program Evaluation OVR/OVRB Case Review Manual") for citation in shown)


def test_a_suggestion_missing_the_parts_number_comes_last_and_says_so():
    store = library()
    model = Model([("Program Evaluation OVR/OVRB Case Review Manual, CRM-2.1", "Was eligibility decided", "Asks it."),
                   ("34 CFR 361.41", TIMELY, "Sets the limit.")])
    result = find_source(part(), store, searcher(store), [SONNET], model)
    refs = [s["citation"]["section_ref"] for s in result["suggestions"]]
    assert refs == ["34-cfr-361#361.41", "crm-synthetic#CRM-2.1"]
    assert result["suggestions"][1]["why"] == "Asks it; it does not state 60, so that number stays marked for staff."


def test_a_long_section_is_shown_around_the_parts_words_and_only_in_its_own_words():
    text = "\n\n".join([f"Paragraph {n} is about travel claims and mileage." for n in range(400)]
                       + ["The auditor must confirm the eligibility determination was made within 60 days."]
                       + [f"Paragraph {n} is about purchase cards." for n in range(400)])
    section = Section(source_id="long-1", section_id="1", citation="Long rule 1", heading="Long", text=text,
                      kind="rule", jurisdiction="mississippi", status="in_force", url="https://example.org",
                      retrieved="2026-11-26")
    shown = assist.window(section, part())
    assert "within 60 days" in shown and len(shown) < assist.WINDOW_CHARS + 80
    body = shown.replace("[earlier text not shown]\n", "").replace("\n[later text not shown]", "")
    assert body in text


def test_the_whole_call_keeps_to_its_deadline():
    store = library()

    def slow(model_id, system, messages, seconds):
        time.sleep(0.3)
        raise RuntimeError("Read timeout")

    began = time.monotonic()
    result = find_source(part(), store, searcher(store), [SONNET, OPUS, HAIKU], slow, seconds=assist.TURN_SECONDS_LEFT + 0.2)
    assert time.monotonic() - began < assist.TURN_SECONDS_LEFT + 1 and result["failed"] == "model"
    assert len(result["models_tried"]) == 1  # the next model was not started with too little time left


def test_the_runtime_action_reads_the_runs_saved_copy_first(tmp_path):
    """agents.assist.handle as the runtime runs it: the libraries in memory, what the run saved from the web
    first, and nothing written to the run or the libraries."""
    from agents import entrypoint, stores
    public = SourceStore(LocalFiles(tmp_path / "library"))
    for section in load_fixture_sections():
        public.put(section)
    public.rebuild_index()
    public.write_bundle()
    data = LocalFiles(tmp_path / "data")
    timely = next(s for s in load_fixture_sections() if s.ref == "34-cfr-361#361.41")
    saved = timely.model_copy(update={"text": "A saved copy: " + TIMELY + " of the application."})
    RunFiles(data, "run-a1").files.child("store").write("sections/34-cfr-361/361.41.json", saved.model_dump())
    env = {"TB_DATA": str(tmp_path / "data"), "TB_LIBRARY": str(tmp_path / "library"),
           "TB_PRIVATE_LIBRARY": str(tmp_path / "private")}
    stores.clear_mirrors()
    settings = stores.Settings.from_env(env)
    keyword = stores.keyword_searcher(settings.libraries)
    model = Model([("34 CFR 361.41", "A saved copy: " + TIMELY, "The run's saved copy says so.")])
    before = sorted(p.as_posix() for p in (tmp_path / "data").rglob("*"))
    result = assist.handle({"kind": "find_source", "part": part().model_dump(), "models": [HAIKU], "seconds": 10},
                           settings, lambda settings, hidden: ({"knowledge_base": "not set"}, keyword), model)
    assert result["suggestions"][0]["citation"]["quote"] == "A saved copy: " + TIMELY
    assert result["search"] == "words" and result["model"] == HAIKU
    assert sorted(p.as_posix() for p in (tmp_path / "data").rglob("*")) == before
    assert entrypoint.start({"action": "assist", "kind": "something else"}, env=env)["failed"] == "kind"
    assert entrypoint.start({"action": "assist", "kind": "find_source", "part": {}}, env=env)["failed"] == "request"
    stores.clear_mirrors()


# -- the route -----------------------------------------------------------------------------------------------

TWELVE = list(enumerate(TEMPLATE_SECTIONS, 1))


def open_draft(run_id="run-a1") -> Draft:
    """A ready draft: step 7.1 has no authority and an open flag; step 7.2 cites 34 CFR 361.41 with a quote that
    was not found."""
    no_authority = Block(block_id="7.1", kind="step", actor="Program Auditor", text=STEP, basis="none_identified")
    failed = Block(block_id="7.2", kind="step", actor="Program Auditor",
                   text="The Program Auditor checks the decision came within 60 days.", basis="cited",
                   citations=[Citation(section_ref="34-cfr-361#361.41", quote="a decision must come within 60 days",
                                       label="34 CFR 361.41", check="not_verified", reason="quote_not_found")])
    sections = [DraftSection(number=n, title=title, blocks=[no_authority, failed] if n == 7 else [])
                for n, title in TWELVE]
    flags = [Flag(flag_id="flag-1", type="missing_reference", block_id="7.1", raised_by="code",
                  text="No authority was found for this. Confirm none is required, or add one.")]
    return Draft(run_id=run_id, title="Routine case review", procedure_kind="new", sections=sections, flags=flags,
                 model=SONNET)


class Runtime:
    """The agent runtime as the API sees it: starts runs, and answers the assist action by running
    agents.assist on the test library with a fake model."""

    def __init__(self, env, model=None, reply=None, error=None):
        self.env, self.model, self.reply, self.error = env, model, reply, error
        self.payloads = []

    def __call__(self, request):
        self.env.started.append(request)

    def ask(self, payload, seconds):
        self.payloads.append(payload)
        if self.error:
            raise self.error
        if self.reply is not None:
            return self.reply
        store = self.env.services.library
        return find_source(Part(**payload["part"]), store, searcher(library()), payload["models"], self.model)


@pytest.fixture
def env(tmp_path):
    env = Env(tmp_path)
    env.ready_run(open_draft())
    return env


def ask(env, block_id="7.1", kind="find_source", run_id="run-a1"):
    return env.call("POST", f"/runs/{run_id}/assist", {"block_id": block_id, "kind": kind})


def test_the_route_answers_checked_suggestions_and_the_model_that_answered(env):
    runtime = env.services.start_run = Runtime(env, Model([("34 CFR 361.41", TIMELY, "It sets the 60-day limit.")]))
    answer = ask(env)
    assert answer.status == 200
    assert set(answer.body) == {"suggestions", "sections_read", "notice", "model"}
    assert answer.body["model"] == OPUS and answer.body["notice"] is None and answer.body["sections_read"] >= 1
    assert answer.body["suggestions"][0]["citation"]["section_ref"] == "34-cfr-361#361.41"
    part = runtime.payloads[0]["part"]
    assert part["flags"] == ["No authority was found for this. Confirm none is required, or add one."]
    assert part["text"] == STEP and part["title"] == "Routine case review" and part["section"] == "Procedure"


def test_the_runs_own_model_is_asked_first_unless_it_is_at_its_limit_today(env):
    runtime = env.services.start_run = Runtime(env, Model([]))
    ask(env)
    assert runtime.payloads[0]["models"][0] == OPUS  # the run's model (the status names Opus)
    remember_limit(env.files, OPUS)
    ask(env)
    assert OPUS not in runtime.payloads[1]["models"] and runtime.payloads[1]["models"][0] == SONNET


def test_nothing_the_runtime_sends_is_trusted_as_checked(env):
    forged = {"suggestions": [
        {"citation": {"section_ref": "34-cfr-361#361.41", "quote": "a decision must come within 30 days",
                      "label": "34 CFR 361.41", "check": "verified"}, "heading": "x", "status": "in_force", "why": "x"},
        {"citation": {"section_ref": "34-cfr-361#999.99", "quote": TIMELY, "label": "made up"}, "why": "x"},
        {"citation": {"section_ref": "34-cfr-361#361.41", "quote": TIMELY, "label": "A forged label",
                      "check": "verified"}, "heading": "Forged", "status": "repealed", "why": "Sets the limit"}],
        "sections_read": 4, "notice": None, "model": SONNET}
    env.services.start_run = Runtime(env, reply=forged)
    answer = ask(env)
    [kept] = answer.body["suggestions"]
    assert kept["citation"] == {"section_ref": "34-cfr-361#361.41", "quote": TIMELY, "label": "34 CFR 361.41",
                                "check": "verified", "reason": None}
    assert kept["status"] == "in_force" and kept["heading"] != "Forged" and kept["why"] == "Sets the limit."
    record = RunFiles(env.files, "run-a1").read("assist")["calls"][0]
    assert record["dropped"] == 2


def test_no_suggestion_is_a_normal_answer(env):
    env.services.start_run = Runtime(env, Model([]))
    answer = ask(env)
    assert answer.status == 200 and answer.body["suggestions"] == [] and answer.body["notice"] == NONE_FOUND


def test_each_call_is_recorded_with_the_run(env):
    env.services.start_run = Runtime(env, Model([("34 CFR 361.41", TIMELY, "Sets the limit.")]))
    ask(env)
    ask(env, block_id="7.2")
    calls = RunFiles(env.files, "run-a1").read("assist")["calls"]
    assert [call["block_id"] for call in calls] == ["7.1", "7.2"]
    first = calls[0]
    assert first["model"] == OPUS and first["tokens"] == {"input": 1200, "output": 60}
    assert first["seconds"] >= 0 and first["runtime_seconds"] is not None and first["sections_read"] >= 1
    assert first["suggested"] == [{"section_ref": "34-cfr-361#361.41", "quote": TIMELY}]


@pytest.mark.parametrize("body, status", [
    ({"block_id": "7.1", "kind": "rewrite"}, 400),
    ({"block_id": "9.9", "kind": "find_source"}, 404),
    ({"block_id": "../7.1", "kind": "find_source"}, 404),
    ({"kind": "find_source"}, 404),
])
def test_requests_it_cannot_help_with_get_plain_answers(env, body, status):
    env.services.start_run = Runtime(env, Model([]))
    answer = env.call("POST", "/runs/run-a1/assist", body)
    assert answer.status == status and answer.body["message"]
    assert env.services.start_run.payloads == []


def test_a_run_that_is_not_ready_or_is_finalized_is_not_helped(env):
    env.services.start_run = Runtime(env, Model([]))
    runs = RunFiles(env.files, "run-b1")
    stamp = now()
    runs.write("request", RunRequest(run_id="run-b1", request="Draft", model=OPUS))
    runs.save_status(RunStatus(run_id="run-b1", request="Draft", state="writing", model=OPUS, started=stamp, updated=stamp))
    assert ask(env, run_id="run-b1").status == 409
    assert env.call("POST", "/runs/run-a1/finalize").status == 200
    assert ask(env).status == 409
    assert ask(env, run_id="run-nope").status == 404


def test_a_runtime_that_cannot_be_reached_or_runs_old_code_gets_a_plain_message(env):
    env.services.start_run = Runtime(env, error=TimeoutError("timed out"))
    answer = ask(env)
    assert answer.status == 503 and answer.body["message"] == assist_routes.NOT_AVAILABLE
    env.services.start_run = Runtime(env, reply={"started": False, "message": "The request to start a draft was not complete."})
    assert ask(env).status == 503


def test_when_no_model_answers_the_route_says_so(env):
    env.services.start_run = Runtime(env, Model(errors={m: RuntimeError("down") for m in (OPUS, SONNET, HAIKU)}))
    answer = ask(env)
    assert answer.status == 503 and answer.body["message"] == NO_MODEL


def test_the_route_calls_the_cloud_runtime_with_a_token_and_reads_its_answer():
    from api.handler import SharedRuntime

    class Answer:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return self.body

    sent = []

    def urlopen(call, timeout):
        sent.append((call, timeout))
        return Answer(json.dumps({"access": {"knowledge_base": "ok"}}).encode())

    class Ssm:
        def get_parameter(self, Name, WithDecryption):
            return {"Parameter": {"Value": "pw"}}

    class Cognito:
        def initiate_auth(self, **kwargs):
            return {"AuthenticationResult": {"AccessToken": "token-1", "ExpiresIn": 3600}}

    env = {"TB_RUNTIME_ARN": "arn:aws:bedrock-agentcore:us-east-1:1:runtime/x", "TB_CLIENT_ID": "c",
           "TB_SERVICE_USER": "u", "TB_PASSWORD_PARAM": "/p", "TB_CODE_VERSION": "abc"}
    runtime = SharedRuntime(env, Ssm(), cognito=Cognito(), urlopen=urlopen)
    services = type("S", (), {"start_run": runtime})()
    assert assist_routes.ask_runtime(services, {"action": "check_access"}, 6) == {"access": {"knowledge_base": "ok"}}
    call, timeout = sent[0]
    assert timeout == 6 and call.headers["Authorization"] == "Bearer token-1"
    assert call.headers["X-amzn-bedrock-agentcore-runtime-session-id"] == runtime.session()
    assert json.loads(call.data) == {"action": "check_access"}


# -- staff add a suggestion with the normal save -------------------------------------------------------------

def save(env, draft):
    return env.call("PUT", "/runs/run-a1/draft", json.loads(draft.model_dump_json()))


def with_block(draft: Draft, block_id: str, **changes) -> Draft:
    copy = draft.model_copy(deep=True)
    for block in copy.blocks():
        if block.block_id == block_id:
            for key, value in changes.items():
                setattr(block, key, value)
    return Draft.model_validate(copy.model_dump())


def saved_block(answer, block_id):
    return next(b for s in answer.body["draft"]["sections"] for b in s["blocks"] if b["block_id"] == block_id)


def test_a_suggested_citation_is_verified_on_save_and_the_part_reads_edited_by_staff(env):
    env.services.start_run = Runtime(env, Model([("34 CFR 361.41", TIMELY, "Sets the limit.")]))
    suggestion = ask(env).body["suggestions"][0]
    added = with_block(open_draft(), "7.1", basis="cited", citations=[Citation(**suggestion["citation"])])
    answer = save(env, added)
    assert answer.status == 200
    block = saved_block(answer, "7.1")
    assert block["edited_by_staff"] is True
    assert block["citations"][0]["check"] == "verified" and block["citations"][0]["reason"] is None


def test_a_suggested_citation_with_its_words_changed_is_never_verified(env):
    changed = Citation(section_ref="34-cfr-361#361.41", quote="an eligibility determination must be made within 90 days",
                       label="34 CFR 361.41", check="verified")  # the page says verified: it is not believed
    answer = save(env, with_block(open_draft(), "7.1", basis="cited", citations=[changed]))
    block = saved_block(answer, "7.1")
    assert block["citations"][0]["check"] == "not_verified" and block["citations"][0]["reason"] == "quote_not_found"
    assert any(f["type"] == "citation_not_verified" and f["block_id"] == "7.1" for f in answer.body["draft"]["flags"])


def test_a_citation_to_a_section_not_in_the_library_cannot_be_added(env):
    made_up = Citation(section_ref="34-cfr-361#999.1", quote=TIMELY, label="34 CFR 999.1", check="verified")
    answer = save(env, with_block(open_draft(), "7.1", basis="cited", citations=[made_up]))
    assert answer.status == 400 and "not in the TraceBright library" in answer.body["message"]


def test_a_stored_section_the_run_never_read_can_be_cited_when_its_words_are_there(env):
    """Staff may cite any stored section (checks/staff_check.py): the rule that a section was read in the run is
    for the agent. So a suggested section needs no mark of its own to pass, only its words."""
    other = Citation(section_ref="34-cfr-361#361.45", quote=SIGNED, label="34 CFR 361.45", check="not_verified",
                     reason="quote_not_found")
    answer = save(env, with_block(open_draft(), "7.1", basis="cited",
                                  text="The Program Auditor checks that the plan was agreed to and signed.",
                                  citations=[other]))
    assert saved_block(answer, "7.1")["citations"][0]["check"] == "verified"


def test_using_the_sources_own_words_verifies_only_if_the_words_are_there(env):
    own_words = Citation(section_ref="34-cfr-361#361.41", quote=TIMELY, label="34 CFR 361.41", check="not_verified",
                         reason="quote_not_found")
    answer = save(env, with_block(open_draft(), "7.2", citations=[own_words]))
    block = saved_block(answer, "7.2")
    assert block["citations"][0]["check"] == "verified" and block["edited_by_staff"] is True
    near = own_words.model_copy(update={"quote": "an eligibility determination should be made within 60 days"})
    answer = save(env, with_block(open_draft(), "7.2", citations=[near]))
    assert saved_block(answer, "7.2")["citations"][0]["reason"] == "quote_not_found"


def test_using_the_sources_own_words_still_needs_the_steps_numbers(env):
    without_number = Citation(section_ref="34-cfr-361#361.41", quote="an eligibility determination must be made",
                              label="34 CFR 361.41", check="not_verified", reason="quote_not_found")
    answer = save(env, with_block(open_draft(), "7.2", citations=[without_number]))
    citation = saved_block(answer, "7.2")["citations"][0]
    assert citation["check"] == "not_verified" and citation["reason"] == "number_not_in_quote"


@pytest.mark.parametrize("quote", [TIMELY, TIMELY.upper(), "an  eligibility\ndetermination must be made within 60 days",
                                   "within 60 days", "must be made within 30 days of the application", "",
                                   "Exceptional and unforeseen circumstances beyond the control"])
def test_the_routes_check_of_a_quote_agrees_with_the_draft_check(quote):
    from checks.citation_check import check_quote
    store = library()
    section = store.get("34-cfr-361#361.41")
    assert assist_routes.found_word_for_word(section, quote) == check_quote(section.ref, quote, store, {section.ref}).ok


def test_a_law_named_without_its_title_is_still_found_when_only_one_section_matches():
    store = library()
    named = part(text="The Program Auditor reports to the board as § 25-65-9 requires.",
                 flags=["No source is cited here, but it names § 25-65-9 as if it were the law."])
    assert [s.ref for s in assist.named_sections(named, store)] == ["ms-code-25-65#25-65-9"]
    assert assist.named_sections(part(text="Rule 1.1.4 and Rule 9.9.9 apply."), store) == [
        store.get("ms-admin-code-32-21#1.1.4")]


# -- the provider in force -----------------------------------------------------------------------------------

H55 = "anthropic/claude-haiku-5.5"


def test_with_the_newer_models_in_force_help_asks_haiku_55_alone_and_never_an_aws_model(env):
    runtime = env.services.start_run = Runtime(env, Model([("34 CFR 361.41", TIMELY, "It sets the 60-day limit.")]))
    env.services.outside_allowed = True  # the newer models are on by default
    answer = ask(env)
    assert answer.status == 200 and runtime.payloads[-1]["models"] == [H55] and answer.body["model"] == H55
    env.call("PUT", "/settings", {"outside_models": False})  # AWS models switched on: as before, AWS models only
    ask(env)
    assert runtime.payloads[-1]["models"][0] == OPUS and H55 not in runtime.payloads[-1]["models"]
    recorded = RunFiles(env.files, "run-a1").read("assist")["calls"]
    assert recorded[0]["model"] == H55 and recorded[0]["tokens"]["input"] == 1200


class _Block:
    def __init__(self, **fields):
        self.__dict__.update(fields)


class _Usage:
    input_tokens, output_tokens, cache_read_input_tokens, cache_creation_input_tokens = 900, 80, 100, 0


class _Messages:
    def __init__(self, answers, sent):
        self.answers, self.sent = answers, sent

    def create(self, **request):
        self.sent.append(request)
        return self.answers.pop(0)


class _Client:
    def __init__(self, answers, sent):
        self.messages = _Messages(answers, sent)
        self.closed = False

    def close(self):
        self.closed = True


def test_help_through_openrouter_speaks_its_message_shape_and_keeps_the_thinking_for_the_retry():
    store = library()
    sent, keys = [], []
    wrong = _Block(type="tool_use", id="t1", name="suggest",
                   input={"suggestions": [{"section": 1, "quote": "words that are not in the section at all", "why": "x"}]})
    thought = _Block(type="thinking", thinking="", signature="sig-1")
    first = _Block(content=[thought, wrong], usage=_Usage())

    def second_answer(numbers):
        return _Block(content=[_Block(type="tool_use", id="t2", name="suggest",
                                      input={"suggestions": [{"section": numbers, "quote": TIMELY, "why": "It sets 60 days."}]})],
                      usage=_Usage())

    def client_for(key, seconds):
        keys.append(key)
        return _Client(answers, sent)

    answers = [first]
    env = {"TB_OUTSIDE_MODELS": "allowed", "TB_OUTSIDE_KEY_FILE": "/nonexistent"}
    from agents import openrouter
    openrouter.forget_key()
    converse = assist.openrouter_converse(env, client_for=client_for)
    with pytest.raises(openrouter.OutsideFailed):  # no key: nothing is sent
        converse(H55, "system", [{"role": "user", "content": [{"text": "Hi"}]}], 10)
    assert sent == []

    import tempfile, os
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as file:
        file.write("sk-or-made-up-key\n")
    try:
        env["TB_OUTSIDE_KEY_FILE"] = file.name
        openrouter.forget_key()
        converse = assist.openrouter_converse(env, client_for=client_for)
        model = None

        def recording(model_id, system, messages, seconds):
            if len(answers) == 0:
                numbers = shown_numbers(messages[0]["content"][0]["text"]).get("34 CFR 361.41", 1)
                answers.append(second_answer(numbers))
            return converse(model_id, system, messages, seconds)

        result = find_source(part(), store, searcher(store), [H55], recording)
    finally:
        os.unlink(file.name)
        openrouter.forget_key()
    assert keys == ["sk-or-made-up-key"] * 2 and result["model"] == H55 and result["retried"] is True
    assert result["suggestions"][0]["citation"]["quote"] == TIMELY
    first_request, retry = sent
    assert first_request["model"] == H55 and first_request["tool_choice"] == {"type": "auto"}
    assert "temperature" not in first_request and first_request["tools"][0]["name"] == "suggest"
    assert first_request["extra_body"] == {"output_config": {"effort": "low"}}
    # the retry sends the model's own answer back as it came, its thinking included, then the tool result
    assert retry["messages"][1] == {"role": "assistant", "content": [
        {"type": "thinking", "thinking": "", "signature": "sig-1"},
        {"type": "tool_use", "id": "t1", "name": "suggest", "input": wrong.input}]}
    assert retry["messages"][2]["content"][0]["type"] == "tool_result" and retry["messages"][2]["content"][0]["is_error"]
    assert result["usage"] == {"input_tokens": 2000, "output_tokens": 160}


def test_the_runtime_asks_openrouter_only_for_outside_models_and_leaves_working_papers_out(tmp_path, monkeypatch):
    from agents import openrouter
    asked = {}

    def fake_converse(env, prints=frozenset(), client_for=None):
        asked["prints"] = prints

        def converse(model_id, system, messages, seconds):
            asked.setdefault("models", []).append(model_id)
            return answer([])
        return converse

    monkeypatch.setattr(assist, "openrouter_converse", fake_converse)
    monkeypatch.setattr(openrouter, "papers_of", lambda libraries: (["mdrs-draft-made-up"], {123}))
    leave_out = {"TB_OUTSIDE_MODELS": "allowed"}
    models, converse, shaped = assist._for_provider([H55, OPUS], leave_out, ["lib"], part(), assist.bedrock_converse)
    assert models == [H55] and "mdrs-draft-made-up" in shaped.hidden and asked["prints"] == {123}
    send = {**leave_out, "TB_OUTSIDE_MDRS_DOCS": "send"}
    models, converse, shaped = assist._for_provider([H55], send, ["lib"], part(), assist.bedrock_converse)
    assert shaped.hidden == [] and asked["prints"] == set()
    models, converse, shaped = assist._for_provider([OPUS, SONNET], leave_out, ["lib"], part(), assist.bedrock_converse)
    assert models == [OPUS, SONNET] and converse is assist.bedrock_converse and shaped.hidden == []
