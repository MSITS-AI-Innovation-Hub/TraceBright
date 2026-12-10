"""Modes, and drafts written by models outside the AWS account (through OpenRouter).

Every model here is a script and every document is made up. The "working paper" below is invented text that is
only marked as MDRS's own, to prove such a paper cannot reach a model outside AWS.
"""
import asyncio
import logging

import pytest

import agents.models
from agents import entrypoint, openrouter, pipeline, runner, stores
from agents.ladder import Ladder, Stop, with_fallback
from agents.scripted_model import Call, ScriptedModel, for_groups
from checks.citation_check import squeeze
from core import modes
from core.files import LocalFiles
from core.runs import RunFiles, RunRequest
from core.settings import MODELS, is_outside, label_of, provider_of
from core.sources import Section, SourceStore
from tests.fakeweb import load_fixture_sections
from tests.test_api import HAIKU, OPUS, SONNET, Env
from tests.test_pipeline import ANGLES, READS, lead_turns, researcher_turns, writer_turn

O55, S55, H55 = modes.OPUS_55, modes.SONNET_55, modes.HAIKU_55
O45, S45, H45 = modes.OPUS_45, modes.SONNET_45, modes.HAIKU_45
ALL_OK = lambda settings: {"knowledge_base": "not set", "web_search": "ok", "memory": "not set"}  # noqa: E731
SECRET = "sk-or-test-0123456789abcdef"  # made up

MARKER = "quillfeather tally"
PAPER = Section(
    source_id="mdrs-draft-made-up-review", section_id="W-1", citation="MDRS draft procedure (made up for this test), W-1",
    heading="Tally step",
    text=("W-1 Before the exit meeting the reviewer completes the " + MARKER + " for every sampled case file, signs "
          "the tally sheet in green ink, and hands the sheet to the unit supervisor, who counts the sampled files a "
          "second time and records the count in the unit's own ledger on the same day."),
    kind="practice", jurisdiction="mdrs", status="unknown", url="https://example.invalid/working-paper",
    retrieved="2026-11-20")
PUBLIC_PAPER = PAPER.model_copy(update={
    "source_id": "mdrs-outline-made-up", "section_id": "O-1", "citation": "MDRS outline (made up for this test), O-1",
    "kind": "manual",
    "text": "O-1 The director's outline asks each unit for a thistledown roster of open reviews every second Tuesday, "
            "kept beside the unit's calendar and shown to the director at the monthly meeting."})


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(runner, "MODEL_RETRY_PAUSE", 0)
    monkeypatch.setattr(entrypoint, "_started", set())
    monkeypatch.setattr(stores, "_searchers", {})
    openrouter.forget_key()
    openrouter.forget_papers()


@pytest.fixture
def libraries(tmp_path):
    """A public library (with one working paper that strayed into it) and MDRS's private one."""
    public, private = SourceStore(LocalFiles(tmp_path / "library")), SourceStore(LocalFiles(tmp_path / "private"))
    for section in load_fixture_sections():
        public.put(section)
    public.put(PUBLIC_PAPER)
    public.rebuild_index()
    private.put(PAPER)
    private.rebuild_index()
    private.write_bundle()
    return [str(tmp_path / "library"), str(tmp_path / "private")]


def scripts(role, label):
    if role == "lead":
        return lead_turns()
    if role == "writer":
        return [for_groups(writer_turn())]
    return researcher_turns(label) if label in READS else ["Done."]  # the warm-up call has nothing to read


class Recording(ScriptedModel):
    """A scripted model that keeps every word it was sent: system prompt, messages and tool answers."""

    def __init__(self, turns, sent, model_id):
        super().__init__(turns, model_id=model_id)
        self.sent = sent

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.sent.append(openrouter._text_of(messages, system_prompt, kwargs))
        async for event in super().stream(messages, tool_specs, system_prompt, **kwargs):
            yield event


# ---- the modes and the setting ---------------------------------------------------------------------------------

def test_without_outside_models_the_two_modes_are_on_aws_with_their_cost_and_one_use(tmp_path):
    env = Env(tmp_path)
    body = env.call("GET", "/modes").body
    assert [(m["id"], m["name"], m["line"], m["default"]) for m in body["modes"]] == [
        ("professional", "Professional", "Everyday use", True), ("expert", "Expert", "Complex procedures", False)]
    assert body["modes"][0]["setup"] == {"lead": O45, "researcher": H45, "writer": S45}
    assert body["modes"][1]["setup"] == {"lead": O45, "researcher": S45, "writer": O45}
    assert [m["about_cost_usd"] for m in body["modes"]] == [modes.MEASURED[(modes.AWS, "professional")]["about_cost_usd"], 1.50]
    for mode in body["modes"]:
        assert set(mode) == {"id", "name", "line", "default", "setup", "about_cost_usd", "about_seconds"}
        assert mode["about_cost_usd"] > 0 and mode["about_seconds"] > 0
    assert body["outside"] == {"allowed": False, "on": False, "provider": "OpenRouter", "note": body["outside"]["note"]}
    assert not any("4-6" in model for mode in body["modes"] for model in mode["setup"].values())


def test_the_newer_models_are_on_by_default_wherever_allowed_and_offer_the_same_two_modes(tmp_path):
    env = Env(tmp_path)
    env.services.outside_allowed = True
    assert env.call("GET", "/settings").body == {"outside_models": {"allowed": True, "on": True}}
    body = env.call("GET", "/modes").body
    assert body["outside"]["allowed"] is True and body["outside"]["on"] is True
    assert [(m["id"], m["name"], m["line"], m["default"], m["about_cost_usd"]) for m in body["modes"]] == [
        ("professional", "Professional", "Everyday use", True, 0.07), ("expert", "Expert", "Complex procedures", False, 0.53)]
    assert body["modes"][0]["setup"] == {"lead": H55, "researcher": H55, "writer": H55}
    assert body["modes"][1]["setup"] == {"lead": S55, "researcher": H55, "writer": S55}
    rows = env.call("GET", "/models").body
    outside = [m for m in rows if m["provider"] == "openrouter"]
    assert [m["model_id"] for m in outside] == [O55, S55, H55] and rows[0]["default"] and rows[0]["provider"] == "aws"
    assert all("OpenRouter" not in m["label"] for m in rows)  # the plain model name; the provider is its own field
    # switching AWS models on needs no confirmation, and nor does switching back
    assert env.call("PUT", "/settings", {"outside_models": False}).body["outside_models"] == {"allowed": True, "on": False}
    assert env.files.read("settings/app.json")["outside_models"] is False  # a stored choice wins over the default
    assert {m["provider"] for m in env.call("GET", "/models").body} == {"aws"}
    assert env.call("GET", "/modes").body["modes"][0]["setup"]["writer"] == S45
    assert env.call("PUT", "/settings", {"outside_models": True}).body["outside_models"]["on"] is True
    env.files.write("settings/app.json", {"outside_models": True, "changed": "2026-11-28T09:00:00+00:00"})  # stored today
    assert env.call("GET", "/settings").body["outside_models"]["on"] is True
    env.files.write("settings/app.json", {"changed": "2026-11-28T09:00:00+00:00"})  # nothing chosen: the default
    assert env.call("GET", "/settings").body["outside_models"]["on"] is True


def test_where_the_deployment_does_not_allow_outside_models_it_is_aws_only_with_nothing_to_switch(tmp_path):
    env = Env(tmp_path)
    assert env.call("GET", "/settings").body == {"outside_models": {"allowed": False, "on": False}}
    refused = env.call("PUT", "/settings", {"outside_models": True})
    assert refused.status == 409 and "cannot be switched on" in refused.body["message"]
    assert env.call("PUT", "/settings", {"outside_models": False}).body == {"outside_models": {"allowed": False, "on": False}}
    assert env.files.read("settings/app.json") is None  # nothing is kept where nothing can be chosen
    assert env.call("PUT", "/settings", {"outside_models": "yes"}).status == 400
    assert {m["provider"] for m in env.call("GET", "/models").body} == {"aws"}
    # a setting left on by an earlier deployment that allowed them changes nothing here
    env.files.write("settings/app.json", {"outside_models": True})
    assert env.call("GET", "/settings").body["outside_models"] == {"allowed": False, "on": False}
    assert env.call("POST", "/runs", {"request": "Draft it"}).status == 200 and env.started[-1].model == S45
    assert env.started[-1].mode == "professional"


def test_the_settings_note_is_one_short_line_by_the_deployments_rule(tmp_path):
    env = Env(tmp_path)
    env.services.outside_allowed = True
    note = env.call("GET", "/modes").body["outside"]["note"]
    assert "not sent" in note and "OpenRouter" in note and len(note) <= 120 and note.count(".") == 1
    env.services.outside_papers = "send"
    note = env.call("GET", "/modes").body["outside"]["note"]
    assert "not sent" not in note and len(note) <= 120 and note.count(".") == 1


def test_a_run_is_started_in_the_mode_asked_for_old_ids_are_mapped_and_a_model_named_by_hand_wins(tmp_path):
    env = Env(tmp_path)
    assert env.call("POST", "/runs", {"request": "Draft it", "mode": "expert"}).status == 200
    started = env.started[-1]
    assert started.mode == "expert" and started.setup.asked() == modes.setup_for("expert") and started.model == O45
    status = RunFiles(env.files, started.run_id).status()
    assert status.mode == "expert" and status.model == O45 and status.model_names == ["Opus 4.5", "Sonnet 4.5"]
    for old, new in (("quality", "expert"), ("balanced", "professional"), ("low_cost", "professional")):
        assert env.call("POST", "/runs", {"request": "Draft it", "mode": old}).status == 200
        assert env.started[-1].mode == new and env.started[-1].setup.asked() == modes.setup_for(new)
    assert env.call("POST", "/runs", {"request": "Draft it"}).status == 200 and env.started[-1].mode == "professional"
    assert env.call("POST", "/runs", {"request": "Draft it", "mode": "expert", "setup": {"writers": 4}}).status == 200
    assert env.started[-1].mode == "expert" and env.started[-1].setup.asked() == {**modes.setup_for("expert"), "writers": 4}
    bad = env.call("POST", "/runs", {"request": "Draft it", "mode": "fastest"})
    assert bad.status == 400 and "professional, expert" in bad.body["message"]
    # tests may still name a model, or a model for one role: that wins, and the draft claims no mode
    assert env.call("POST", "/runs", {"request": "Draft it", "mode": "expert", "model": SONNET}).status == 200
    assert env.started[-1].model == SONNET and env.started[-1].mode is None and env.started[-1].setup is None
    assert RunFiles(env.files, env.started[-1].run_id).status().model_names == ["Sonnet 4.6"]
    assert env.call("POST", "/runs", {"request": "Draft it", "mode": "expert", "setup": {"writer": HAIKU}}).status == 200
    assert env.started[-1].setup.asked() == {**modes.setup_for("expert"), "writer": HAIKU}
    assert env.started[-1].mode is None and env.started[-1].model == HAIKU


def test_with_the_newer_models_a_mode_uses_its_recipe_and_the_mode_is_always_recorded(tmp_path):
    env = Env(tmp_path)
    for body in ({"request": "Draft it", "model": H55}, {"request": "Draft it", "setup": {"writer": H55}}):
        refused = env.call("POST", "/runs", body)
        assert refused.status == 400 and "switched off" in refused.body["message"]
    env.services.outside_allowed = True
    env.call("PUT", "/settings", {"outside_models": False})
    assert env.call("POST", "/runs", {"request": "Draft it", "model": H55}).status == 400  # allowed, but AWS is in force
    env.call("PUT", "/settings", {"outside_models": True})
    assert env.call("POST", "/runs", {"request": "Draft it"}).status == 200
    started = env.started[-1]
    assert started.mode == "professional" and started.setup.asked() == modes.RECIPES["haiku-checked"]
    status = RunFiles(env.files, started.run_id).status()
    assert status.mode == "professional" and status.model_names == ["Haiku 5.5"]
    assert env.call("POST", "/runs", {"request": "Draft it", "mode": "expert"}).status == 200
    expert = env.started[-1]
    assert expert.mode == "expert" and expert.setup.asked() == modes.RECIPES["mix-sonnet-writes"] and expert.model == S55
    assert RunFiles(env.files, expert.run_id).status().model_names == ["Sonnet 5.5", "Haiku 5.5"]
    assert env.call("POST", "/runs", {"request": "Draft it", "mode": "quality"}).status == 200
    assert env.started[-1].mode == "expert"
    # a recipe by name, and effort for the outside models
    assert env.call("POST", "/runs", {"request": "Draft it", "recipe": "haiku-quick"}).status == 200
    quick = env.started[-1].setup
    assert quick.writer == H55 and quick.writer_effort == "low" and quick.editor is True and env.started[-1].mode is None
    assert env.call("POST", "/runs", {"request": "Draft it", "recipe": "haiku-plain"}).status == 200  # the setup it replaced
    assert env.started[-1].setup.editor is False and env.started[-1].setup.writer_effort is None
    # a stronger model may sit in the editor's seat alone
    stronger = {**modes.RECIPES["haiku-quick"], "editor_model": S55, "editor_effort": "medium"}
    assert env.call("POST", "/runs", {"request": "Draft it", "recipe": stronger}).status == 200
    assert env.started[-1].setup.editor_model == S55
    refused = env.call("POST", "/runs", {"request": "Draft it", "recipe": {"editor_model": S55}})
    assert refused.status == 400 and "editor_model needs the editor" in refused.body["message"]
    assert env.call("POST", "/runs", {"request": "Draft it", "setup": {"lead": H55, "researcher": H55, "writer": H55}}).status == 200
    assert env.started[-1].model == H55 and env.started[-1].mode is None
    assert env.call("POST", "/runs", {"request": "Draft it", "model": H55}).status == 200


def test_with_the_newer_models_in_force_a_draft_starts_though_no_aws_model_answers(tmp_path):
    env = Env(tmp_path)
    env.services.outside_allowed = True
    env.services.models.available = lambda max_age=None: []
    assert env.call("POST", "/runs", {"request": "Draft it"}).status == 200 and env.started[-1].model == H55
    env.call("PUT", "/settings", {"outside_models": False})
    assert env.call("POST", "/runs", {"request": "Draft it"}).status == 503


def test_the_modes_table_offers_two_modes_for_each_provider_and_takes_the_old_ids():
    for outside in (False, True):
        assert modes.offered(outside) == ["professional", "expert"]
        assert modes.mode_for(None, outside) == "professional" and modes.mode_for("fastest", outside) == "professional"
        assert modes.mode_for("quality", outside) == "expert" and modes.mode_for("low_cost", outside) == "professional"
        assert modes.mode_for("balanced", outside) == "professional"
        assert [(r["name"], r["line"], r["default"]) for r in modes.listing(outside)] == [
            ("Professional", "Everyday use", True), ("Expert", "Complex procedures", False)]
    assert modes.known("quality") and modes.known("expert") and not modes.known("Expert") and not modes.known(None)
    assert modes.recipe_for("professional", outside=True)["claim_check"] is True
    assert modes.recipe_for("expert", outside=True)["editor_model"] == S55
    assert modes.recipe_for("expert") == {"lead": O45, "researcher": S45, "writer": O45}  # AWS takes no effort setting
    assert modes.aws_setup("low_cost") == {"lead": O45, "researcher": H45, "writer": S45}
    # no Opus-writing or split-writing mode is offered; the candidates stay as named recipes
    offered = [m for outside in (False, True) for r in modes.listing(outside) for m in r["setup"].values()]
    assert O55 not in offered and {"mix-opus-writes", "mix-split"} <= set(modes.RECIPES)
    assert modes.mode_name("expert") == "Expert" and modes.mode_name("quality") is None and modes.mode_name(None) is None


def test_model_names_are_short_the_writers_first_then_lead_researcher_and_editor_each_once():
    assert modes.model_names({"lead": S55, "researcher": H55, "writer": S55, "editor": S55}) == ["Sonnet 5.5", "Haiku 5.5"]
    assert modes.model_names({"researcher": H45, "lead": O45, "writer": S45}) == ["Sonnet 4.5", "Opus 4.5", "Haiku 4.5"]
    assert modes.model_names({"writer:7": O55, "writer": S55, "editor": H55, "lead": [S55, O45]}) == [
        "Sonnet 5.5", "Opus 5.5", "Opus 4.5", "Haiku 5.5"]
    assert modes.model_names({}) == [] and modes.model_names({"writer": None}) == []
    assert modes.asked_names(modes.recipe_for("expert", outside=True), None) == ["Sonnet 5.5", "Haiku 5.5"]
    assert modes.asked_names(modes.recipe_for("professional"), O45) == ["Sonnet 4.5", "Opus 4.5", "Haiku 4.5"]
    assert modes.asked_names(None, SONNET) == ["Sonnet 4.6"]
    # older records: from the usage by role when it was kept, else the writer's model and then the others
    usage = {"by_role": {"lead": {"models": {O45: {}}}, "writer": {"models": {S45: {}}}, "researcher": {"models": {H45: {}}}}}
    assert modes.recorded_names(S45, [O45, H45, S45], usage) == ["Sonnet 4.5", "Opus 4.5", "Haiku 4.5"]
    assert modes.recorded_names(O45, [S45, O45]) == ["Opus 4.5", "Sonnet 4.5"]
    assert modes.recorded_names(None, []) == []
    assert all(not name.startswith("Claude") for name in modes.model_names({"writer": [m.model_id for m in MODELS]}))


def test_every_outside_model_has_a_price_a_plain_name_and_ranks_after_every_aws_model():
    from core import prices
    outside = [m for m in MODELS if m.provider != "aws"]
    assert {m.model_id for m in outside} == {O55, S55, H55}
    for model in outside:
        assert model.model_id in prices.PRICES and provider_of(model.model_id) == "openrouter"
        assert label_of(model.model_id).startswith("Claude ") and "OpenRouter" not in model.label
        assert model.rank > max(m.rank for m in MODELS if m.provider == "aws")
    assert provider_of(O45) == "aws" and provider_of("something-else") == "aws"


# ---- the ladder, with hand-over on (TB_HAND_OVER=on; off by default: tests/test_no_hand_over.py) ----------------

def test_a_role_moves_to_the_model_named_after_its_own_and_never_falls_back_on_an_outside_model():
    ladder = Ladder([H55, O45, S45, H45], wanted={"lead": O55, "researcher": H55, "writer": S55},
                    after=modes.aws_setup("low_cost"), hand_over=True)
    assert ladder.model_for("researcher") == H55 and ladder.model_for("writer") == S55
    assert ladder.step(H55, "outside", "researcher") == H45  # low cost on AWS reads with Haiku 4.5
    assert ladder.model_for("writer") == S55 and ladder.model_for("lead") == O55  # the other roles stay
    assert ladder.step(S55, "outside", "writer") == S45
    assert ladder.step(S45, "limit", "writer") == O45  # then down the ladder, on AWS only
    assert ladder.step(H45, "limit", "researcher") == O45
    assert ladder.model_for("researcher") == O45 and ladder.model_for("lead") == O55
    assert [reason for _, _, reason in ladder.steps] == ["outside", "outside", "limit", "limit"]


def test_an_outside_model_that_may_not_be_used_is_passed_over_before_the_run_begins():
    ladder = Ladder([H55, O45, S45], wanted=dict.fromkeys(("lead", "researcher", "writer"), H55),
                    after=modes.aws_setup("quality"), closed={H55}, hand_over=True)
    assert ladder.model_for("writer") == O45 and ladder.model_for("researcher") == S45
    assert ladder.steps == [(H55, O45, "closed")]
    assert pipeline.model_notice(H55, O45, "closed") == "Claude Haiku 5.5 cannot be used here, so Claude Opus 4.5 finished this draft."
    assert pipeline.model_notice(H55, S45, "outside", whole=False) == (
        "Claude Haiku 5.5 could not be reached, so Claude Sonnet 4.5 took over its part of this draft.")


def test_a_tool_call_the_outside_model_wrote_as_broken_json_is_made_once_more_on_it_before_any_hand_over():
    from agents.ladder import Switching
    broken = openrouter.OutsideFailed("Unable to parse tool parameter JSON from model. Please retry your request or "
                                      "adjust your prompt. Error: expected `:` at line 1 column 3552.")
    ladder = Ladder([H55, O45, S45, H45], wanted=dict.fromkeys(("lead", "researcher", "writer"), H55),
                    after=modes.aws_setup("low_cost"), hand_over=True)
    scripts_of = {H55: [broken, "Done.", broken, broken], H45: ["Done."]}
    switching = Switching(ladder, lambda model_id: ScriptedModel(scripts_of[model_id], model_id=model_id), "researcher")

    async def call():
        return [event async for event in switching.stream([{"role": "user", "content": [{"text": "Hello"}]}])]

    with pytest.raises(openrouter.OutsideFailed):  # the first broken call goes back to the agent's own retry
        asyncio.run(call())
    assert ladder.steps == [] and ladder.model_for("researcher") == H55
    assert asyncio.run(call()) and ladder.wrote == [H55]  # and the call made again on Haiku 5.5 comes back whole
    with pytest.raises(openrouter.OutsideFailed):
        asyncio.run(call())
    assert asyncio.run(call()) and ladder.steps == [(H55, H45, "outside")]  # twice in a row: the role moves to AWS
    assert ladder.wrote == [H55, H45]
    # any other failure of an outside model still moves the role at once
    other = Ladder([H55, O45, S45, H45], wanted={"researcher": H55}, after=modes.aws_setup("low_cost"), hand_over=True)
    scripts_of.update({H55: [RuntimeError("402 Payment Required")], H45: ["Done."]})
    assert asyncio.run(Switching(other, lambda model_id: ScriptedModel(scripts_of[model_id], model_id=model_id),
                                 "researcher").stream([{"role": "user", "content": [{"text": "Hi"}]}]).__anext__())
    assert other.steps == [(H55, H45, "outside")]


@pytest.fixture
def one_library(tmp_path):
    store = SourceStore(LocalFiles(tmp_path / "library"))
    for section in load_fixture_sections():
        store.put(section)
    store.rebuild_index()
    return store, RunFiles(LocalFiles(tmp_path / "out"), "run-1")


def test_with_hand_over_on_when_openrouter_fails_once_the_role_moves_to_its_aws_model_and_the_draft_is_ready(one_library):
    made = []

    def make(model_id, role, label):
        made.append((model_id, role))
        if model_id == H55 and role == "researcher":  # OpenRouter refuses every researcher
            return ScriptedModel([RuntimeError("402 Payment Required")] * 6, model_id=model_id)
        return ScriptedModel(scripts(role, label), model_id=model_id)

    wanted = dict.fromkeys(("lead", "researcher", "writer"), H55)
    models = with_fallback([H55, O45, S45, H45], make, wanted=wanted, after=modes.aws_setup("low_cost"), hand_over=True)
    models.models = wanted
    store, runs = one_library
    request = RunRequest(run_id="run-1", request="Draft a procedure for routine case reviews.", model=H55,
                         setup=wanted, mode="low_cost")
    draft = pipeline.run_pipeline(request, store, runs, models, H55)
    status = runs.status()
    assert status.state == "ready" and [r.state for r in status.researchers] == ["done"] * 3
    said = [n.message for n in status.notices]
    # Haiku 5.5 is out for every role: the researchers go on with Haiku 4.5 and the writers with Sonnet 4.5,
    # as the same mode has them on AWS, and the one notice names the model that writes the draft
    assert said.count("Claude Haiku 5.5 could not be reached, so Claude Sonnet 4.5 finished this draft.") == 1
    assert sum("could not be reached" in text for text in said) == 1
    # one refused call was enough: the researchers that started after it never tried OpenRouter at all
    assert 1 <= sum(1 for model, role in made if (model, role) == (H55, "researcher")) <= 4
    assert sum(1 for model, role in made if (model, role) == (H45, "researcher")) >= 3
    assert {model for model, role in made if role == "writer"} == {S45} and draft.model == S45 == status.model
    # every call after the refusal went to the same mode's AWS models, and none to a 4.6 model
    assert {model for model, _ in made} - {H55} <= set(modes.aws_setup("low_cost").values())
    usage = status.usage
    assert usage["mode"] == "low_cost" == status.mode == draft.mode
    rows = {model: row for role in usage["by_role"].values() for model, row in role["models"].items()}
    assert rows[H45]["provider"] == "aws" and rows[H45]["label"] == "Claude Haiku 4.5"
    assert H45 in draft.models and S45 in draft.models
    assert runs.read("usage")["model_changes"] == [[H55, H45, "outside"]]


# ---- the key ---------------------------------------------------------------------------------------------------

class Secrets:
    def __init__(self, value=SECRET, error=None):
        self.value, self.error, self.asked = value, error, 0

    def get_secret_value(self, SecretId):
        self.asked += 1
        if self.error:
            raise self.error
        return {"SecretString": self.value + "\n"}


def test_the_key_is_read_once_from_the_secret_store_and_never_written_to_a_log(caplog):
    env = {"TB_OUTSIDE_MODELS": "allowed", "TB_OUTSIDE_KEY_SECRET": "tracebright/openrouter-key"}
    store = Secrets()
    with caplog.at_level(logging.DEBUG):
        assert openrouter.read_key(env, store) == SECRET and openrouter.read_key(env, store) == SECRET
        assert store.asked == 1
        openrouter.forget_key()
        assert openrouter.read_key(env, Secrets(error=RuntimeError(f"denied for {SECRET}"))) is None
        assert openrouter.read_key({}, store) is None
    assert SECRET not in caplog.text


def test_a_failure_leaves_the_outside_model_without_the_key_in_its_words():
    inner = ScriptedModel([RuntimeError(f"401 Unauthorized: bad token {SECRET}")], model_id=H55)
    sealed = openrouter.Sealed(inner, (), SECRET)

    async def call():
        async for _ in sealed.stream([{"role": "user", "content": [{"text": "Hello"}]}]):
            pass

    with pytest.raises(openrouter.OutsideFailed) as failure:
        asyncio.run(call())
    assert SECRET not in str(failure.value) and "[key]" in str(failure.value)
    assert failure.value.__cause__ is None and failure.value.__suppress_context__  # no chained error to print either


def test_the_check_before_a_demo_says_key_and_credit_and_fails_when_no_draft_could_be_made(tmp_path):
    key_file = tmp_path / "key.txt"
    key_file.write_text(SECRET + "\n")
    env = {"TB_OUTSIDE_MODELS": "allowed", "TB_OUTSIDE_KEY_FILE": str(key_file)}
    assert openrouter.check({}) is None and openrouter.check({"TB_OUTSIDE_KEY_FILE": str(key_file)}) is None
    good = openrouter.check(env, lambda: {"data": {"usage": 1.25, "limit": 5, "limit_remaining": 3.75}})
    assert good == {"name": "OpenRouter", "state": "ok", "text": "Key accepted; 3.75 USD of credit left."}
    low = openrouter.check(env, lambda: {"data": {"usage": 4.9, "limit": 5}})
    assert low == {"name": "OpenRouter", "state": "warning", "text": "Only 0.10 USD of credit is left."}
    out = openrouter.check(env, lambda: {"data": {"usage": 5, "limit": 5}})
    assert out["state"] == "failed" and out["text"] == "Its credit has run out. Switch models in Settings."
    assert openrouter.check(env, lambda: {"data": {"usage": 1, "limit": None}}) == {"name": "OpenRouter", "state": "ok",
                                                                                    "text": "Key accepted."}

    def refused():
        import urllib.error
        raise urllib.error.HTTPError("https://example.invalid", 401, "Unauthorized", {}, None)

    def down():
        raise TimeoutError(f"timed out with {SECRET}")

    assert openrouter.check(env, refused) == {"name": "OpenRouter", "state": "failed", "text": "It did not accept the key."}
    assert openrouter.check(env, down) == {"name": "OpenRouter", "state": "warning", "text": "It could not be reached."}
    openrouter.forget_key()
    unread = openrouter.check({"TB_OUTSIDE_MODELS": "allowed", "TB_OUTSIDE_KEY_FILE": str(tmp_path / "none")})
    assert unread["state"] == "failed" and "could not be read" in unread["text"]
    for row in (good, low, out, openrouter.check(env, down)):
        assert SECRET not in str(row) and "AWS" not in row["text"]  # nothing moves to AWS by itself


class _Runtime:
    """A runtime that answers the check before a demo."""

    def __init__(self, outside=None):
        self.asked = []
        self.outside = outside or {"name": "OpenRouter", "state": "ok", "text": "Key accepted; 4.10 USD of credit left."}

    def __call__(self, request):
        pass

    def ask(self, payload, seconds):
        self.asked.append(payload["action"])
        if payload["action"] == "check_outside":
            return {"outside": self.outside}
        return {"access": {"knowledge_base": "ok", "web_search": "ok", "memory": "not set"}}


def test_preflight_checks_the_provider_in_force_first_and_says_it_is_in_use(tmp_path):
    from api import preflight_routes
    env = Env(tmp_path, answering=(O45, S45, H45))
    env.services.start_run = _Runtime()
    body = env.call("GET", "/preflight?fresh=1").body
    first = body["checks"][0]
    assert first["name"] == "AWS models" and first["state"] == "ok" and first["text"].startswith("In use.")
    assert "Opus 4.5" in first["text"] and "Haiku 4.5" in first["text"] and "Sonnet 4.5" in first["text"]
    assert "OpenRouter" not in [line["name"] for line in body["checks"]] and "check_outside" not in env.services.start_run.asked
    env.services.outside_allowed = True  # the newer models: on by default
    body = env.call("GET", "/preflight?fresh=1").body
    names = [line["name"] for line in body["checks"]]
    assert body["checks"][0] == {"name": "OpenRouter", "state": "ok", "text": "In use. Key accepted; 4.10 USD of credit left."}
    assert "AWS models" not in names and names.count("OpenRouter") == 1 and body["ready"] is True
    # credit run out: nothing moves to AWS by itself, so no draft could be made
    env.services.start_run = _Runtime({"name": "OpenRouter", "state": "failed", "text": "Its credit has run out. Switch models in Settings."})
    body = env.call("GET", "/preflight?fresh=1").body
    assert body["checks"][0]["state"] == "failed" and body["ready"] is False
    env.services.start_run.ask = lambda payload, seconds: {"access": {"knowledge_base": "ok"}}  # an older runtime
    body = env.call("GET", "/preflight?fresh=1").body
    assert body["checks"][0]["state"] == "failed" and body["ready"] is False
    env.call("PUT", "/settings", {"outside_models": False})  # AWS models switched on: they are checked instead
    env.services.start_run = _Runtime()
    assert env.call("GET", "/preflight?fresh=1").body["checks"][0]["name"] == "AWS models"
    assert set(preflight_routes.NAMES) == set(preflight_routes.DEADLINES)


# ---- MDRS's working papers -------------------------------------------------------------------------------------

def request_for(model=H55, **more):
    return RunRequest(run_id=more.pop("run_id", "run-o1"), request="Draft a procedure for routine case reviews.",
                      model=model, setup=dict.fromkeys(("lead", "researcher", "writer"), model), mode="professional", **more)


def test_the_door_is_closed_without_the_switch_or_a_key_and_open_with_both(libraries, tmp_path):
    key_file = tmp_path / "key.txt"
    key_file.write_text(SECRET)
    aws_only = RunRequest(run_id="run-a", request="Draft it", model=O45, setup={"researcher": S45})
    assert openrouter.door_for(aws_only, libraries, {"TB_OUTSIDE_MODELS": "allowed", "TB_OUTSIDE_KEY_FILE": str(key_file)}) is None
    for env in ({}, {"TB_OUTSIDE_KEY_FILE": str(key_file)}, {"TB_OUTSIDE_MODELS": "allowed"},
                {"TB_OUTSIDE_MODELS": "allowed", "TB_OUTSIDE_KEY_FILE": str(tmp_path / "missing.txt")}):
        door = openrouter.door_for(request_for(), libraries, env)
        assert not door.open and door.closed == {H55} and door.hidden == () and door.notice is None
        assert openrouter.without_papers(door, ["x"], ["said"]) == (("x",), ["said"]) and openrouter.lessons_allowed(door)
    door = openrouter.door_for(request_for(), libraries, {"TB_OUTSIDE_MODELS": "allowed", "TB_OUTSIDE_KEY_FILE": str(key_file)})
    assert door.open and set(door.hidden) == {PAPER.source_id, PUBLIC_PAPER.source_id}
    assert not door.lessons and "left out" in door.notice and "OpenRouter" not in door.notice
    sending = openrouter.door_for(request_for(), libraries, {"TB_OUTSIDE_MODELS": "allowed", "TB_OUTSIDE_MDRS_DOCS": "send",
                                                             "TB_OUTSIDE_KEY_FILE": str(key_file)})
    assert sending.open and sending.hidden == () and sending.lessons and sending.notice is None


def test_only_working_papers_are_left_out_public_and_made_up_mdrs_documents_stay(libraries):
    ids, prints = openrouter.papers_of(libraries)
    assert set(ids) == {PAPER.source_id, PUBLIC_PAPER.source_id}  # everything private, and the paper that strayed
    assert "crm-synthetic" not in ids and "34-cfr-361" not in ids
    assert prints and openrouter.holds(PAPER.text[40:200], prints) and openrouter.holds(PUBLIC_PAPER.text, prints)
    assert not openrouter.holds("Draft a procedure for routine case reviews.", prints)
    assert not openrouter.is_own_paper("mdrs", "practice", "synthetic") and not openrouter.is_own_paper("mdrs", "guidance", "in_force")
    assert openrouter.is_own_paper("mdrs", "manual", "unknown") and not openrouter.is_own_paper("federal", "manual", "in_force")


def test_a_prompt_that_holds_a_working_papers_words_is_not_sent_outside():
    _, prints = openrouter.own_papers([PAPER], all_of_it=True)
    sent = []
    sealed = openrouter.Sealed(Recording(["Done."], sent, H55), prints)

    async def call(**parts):
        async for _ in sealed.stream(parts.get("messages", []), None, parts.get("system_prompt"),
                                     **{k: v for k, v in parts.items() if k == "system_prompt_content"}):
            pass

    quoted = PAPER.text[40:200].replace(" ", "\n  ")  # the same words laid out differently
    cases = [
        {"messages": [{"role": "user", "content": [{"text": f"Staff attached this: {quoted}"}]}]},
        {"messages": [{"role": "user", "content": [{"toolResult": {"content": [{"text": PAPER.text}]}}]}]},
        {"messages": [{"role": "user", "content": [{"toolResult": {"content": [{"json": {"text": PAPER.text}}]}}]}]},
        {"messages": [{"role": "assistant", "content": [{"toolUse": {"name": "submit", "input": {"quote": PAPER.text}}}]}]},
        {"messages": [], "system_prompt": PAPER.text},
        {"messages": [], "system_prompt_content": [{"text": "Rules."}, {"cachePoint": {"type": "default"}}, {"text": PAPER.text}]},
    ]
    for parts in cases:
        with pytest.raises(openrouter.MdrsTextRefused):
            asyncio.run(call(**parts))
    assert sent == []  # refused before the model was called at all
    asyncio.run(call(messages=[{"role": "user", "content": [{"text": "Draft a procedure for routine case reviews."}]}]))
    assert len(sent) == 1


def run_through_the_entry_point(tmp_path, libraries, monkeypatch, env, request=None, researcher_reads=PAPER.ref):
    """One whole draft started as the runtime starts it, its outside models scripted and recorded."""
    monkeypatch.setattr(agents.models, "shared_session", lambda: object())
    monkeypatch.setattr(agents.models, "answers", lambda model_id, client=None: True)
    sent, got = [], {}

    def outside_make(model_id, role, label, prints):
        turns = scripts(role, label)
        if role == "researcher" and label == ANGLES[0]["name"]:  # this researcher also asks for the working paper
            turns = [Call("read_section", {"citation_or_ref": researcher_reads}), *turns]
        return Recording(turns, sent, model_id)

    real = pipeline.run_pipeline

    def watching(request, store, runs, make_model, model_id, searcher, lessons=None, **more):
        got.update(store=store, lessons=lessons, ladder=make_model.ladder, searcher=searcher)
        return real(request, store, runs, make_model, model_id, searcher, lessons=lessons, **more)

    settings = stores.Settings(data=str(tmp_path / "data"), libraries=libraries, extra=env)
    request = request or request_for()
    entrypoint.run_in_background(request, settings, pipeline=watching, check=ALL_OK, outside_make=outside_make)
    return RunFiles(LocalFiles(tmp_path / "data"), request.run_id), sent, got


ALLOWED = {"TB_OUTSIDE_MODELS": "allowed"}


def test_a_working_paper_cannot_reach_a_prompt_of_a_draft_written_outside(tmp_path, libraries, monkeypatch):
    runs, sent, got = run_through_the_entry_point(tmp_path, libraries, monkeypatch, ALLOWED)
    status = runs.status()
    assert status.state == "ready", status.error
    assert len(sent) >= 5  # the lead, three researchers and the writers all went through the outside path
    everything = " ".join(sent)
    for paper in (PAPER, PUBLIC_PAPER):
        assert got["store"].get(paper.ref) is None  # hidden from the whole draft, as if not held
        assert not openrouter.holds(everything, openrouter.fingerprints(paper.text))
        assert squeeze(paper.text[30:90]) not in squeeze(everything)
        assert all(not hit.section_ref.startswith(paper.source_id) for hit in got["searcher"].search(paper.text[20:80]))
    assert MARKER not in everything
    assert got["store"].get("34-cfr-361#361.47") is not None and "crm-synthetic" not in got["ladder"].out
    assert got["lessons"] is None  # lessons from earlier edits stay inside too
    said = [n.message for n in status.notices]
    assert said.count(modes.OUTSIDE_NOTICE["leave_out"]) == 1 and not any("OpenRouter" in text for text in said)
    usage = status.usage
    rows = [row for role in usage["by_role"].values() for row in role["models"].values()]
    assert rows and all(row["provider"] == "openrouter" and row["label"] == "Claude Haiku 5.5" for row in rows)
    assert status.mode == "professional" and runs.read("draft")["mode"] == "professional" and usage["mode"] == "professional"
    assert status.model_names == ["Haiku 5.5"] and runs.read("draft")["model_names"] == ["Haiku 5.5"]
    # the whole recipe the draft was made with is saved with it, the usual parts filled in
    recipe = usage["recipe"]
    assert recipe == status.recipe and recipe["models"]["writer"] == {"model": H55, "label": "Claude Haiku 5.5",
                                                                     "provider": "openrouter", "effort": None}
    assert recipe["steps"] == {"one_home": True, "said_once": True, "budgets": True, "editor": False, "scope_check": True,
                               "outline": False, "claim_check": False}
    assert recipe["editor_effort"] is None  # no editor in this draft, so nothing to say about it
    assert recipe["writers"] == 6 and recipe["writers_first"] == 1 and recipe["mode"] == "professional"
    assert status.models == [H55] and got["ladder"].steps == []


def test_a_request_that_carries_a_working_papers_words_stops_the_draft_before_it_is_sent(tmp_path, libraries, monkeypatch):
    """Staff may paste or attach a working paper. Hiding the library is not enough then: the prompt itself is
    refused at the door, and since no other model takes over, the draft stops at once with a short reason."""
    request = request_for(run_id="run-o2", notes=f"Keep this step: {PAPER.text}")
    runs, sent, got = run_through_the_entry_point(tmp_path, libraries, monkeypatch, ALLOWED, request)
    assert not openrouter.holds(" ".join(sent), openrouter.fingerprints(PAPER.text)) and MARKER not in " ".join(sent)
    status = runs.status()
    assert status.state == "failed" and status.error.code == "papers_held"
    assert status.error.message.endswith("Switch models in Settings.") and got["ladder"].steps == []


def test_with_hand_over_on_a_request_that_carries_a_working_papers_words_is_handled_inside_aws(tmp_path, libraries, monkeypatch):
    from strands import models as strands_models
    inside = []

    class Bedrock(ScriptedModel):
        def __init__(self, model_id, **more):
            super().__init__(lead_turns(), model_id=model_id)
            inside.append(model_id)

    monkeypatch.setattr(strands_models, "BedrockModel", Bedrock)
    monkeypatch.setenv("TB_HAND_OVER", "on")
    request = request_for(run_id="run-o2", notes=f"Keep this step: {PAPER.text}")
    runs, sent, got = run_through_the_entry_point(tmp_path, libraries, monkeypatch, ALLOWED, request)
    assert not openrouter.holds(" ".join(sent), openrouter.fingerprints(PAPER.text)) and MARKER not in " ".join(sent)
    assert inside and set(inside) <= {O45, S45, H45}  # the mode's own AWS models took the calls
    assert (H55, modes.aws_setup("professional")["lead"], "outside") in got["ladder"].steps
    assert any("could not be reached" in n.message for n in runs.status().notices)


def test_where_the_deployment_sends_them_a_draft_written_outside_reads_the_working_papers_and_says_nothing(
        tmp_path, libraries, monkeypatch):
    env = {**ALLOWED, "TB_OUTSIDE_MDRS_DOCS": "send"}
    runs, sent, got = run_through_the_entry_point(tmp_path, libraries, monkeypatch, env)
    status = runs.status()
    assert status.state == "ready", status.error
    assert got["store"].get(PAPER.ref) is not None and got["lessons"] is not None
    assert MARKER in " ".join(sent)  # the researcher read it, so its words went out
    assert not any("left out" in n.message or "OpenRouter" in n.message for n in status.notices)  # no notice at all
    rows = [row for role in status.usage["by_role"].values() for row in role["models"].values()]
    assert all(row["provider"] == "openrouter" for row in rows)  # where it was written is in the details


def _aws_only(monkeypatch):
    from strands import models as strands_models
    made, probed = [], []

    class Bedrock(ScriptedModel):
        def __init__(self, model_id, **more):
            made.append(model_id)
            super().__init__([], model_id=model_id)

    monkeypatch.setattr(strands_models, "BedrockModel", Bedrock)
    monkeypatch.setattr(agents.models, "shared_session", lambda: object())
    monkeypatch.setattr(agents.models, "answers", lambda model_id, client=None: probed.append(model_id) or True)
    return made, probed


def test_a_draft_that_asks_for_outside_models_where_they_cannot_be_used_stops_before_it_starts(tmp_path, libraries, monkeypatch):
    made, probed = _aws_only(monkeypatch)
    door = openrouter.door_for(request_for(), libraries, {})
    factory = agents.models.factory_for(request_for(), H55, door, env={})
    assert factory.ladder.stopped == Stop("outside_closed", H55) and factory.ladder.steps == [] and probed == []
    store = SourceStore(LocalFiles(tmp_path / "library"))
    runs = RunFiles(LocalFiles(tmp_path / "out"), "run-o1")
    assert pipeline.run_pipeline(request_for(), store, runs, factory, H55) is None and made == []
    status = runs.status()
    assert status.state == "failed" and status.error.message == "OpenRouter cannot be used here just now. Switch models in Settings."


def test_with_hand_over_on_a_draft_that_asks_for_outside_models_where_they_are_not_allowed_is_written_on_aws(
        tmp_path, libraries, monkeypatch):
    made, _ = _aws_only(monkeypatch)
    door = openrouter.door_for(request_for(), libraries, {})
    factory = agents.models.factory_for(request_for(), H55, door, env={"TB_HAND_OVER": "on"})
    ladder = factory.ladder
    assert ladder.out == {H55} and ladder.steps and all(reason == "closed" for _, _, reason in ladder.steps)
    aws = modes.aws_setup("professional")
    assert {role: ladder.model_for(role) for role in aws} == aws
    factory("writer", "writer: one")._model()
    assert made == [aws["writer"]]


def test_a_mode_on_aws_uses_its_own_models_only_and_asks_no_other_whether_it_answers(monkeypatch):
    _, probed = _aws_only(monkeypatch)
    request = RunRequest(run_id="run-m", request="Draft it", model=S45, setup=modes.setup_for("professional"), mode="professional")
    ladder = agents.models.factory_for(request, S45, env={}).ladder
    assert ladder.hand_over is False and set(ladder.model_ids) == {S45, O45, H45} and ladder.after == {}
    assert ladder.wanted == modes.setup_for("professional") and probed == []


def test_with_hand_over_on_a_mode_on_aws_carries_on_with_the_45_models_before_any_other(monkeypatch):
    _aws_only(monkeypatch)
    on = {"TB_HAND_OVER": "on"}
    request = RunRequest(run_id="run-m", request="Draft it", model=S45, setup=modes.setup_for("professional"), mode="professional")
    ladder = agents.models.factory_for(request, S45, env=on).ladder
    assert ladder.hand_over is True
    assert ladder.model_ids[:3] == [S45, O45, H45] and not any(is_outside(model) for model in ladder.model_ids)
    assert all("4-6" not in model for model in ladder.model_ids[:3])
    assert ladder.wanted == modes.setup_for("professional") and ladder.after == modes.aws_setup("professional")
    by_hand = RunRequest(run_id="run-h", request="Draft it", model=SONNET)
    assert agents.models.factory_for(by_hand, SONNET, env=on).ladder.model_ids[0] == SONNET
    assert agents.models.factory_for(by_hand, SONNET, env=on).ladder.after == {}


# ---- a key the owner replaces ---------------------------------------------------------------------------------

def test_a_replaced_key_is_taken_up_after_a_few_minutes_or_at_once_when_asked_and_a_failed_reading_keeps_the_old(monkeypatch):
    env = {"TB_OUTSIDE_MODELS": "allowed", "TB_OUTSIDE_KEY_SECRET": "tracebright/openrouter-key"}
    store = Secrets("first-key-0000000000")
    clock = [1000.0]
    monkeypatch.setattr(openrouter.time, "monotonic", lambda: clock[0])
    assert openrouter.read_key(env, store) == "first-key-0000000000"
    store.value = "second-key-1111111111"
    clock[0] += openrouter.KEY_SECONDS - 1
    assert openrouter.read_key(env, store) == "first-key-0000000000" and store.asked == 1  # still held
    assert openrouter.read_key(env, store, fresh=True) == "second-key-1111111111"       # read again at once when asked
    store.value = "third-key-2222222222"
    clock[0] += openrouter.KEY_SECONDS + 1
    assert openrouter.read_key(env, store) == "third-key-2222222222"                    # and by itself after a few minutes
    store.error = RuntimeError("the secret store is down")
    clock[0] += openrouter.KEY_SECONDS + 1
    assert openrouter.read_key(env, store) == "third-key-2222222222"                    # a failed reading keeps the key held


class Refused(Exception):
    status_code = 401


def test_when_openrouter_refuses_the_key_it_is_read_again_and_the_call_made_once_more_before_any_hand_over():
    made, looked = [], []

    class Inner(ScriptedModel):
        async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
            if self.client == "old-client":
                raise Refused("User not found. key first-key-0000000000")
            async for event in super().stream(messages, tool_specs, system_prompt, **kwargs):
                yield event

    def new_client():
        made.append("old-client" if not looked else "new-client")
        return type("Client", (str,), {"close": lambda self: asyncio.sleep(0)})(made[-1])

    async def call(sealed):
        return [event async for event in sealed.stream([{"role": "user", "content": [{"text": "Hello"}]}])]

    replaced = openrouter.Sealed(Inner(["Done."], model_id=H55), (), "first-key-0000000000", new_client,
                                 replaced=lambda: looked.append(1) or True)
    assert asyncio.run(call(replaced)) and made == ["old-client", "new-client"] and looked == [1]
    made.clear(), looked.clear()
    same_key = openrouter.Sealed(Inner(["Done."], model_id=H55), (), "first-key-0000000000", lambda: new_client() and "old-client",
                                 replaced=lambda: False)
    with pytest.raises(openrouter.OutsideFailed) as failure:  # the key is the same: the role is handed over as before
        asyncio.run(call(same_key))
    assert "first-key" not in str(failure.value)
    assert not openrouter.not_accepted(RuntimeError("402 Payment Required")) and openrouter.not_accepted(Refused("no"))


def test_the_check_before_a_demo_looks_once_more_with_a_replaced_key(tmp_path):
    import urllib.error
    key_file = tmp_path / "key.txt"
    key_file.write_text("first-key-0000000000")
    env = {"TB_OUTSIDE_MODELS": "allowed", "TB_OUTSIDE_KEY_FILE": str(key_file)}
    assert openrouter.read_key(env) == "first-key-0000000000"
    key_file.write_text("second-key-1111111111")
    calls = []

    def fetch():
        calls.append(openrouter.read_key(env))
        if len(calls) == 1:
            raise urllib.error.HTTPError("https://example.invalid", 401, "Unauthorized", {}, None)
        return {"data": {"usage": 0, "limit": 20, "limit_remaining": 20}}

    row = openrouter.check(env, fetch)
    assert row["state"] == "ok" and "20.00 USD" in row["text"] and calls == ["first-key-0000000000", "second-key-1111111111"]


# ---- a model for each writer group -----------------------------------------------------------------------------

def test_a_writer_group_with_a_model_of_its_own_moves_like_a_writer_and_is_counted_with_the_writers():
    from agents.ladder import Switching
    ladder = Ladder([S55, O45, S45, H45], wanted={"lead": S55, "researcher": H55, "writer": S55, "writer:7": O55},
                    after=modes.aws_setup("quality"), hand_over=True)
    assert ladder.model_for("writer:7") == O55 and ladder.model_for("writer") == S55
    assert ladder.model_for("writer:1") == S55  # a seat with no model of its own takes the writers'
    seat = Switching(ladder, lambda model_id: ScriptedModel([RuntimeError("402 Payment Required")] if model_id == O55
                                                            else ["Done."], model_id=model_id), "writer:7")
    assert asyncio.run(seat.stream([{"role": "user", "content": [{"text": "Hi"}]}]).__anext__())
    assert ladder.steps == [(O55, O45, "outside")]  # it moves to the writers' AWS model, as a writer does
    assert ladder.model_for("writer") == S55  # and the other writers stay where they were
    assert set(ladder.tokens) <= {("writer", O45)}  # its tokens are the writers'


def test_the_mixed_candidates_name_their_writers_by_group_and_the_api_takes_them(tmp_path):
    split = modes.RECIPES["mix-split"]
    assert split["writer"] == S55 and split["writer_models"] == dict.fromkeys((4, 5, 7, 8, 9), O55)
    assert split["writer_efforts"] == dict.fromkeys((4, 5, 7, 8, 9), "medium") and split["writer_effort"] == "low"
    for name in ("mix-opus-writes", "mix-split", "mix-sonnet-writes"):
        recipe = modes.RECIPES[name]
        assert (recipe["lead"], recipe["researcher"], recipe["editor_model"]) == (S55, H55, S55)
        assert recipe["claim_check"] and recipe["editor_effort"] == "medium" and recipe["lead_effort"] == "medium"
    env = Env(tmp_path)
    env.services.outside_allowed = True
    env.call("PUT", "/settings", {"outside_models": True})
    assert env.call("POST", "/runs", {"request": "Draft it", "recipe": "mix-split"}).status == 200
    setup = env.started[-1].setup
    assert setup.writer_models == dict.fromkeys((4, 5, 7, 8, 9), O55) and setup.writer == S55
    # sent as JSON, the sections are text; a section no writer writes, an unknown model, or effort on AWS is refused
    sent = {**modes.RECIPES["haiku-quick"], "writer_models": {"7": O55}, "writer_efforts": {"7": "medium"}}
    assert env.call("POST", "/runs", {"request": "Draft it", "recipe": sent}).status == 200
    assert env.started[-1].setup.writer_models == {7: O55} and env.started[-1].setup.writer_efforts == {7: "medium"}
    for wrong, said in (({"writer_models": {"3": O55}}, "names sections a writer writes"),
                        ({"writer_models": {"7": "no-such-model"}}, "for the writer of section 7"),
                        ({"writer_efforts": {"7": "hard"}}, "writer_efforts is one of"),
                        ({"writer_models": {"7": OPUS}, "writer_efforts": {"7": "medium"}}, "writer_efforts for section 7")):
        refused = env.call("POST", "/runs", {"request": "Draft it", "recipe": {**modes.RECIPES["haiku-quick"], **wrong}})
        assert refused.status == 400 and said in refused.body["message"], refused.body


def test_the_door_gives_each_writer_seat_its_own_effort(libraries, tmp_path, monkeypatch):
    key_file = tmp_path / "key.txt"
    key_file.write_text(SECRET)
    made = []
    monkeypatch.setattr(openrouter, "_anthropic_model", lambda model_id, role, key, spend, prints, effort=None, replaced=None:
                        made.append((model_id, role, effort)))
    request = RunRequest(run_id="run-m", request="Draft it", model=S55, setup=modes.RECIPES["mix-split"])
    door = openrouter.door_for(request, libraries, {"TB_OUTSIDE_MODELS": "allowed", "TB_OUTSIDE_MDRS_DOCS": "send",
                                                    "TB_OUTSIDE_KEY_FILE": str(key_file)})
    assert door.open
    for model_id, seat in ((O55, "writer:7"), (O55, "writer:4"), (S55, "writer"), (S55, "editor"), (S55, "lead"), (H55, "researcher")):
        door.make(model_id, seat, "x")
    assert made == [(O55, "writer:7", "medium"), (O55, "writer:4", "medium"), (S55, "writer", "low"),
                    (S55, "editor", "medium"), (S55, "lead", "medium"), (H55, "researcher", "low")]
