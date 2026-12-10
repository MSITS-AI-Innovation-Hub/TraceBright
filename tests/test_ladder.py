"""With hand-over on (TB_HAND_OVER=on): a run carries on with the next model when its model is refused for the day or
stops answering. The deployment default is off (tests/test_no_hand_over.py)."""
import re

import pytest

from agents import pipeline, runner
from agents.ladder import Ladder, with_fallback
from agents.scripted_model import Call, ScriptedModel, for_groups
from core.files import LocalFiles
from core.limits import limited_now, remember_limit
from core.runs import RunFiles, RunRequest
from core.sources import SourceStore
from tests.fakeweb import load_fixture_sections
from tests.test_pipeline import ANGLES, lead_turns, researcher_turns, writer_turn

SONNET, OPUS, HAIKU = "us.anthropic.claude-sonnet-4-6", "us.anthropic.claude-opus-4-6-v1", "us.anthropic.claude-haiku-4-5-20251001-v1:0"
DAILY = RuntimeError("ThrottlingException: Too many tokens per day, please wait before trying again.")


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(runner, "MODEL_RETRY_PAUSE", 0)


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


def factory(order, down=lambda model_id, role, label: None, limited=()):
    """Models on a ladder. `down(model_id, role, label)` gives the error a model answers every call with."""
    made = []

    def make(model_id, role, label):
        made.append((model_id, role, label))
        error = down(model_id, role, label)
        return ScriptedModel([error] * 6 if error else scripts(role, label), model_id=model_id)

    result = with_fallback(order, make, set(limited), hand_over=True)
    result.made = made
    return result


def run(setup, models, model_id=SONNET):
    store, runs = setup
    request = RunRequest(run_id="run-1", request="Draft a procedure for routine case reviews.", model=model_id)
    return pipeline.run_pipeline(request, store, runs, models, model_id), runs


def test_a_model_refused_for_the_day_from_the_start_is_replaced_and_the_draft_names_the_one_that_wrote_it(setup):
    models = factory([SONNET, OPUS, HAIKU], lambda model_id, role, label: DAILY if model_id == SONNET else None)
    draft, runs = run(setup, models)
    status = runs.status()
    assert status.state == "ready" and status.error is None
    notices = [n.message for n in status.notices]
    assert notices.count("Claude Sonnet 4.6 reached this account's daily limit, so Claude Opus 4.6 finished this draft.") == 1
    assert draft.model == OPUS and draft.models == [OPUS] and status.model == OPUS and status.models == [OPUS]
    assert limited_now(runs.data) == {SONNET}
    assert runs.read("usage")["model_changes"] == [[SONNET, OPUS, "limit"]]
    assert draft.sections[6].blocks[0].citations[0].check == "verified"


def test_a_model_refused_in_the_middle_of_the_run_hands_over_and_both_models_are_recorded(setup):
    models = factory([SONNET, OPUS], lambda model_id, role, label: DAILY if (model_id, role) == (SONNET, "writer") else None)
    draft, runs = run(setup, models)
    status = runs.status()
    assert status.state == "ready" and len(runs.findings()) == 3
    assert draft.models == [SONNET, OPUS] and draft.model == OPUS and status.models == [SONNET, OPUS]
    assert sum("so Claude Opus 4.6 finished this draft" in n.message for n in status.notices) == 1
    assert any(a.kind == "notice" and "daily limit" in a.text for a in status.activity)
    assert {model for model, role, _ in models.made if role == "researcher"} == {SONNET}


def test_a_model_that_stops_answering_is_replaced_after_its_short_retries(setup):
    def down(model_id, role, label):
        return RuntimeError("connection reset") if model_id == SONNET and label == "Manual" else None

    models = factory([SONNET, HAIKU], down)
    draft, runs = run(setup, models)
    status = runs.status()
    assert status.state == "ready" and [r.state for r in status.researchers] == ["done"] * 3
    assert "Claude Sonnet 4.6 stopped answering, so Claude Haiku 4.5 finished this draft." in [n.message for n in status.notices]
    assert limited_now(runs.data) == set()  # not a daily limit: the next run may start on Sonnet again
    assert set(draft.models) == {SONNET, HAIKU}


def test_only_when_no_model_answers_does_the_run_fail_with_the_plain_reason(setup):
    models = factory([SONNET, OPUS, HAIKU], lambda model_id, role, label: DAILY)
    draft, runs = run(setup, models)
    status = runs.status()
    assert draft is None and status.state == "failed" and status.error.code == "model_limit"
    assert "Claude Haiku 4.5 has reached this account's daily limit" in status.error.message
    assert limited_now(runs.data) == {SONNET, OPUS}  # the last one is recorded by the API when it reads the failure


def test_a_run_asked_for_a_model_refused_within_the_hour_starts_on_the_next_with_the_same_notice(setup):
    store, runs = setup
    remember_limit(runs.data, SONNET)
    models = factory([SONNET, OPUS], limited=limited_now(runs.data))
    draft, runs = run(setup, models)
    assert draft.model == OPUS and draft.models == [OPUS]
    assert [n.message for n in runs.status().notices][0] == \
        "Claude Sonnet 4.6 reached this account's daily limit, so Claude Opus 4.6 finished this draft."
    assert not [made for made in models.made if made[0] == SONNET]  # no call was spent on the refused model


def test_agents_share_the_ladder_so_one_step_serves_all_and_a_late_failure_does_not_step_twice():
    ladder = Ladder([SONNET, OPUS, HAIKU], hand_over=True)
    seen = []
    ladder.on_step = lambda *step: seen.append(step)
    assert ladder.step(SONNET, "limit") == OPUS
    assert ladder.step(SONNET, "limit") == OPUS  # another agent, still failing on the old model
    assert ladder.step(OPUS, "silent") == HAIKU and ladder.step(HAIKU, "limit") is None
    assert seen == [(SONNET, OPUS, "limit"), (OPUS, HAIKU, "silent")] and ladder.current == HAIKU
    assert Ladder([SONNET, OPUS], limited={SONNET, OPUS}, hand_over=True).current == OPUS  # the last one is always tried


def test_without_a_ladder_the_draft_names_the_one_model(setup):
    from tests.test_pipeline import Models
    draft, runs = run(setup, Models(lead_turns(), {a["name"]: researcher_turns(a["name"]) for a in ANGLES}, [writer_turn()]),
                      model_id="test-model")
    assert draft.model == "test-model" and draft.models == ["test-model"] and runs.status().models == ["test-model"]


def test_every_run_says_what_it_took_and_a_run_on_two_models_is_priced_at_each_ones_rate(setup):
    from core import prices
    models = factory([SONNET, OPUS], lambda model_id, role, label: DAILY if (model_id, role) == (SONNET, "writer") else None)
    draft, runs = run(setup, models)
    usage = runs.status().usage
    assert usage["cost_basis"] == "list prices" and usage["models"] == [SONNET, OPUS] and usage["assist_cost_usd"] == 0.0
    assert set(usage["by_role"]) == {"lead", "researcher", "writer"} and usage["seconds"] >= 0
    assert set(usage["tokens"]) == {"input", "output", "cache_read", "cache_write"}
    writer_tokens = {kind: usage["by_role"]["writer"][kind] for kind in prices.KINDS}
    assert usage["by_role"]["writer"]["cost_usd"] == round(prices.cost(writer_tokens, OPUS), 4)  # the writers ran on Opus
    lead_tokens = {kind: usage["by_role"]["lead"][kind] for kind in prices.KINDS}
    assert usage["by_role"]["lead"]["cost_usd"] == round(prices.cost(lead_tokens, SONNET), 4)
    assert usage["cost_usd"] == round(sum(row["cost_usd"] for row in usage["by_role"].values()), 4) > 0
    saved = runs.read("usage")
    assert saved["cost_usd"] == usage["cost_usd"] and saved["models"] == [SONNET, OPUS]
    assert {kind: saved["tokens"][kind] for kind in prices.KINDS} == usage["tokens"]


def test_a_model_without_a_listed_price_gives_no_cost_rather_than_a_wrong_one(setup):
    from tests.test_pipeline import Models
    draft, runs = run(setup, Models(lead_turns(), {a["name"]: researcher_turns(a["name"]) for a in ANGLES}, [writer_turn()]),
                      model_id="test-model")
    usage = runs.status().usage
    assert usage["cost_usd"] is None and usage["tokens"]["output"] > 0 and usage["models"] == ["test-model"]


def test_the_api_adds_what_help_on_a_run_has_cost_kept_apart_from_the_run(tmp_path):
    from core import prices
    from tests.test_api import Env
    env = Env(tmp_path)
    runs = env.ready_run()
    status = runs.status()
    status.usage = {"seconds": 82.0, "cost_usd": 1.4, "cost_basis": "list prices", "tokens": {}, "by_role": {},
                    "models": [SONNET], "assist_cost_usd": 0.0}
    runs.save_status(status)
    runs.write("assist", {"calls": [{"model": HAIKU, "tokens": {"input": 5000, "output": 200}},
                                    {"model": HAIKU, "tokens": {"input": 5000, "output": 200}}, {"model": None, "tokens": {}}]})
    shown = env.call("GET", "/runs/run-a1").body["status"]["usage"]
    assert shown["cost_usd"] == 1.4 and shown["assist_cost_usd"] == round(2 * prices.cost({"input": 5000, "output": 200}, HAIKU), 4)
    assert prices.cost({"input": 1_000_000}, SONNET) == 3.0 and prices.cost({"output": 1}, "unknown-model") is None


# a draft set up with a model for each role

def test_each_role_uses_the_model_it_was_asked_to_and_the_usage_says_which_really_answered(setup):
    made = []

    def make(model_id, role, label):
        made.append((role, model_id))
        return ScriptedModel(scripts(role, label), model_id=model_id)

    models = with_fallback([SONNET, OPUS, HAIKU], make, wanted={"lead": HAIKU, "researcher": HAIKU, "writer": OPUS}, hand_over=True)
    models.models = {"lead": HAIKU, "researcher": HAIKU, "writer": OPUS}
    store, runs = setup
    request = RunRequest(run_id="run-1", request="Draft a procedure for routine case reviews.", model=SONNET,
                         setup={"lead": HAIKU, "researcher": HAIKU, "writer": OPUS, "researcher_sections": 5})
    draft = pipeline.run_pipeline(request, store, runs, models, SONNET)
    status = runs.status()
    assert {model for role, model in made if role == "writer"} == {OPUS}
    assert {model for role, model in made if role in ("lead", "researcher")} == {HAIKU}
    assert draft.model == OPUS and status.model == OPUS and set(draft.models) == {HAIKU, OPUS}
    assert not any("daily limit" in n.message or "stopped answering" in n.message for n in status.notices)
    usage = status.usage
    assert usage["setup"] == {"lead": HAIKU, "researcher": HAIKU, "writer": OPUS, "researcher_sections": 5}
    assert usage["asked"] == {"lead": HAIKU, "researcher": HAIKU, "writer": OPUS}
    assert list(usage["by_role"]["writer"]["models"]) == [OPUS] and list(usage["by_role"]["researcher"]["models"]) == [HAIKU]
    from core import prices
    writer = usage["by_role"]["writer"]["models"][OPUS]
    assert writer["cost_usd"] == round(prices.cost(writer, OPUS), 4)
    assert writer["counted"] == writer["input"] + writer["cache_write"] + 5 * writer["output"]
    assert set(usage["counted"]) == {HAIKU, OPUS}
    assert usage["counted"][OPUS] == writer["counted"]
    assert usage["cost_usd"] == round(sum(row["cost_usd"] for row in usage["by_role"].values()), 4)
    assert runs.read("usage")["setup"] == usage["setup"] and runs.read("request")["setup"]["writer"] == OPUS


def test_a_role_whose_own_model_is_refused_moves_down_the_ladder_and_the_other_roles_stay(setup):
    def down(model_id, role, label):
        return DAILY if model_id == HAIKU else None

    made = []

    def make(model_id, role, label):
        made.append((role, model_id))
        error = down(model_id, role, label)
        return ScriptedModel([error] * 6 if error else scripts(role, label), model_id=model_id)

    models = with_fallback([SONNET, OPUS, HAIKU], make, wanted={"researcher": HAIKU, "writer": OPUS}, hand_over=True)
    models.models = {"lead": SONNET, "researcher": HAIKU, "writer": OPUS}
    store, runs = setup
    request = RunRequest(run_id="run-1", request="Draft a procedure for routine case reviews.", model=SONNET,
                         setup={"researcher": HAIKU, "writer": OPUS})
    draft = pipeline.run_pipeline(request, store, runs, models, SONNET)
    status = runs.status()
    assert status.state == "ready" and len(runs.findings()) == 3
    notices = [n.message for n in status.notices]
    assert notices.count("Claude Haiku 4.5 reached this account's daily limit, so Claude Sonnet 4.6 took over its part "
                         "of this draft.") == 1
    assert draft.model == OPUS and status.model == OPUS  # the writers were not touched
    researchers = status.usage["by_role"]["researcher"]["models"]
    assert list(researchers) == [SONNET] and status.usage["asked"]["researcher"] == HAIKU
    assert list(status.usage["by_role"]["writer"]["models"]) == [OPUS]
    assert runs.read("usage")["model_changes"] == [[HAIKU, SONNET, "limit"]]


def test_the_ladder_gives_each_role_its_model_and_one_refusal_serves_every_role_that_used_it():
    ladder = Ladder([SONNET, OPUS], wanted={"researcher": HAIKU, "writer": OPUS}, hand_over=True)
    assert (ladder.model_for("lead"), ladder.model_for("researcher"), ladder.model_for("writer")) == (SONNET, HAIKU, OPUS)
    assert ladder.model_ids == [SONNET, OPUS, HAIKU] and ladder.current == SONNET
    assert ladder.step(OPUS, "limit", "writer") == SONNET and ladder.model_for("writer") == SONNET
    assert ladder.model_for("researcher") == HAIKU
    assert ladder.step(SONNET, "silent", "lead") == HAIKU
    assert {ladder.model_for(role) for role in ("lead", "researcher", "writer")} == {HAIKU}
    assert ladder.step(HAIKU, "limit", "researcher") is None  # nothing is left: the call fails
    known = Ladder([SONNET, OPUS, HAIKU], limited={HAIKU}, wanted={"researcher": HAIKU}, hand_over=True)
    assert known.model_for("researcher") == SONNET and known.steps == [(HAIKU, SONNET, "limit")]
