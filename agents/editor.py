"""The editor: one reader goes over the whole draft before staff see it, and hands back edits only.

The writers work at the same time and cannot see each other's sections. Blind readers kept finding what only
someone who reads the whole draft can see: the same reporting chain told in three sections, a passage that is
there because a source says it and not because this procedure needs it, open items that repeat or that the
draft's own cited source answers, a step that sends a paper before the step that makes it, and a checked
finding that every writer left to another.

The editor writes nothing. It may only: take a block out, drop an open item, put the steps in working order,
attach a checked finding to a block whose text it supports, and take a citation off a block whose text its
passage does not govern. Code applies each edit only where it is safe (no source is lost from the draft, no
section is emptied, no step is removed, a part that follows a staff lesson is neither taken out nor given a
citation, code's own open items stay), and the draft then goes through the word-for-word check again like any
other. A reader that fails or says nothing changes nothing.
"""
import logging
import time
from typing import Literal

from pydantic import BaseModel, Field
from strands import Agent, tool
from strands.types.tools import ToolContext

from agents import prompts
from agents.runner import Guard, Kit, Limits, RetryModelErrors, run_agent
from core.draft import Block, Citation, Draft, Finding

log = logging.getLogger(__name__)
LIMITS = Limits(seconds=75, tool_calls=2)
QUOTE_SHOWN = 160  # characters of a cited quote the editor is shown: enough to see what the passage is about
ORPHANS_SHOWN = 25
ROLE = "editor"


class RemoveIn(BaseModel):
    block_id: str
    why: Literal["told_elsewhere", "not_needed"] = Field(
        description="told_elsewhere: another block already says this. not_needed: staff do not need it to do this work.")
    same_as: str | None = Field(default=None, description="For told_elsewhere: the block that says it.")


class DropIn(BaseModel):
    item: str = Field(description="The open item's id, for example \"flag-7\".")
    why: Literal["duplicate", "answered", "noise"] = Field(
        description="duplicate: another item asks the same. answered: the draft's own cited source answers it. "
                    "noise: not a decision for staff (a note about the research, a reference number).")
    see: str | None = Field(default=None, description="The item or block that makes this one unnecessary.")


class AttachIn(BaseModel):
    finding_id: str
    block_id: str = Field(description="A block whose text this finding's quote supports as it stands.")


class NotGoverningIn(BaseModel):
    block_id: str
    finding_id: str = Field(description="The cited finding whose passage governs something other than what the block says.")


def _finding_of(citation: Citation, findings: dict[str, Finding]) -> Finding | None:
    return next((f for f in findings.values() if f.section_ref == citation.section_ref and f.quote == citation.quote), None)


def orphans(draft: Draft, findings: dict[str, Finding]) -> list[Finding]:
    """Checked findings that govern this work and whose section no block of the draft cites."""
    cited = {citation.section_ref for block in draft.blocks() for citation in block.citations}
    seen, left = set(), []
    for finding in findings.values():
        if finding.bears == "direct" and finding.angle != "writer" and finding.section_ref not in cited | seen:
            seen.add(finding.section_ref)
            left.append(finding)
    return left


def shown(draft: Draft, findings: dict[str, Finding], left: list[Finding]) -> str:
    """The whole draft as the editor reads it: every block with its id, kind and text, the findings it cites with
    what their passages govern, the open items, and the checked findings nothing cites."""
    lines = [f"TITLE: {draft.title}", ""]
    by_block: dict[str | None, list] = {}
    for flag in draft.flags:
        by_block.setdefault(flag.block_id, []).append(flag)
    for section in draft.sections:
        if section.number in (3, 12):
            continue  # the list of sources is built by code from what the other sections cite
        lines.append(f"## {section.number}. {section.title}")
        for block in section.blocks:
            who = f"({block.actor}) " if block.actor else ""
            lines.append(f"[{block.block_id} {block.kind}] {who}{block.text}")
            for citation in block.citations:
                finding = _finding_of(citation, findings)
                governs = f"; governs: {finding.governs}" if finding is not None and finding.governs else ""
                name = finding.finding_id if finding is not None else "?"
                lines.append(f"      cites {name}: {citation.label}{governs}; quote: \"{citation.quote[:QUOTE_SHOWN]}\"")
            if block.basis == "practice_lesson":
                lines.append(f"      MDRS practice from a staff edit on {block.lesson_date or 'an earlier date'}: "
                             "staff decided it, so it stays as it is")
            elif not block.citations:
                lines.append("      cites nothing")
            for flag in by_block.get(block.block_id, []):
                lines.append(f"      open item {flag.flag_id} ({flag.raised_by}): {flag.text}")
        lines.append("")
    lines.append("## Open items on the whole draft")
    lines += [f"open item {flag.flag_id} ({flag.raised_by}): {flag.text}" for flag in by_block.get(None, [])]
    if left:
        lines += ["", "## Checked findings that no block cites"]
        lines += [f"{f.finding_id}: {f.point} (governs: {f.governs or 'not said'}; quote: \"{f.quote[:QUOTE_SHOWN]}\")"
                  for f in left[:ORPHANS_SHOWN]]
    return "\n".join(lines)


def apply(draft: Draft, findings: dict[str, Finding], remove: list[dict] = (), drop: list[dict] = (),
          order: list[str] = (), attach: list[dict] = (), not_governing: list[dict] = (), cite=None) -> tuple[Draft, dict]:
    """The draft with the editor's edits applied where each is safe, and what was done and what was refused.
    `cite(finding)` makes the citation for a finding that is attached (its label as staff read it)."""
    done: dict[str, list[str]] = {"removed": [], "dropped": [], "attached": [], "citations_off": [], "reordered": [],
                                  "refused": []}
    blocks: dict[str, Block] = {}
    section_of: dict[str, int] = {}
    for section in draft.sections:
        for block in section.blocks:
            blocks[block.block_id] = block
            section_of[block.block_id] = section.number
    left = {section.number: len(section.blocks) for section in draft.sections}
    orphan_ids = {f.finding_id for f in orphans(draft, findings)}

    def cited_elsewhere(refs: set[str], but: str) -> bool:
        others = {c.section_ref for other_id, other in blocks.items()
                  if other_id != but and section_of[other_id] != 3 for c in other.citations}
        return refs <= others

    # 1. a checked finding nobody cited goes onto the block it supports (before anything is taken out)
    for item in attach:
        finding, block = findings.get(str(item.get("finding_id"))), blocks.get(str(item.get("block_id")))
        if finding is None or block is None or finding.finding_id not in orphan_ids or section_of[block.block_id] in (3, 12):
            done["refused"].append(f"attach {item.get('finding_id')} to {item.get('block_id')}: not a finding left over, or no such block")
            continue
        if block.basis == "practice_lesson":
            done["refused"].append(f"attach {finding.finding_id} to {block.block_id}: it is MDRS practice from a staff "
                                   "edit, which cites nothing")
            continue
        citation = cite(finding) if cite else Citation(section_ref=finding.section_ref, quote=finding.quote,
                                                       check="verified", label=finding.section_ref)
        blocks[block.block_id] = block.model_copy(update={"citations": [*block.citations, citation], "basis": "cited"})
        done["attached"].append(f"{finding.finding_id} to {block.block_id}")

    # 2. a citation whose passage governs something else comes off, when the block and the draft keep their sources
    for item in not_governing:
        block, finding = blocks.get(str(item.get("block_id"))), findings.get(str(item.get("finding_id")))
        if block is None or finding is None:
            continue
        rest = [c for c in block.citations if not (c.section_ref == finding.section_ref and c.quote == finding.quote)]
        if len(rest) == len(block.citations) or not rest or not cited_elsewhere({finding.section_ref}, block.block_id):
            done["refused"].append(f"take {finding.finding_id} off {block.block_id}: it is the block's only source, or the "
                                   "draft's only use of that section")
            continue
        blocks[block.block_id] = block.model_copy(update={"citations": rest})
        done["citations_off"].append(f"{finding.finding_id} off {block.block_id}")

    # 3. blocks told elsewhere or not needed go, when no step, no source and no section is lost
    moved: dict[str, str | None] = {}
    for item in remove:
        block = blocks.get(str(item.get("block_id")))
        if block is None:
            continue
        number = section_of[block.block_id]
        refs = {c.section_ref for c in block.citations}
        why = None
        if block.kind == "step":
            why = "a step is never taken out"
        elif block.basis == "practice_lesson":
            why = "it is MDRS practice from a staff edit, which only staff take out"
        elif number in (3, 12) or left[number] <= 1:
            why = "its section would be left empty"
        elif not cited_elsewhere(refs, block.block_id):
            why = "a source it cites would no longer be cited"
        if why:
            done["refused"].append(f"remove {block.block_id}: {why}")
            continue
        del blocks[block.block_id]
        left[number] -= 1
        same = str(item.get("same_as") or "")
        moved[block.block_id] = same if same in blocks else None
        done["removed"].append(f"{block.block_id} ({item.get('why')}" + (f", see {same}" if same in blocks else "") + ")")

    # 4. the steps in working order, renumbered, with their open items following them
    renamed: dict[str, str] = {}
    steps = [block_id for block_id, block in blocks.items() if block.kind == "step" and section_of[block_id] == 7]
    wanted = [str(block_id) for block_id in order]
    if wanted and wanted != steps:
        if sorted(wanted) == sorted(steps):
            renamed = {old: f"7.{position}" for position, old in enumerate(wanted, 1)}
            done["reordered"] = [f"{old} is now {new}" for old, new in renamed.items() if old != new]
        else:
            done["refused"].append("reorder the steps: the list did not hold every step exactly once")

    def built(section):
        kept = [blocks[b.block_id] for b in section.blocks if b.block_id in blocks]
        if section.number == 7 and renamed:
            in_order = iter(sorted((b for b in kept if b.kind == "step"), key=lambda b: wanted.index(b.block_id)))
            kept = [next(in_order).model_copy() if b.kind == "step" else b for b in kept]
            kept = [b.model_copy(update={"block_id": renamed[b.block_id]}) if b.block_id in renamed else b for b in kept]
        return section.model_copy(update={"blocks": kept})

    # 5. open items: a writer's item goes when the editor says so; code's own always stay
    dropped = {str(item.get("item")): item for item in drop}
    flags = []
    for flag in draft.flags:
        if flag.flag_id in dropped:
            if flag.raised_by != "writer":
                done["refused"].append(f"drop {flag.flag_id}: code raised it")
            else:
                done["dropped"].append(f"{flag.flag_id} ({dropped[flag.flag_id].get('why')}): {flag.text[:120]}")
                continue
        block_id = flag.block_id
        if block_id in moved:
            block_id = moved[block_id]  # the block that says the same, or the whole draft
        block_id = renamed.get(block_id, block_id)
        flags.append(flag if block_id == flag.block_id else flag.model_copy(update={"block_id": block_id}))
    edited = draft.model_copy(update={"sections": [built(section) for section in draft.sections], "flags": flags})
    return edited, {name: rows for name, rows in done.items() if rows}


def read(draft: Draft, kit: Kit) -> tuple[dict | None, float]:
    """Have the editor read the draft. Returns (its edits, or None when it failed or handed nothing in; the
    seconds it took). Nothing is changed here."""
    handed: list[dict] = []

    @tool(name="submit_edits", context=True)
    def submit_edits(tool_context: ToolContext, remove: list[RemoveIn] | None = None, drop_items: list[DropIn] | None = None,
                     steps_in_order: list[str] | None = None, attach: list[AttachIn] | None = None,
                     not_governing: list[NotGoverningIn] | None = None) -> str:
        """Hand in your edits, once. Leave out any list you have nothing for.

        Args:
            remove: Blocks to take out: told elsewhere, or not needed to do this work.
            drop_items: Open items to drop: duplicates, ones the draft's own cited source answers, noise.
            steps_in_order: Only if the steps are out of working order: every step id of section 7, in the right order.
            attach: Checked findings that no block cites, each with the block whose text it supports as it stands.
            not_governing: Citations whose passage governs something other than what the block says.
        """
        plain = lambda rows: [row.model_dump() if isinstance(row, BaseModel) else dict(row) for row in rows or []]  # noqa: E731
        handed.append({"remove": plain(remove), "drop": plain(drop_items), "order": list(steps_in_order or []),
                       "attach": plain(attach), "not_governing": plain(not_governing)})
        tool_context.agent.cancel(after_current_tools=True)
        return "Edits received. Stop now."

    left = orphans(draft, kit.findings)
    agent = Agent(
        model=kit.make_model(ROLE, "editor"),
        system_prompt=prompts.system_prompt("editor"),
        tools=[submit_edits],
        hooks=[Guard(LIMITS, ("submit_edits",)), kit.tracer(ROLE, "editor")],
        retry_strategy=RetryModelErrors(),
        callback_handler=None,
        name="editor",
    )
    prompt = (f"{prompts.request_text(kit.run.request)}\n\nThe draft:\n\n{shown(draft, kit.findings, left)}\n\n"
              "Read it as the director who must hand it to staff, and call submit_edits once.")
    started = time.monotonic()
    try:
        run_agent(agent, prompt, started + LIMITS.seconds)
    except Exception as error:
        log.warning("the editor did not finish: %s", str(error)[:200])
    finally:
        kit.usage.add(ROLE, agent)
    return (handed[0] if handed else None), round(time.monotonic() - started, 1)


def applied(draft: Draft, kit: Kit, edits: dict | None, seconds: float = 0.0, scope_check: bool = True) -> tuple[Draft, dict]:
    """The draft with the editor's edits applied by code, and the record of it."""
    if not edits:
        return draft, {"note": "the editor handed in no edits", "seconds": seconds}
    from agents.writer import _citation
    edits = dict(edits) if scope_check else {**edits, "not_governing": []}
    edited, done = apply(draft, kit.findings, **edits, cite=lambda finding: _citation(finding, kit))
    done["seconds"] = seconds
    return edited, done


def edit(draft: Draft, kit: Kit, scope_check: bool = True) -> tuple[Draft, dict]:
    """Have the editor read the draft and apply its edits. Returns the draft (unchanged when the editor fails or
    hands nothing in) and a record of what was done."""
    edits, seconds = read(draft, kit)
    return applied(draft, kit, edits, seconds, scope_check)
