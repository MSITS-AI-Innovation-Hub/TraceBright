"""No hand-over (the deployment default): a failed model call is made once more on the same model, and then the
draft stops with a short reason; when the account itself is out it stops at once. No role ever moves to another
model, and a draft never moves between OpenRouter and AWS. Every model here is a script; all data is synthetic."""
import asyncio

import pytest
from strands.types.exceptions import ModelThrottledException

from agents import openrouter, pipeline, runner
from agents.ladder import THROTTLE_TRIES, DraftStopped, Ladder, Stop, Switching, account_out, with_fallback
from agents.scripted_model import ScriptedModel, for_groups
from core import modes
from core.errors import message_for
from core.files import LocalFiles
from core.limits import limited_now
from core.runs import RunFiles, RunRequest
from core.settings import hand_over
from core.sources import SourceStore
from tests.fakeweb import load_fixture_sections
from tests.test_pipeline import lead_turns, researcher_turns, writer_turn

O45, S45, H45 = modes.OPUS_45, modes.SONNET_45, modes.HAIKU_45
S55, H55 = modes.SONNET_55, modes.HAIKU_55
DAILY = ModelThrottledException("Too many tokens per day, please wait before trying again.")
HELLO = [{"role": "user", "content": [{"text": "Hello"}]}]


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(runner, "MODEL_RETRY_PAUSE", 0)


def credit_out() -> openrouter.OutsideFailed:
    failed = openrouter.OutsideFailed("Error code: 402 - Insufficient credits")
    failed.account = "credit_out"
    return failed


def call(switching: Switching):
    async def go():
        return [event async for event in switching.stream(HELLO)]
    return asyncio.run(go())


# ---- the setting -----------------------------------------------------------------------------------------------

def test_hand_over_is_off_unless_the_deployment_says_on():
    assert hand_over({}) is False and hand_over({"TB_HAND_OVER": "off"}) is False and hand_over({"TB_HAND_OVER": ""}) is False
    assert hand_over({"TB_HAND_OVER": "on"}) is True and hand_over({"TB_HAND_OVER": " ON "}) is True
    assert Ladder([H55]).hand_over is False and with_fallback([H55], lambda *a: None).ladder.hand_over is False


# ---- one agent's calls -----------------------------------------------------------------------------------------

def test_a_failed_call_is_made_once_more_on_the_same_model_and_then_the_draft_stops():
    ladder = Ladder([H55], wanted={"researcher": H55})
    made = []
    switching = Switching(ladder, lambda model_id: made.append(model_id) or ScriptedModel(
        [RuntimeError("502 Bad Gateway"), RuntimeError("502 Bad Gateway")], model_id=model_id), "researcher")
    with pytest.raises(RuntimeError, match="502"):  # the first failure goes back to the agent's own retry
        call(switching)
    assert ladder.stopped is None
    with pytest.raises(DraftStopped) as stopped:  # the second: the draft stops
        call(switching)
    assert stopped.value.stop == ladder.stopped == Stop("model_failed", H55)
    assert ladder.steps == [] and set(made) == {H55}  # no other model, ever
    # every later call of any agent of the draft is refused before it is sent
    other = ScriptedModel(["Done."], model_id=H55)
    with pytest.raises(DraftStopped):
        call(Switching(ladder, lambda model_id: other, "writer"))
    assert other.calls == 0
    assert message_for("model_failed", model="Haiku 5.5") == \
        "Haiku 5.5 did not answer, even on a second try. Try again in a few minutes."


def test_a_call_that_answers_between_two_failures_starts_the_count_again():
    ladder = Ladder([H55])
    model = ScriptedModel([RuntimeError("timed out"), "Done.", RuntimeError("timed out"), "Done."], model_id=H55)
    switching = Switching(ladder, lambda model_id: model, "writer")
    for _ in range(2):
        with pytest.raises(RuntimeError):
            call(switching)
        assert call(switching)
    assert ladder.stopped is None and ladder.wrote == [H55]


@pytest.mark.parametrize("error, code", [
    (DAILY, "daily_limit"),
    (credit_out(), "credit_out"),
    (openrouter.MdrsTextRefused("held"), "papers_held"),
])
def test_when_the_account_is_out_the_draft_stops_at_once_without_a_second_try(error, code):
    ladder = Ladder([O45, H55], wanted={"lead": O45, "researcher": H55})
    model = ScriptedModel([error, "Done."], model_id=O45)
    with pytest.raises(DraftStopped) as stopped:
        call(Switching(ladder, lambda model_id: model, "lead"))
    assert stopped.value.stop == Stop(code, O45) and model.calls == 1 and account_out(error) == code


def test_the_short_reasons_say_what_to_do():
    assert message_for("credit_out") == "OpenRouter credit has run out. Switch models in Settings."
    assert message_for("daily_limit") == "This model's daily limit is reached. Switch models in Settings."
    for code in ("credit_out", "daily_limit", "key_refused", "outside_closed", "papers_held", "model_failed"):
        assert len(message_for(code, model="Haiku 5.5")) <= 110


def test_a_call_the_service_asks_to_slow_down_for_is_waited_out_on_the_same_model():
    ladder = Ladder([S45])
    busy = ModelThrottledException("Too many requests, please wait before trying again.")
    model = ScriptedModel([busy] * (THROTTLE_TRIES - 1) + ["Done."], model_id=S45)
    switching = Switching(ladder, lambda model_id: model, "researcher")
    for _ in range(THROTTLE_TRIES - 1):
        with pytest.raises(ModelThrottledException):
            call(switching)
    assert call(switching) and ladder.stopped is None
    always = Switching(ladder, lambda model_id: ScriptedModel([busy] * 9, model_id=S45), "researcher")
    for _ in range(THROTTLE_TRIES - 1):
        with pytest.raises(ModelThrottledException):
            call(always)
    with pytest.raises(DraftStopped):
        call(always)
    assert ladder.stopped == Stop("model_failed", S45)


def test_a_model_refused_within_the_hour_is_still_tried_and_a_closed_one_stops_the_draft_before_it_starts():
    ladder = Ladder([S45], limited={S45, O45}, wanted={"lead": O45, "researcher": H45, "writer": S45})
    assert ladder.out == set() and ladder.stopped is None and ladder.model_for("lead") == O45
    closed = Ladder([H55], wanted={"lead": H55, "researcher": H55, "writer": H55}, closed={H55})
    assert closed.stopped == Stop("outside_closed", H55) and closed.steps == []


def test_the_agents_retry_makes_the_second_try_and_a_stopped_draft_is_not_retried():
    strategy = runner.RetryModelErrors()
    assert strategy.is_retryable(RuntimeError("502 Bad Gateway"))
    assert not strategy.is_retryable(DraftStopped(Stop("model_failed", H55)))
    wrapped = RuntimeError("the event loop failed")
    wrapped.__cause__ = DraftStopped(Stop("credit_out", H55))
    assert runner.ModelFailed("x", stop=runner.stopped_by(wrapped)).code == "credit_out"
    assert runner.ModelFailed("Too many tokens per day").code == "model_limit"  # with hand-over, as before


# ---- what OpenRouter says --------------------------------------------------------------------------------------

class _Answer:
    def __init__(self, headers):
        self.headers = headers


class _Refused(Exception):
    def __init__(self, status_code, body=None, headers=None, name="APIStatusError"):
        super().__init__(f"Error code: {status_code}")
        self.status_code, self.body, self.response = status_code, body, _Answer(headers or {})


@pytest.mark.parametrize("error, code", [
    (_Refused(402, {"error": {"message": "Insufficient credits"}}), "credit_out"),
    (_Refused(402, {"error": {"metadata": {"limit_source": "openrouter_in_flight_budget"}}}), None),  # held for calls in flight
    (_Refused(402, {"error": {"message": "Insufficient credits"}}, {"retry-after": "2"}), None),
    (_Refused(403, {"error": {"message": "Key limit exceeded. $15 of $15 used.", "metadata": {"limit_source": "openrouter_key_limit"}}}), "credit_out"),
    (_Refused(403, {"error": {"message": "Request flagged by moderation", "metadata": {"reasons": ["x"]}}}), None),
    (_Refused(401, {"error": {"message": "No auth credentials found"}}), "key_refused"),
    (_Refused(502, {"error": {"message": "Provider returned error"}}), None),
    (RuntimeError("connection reset"), None),
])
def test_openrouter_says_whether_the_account_is_out(error, code):
    assert openrouter.account_problem(error) == code


def test_a_sealed_model_marks_the_error_so_the_ladder_knows_the_account_is_out():
    class Inner(ScriptedModel):
        async def stream(self, *args, **kwargs):
            raise _Refused(402, {"error": {"message": "Insufficient credits, key sk-or-secret-123"}})
            yield  # pragma: no cover

    sealed = openrouter.Sealed(Inner([], model_id=H55), key="sk-or-secret-123")
    ladder = Ladder([H55])
    with pytest.raises(DraftStopped) as stopped:
        call(Switching(ladder, lambda model_id: sealed, "lead"))
    assert stopped.value.stop == Stop("credit_out", H55)
    assert "sk-or-secret-123" not in str(stopped.value.__cause__)


# ---- whole drafts ----------------------------------------------------------------------------------------------

@pytest.fixture
def setup(tmp_path):
    store = SourceStore(LocalFiles(tmp_path / "library"))
    for section in load_fixture_sections():
        store.put(section)
    store.rebuild_index()
    return store, RunFiles(LocalFiles(tmp_path / "out"), "run-1")


def scripts(role, label):
    if role == "lead":
        return lead_turns()
    if role == "writer":
        return [for_groups(writer_turn())]
    return researcher_turns(label)


def draft_with(setup, wanted, down=lambda model_id, role, label: None, mode="professional"):
    """A whole draft on the default ladder. `down(model_id, role, label)` gives the errors a model answers with."""
    made = []

    def make(model_id, role, label):
        made.append((model_id, role))
        errors = down(model_id, role, label)
        return ScriptedModel(list(errors) if errors else scripts(role, label), model_id=model_id)

    models = with_fallback([wanted["writer"]], make, wanted=wanted)
    models.models = wanted
    store, runs = setup
    request = RunRequest(run_id="run-1", request="Draft a procedure for routine case reviews.", model=wanted["writer"],
                         setup=wanted, mode=mode)
    draft = pipeline.run_pipeline(request, store, runs, models, wanted["writer"])
    return draft, runs.status(), runs, made


AWS_PRO = {"lead": O45, "researcher": H45, "writer": S45}


def test_a_ready_draft_records_its_mode_and_the_short_names_of_the_models_that_answered(setup):
    draft, status, runs, made = draft_with(setup, AWS_PRO)
    assert status.state == "ready" and status.mode == "professional" == draft.mode
    assert status.model_names == draft.model_names == ["Sonnet 4.5", "Opus 4.5", "Haiku 4.5"]
    assert runs.read("draft")["model_names"] == ["Sonnet 4.5", "Opus 4.5", "Haiku 4.5"]
    assert {model for model, _ in made} == {O45, H45, S45} and not any("took over" in n.message for n in status.notices)


def test_a_writer_that_fails_twice_stops_the_draft_with_the_reason_and_no_other_model_is_used(setup):
    def down(model_id, role, label):
        return [RuntimeError("502 Bad Gateway")] * 2 if role == "writer" else None

    draft, status, runs, made = draft_with(setup, AWS_PRO, down)
    assert draft is None and status.state == "failed" and status.error.code == "model_failed"
    assert status.error.message == "Sonnet 4.5 did not answer, even on a second try. Try again in a few minutes."
    assert {model for model, _ in made} == {O45, H45, S45}  # the models asked for and none other
    assert runs.read("usage")["model_changes"] == [] and not any("took over" in n.message for n in status.notices)
    assert status.model_names == ["Opus 4.5", "Haiku 4.5"]  # when it ends: the models that really answered


def test_openrouter_credit_running_out_stops_the_draft_at_once(setup):
    calls = []

    def down(model_id, role, label):
        if role == "researcher":
            calls.append(label)
            return [credit_out()] * 3
        return None

    wanted = dict.fromkeys(("lead", "researcher", "writer"), H55)
    draft, status, runs, made = draft_with(setup, wanted, down)
    assert draft is None and status.state == "failed" and status.error.code == "credit_out"
    assert status.error.message == "OpenRouter credit has run out. Switch models in Settings."
    assert {model for model, _ in made} == {H55}  # never moved to AWS
    assert not any(isinstance(r.note, str) and "took over" in r.note for r in status.researchers)


def test_the_daily_limit_on_aws_stops_the_draft_at_once_and_is_written_down(setup):
    def down(model_id, role, label):
        return [DAILY] * 3 if model_id == O45 else None

    draft, status, runs, made = draft_with(setup, AWS_PRO, down)
    assert draft is None and status.state == "failed" and status.error.code == "daily_limit"
    assert status.error.message == "This model's daily limit is reached. Switch models in Settings."
    assert limited_now(runs.data) == {O45}  # so the check before a demo says so
    assert sum(1 for model, role in made if role == "lead") == 1 and {model for model, _ in made} <= {O45, H45, S45}


def test_with_hand_over_on_the_same_failure_hands_over_as_before(setup):
    store, runs = setup
    made = []

    def make(model_id, role, label):
        made.append(model_id)
        if model_id == S45 and role == "writer":
            return ScriptedModel([RuntimeError("502 Bad Gateway")] * 6, model_id=model_id)
        return ScriptedModel(scripts(role, label), model_id=model_id)

    models = with_fallback([S45, O45, H45], make, wanted=AWS_PRO, hand_over=True)
    models.models = AWS_PRO
    request = RunRequest(run_id="run-1", request="Draft a procedure for routine case reviews.", model=S45,
                         setup=AWS_PRO, mode="professional")
    draft = pipeline.run_pipeline(request, store, runs, models, S45)
    status = runs.status()
    assert status.state == "ready" and draft.model != S45
    assert any("finished this draft" in n.message for n in status.notices)
