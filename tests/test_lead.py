import pytest

from agents import lead, runner
from agents.runner import Kit
from agents.scripted_model import Call, ScriptedModel, last_tool_results
from tests.fakeweb import load_fixture_sections, make_run


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(runner, "MODEL_RETRY_PAUSE", 0)


@pytest.fixture
def run(tmp_path):
    return make_run(tmp_path, load_fixture_sections())


def angles(count):
    return [{"name": f"Angle {n}", "question": f"Question {n}?", "toolsets": ["ecfr"]} for n in range(count)]


def plan_for(run, turns):
    model = ScriptedModel(turns)
    return lead.make_plan(run.request, Kit(run, lambda role, label: model)), model


def test_with_no_practice_documents_the_case_review_request_is_new(run):
    plan, model = plan_for(run, [Call("submit_plan", {"procedure_kind": "new", "angles": angles(3)})])
    assert plan.procedure_kind == "new" and plan.held_draft_ref is None
    assert [a.name for a in plan.angles] == ["Angle 0", "Angle 1", "Angle 2"]
    assert plan.angles[0].toolsets == ["library", "ecfr"]
    assert plan.lessons == [] and plan.title is None
    assert model.calls == 1


def test_a_plan_with_one_or_seven_angles_is_rejected_with_the_reason(run):
    replies = []

    def note(turn):
        def step(messages):
            replies.extend(last_tool_results(messages))
            return turn
        return step

    plan, _ = plan_for(run, [
        Call("submit_plan", {"procedure_kind": "new", "angles": angles(7)}),
        note(Call("submit_plan", {"procedure_kind": "new", "angles": angles(2)})),
    ])
    assert "2 to 6 research angles; this one has 7" in replies[0]
    assert len(plan.angles) == 2


def test_the_plan_keeps_the_title_and_what_code_should_read_for_each_angle(run):
    angle = {"name": "Case records", "question": "What must the record hold?", "toolsets": [],
             "sections": ["34-cfr-361#361.47", " ", "34 CFR 361.41"], "sources": ["crm-synthetic"],
             "searches": [{"query": "Who may see the case record?", "jurisdiction": "mississippi", "kind": "rule"},
                          {"query": "  "}, {"query": "Record retention", "source": "Miss. Admin. Code, Title 32, Part 21"},
                          {"query": "a fourth search"}, {"query": "a fifth search"}]}
    plan, _ = plan_for(run, [Call("submit_plan", {"procedure_kind": "new", "title": " Routine case\nreviews ",
                                                  "angles": [angle, *angles(2)]})])
    first = plan.angles[0]
    assert plan.title == "Routine case reviews"
    assert first.sections == ["34-cfr-361#361.47", "34 CFR 361.41"] and first.sources == ["crm-synthetic"]
    assert [s.query for s in first.searches] == ["Who may see the case record?", "Record retention", "a fourth search"]
    assert first.searches[0].kind == "rule" and first.searches[1].source == "Miss. Admin. Code, Title 32, Part 21"
    assert plan.angles[1].sections == [] and plan.angles[1].searches == []


def test_the_lead_plans_from_what_the_search_found_and_has_no_search_tools(run):
    from agents.survey import survey
    found = survey(run.request, run, None)
    model = ScriptedModel([Call("search_library", {"query": "anything"}),
                           Call("submit_plan", {"procedure_kind": "new", "angles": angles(2)})])
    plan = lead.make_plan(run.request, Kit(run, lambda role, label: model), found=found)
    prompt = model.seen[0][0]["content"][0]["text"]
    assert "What a search of the library found for the request" in prompt
    assert "[ref 34-cfr-361#361.47]" in prompt and "Contents of the sources that came up most" in prompt
    assert len(plan.angles) == 2
    results = last_tool_results(model.seen[1])
    assert results and "search_library" in results[0]  # the tool does not exist for the lead


def test_when_the_lead_hands_in_nothing_code_can_plan_from_the_search(run):
    from agents.survey import survey
    found = survey(run.request, run, None)
    plan = lead.plan_from_search(run.request, found)
    assert plan.procedure_kind == "new" and 2 <= len(plan.angles) <= 6
    assert all(angle.sections for angle in plan.angles)
    assert {ref.partition("#")[0] for angle in plan.angles for ref in angle.sections} >= {"34-cfr-361", "crm-synthetic"}
    assert lead.plan_from_search(run.request, None) is None


def test_an_existing_procedure_must_name_a_draft_that_is_in_the_library(run):
    replies = []

    def fix(messages):
        replies.extend(last_tool_results(messages))
        return Call("submit_plan", {"procedure_kind": "new", "angles": angles(2)})

    plan, _ = plan_for(run, [
        Call("submit_plan", {"procedure_kind": "existing", "held_draft_ref": "mdrs-drafts#none",
                             "angles": angles(2) + [{"name": "Bad", "question": "q", "toolsets": ["google"]}]}),
        fix,
    ])
    assert "held_draft_ref: mdrs-drafts#none is not a section in the library" in replies[0]
    assert "unknown toolset(s) google" in replies[0]
    assert plan.procedure_kind == "new"


def test_two_bad_plans_fail(run):
    with pytest.raises(lead.PlanFailed):
        plan_for(run, [Call("submit_plan", {"procedure_kind": "new", "angles": angles(1)}),
                       Call("submit_plan", {"procedure_kind": "new", "angles": angles(1)}),
                       Call("submit_plan", {"procedure_kind": "new", "angles": angles(2)})])


def test_a_lead_that_only_chats_is_asked_once(run):
    plan, model = plan_for(run, ["Here is my plan: ...", Call("submit_plan", {"procedure_kind": "new",
                                                                              "angles": angles(2)})])
    assert len(plan.angles) == 2


def test_a_failing_model_raises_model_failed(run):
    with pytest.raises(runner.ModelFailed):
        plan_for(run, [RuntimeError("down")] * 3)


def test_a_manual_is_not_a_held_draft(run):
    replies = []

    def fix(messages):
        replies.extend(last_tool_results(messages))
        return Call("submit_plan", {"procedure_kind": "new", "angles": angles(2)})

    plan, _ = plan_for(run, [Call("submit_plan", {"procedure_kind": "existing", "held_draft_ref": "crm-synthetic#CRM-1.1",
                                                  "angles": angles(2)}), fix])
    assert "is a manual, not an MDRS draft" in replies[0]
    assert plan.procedure_kind == "new"
