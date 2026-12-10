"""The outline: before the writers start, one call decides which section states each finding and the order of
the procedure's steps.

Writers work at the same time and cannot see each other's sections. Each researcher tags its own findings with
the sections they bear on, so two findings on one subject could belong to two sections, and blind readers kept
finding the same reporting chain in the procedure, in reporting and in records. The outline is made by one
reader who sees every finding. It writes no text: it gives each finding one home, and lists the steps of
section 7 in working order. Code then tells every writer where each finding belongs and what section 7 does.
An outline that fails or says nothing changes nothing: the researchers' own tags stand.
"""
import logging
import time

from pydantic import BaseModel, Field
from strands import Agent, tool
from strands.types.tools import ToolContext

from agents import prompts
from agents.runner import Guard, Kit, Limits, RetryModelErrors, run_agent
from core.draft import TEMPLATE_SECTIONS, Finding

log = logging.getLogger(__name__)
LIMITS = Limits(seconds=45, tool_calls=2)
WRITTEN = (2, 4, 5, 6, 7, 8, 9, 10, 11)  # the sections a finding may belong to
STEPS_MOST = 32


class HomeIn(BaseModel):
    section: int = Field(description="One of 2, 4, 5, 6, 7, 8, 9, 10, 11.")
    finding_ids: list[str]


class StepIn(BaseModel):
    does: str = Field(description="What is done in this step, in a short phrase.")
    finding_ids: list[str] = Field(default_factory=list)


def lines(findings: list[Finding], label) -> str:
    """Every direct finding on one line, as the outline's reader sees it."""
    return "\n".join(f"{f.finding_id} | {label(f)} | {f.point}" + (f" | governs: {f.governs}" if f.governs else "")
                     + (f" | researcher's sections: {', '.join(map(str, f.sections))}" if f.sections else "")
                     for f in findings if f.bears == "direct")


def apply(findings: dict[str, Finding], homes: list[dict], steps: list[dict]) -> tuple[list[str], dict]:
    """Give each finding the home the outline chose (its researcher's other tags follow), and return the steps
    as lines for the writers, with a record of what was done. A finding the outline left out keeps its
    researcher's tags; an id that is not a finding, a section no writer writes and a second home are ignored."""
    placed: dict[str, int] = {}
    for home in homes:
        number = home.get("section")
        if number not in WRITTEN:
            continue
        for finding_id in home.get("finding_ids") or []:
            if finding_id in findings and finding_id not in placed and findings[finding_id].bears == "direct":
                placed[finding_id] = number
    moved = 0
    for finding_id, number in placed.items():
        finding = findings[finding_id]
        if finding.sections[:1] != [number]:
            moved += 1
            findings[finding_id] = finding.model_copy(update={"sections": [number, *(n for n in finding.sections if n != number)]})
    plan = []
    for step in steps[:STEPS_MOST]:
        does = " ".join(str(step.get("does") or "").split())[:200]
        ids = [i for i in step.get("finding_ids") or [] if i in findings]
        if does:
            plan.append(does + (f" ({', '.join(ids)})" if ids else ""))
    return plan, {"placed": len(placed), "moved": moved, "left_to_their_researchers": len(findings) - len(placed),
                  "steps": len(plan)}


def make(kit: Kit) -> tuple[list[str], dict]:
    """Ask for the outline and apply it to the run's findings. Returns (the steps of section 7 as lines, a
    record). Never raises: with no outline the steps are empty and the findings are as the researchers left
    them."""
    from agents.writer import label_for
    handed: list[dict] = []

    @tool(name="submit_outline", context=True)
    def submit_outline(homes: list[HomeIn], steps: list[StepIn], tool_context: ToolContext) -> str:
        """Hand in the outline, once.

        Args:
            homes: For each section, the findings it states. Each finding in one section at most.
            steps: The steps of section 7 in working order, each with the findings that support it.
        """
        plain = lambda rows: [row.model_dump() if isinstance(row, BaseModel) else dict(row) for row in rows or []]  # noqa: E731
        handed.append({"homes": plain(homes), "steps": plain(steps)})
        tool_context.agent.cancel(after_current_tools=True)
        return "Outline received. Stop now."

    def label(finding: Finding) -> str:
        section = kit.run.store.get(finding.section_ref)
        return label_for(section) if section else finding.section_ref

    started = time.monotonic()
    template = "\n".join(f"{n}. {title}" for n, title in enumerate(TEMPLATE_SECTIONS, 1))
    agent = Agent(model=kit.make_model("lead", "outline"), system_prompt=prompts.system_prompt("outline"),
                  tools=[submit_outline], hooks=[Guard(LIMITS, ("submit_outline",)), kit.tracer("lead", "outline")],
                  retry_strategy=RetryModelErrors(), callback_handler=None, name="outline")
    prompt = (f"{prompts.request_text(kit.run.request)}\n\nThe template's sections:\n{template}\n\n"
              f"The checked findings:\n{lines(list(kit.findings.values()), label)}\n\nMake the outline and call submit_outline.")
    try:
        run_agent(agent, prompt, started + LIMITS.seconds)
    except Exception as error:
        log.warning("the outline was not made: %s", str(error)[:200])
    finally:
        kit.usage.add("lead", agent)
    if not handed:
        return [], {"note": "no outline was handed in", "seconds": round(time.monotonic() - started, 1)}
    plan, done = apply(kit.findings, handed[0]["homes"], handed[0]["steps"])
    done["seconds"] = round(time.monotonic() - started, 1)
    return plan, done
