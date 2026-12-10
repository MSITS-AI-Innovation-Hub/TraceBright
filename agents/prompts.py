"""System prompts: the shared rules plus one playbook, and the template the lead and writer follow."""
from functools import lru_cache
from pathlib import Path

import toolsets

ROOT = Path(__file__).parent


@lru_cache(maxsize=None)
def read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8").strip()


def system_prompt(role: str) -> str:
    return read("rules.md") + "\n\n" + read(f"playbooks/{role}.md")


def template() -> str:
    return read("playbooks/template.md")


@lru_cache(maxsize=1)
def toolset_lines() -> str:
    """One line per toolset: its name and the "Use when" line from its skill file."""
    lines = []
    for path in toolsets.skill_dirs():
        text = (path / "SKILL.md").read_text(encoding="utf-8")
        description = next((line.split(":", 1)[1].strip() for line in text.splitlines()
                            if line.startswith("description:")), "")
        lines.append(f"- {path.name}: {description}")
    return "\n".join(lines)


def request_text(request) -> str:
    parts = [f"Staff request: {request.request.strip()}"]
    if request.notes:
        parts.append(f"Notes from staff: {request.notes.strip()}")
    if request.attachment_text:
        parts.append(f"Attached text from staff:\n{request.attachment_text.strip()}")
    return "\n\n".join(parts)
