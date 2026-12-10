"""The code packages hold every module the agent and the API import, and their prompt and skill files."""
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "infra"))
import package  # noqa: E402

ROOT = Path(__file__).parents[1].resolve()


def names(kind):
    return {p.relative_to(ROOT).as_posix() for p in package.source_files(ROOT, package.ENTRY_MODULES[kind])}


def test_agent_package_holds_prompts_skills_and_only_the_library_build_modules_it_imports():
    files = names("agent")
    assert {"agents/entrypoint.py", "agents/rules.md", "agents/playbooks/writer.md", "agents/playbooks/template.md",
            "toolsets/_shared/allowed_sites.txt", "toolsets/mississippi-code/pdf_addresses.json",
            "library_build/kb.py", "memory/store.py", "checks/auto_flags.py", "core/layers.py"} <= files
    assert {f"toolsets/{name}/SKILL.md" for name in package.TOOLSET_NAMES} <= files
    assert not any(f.startswith(("tests/", "eval/", "infra/", "library_build/parsers")) for f in files)
    assert "library_build/refresh.py" not in files and "library_build/refresh_addresses.json" not in files


def test_api_package_holds_export_memory_and_the_gaps_list():
    files = names("api")
    assert {"api/handler.py", "api/gaps.json", "api/procedures.json", "api/procedure_routes.py", "export/word.py",
            "memory/lessons.py", "memory/store.py", "core/layers.py"} <= files
    assert not any(f.startswith(("agents/", "toolsets/")) for f in files)


@pytest.mark.parametrize("kind, modules", [
    ("agent", ["agents.entrypoint", "agents.pipeline", "agents.stores", "library_build.kb", "memory.store",
               *(f"toolsets.{name}.tools" for name in package.TOOLSET_NAMES)]),
    ("api", ["api.handler", "api.run_routes", "api.lesson_routes", "memory.store"]),
])
def test_each_package_imports_from_its_own_files_alone(tmp_path, kind, modules):
    for name in names(kind):
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, target)
    script = textwrap.dedent(f"""
        import importlib, sys
        from pathlib import Path
        root = Path({str(ROOT)!r})
        sys.path = [p for p in sys.path if p and Path(p).resolve() != root]
        sys.path.insert(0, {str(tmp_path)!r})
        for name in {modules!r}:
            module = importlib.import_module(name)
            assert {str(tmp_path)!r} in module.__file__, (name, module.__file__)
        if {kind!r} == "agent":
            from agents import prompts
            assert "Lead playbook" in prompts.system_prompt("lead") and prompts.toolset_lines().count("- ") >= 9
        print("ok")
    """)
    done = subprocess.run([sys.executable, "-c", script], cwd=tmp_path, capture_output=True, text=True)
    assert done.stdout.strip().endswith("ok"), done.stderr[-2000:]
