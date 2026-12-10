"""The claim check: risky claims are looked at one part at a time, by a reader who sees only the part and the
passages it cites.

A reader of the whole draft is swayed by the draft. Shown one part and its evidence and nothing else, it can
answer four narrow questions well: does this passage govern what the part says, is the duty on the officer the
passage names, did the part drop an exception, and does the part say nothing exists when its own passage sets
it. The reader writes nothing into the draft. Code takes a citation off a part its passage does not govern,
where that is safe, and otherwise leaves staff one plain open item on the part. A reader that fails changes
nothing.
"""
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Literal

from pydantic import BaseModel, Field
from strands import Agent, tool
from strands.types.tools import ToolContext

from agents import prompts
from agents.runner import Guard, Kit, Limits, RetryModelErrors, run_agent
from checks import review
from core.draft import Draft, Finding, Flag

log = logging.getLogger(__name__)
LIMITS = Limits(seconds=60, tool_calls=2)
BATCH = 16          # parts in one call
QUOTE_SHOWN = 420   # characters of each cited passage shown
ITEMS_MOST = 3      # open items the check may add to one draft
SERIOUS = ("absence", "exception", "officer", "not_governing")  # the order in which problems become open items
WORDS = {"absence": "This part says nothing sets it, while a passage it cites does",
         "exception": "This part leaves out a condition its source sets",
         "officer": "This part gives the duty to a different officer than its source names",
         "not_governing": "Check that the source cited here governs this"}


class ProblemIn(BaseModel):
    block_id: str
    kind: Literal["not_governing", "officer", "exception", "absence"]
    finding_id: str | None = Field(default=None, description="For not_governing: the finding whose passage does not govern.")
    note: str = Field(description="One plain sentence for staff, without ids.")


def parts(draft: Draft, findings: dict[str, Finding]) -> list[tuple[str, str]]:
    """(block id, what the reader is shown) for every part that cites something, outside the list of sources."""
    by_quote = {(f.section_ref, f.quote): f for f in findings.values()}
    shown = []
    for section in draft.sections:
        if section.number in (3, 12):
            continue
        for block in section.blocks:
            if not block.citations or block.basis == "practice_lesson":
                continue  # a part that follows a staff lesson cites nothing: it is staff's practice, not a claim on a source
            rows = [f"PART {block.block_id} ({block.kind}" + (f", done by {block.actor}" if block.actor else "") + f"): {block.text}"]
            for citation in block.citations:
                finding = by_quote.get((citation.section_ref, citation.quote))
                rows.append(f"   cites {finding.finding_id if finding else '?'} | {citation.label}"
                            + (f" | governs: {finding.governs}" if finding is not None and finding.governs else "")
                            + (f" | names as responsible: {finding.who}" if finding is not None and finding.who else "")
                            + f"\n      \"{citation.quote[:QUOTE_SHOWN]}\"")
            shown.append((block.block_id, "\n".join(rows)))
    return shown


def _ask(kit: Kit, batch: list[tuple[str, str]], number: int, on_read: Callable[[int], None] | None = None) -> list[dict]:
    handed: list[dict] = []
    answered: list[bool] = []

    @tool(name="submit_checks", context=True)
    def submit_checks(tool_context: ToolContext, problems: list[ProblemIn] | None = None) -> str:
        """Hand in the problems you found, once. An empty list when every part is sound.

        Args:
            problems: One row for each clear problem.
        """
        handed.extend(row.model_dump() if isinstance(row, BaseModel) else dict(row) for row in problems or [])
        tool_context.agent.cancel(after_current_tools=True)
        if not answered:
            answered.append(True)
            if on_read is not None:  # these parts have been read: the run's status counts them
                try:
                    on_read(len(batch))
                except Exception:
                    log.warning("the parts checked could not be counted", exc_info=True)
        return "Received. Stop now."

    label = f"claims {number}"
    agent = Agent(model=kit.make_model("editor", label), system_prompt=prompts.system_prompt("claims"), tools=[submit_checks],
                  hooks=[Guard(LIMITS, ("submit_checks",)), kit.tracer("editor", label)], retry_strategy=RetryModelErrors(),
                  callback_handler=None, name=f"claims-{number}")
    try:
        run_agent(agent, "\n\n".join(text for _block_id, text in batch) + "\n\nCheck each part and call submit_checks.",
                  time.monotonic() + LIMITS.seconds)
    except Exception as error:
        log.warning("a claim check did not finish: %s", str(error)[:200])
    finally:
        kit.usage.add("editor", agent)
    known = {block_id for block_id, _text in batch}
    return [row for row in handed if row.get("block_id") in known]


def read(draft: Draft, kit: Kit, on_read: Callable[[int], None] | None = None) -> list[dict]:
    """Every problem the readers found, each batch of parts read by a call of its own, all at the same time.
    `on_read(n)` is told the number of parts in a batch the moment its reader hands in its answer."""
    shown = parts(draft, kit.findings)
    batches = [shown[start:start + BATCH] for start in range(0, len(shown), BATCH)]
    if not batches:
        return []
    with ThreadPoolExecutor(max_workers=len(batches), thread_name_prefix="claims") as pool:
        found = list(pool.map(lambda item: _ask(kit, item[1], item[0], on_read), enumerate(batches, 1)))
    return [row for rows in found for row in rows]


def apply(draft: Draft, findings: dict[str, Finding], problems: list[dict]) -> tuple[Draft, dict]:
    """The draft after the check. A citation whose passage does not govern its part comes off where the part
    keeps another source and the draft keeps that section elsewhere. Every other problem, most serious first,
    becomes one open item on its part, three a draft at most and one a part; the rest are only recorded."""
    done: dict[str, list[str]] = {"citations_off": [], "items": [], "recorded_only": []}
    blocks = {block.block_id: block for block in draft.blocks()}
    section_of = {block.block_id: section.number for section in draft.sections for block in section.blocks}
    flags = list(draft.flags)
    number = max([int(f.flag_id.partition("-")[2]) for f in flags if f.flag_id.partition("-")[2].isdigit()], default=0)
    flagged: set[str] = set()
    for problem in sorted(problems, key=lambda row: SERIOUS.index(row["kind"]) if row.get("kind") in SERIOUS else 9):
        block = blocks.get(str(problem.get("block_id")))
        kind, note = problem.get("kind"), review.plain_item(" ".join(str(problem.get("note") or "").split()))[:300]
        if block is None or not block.citations or block.basis == "practice_lesson" or kind not in SERIOUS or not note:
            continue  # a part that cites nothing, or follows a staff lesson, was never shown, so nothing can be said of it
        if kind == "not_governing":
            finding = findings.get(str(problem.get("finding_id")))
            rest = [c for c in block.citations if finding is None or (c.section_ref, c.quote) != (finding.section_ref, finding.quote)]
            elsewhere = finding is not None and any(
                c.section_ref == finding.section_ref for other_id, other in blocks.items()
                if other_id != block.block_id and section_of[other_id] != 3 for c in other.citations)
            if finding is not None and rest and len(rest) < len(block.citations) and elsewhere:
                blocks[block.block_id] = block.model_copy(update={"citations": rest})
                done["citations_off"].append(f"{finding.finding_id} off {block.block_id}: {note}")
                continue
        if len(done["items"]) >= ITEMS_MOST or block.block_id in flagged:
            done["recorded_only"].append(f"{block.block_id} ({kind}): {note}")
            continue
        number += 1
        flagged.add(block.block_id)
        flags.append(Flag(flag_id=f"flag-{number}", type="open_question", block_id=block.block_id, raised_by="code",
                          text=f"{WORDS[kind]}: {note}"))
        done["items"].append(f"{block.block_id} ({kind}): {note}")
    sections = [section.model_copy(update={"blocks": [blocks[b.block_id] for b in section.blocks]}) for section in draft.sections]
    return draft.model_copy(update={"sections": sections, "flags": flags}), {name: rows for name, rows in done.items() if rows}
