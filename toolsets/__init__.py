"""Nine toolsets, one folder per source. Each folder holds a SKILL.md and a tools.py with make_tools(run, searcher).

Folder names have hyphens (they are the skill names), so tool modules load by name through importlib.
"""
import importlib
from pathlib import Path

from core.runs import RunContext
from core.search import Searcher

TOOLSETS = ("library", "ecfr", "us-code", "federal-register", "govinfo",
            "ssa-poms", "mississippi-code", "standards", "web-search")
ROOT = Path(__file__).parent


def tools_module(name: str):
    if name not in TOOLSETS:
        raise ValueError(f"unknown toolset {name!r}; the toolsets are: {', '.join(TOOLSETS)}")
    return importlib.import_module(f"toolsets.{name}.tools")


def make_tools(name: str, run: RunContext, searcher: Searcher | None = None) -> list:
    return tools_module(name).make_tools(run, searcher)


def all_tools(run: RunContext, searcher: Searcher | None = None, names: list[str] | None = None) -> list:
    """The tools of the named toolsets (all nine when no names are given), bound to one run."""
    tools = []
    for name in names or TOOLSETS:
        tools += make_tools(name, run, searcher)
    return tools


def skill_dirs(names: list[str] | None = None) -> list[Path]:
    """The skill folders, for the Strands AgentSkills plugin."""
    return [ROOT / name for name in names or TOOLSETS if (ROOT / name / "SKILL.md").is_file()]
