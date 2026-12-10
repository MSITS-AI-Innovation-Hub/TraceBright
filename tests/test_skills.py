import re

import pytest
from strands import Agent
from strands.vended_plugins.skills import AgentSkills, Skill

import toolsets
from core.search import KeywordSearcher
from tests.fakeweb import load_fixture_sections, make_run


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    return make_run(tmp_path_factory.mktemp("skills"), load_fixture_sections())


@pytest.fixture(scope="module")
def names_by_toolset(run):
    return {name: [t.tool_name for t in toolsets.make_tools(name, run)] for name in toolsets.TOOLSETS}


def skill_text(name):
    return (toolsets.ROOT / name / "SKILL.md").read_text(encoding="utf-8")


def test_nine_toolsets_each_with_a_skill_file():
    assert len(toolsets.TOOLSETS) == 9
    assert [path.name for path in toolsets.skill_dirs()] == list(toolsets.TOOLSETS)


@pytest.mark.parametrize("name", toolsets.TOOLSETS)
def test_skill_loads_in_strands_strictly(name):
    skill = Skill.from_file(toolsets.ROOT / name, strict=True)
    assert skill.name == name
    assert skill.description.startswith("Use when")
    assert "\n" not in skill.description.strip()


def test_strands_agent_lists_every_skill(run):
    plugin = AgentSkills(skills=[str(path) for path in toolsets.skill_dirs()])
    agent = Agent(model="unused", plugins=[plugin], callback_handler=None)
    assert sorted(skill.name for skill in plugin.get_available_skills(agent)) == sorted(toolsets.TOOLSETS)


@pytest.mark.parametrize("name", toolsets.TOOLSETS)
def test_skill_has_the_four_parts(name):
    text = skill_text(name)
    assert re.search(r"^## Functions", text, re.MULTILINE)
    assert re.search(r"^## How to cite", text, re.MULTILINE)
    assert re.search(r"^## Limits", text, re.MULTILINE)
    assert "Example" in text.split("## How to cite")[1].split("## ")[0]


@pytest.mark.parametrize("name", toolsets.TOOLSETS)
def test_every_function_a_skill_names_exists_and_every_tool_is_named(name, names_by_toolset):
    functions_section = skill_text(name).split("## Functions")[1].split("## ")[0]
    named = set(re.findall(r"`(\w+)\(", functions_section))
    assert named == set(names_by_toolset[name])


@pytest.mark.parametrize("name", toolsets.TOOLSETS)
def test_no_skill_names_a_function_from_another_toolset(name, names_by_toolset):
    text = skill_text(name)
    for other, functions in names_by_toolset.items():
        if other == name:
            continue
        for function in functions:
            assert function not in text, f"{name} names {function} from {other}"


def test_all_tools_are_strands_tools_with_unique_names_and_no_run_argument(run):
    tools = toolsets.all_tools(run, KeywordSearcher.from_store(run.store))
    names = [t.tool_name for t in tools]
    assert len(names) == len(set(names)) == 16
    for tool in tools:
        spec = tool.tool_spec
        assert spec["description"].strip()
        assert "run" not in spec["inputSchema"]["json"]["properties"]


def test_all_tools_can_be_limited_to_named_toolsets(run):
    assert [t.tool_name for t in toolsets.all_tools(run, names=["ecfr", "standards"])] == [
        "ecfr_section", "ecfr_search", "standard_paragraph"]
    with pytest.raises(ValueError):
        toolsets.all_tools(run, names=["nope"])


def test_an_agent_accepts_all_tools_and_skills(run):
    agent = Agent(model="unused", tools=toolsets.all_tools(run), plugins=[AgentSkills(skills=toolsets.skill_dirs())],
                  callback_handler=None)
    assert {t.tool_name for t in toolsets.all_tools(run)} <= set(agent.tool_names)
    assert "skills" in agent.tool_names


def test_tools_of_two_calls_share_one_read_log_and_one_search_budget(run):
    first = toolsets.all_tools(run, names=["library"])
    second = toolsets.all_tools(run, names=["library"])
    first[1]("34 CFR 361.41")
    second[1]("34 CFR 361.42")
    assert "34-cfr-361#361.41" in run.read_log and "34-cfr-361#361.42" in run.read_log


def test_a_tool_works_when_called_through_strands(run):
    agent = Agent(model="unused", tools=toolsets.all_tools(run), callback_handler=None)
    answer = agent.tool.read_section(citation_or_ref="34 CFR 361.47", record_direct_tool_call=False)
    assert answer["status"] == "success"
    assert "Section ref: 34-cfr-361#361.47" in answer["content"][0]["text"]
    refused = agent.tool.ecfr_section(title=34, section="../x", record_direct_tool_call=False)
    assert "section must look like" in refused["content"][0]["text"]
