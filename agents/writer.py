"""The writers: several agents draft the procedure in the template at the same time, each a group of sections,
from the same checked findings. Code fills in every quote, checks each group's citations the moment it is
handed in, and sends back only what failed, once, to the writer of that group.

One writer used to emit the whole draft as a single tool call, about 100 seconds of the run with nothing to
show until the end. A group of sections now takes 10 to 40 seconds and is shown as soon as it passes.
"""
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Literal

from pydantic import BaseModel, Field, ValidationError
from strands import Agent, tool
from strands.types.tools import ToolContext

from agents import prompts
from agents.authority import AUTHORITY, authority_blocks
from agents.lead import lesson_lines
from agents.researcher import beyond_shown, said_finding
from agents.runner import Guard, Kit, Limits, ModelFailed, RetryModelErrors, plain_errors, run_agent
from checks import named, review
from checks.citation_check import about_sources, check_block, check_finding, missing_numbers
from core.errors import message_for
from core.draft import TEMPLATE_SECTIONS, Block, Citation, Draft, DraftSection, Finding, Flag, Lesson
from core.runs import Plan, WriterStatus, now_exact, step_on, writer_seat
from core.settings import fan_out
from core.sources import Section
from export.marks import pretty_date
from memory.lessons import says_the_same, still_says_before
from toolsets._shared.capture import mark_shown

LIMITS = Limits(seconds=240, tool_calls=12)  # one group of sections; most take under a minute
SUBMISSIONS = 2  # the group as written, then one round of fixes
QUOTES_PER_BLOCK = 2  # words of the held draft a writer may quote itself with one block
# Findings gathered for a group and cited by none of its blocks send it back, once. It was three or more, to save
# the second turn; then a run cited 20 of 23 authorities because one writer left one finding out. Quality comes
# before cost and time, so one is enough.
UNUSED_SENT_BACK = 1
REVIEW = 12      # For staff review: no blocks, only flags
log = logging.getLogger(__name__)
HELD_CHARS = 40000  # held-draft text given in the prompt; past this the writer reads the rest itself
HEADINGS = {h.casefold() for h in ("What the Program Auditor looks for", "Sampling process",
                                    "Tools and instruments", "Steps", "Submission process")}


class DraftFailed(Exception):
    """The writer did not hand in a draft in the required format."""


class QuoteIn(BaseModel):
    section_ref: str = Field(description="The section ref exactly as shown in your prompt.")
    quote: str = Field(description="Exact words copied from that section, 20 to 1200 characters.")


class BlockIn(BaseModel):
    block_id: str = Field(description='"N.p1" for a paragraph, "N.b1" for a bullet, "7.1" for a step.')
    kind: Literal["step", "paragraph", "bullet"]
    text: str
    basis: Literal["cited", "practice_lesson", "none_identified"]
    heading: str | None = Field(default=None, description="Section 7 headings, such as \"Sampling process\".")
    actor: str | None = Field(default=None, description="Steps only: the role that does it.")
    finding_ids: list[str] = Field(default_factory=list, description='Findings that support the block, e.g. ["f-03"].')
    lesson_id: str | None = Field(default=None, description='basis "practice_lesson" only: the lesson it follows.')
    quotes: list[QuoteIn] = Field(default_factory=list, description="Rarely needed. Only for words of the held MDRS "
                                  "draft in your prompt that no finding quotes: one quote at most, 300 characters or "
                                  "fewer. Cite findings by id wherever a finding holds the words.")


class FlagIn(BaseModel):
    type: Literal["missing_reference", "outdated_reference", "conflicting_reference", "open_question"]
    text: str
    block_id: str | None = None


class SectionIn(BaseModel):
    number: int = Field(description="1 to 12, in template order.")
    blocks: list[BlockIn] = Field(default_factory=list)
    # Writers often hand in their items for staff inside a section rather than beside the sections. They are
    # taken from either place, so a submission is never refused, and written again in full, for that alone.
    flags: list[FlagIn] = Field(default_factory=list, description="Items for staff review on this section, if "
                                "not in the top-level flags.")


def split_flags(sections: list, flags: list | None) -> tuple[list[dict], list]:
    """The sections without any items for staff held inside them, and every item: the top-level ones first."""
    plain = [_plain(section) for section in sections]
    inside = [flag for section in plain for flag in (section.pop("flags", None) or [])]
    return plain, [*(flags or []), *inside]


def label_for(section: Section) -> str:
    label = section.citation
    if section.heading and section.heading.casefold() not in label.casefold():
        label += f" ({section.heading})"
    if section.kind == "practice":
        label += " [MDRS practice]"
    return label


def finding_line(finding: Finding, kit: Kit) -> str:
    section = kit.run.store.get(finding.section_ref)
    label = label_for(section) if section else finding.section_ref
    status = f"status {section.status}" + (f": {section.status_note}" if section and section.status_note else "") \
        if section else "status unknown"
    scope = "".join(f"\n  {name}: {value}" for name, value in (("names as responsible", finding.who),
                                                               ("governs", finding.governs)) if value)
    home = home_of(finding) if step_on(kit.run.request.setup, "one_home") else None
    place = "background only" if finding.bears == "background" else f"belongs to section {home}" if home else ""
    return (f"{finding.finding_id} | {label} | {status}" + (f" | {place}" if place else "")
            + f"\n  point: {finding.point}{scope}\n  quote: \"{finding.quote}\"")


def home_of(finding: Finding) -> int | None:
    """The one template section a finding belongs to: the first its researcher tagged that a writer writes.
    That section states the fact; the others point to it. None when the researcher tagged none."""
    return next((number for number in finding.sections if number not in (AUTHORITY, REVIEW)), None)


def _citation(finding: Finding, kit: Kit) -> Citation:
    section = kit.run.store.get(finding.section_ref)
    return Citation(section_ref=finding.section_ref, quote=finding.quote,
                    label=label_for(section) if section else finding.section_ref, check="verified")


def _distinct(findings, kit: Kit) -> list[Citation]:
    """The block's citations, one per distinct section and quote. Two quotes from one section are both kept,
    so the number check sees every number they hold."""
    by_quote: dict[tuple[str, str], Citation] = {}
    for finding in findings:
        by_quote.setdefault((finding.section_ref, finding.quote), _citation(finding, kit))
    return list(by_quote.values())


def _lesson_problem(where: str, data: dict, lessons: dict[str, Lesson]) -> str | None:
    lesson_id = data.get("lesson_id")
    if data["basis"] != "practice_lesson":
        return f"- {where}: lesson_id is only for basis \"practice_lesson\"" if lesson_id else None
    if not lessons:
        return f"- {where}: basis \"practice_lesson\" needs a lesson, and this run has none"
    if lesson_id not in lessons:
        return (f"- {where}: basis \"practice_lesson\" needs the lesson_id it follows, one of: "
                f"{', '.join(lessons)}")
    extra = missing_numbers(data["text"], [lessons[lesson_id].after])
    if extra:
        return (f"- {where}: says {', '.join(extra)}, which lesson {lesson_id} does not; "
                "use the lesson's own numbers or leave the number out")
    return None


def _repeats_lesson(data: dict, lessons: dict[str, Lesson]) -> Lesson | None:
    """The newest lesson whose words a block gives with no source: the words are staff's, so the block is that
    lesson's MDRS practice even when the writer forgot to say so."""
    text = str(data.get("text") or "")
    newest = sorted(lessons.values(), key=lambda lesson: (lesson.date, lesson.lesson_id), reverse=True)
    return next((lesson for lesson in newest if lesson.after.strip() and says_the_same(text, lesson.after)), None)


def ignored_lesson(block: Block, lessons: list[Lesson]) -> Lesson | None:
    """The newest lesson whose earlier words this part still gives, when the part does not follow a lesson."""
    if block.basis == "practice_lesson":
        return None
    newest = sorted(lessons, key=lambda lesson: (lesson.date, lesson.lesson_id), reverse=True)
    return next((lesson for lesson in newest if still_says_before(block.text, lesson)), None)


def _clipped(text: str, most: int = 300) -> str:
    text = " ".join(text.split())
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + "..."


def lesson_doubts(blocks: list[Block], lessons: list[Lesson], flags: list[dict] = ()) -> list[dict]:
    """The open items code raises for staff's lessons, so a lesson never shapes a part, or fails to, in silence:
    - on a part that follows a lesson code doubts (the part staff edited cited a source whose quote was not found,
      or whose words do not hold a number the edit states): practice must not stand silently against a source;
    - on a part that still gives the words staff changed, without following their edit and without a writer's
      item saying why: staff see that their edit was not taken up, and decide which wording stands."""
    doubts = {lesson.lesson_id: lesson for lesson in lessons if lesson.doubt}
    argued = {f.get("block_id") for f in flags if f.get("type") == "conflicting_reference"}
    items = []
    for block in blocks:
        lesson = doubts.get(block.lesson_id) if block.basis == "practice_lesson" else None
        if lesson is not None:
            items.append({"type": "open_question", "block_id": block.block_id, "raised_by": "code",
                          "text": f"This part follows a staff edit of {pretty_date(lesson.date)} (MDRS practice). "
                                  f"{lesson.doubt}"})
        elif block.block_id not in argued and (lesson := ignored_lesson(block, lessons)) is not None:
            items.append({"type": "open_question", "block_id": block.block_id, "raised_by": "code",
                          "text": f"In an earlier draft of this procedure staff changed these words, on "
                                  f"{pretty_date(lesson.date)}, to: \"{_clipped(lesson.after)}\" This part keeps the "
                                  "earlier wording. Staff decide which stands."})
    return items


def _quoted(quotes: list, kit: Kit) -> tuple[list[str], list[str]]:
    """Findings made from the quotes a writer gave with a block (words of the held MDRS draft shown in its
    prompt). Each is checked like a researcher's finding. Returns the finding ids, or the problems."""
    ids, problems = [], []
    for item in quotes[:QUOTES_PER_BLOCK]:  # more than this is left out: findings are the way to cite at length
        item = _plain(item)
        ref, quote = str(item.get("section_ref") or "").strip(), str(item.get("quote") or "").strip()
        try:
            finding = Finding(finding_id="new", angle="writer", point="Quoted by the writer from the text in front of it.",
                              section_ref=ref, quote=quote)
        except ValidationError:
            problems.append(f"the quote from {ref or 'no section'} must be 20 to 1200 characters")
            _refused(kit, ref, quote)
            continue
        result = check_finding(finding, kit.run.store, kit.run.read_log)
        if not result.ok:
            problems.append(f"the quote from {ref} was not accepted: {result.reason}. {result.message} Copy the words "
                            "exactly as your prompt shows them, or leave the quote out.")
            _refused(kit, ref, quote)
            continue
        if (beyond := beyond_shown(kit.run, finding)):
            problems.append(f"the quote from {ref} was not accepted: not_read_this_run. {beyond}")
            _refused(kit, ref, quote)
            continue
        before = len(kit.findings)
        kept = kit.keep(finding, once=True)
        if len(kit.findings) > before:
            said_finding(kit, kept)
        ids.append(kept.finding_id)
    return ids, problems


def _refused(kit: Kit, ref: str, quote: str) -> None:
    """Count on the run's status a writer's own quote that code refused (agents/progress.py). Never raises."""
    progress = getattr(kit, "progress", None)
    if progress is not None:
        try:
            progress.writer_refused(ref, quote)
        except Exception:
            log.warning("a refused quote could not be counted", exc_info=True)


def build_blocks(number: int, blocks: list[dict], kit: Kit,
                 lessons: dict[str, Lesson] | None = None) -> tuple[list[Block], list[str]]:
    lessons = lessons or {}
    built, problems = [], []
    for position, data in enumerate(blocks):
        where = f"section {number}, block {data.get('block_id') or position + 1}"
        ids = list(data.get("finding_ids") or [])
        quoted, quote_problems = _quoted(data.get("quotes") or [], kit)
        if quote_problems:
            problems += [f"- {where}: {problem}" for problem in quote_problems]
            continue
        ids += [i for i in quoted if i not in ids]
        unknown = [i for i in ids if i not in kit.findings]
        if unknown:
            problems.append(f"- {where}: cites {', '.join(unknown)}, which is not a finding from this run. "
                            "Cite only the finding ids you were given, or call add_finding first.")
            continue
        basis = data["basis"]
        if ids and basis != "cited":
            problems.append(f"- {where}: it has finding ids, so basis must be \"cited\"")
            continue
        if not ids and basis == "cited":
            problems.append(f"- {where}: basis is \"cited\" but it has no finding ids; cite a finding "
                            "or use \"none_identified\"")
            continue
        if basis == "none_identified" and not data.get("lesson_id") and (lesson := _repeats_lesson(data, lessons)):
            data, basis = {**data, "basis": "practice_lesson", "lesson_id": lesson.lesson_id}, "practice_lesson"
        if (problem := _lesson_problem(where, data, lessons)):
            problems.append(problem)
            continue
        if data["kind"] != "step" and data["text"].strip().rstrip(":").casefold() in HEADINGS:
            problems.append(f"- {where}: \"{data['text'].strip()}\" is a heading; put it in the `heading` field of "
                            "the block it introduces instead of making a block of it")
            continue
        heading = data.get("heading") or ("Steps" if data["kind"] == "step" else None)
        lesson = lessons.get(data.get("lesson_id")) if basis == "practice_lesson" else None
        try:
            built.append(Block(block_id=data["block_id"].strip(), kind=data["kind"], heading=heading,
                               actor=data.get("actor"), text=data["text"].strip(), basis=basis,
                               lesson_id=lesson.lesson_id if lesson else None,
                               lesson_date=lesson.date if lesson else None,
                               citations=_distinct((kit.findings[i] for i in ids), kit)))
        except ValidationError as error:
            problems.append(plain_errors(error).replace("- ", f"- {where}: ", 1))
    return built, problems


def headings_once(blocks: list[Block]) -> list[Block]:
    """A heading starts a run of blocks, so it is kept only where it changes ("Steps" once, not on every step)."""
    current, result = None, []
    for block in blocks:
        if block.heading and block.heading == current:
            block = block.model_copy(update={"heading": None})
        elif block.heading:
            current = block.heading
        result.append(block)
    return result


_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")
NO_STEPS = ("This draft has no steps: the writer did not write the procedure itself. Write the steps (who does what, from "
            "setting the sample to submitting results) before using it.")


def clean(text):
    """Model text without control characters or broken characters, which break the saved draft and the Word file."""
    if not isinstance(text, str):
        return text
    return re.sub(r" {2,}", " ", _CONTROL.sub(" ", text))


def one_line(text: str) -> str:
    return " ".join(clean(text or "").split())


def _cleaned(sections: list, flags: list) -> tuple[list[dict], list[dict]]:
    """What a writer handed in, without broken characters and without the run's own reference numbers in the
    words staff read ("... as the manual says (f-20)"): a finding id belongs in finding_ids, and code prints
    the citation."""
    def words(name: str, value):
        return review.plain_item(clean(value)) if name == "text" and isinstance(value, str) else clean(value)

    sections = [dict(_plain(s), blocks=[{k: words(k, v) for k, v in _plain(b).items()} for b in _plain(s).get("blocks", [])])
                for s in sections]
    return sections, [{k: words(k, v) for k, v in _plain(f).items()} for f in flags]




# One group of sections ------------------------------------------------------------------------

@dataclass(frozen=True)
class Group:
    """The template sections one writer writes."""
    name: str
    numbers: tuple[int, ...]

    @property
    def review(self) -> bool:
        return self.numbers == (REVIEW,)

    def titles(self) -> str:
        return ", ".join(f"section {n} ({TEMPLATE_SECTIONS[n - 1]})" for n in self.numbers)


# Section 3 (Authority) is built by code. Section 7 is the longest, so it has a writer to itself.
GROUPS = (
    Group("Title, purpose and review types", (1, 2, 6)),
    Group("Roles and standards", (4, 5)),
    Group("Procedure", (7,)),
    Group("Escalation and reporting", (8, 9)),
    Group("Training and records", (10, 11)),
    Group("For staff review", (REVIEW,)),
)


# Fewer writers, each with more to write: slower, and a little cheaper (TB_WRITERS=4, core/settings.py).
FEWER_GROUPS = (
    Group("Title, purpose, roles and standards", (1, 2, 4, 5, 6)),
    Group("Procedure", (7,)),
    Group("Reporting, training and records", (8, 9, 10, 11)),
    Group("For staff review", (REVIEW,)),
)


def groups_now(setting=None) -> tuple[Group, ...]:
    """The writers of a run, as its fan-out has them (the settings, or the run's own setup)."""
    return FEWER_GROUPS if (setting or fan_out()).writers == 4 else GROUPS


def group_of(number: int, groups: tuple[Group, ...] | None = None) -> Group | None:
    return next((group for group in groups or groups_now() if number in group.numbers), None)


def owner(finding: Finding, groups: tuple[Group, ...] | None = None) -> Group | None:
    """The group a finding was gathered for: the one that writes the first template section it is tagged
    with. Section 3 lists what the others cite and section 12 holds flags, so they own no findings."""
    for number in finding.sections:
        group = group_of(number, groups)
        if group is not None and not group.review:
            return group
    return None


def repaired(row: dict, kit: Kit, lessons: dict) -> dict:
    """A block that did not come in the required format, put right as far as code can without changing a word of
    its text: finding ids that do not exist and quotes that failed are taken off, the basis is set from what is
    left, and a step with no actor gets the first role its text names. What it cited may be thinner; a flag
    says so."""
    row = dict(row)
    ids = [i for i in row.get("finding_ids") or [] if i in kit.findings]
    row["finding_ids"], row["quotes"] = ids, []
    lesson = row.get("lesson_id") if row.get("basis") == "practice_lesson" and row.get("lesson_id") in lessons else None
    if lesson and _lesson_problem("block", row, lessons):
        lesson = None
    row["lesson_id"] = lesson
    row["basis"] = "cited" if ids else "practice_lesson" if lesson else "none_identified"
    if lesson:
        row["finding_ids"] = []
        row["basis"] = "practice_lesson"
    if row.get("kind") == "step" and not (row.get("actor") or "").strip():
        row["actor"] = review.first_role(str(row.get("text") or "")) or "[to be set]"
    return row


def _repaired_flag(block_id: str) -> dict:
    return {"type": "missing_reference", "block_id": block_id, "raised_by": "code",
            "text": "Part of what this block cited did not come in a form that could be checked, so it was taken off. "
                    "Its text is as written. Check what supports it."}


def _left_out(where: str) -> dict:
    return {"type": "open_question", "block_id": None, "raised_by": "code",
            "text": f"A block of {where} was left out because it did not come in the required format. Check that "
                    "nothing is missing there."}


def build_group(numbers: tuple[int, ...], sections: list[dict], flags: list[dict], plan: Plan, kit: Kit,
                last_try: bool = False) -> tuple[list[DraftSection], list[dict], list[str]]:
    """Turn one writer's submission into its template sections, or list every problem with it.

    Returns (sections, flags, problems). With problems and not the last try, nothing is kept. On the last try
    a block that is still malformed is left out with a flag saying so, a missing section is left empty, and a
    section 7 without steps is kept with a flag at the top: one bad block never sinks the group."""
    problems: list[str] = []
    code_flags: list[dict] = []
    sections, flags = _cleaned(sections, flags)
    lessons = {lesson.lesson_id: lesson for lesson in plan.lessons}
    given = [s.get("number") for s in sections]
    missing = [n for n in numbers if n not in given]
    extra = sorted({n for n in given if n not in numbers or given.count(n) > 1}, key=str)
    if (missing or extra) and not last_try:
        wanted = "sections 1 to 12" if len(numbers) == len(TEMPLATE_SECTIONS) else \
            "section" + ("s " if len(numbers) > 1 else " ") + ", ".join(map(str, numbers))
        problems.append(f"- sections: give each of {wanted} exactly once"
                        + (f"; missing {missing}" if missing else "") + (f"; repeated or unknown {extra}" if extra else ""))
    built: list[DraftSection] = []
    seen_ids: set[str] = set()
    by_number: dict[int, dict] = {}
    for data in sections:
        by_number.setdefault(data.get("number"), data)
    for number in numbers:
        data = by_number.get(number, {"number": number, "blocks": []})
        rows = [] if number in (AUTHORITY, REVIEW) else list(data.get("blocks", []))
        kept_rows = []
        for position, row in enumerate(rows):
            block_id = str(row.get("block_id") or "").strip()
            where = f"section {number}, block {block_id or position + 1}"
            problem = None
            if not block_id.startswith(f"{number}."):
                problem = f"- {where}: a block of section {number} has an id that starts with \"{number}.\""
            elif block_id in seen_ids:
                problem = f"- {where}: this block id is used twice; give each block its own id"
            if problem:
                problems.append(problem)
                continue
            seen_ids.add(block_id)
            kept_rows.append(row)
        if last_try:  # a block that is still malformed is repaired where code can, so no step of the work is lost
            blocks = []
            for row in kept_rows:
                built_row, row_problems = build_blocks(number, [row], kit, lessons)
                if row_problems:
                    built_row, row_problems = build_blocks(number, [repaired(row, kit, lessons)], kit, lessons)
                    if built_row:
                        code_flags.append(_repaired_flag(built_row[0].block_id))
                problems += row_problems
                blocks += built_row
            if len(blocks) < len(rows):
                code_flags.append(_left_out(f"section {number} ({TEMPLATE_SECTIONS[number - 1]})"))
        else:
            blocks, block_problems = build_blocks(number, kept_rows, kit, lessons)
            problems += block_problems
        built.append(DraftSection(number=number, title=TEMPLATE_SECTIONS[number - 1], blocks=headings_once(blocks)))

    block_ids = {b.block_id for s in built for b in s.blocks}
    flags = [dict(f, block_id=None) if (f.get("block_id") or "").startswith(f"{AUTHORITY}.") else f for f in flags]
    flagged = {(f.get("type"), f.get("block_id")) for f in flags}
    written = [b for s in built for b in s.blocks]
    if not last_try:
        for block in written:
            if block.kind == "step" and block.basis == "none_identified" and ("missing_reference", block.block_id) not in flagged:
                problems.append(f"- block {block.block_id}: a step with no authority needs a missing_reference flag "
                                "on that block saying what authority seems needed")
    if 7 in numbers and not any(b.kind == "step" for b in written):
        if not last_try or not written:
            problems.append("- section 7: the procedure has no steps. Write the steps (kind \"step\", ids 7.1, 7.2, ...) "
                            "and send section 7 again")
        else:
            code_flags.insert(0, {"type": "open_question", "block_id": None, "text": NO_STEPS, "raised_by": "code"})
    if problems and not last_try:
        return [], [], problems
    if problems and last_try and not written and not flags and 7 in numbers:
        return [], [], problems
    kept_flags = code_flags + [dict(f, raised_by="writer", block_id=(f.get("block_id") or None)) for f in flags]
    for flag in kept_flags:
        if flag.get("block_id") and flag["block_id"] not in block_ids and len(numbers) < len(TEMPLATE_SECTIONS):
            flag["block_id"] = None  # a flag on a block of another writer, or one that was left out
    return built, kept_flags, []


def make_draft(title: str, sections: list[DraftSection], flags: list[dict], plan: Plan, kit: Kit) -> Draft:
    """One Draft from the written sections: section 3 built by code, flags numbered, nothing left dangling."""
    by_number = {section.number: section for section in sections}
    ordered = [by_number.get(n) or DraftSection(number=n, title=TEMPLATE_SECTIONS[n - 1])
               for n in range(1, len(TEMPLATE_SECTIONS) + 1)]
    for section in ordered:
        if section.number == AUTHORITY:
            section.blocks = authority_blocks(ordered, kit.run.store)
    block_ids = {b.block_id for s in ordered for b in s.blocks}
    flags = [*flags, *lesson_doubts([b for s in ordered for b in s.blocks], plan.lessons, flags)]
    code_first = sorted(flags, key=lambda f: f.get("raised_by") != "code" or f.get("text") != NO_STEPS)
    built = [Flag(flag_id=f"flag-{n}", type=f["type"], text=one_line(f["text"]), raised_by=f.get("raised_by", "writer"),
                  block_id=f.get("block_id") if f.get("block_id") in block_ids else None)
             for n, f in enumerate(code_first, 1) if one_line(f.get("text", ""))]
    all_blocks = [b for s in ordered for b in s.blocks]
    return Draft(run_id=kit.run.run_id, title=title, procedure_kind=plan.procedure_kind, sections=ordered,
                 flags=built, model=kit.run.model_id,
                 lessons_applied=list(dict.fromkeys(b.lesson_id for b in all_blocks if b.lesson_id)))


def working_title(title: str | None, kit: Kit) -> str:
    return one_line(title or "") or "Draft procedure: " + one_line(kit.run.request.request)[:100]


def build_draft(title: str, sections: list[dict], flags: list[dict], plan: Plan, kit: Kit,
                last_try: bool = False) -> tuple[Draft | None, list[str]]:
    """A whole draft from one submission of all 12 sections, or every problem with it. The writers hand in
    groups of sections (build_group); this is the same check over all of them at once."""
    problems = []
    title = one_line(clean(title))
    if not title:
        if last_try:
            title = working_title(None, kit)
        else:
            problems.append("- title: give the procedure a name")
    numbers = tuple(range(1, len(TEMPLATE_SECTIONS) + 1))
    built, kept_flags, group_problems = build_group(numbers, sections, flags, plan, kit, last_try)
    problems += group_problems
    if problems:
        return None, problems
    try:
        return make_draft(title, built, kept_flags, plan, kit), []
    except ValidationError as error:
        return None, [plain_errors(error)]


def _plain(block) -> dict:
    return block.model_dump() if isinstance(block, BaseModel) else dict(block)


def replace_raw_blocks(sections: list, blocks: list) -> tuple[list[dict], list[str]]:
    """The submitted sections with blocks replaced by id, and the ids that were not in them."""
    by_id = {_plain(b)["block_id"]: _plain(b) for b in blocks}
    found = set()
    result = []
    for section in sections:
        section = _plain(section)
        rows = []
        for block in section.get("blocks", []):
            block = _plain(block)
            if block.get("block_id") in by_id:
                found.add(block["block_id"])
                block = by_id[block["block_id"]]
            rows.append(block)
        result.append(dict(section, blocks=rows))
    return result, [block_id for block_id in by_id if block_id not in found]


def _ids_for(block: Block, kit: Kit) -> list[str]:
    ids = []
    for citation in block.citations:
        for finding in kit.findings.values():
            if finding.section_ref == citation.section_ref and finding.quote == citation.quote:
                ids.append(finding.finding_id)
                break
    return ids




def held_text(plan: Plan, kit: Kit) -> str:
    """The held MDRS draft, part by part with its text, so a writer can cite it without reading it first.
    Code records each part shown as read, as a tool would."""
    if plan.procedure_kind != "existing" or not plan.held_draft_ref:
        return "This is a new procedure: the library holds no MDRS draft of it."
    store = kit.run.store
    source_id = plan.held_draft_ref.partition("#")[0]
    parts, shown, left = [], 0, []
    for section_id, heading in store.list_source(source_id):
        ref = f"{source_id}#{section_id}"
        section = store.get(ref)
        if section is None or shown + len(section.text) > HELD_CHARS:
            left.append(f"- {ref}: {heading}")
            continue
        shown += len(section.text)
        mark_shown(kit.run, ref, 0, len(section.text))
        parts.append(f"### {heading}\nSection ref: {ref}\n{section.text}")
    text = ("This is an existing procedure. The library holds MDRS's draft of it; its parts follow. Keep what "
            "the draft says unless a finding contradicts it, and cite the findings that quote it (they are marked "
            "MDRS practice). Only where no finding holds the words you need, give them in the block's `quotes` "
            "with the section ref shown here: one short quote. Write only the kind of review the request asks "
            "for. It is MDRS practice, not law.\n\n" + "\n\n".join(parts))
    if left:
        text += "\n\nParts not shown here; read them with read_section:\n" + "\n".join(left)
    return text


@dataclass
class Brief:
    """What every writer of one run is given."""
    plan: Plan
    findings: list[Finding]
    kit: Kit
    gaps: list[str] = field(default_factory=list)
    title: str = ""
    held: str = ""
    steps: list[str] = field(default_factory=list)  # the outline's steps of section 7, in working order (agents/outline.py)

    shared: str = ""

    def __post_init__(self):
        self.title = working_title(self.title or self.plan.title, self.kit)
        self.held = self.held or held_text(self.plan, self.kit)
        self.shared = self._shared()

    def _shared(self) -> str:
        """What every writer of the run is given, word for word the same, so that Bedrock keeps it once and
        the writers that start a moment after the first read it from the cache: the request, the held draft,
        the template, every finding and the gaps. What differs between writers comes after it."""
        plan, kit = self.plan, self.kit
        angles = "\n".join(f"- {a.name}: {a.question}" for a in plan.angles)
        lessons = ("\n" + lesson_lines(plan.lessons)) if plan.lessons else "none"
        gaps = "\n".join(f"- {gap}" for gap in self.gaps) or "none"
        return "\n\n".join([
            prompts.request_text(kit.run.request),
            f"The procedure's working title: {self.title}",
            self.held,
            f"Research angles:\n{angles}",
            f"Lessons from staff edits (MDRS practice): {lessons}",
            f"The template:\n\n{prompts.template()}",
            f"Checked findings ({len(self.findings)}). Cite them by id:\n\n"
            + "\n".join(finding_line(f, kit) for f in self.findings),
            "Gaps the researchers reported:\n" + gaps,
            *(["The steps of section 7, planned in working order before writing began:\n"
               + "\n".join(f"{n}. {step}" for n, step in enumerate(self.steps, 1))] if self.steps else []),
        ])


class GroupWriter:
    """One writer agent for one group of sections: writes them, then may fix what code sends back, once."""

    def __init__(self, group: Group, brief: Brief, on_ready: Callable[["GroupWriter"], None] | None = None,
                 on_state: Callable[[WriterStatus], None] | None = None):
        self.group = group
        self.brief = brief
        self.plan, self.kit = brief.plan, brief.kit
        self.on_ready = on_ready
        self.on_state = on_state
        self.state = WriterStatus(name=group.name, sections=list(group.numbers), returned=0)
        self.sections: list[DraftSection] | None = None  # checked by code, once accepted
        self.flags: list[dict] = []
        self.title: str | None = None       # the writer of section 1 may name the procedure
        self.attempts = 0
        self.problems: list[list[str]] = []  # what code returned for each submission, kept for diagnosis
        self.pending: tuple[list[dict], list[dict]] | None = None  # a submission sent back for fixes
        self.failure: str | None = None      # a model failure code, when the model service failed
        self.unused: list[str] = []          # findings gathered for this group that no block cites
        self.answering = threading.Event()   # set when the model's answer begins, or the writer has ended
        self.held: list = []                 # items for staff handed in with no blocks, kept for the next submission
        self.held_once = False
        self._lock = threading.RLock()       # the writer's tool calls of one turn run at the same time
        # "writer", or "writer:N" when the recipe gives this group a model or effort of its own (core/runs.py)
        self.seat = writer_seat(group.numbers, getattr(getattr(self.kit.run, "request", None), "setup", None))
        self.agent = self._agent()

    @property
    def done(self) -> bool:
        return self.sections is not None

    def _say(self, state: str, citations: int | None = None) -> None:
        """Tell the run's status where this writer is: waiting, working, checking, done or failed."""
        stamp = now_exact()
        if state != "waiting" and self.state.started is None:
            self.state.started = stamp
        if state in ("done", "failed") and self.state.ended is None:
            self.state.ended = stamp
        self.state.state = state
        if citations is not None:
            self.state.citations = citations
        if self.on_state:
            try:
                self.on_state(self.state.model_copy())
            except Exception:
                log.warning("the state of the writer of %s could not be shown", self.group.name, exc_info=True)

    def own_findings(self) -> list[Finding]:
        """The findings this group states: those that belong to its sections and govern the work asked for."""
        groups = groups_now(getattr(self.kit.run, "fan_out", None))
        return [f for f in self.brief.findings if owner(f, groups) == self.group and f.bears != "background"]

    def _mine(self, finding: Finding) -> bool:
        return home_of(finding) in self.group.numbers

    # What comes back to the writer ---------------------------------------------------------------

    def _check(self, sections: list[DraftSection]) -> tuple[list[DraftSection], list[str]]:
        """Check every citation by code, and that each authority a block names is cited by that block."""
        store, read_log = self.kit.run.store, self.kit.run.read_log
        block_ids = tuple(b.block_id for s in sections for b in s.blocks)
        problems, checked = [], []
        for section in sections:
            blocks = []
            for block in section.blocks:
                block = check_block(block, store, read_log, block_ids) if block.citations else block
                reasons = self._why_failed(block, block_ids)
                if reasons:
                    problems.append(f"- section {section.number}, block {block.block_id}: failed the citation check. "
                                    f"{reasons} Cite a finding whose quote supports the text, or take out the number "
                                    "or claim the quotes do not support.")
                for name in named.uncited(block, store):
                    problems.append(f"- section {section.number}, block {block.block_id}: names {name.name} but cites "
                                    f"no finding from it. {self._where_held(name)}")
                problems += self._reading_problems(section.number, block)
                if (lesson := ignored_lesson(block, self.plan.lessons)) is not None:
                    problems.append(f"- section {section.number}, block {block.block_id}: it gives the words staff "
                                    f"changed in lesson {lesson.lesson_id} (staff edit on {lesson.date}). Follow the "
                                    "edit: send the block again with the lesson's \"after\" words, basis "
                                    f"\"practice_lesson\" and lesson_id {lesson.lesson_id}. Only if a finding here "
                                    "says otherwise, keep it and raise a conflicting_reference flag on it naming the "
                                    "staff edit.")
                blocks.append(block)
            checked.append(section.model_copy(update={"blocks": blocks}))
            if (long := review.too_long(checked[-1])):
                problems.append(long)
            if section.number not in (4, 7):  # roles are listed one a block, and each step cites what it checks
                for title, ids in review.one_extract_a_block(checked[-1], store):
                    problems.append(f"- section {section.number}: blocks {', '.join(ids)} each tell back one passage of "
                                    f"{title}. A procedure is not a digest of its sources: say what that source asks "
                                    "of this work in one block (two at most) that cites the findings together, list "
                                    "the others in `remove`, and leave out what this work does not need.")
        steps = [block for section in checked for block in section.blocks if block.kind == "step"]
        for sends, makes, paper in review.sent_before_made(steps):
            problems.append(f"- block {sends}: it sends the {paper} on before block {makes} makes it. Put the steps in "
                            "the order the work is done: send both again with their texts in the right order.")
        for block_id, twin in review.repeated(checked):
            problems.append(f"- block {block_id}: it says the same as block {twin}. Keep one of them: list the other in "
                            "`remove`, or send it again with what differs.")
        return checked, problems

    def _reading_problems(self, number: int, block: Block) -> list[str]:
        """What a careful reader would send back (checks/review.py): law called MDRS practice, and a duty moved
        from the officer the source names to another title."""
        problems = []
        where = f"- section {number}, block {block.block_id}"
        if (law := review.practice_named_law(block, self.kit.run.store)):
            problems.append(f"{where}: it calls MDRS practice what {law} says. A law, a rule or a standard is never "
                            "MDRS practice, even where an MDRS document repeats it. Say that the law requires it, and "
                            "keep \"MDRS practice\" for what only MDRS's own documents say.")
        cited = [self.kit.findings[i] for i in _ids_for(block, self.kit) if i in self.kit.findings]
        if (background := review.only_background(cited)):
            problems.append(f"{where}: it rests only on {background.finding_id}, which is background: its source governs "
                            f"{background.governs or 'something else'}, not the work this procedure is for. Take the "
                            "block out (list it in `remove`). If staff must decide whether that rule applies here, "
                            "raise one open question that names it.")
        elif step_on(self.kit.run.request.setup, "one_home") and (elsewhere := review.restates(block, cited, self._mine, home_of)):
            problems.append(f"{where}: its findings belong to section {elsewhere}, which states them in full. Say a "
                            f"fact once: here, point to section {elsewhere} in one sentence, or take the block out.")
        if (citation := review.exception_dropped(block)):
            rest = review.goes_on(citation, self.kit.run.store)
            problems.append(f"{where}: it gives a number from {citation.label} without the exception that source "
                            f"allows (\"{citation.quote[-80:]}\"" + (f", which goes on: \"{rest}\"" if rest else "")
                            + "). Say the exception in the text, or the check would report what the source allows.")
        for sentence in review.says_nothing_exists(block.text):
            if review.unscoped(sentence):
                problems.append(f"{where}: \"{sentence[:120]}\" says that no requirement exists. A draft cannot know "
                                "that. Say that none was found in the sources read, write [to be set], and raise the "
                                "question for staff.")
                break
        if (held := [f for f in review.findings_with_periods(block.text, list(self.kit.findings.values()))
                     if f.finding_id not in {c.finding_id for c in cited}]):
            problems.append(f"{where}: it says no period or deadline was found. Check these findings first, which set "
                            "one: " + "; ".join(f"{f.finding_id} ({f.point})" for f in held) + ". If one covers the "
                            "point, cite it and give its period with its conditions; if none does, leave the block.")
        for finding in review.officer_left_out(block, cited):
            problems.append(f"{where}: it cites {finding.finding_id}, whose source puts this on \"{finding.who}\", and "
                            "the text gives it to another title without naming that officer. Keep the source's own "
                            f"officer in the text (\"the {finding.who}\"); if the procedure must say who that is at "
                            "MDRS, write [MDRS role to be confirmed]. If the sentence is about something else, do not "
                            "cite that finding for it.")
        return problems

    def _why_failed(self, block: Block, block_ids: tuple[str, ...]) -> str:
        """Why a block failed the citation check, in the words staff would be shown; empty when it passed."""
        bad = [c for c in block.citations if c.check != "verified"]
        if not bad:
            return ""
        parts = []
        if any(c.reason == "number_not_in_quote" for c in bad):
            quotes = [c.quote for c in block.citations if c.check == "verified" or c.reason == "number_not_in_quote"]
            numbers = missing_numbers(block.text, quotes, block_ids, about_sources(block, self.kit.run.store))
            parts += [message_for("number_not_in_quote", number=number) for number in numbers or ["a number"]]
        parts += [f"{c.label}: {message_for(c.reason)}" for c in bad if c.reason != "number_not_in_quote"]
        return " ".join(dict.fromkeys(parts))

    def _where_held(self, name: named.Named) -> str:
        """Which findings hold a named authority, so the writer can cite it; or that none does."""
        held = []
        for finding in self.kit.findings.values():
            section = self.kit.run.store.get(finding.section_ref)
            label = f"{section.citation if section else ''} | {finding.section_ref.replace('#', ' ')}".lower()
            if name.cited_by([label]):
                held.append(finding.finding_id)
        if held:
            return f"Add {' or '.join(held[:4])} to its finding_ids, or take the name out of the text."
        return ("No finding holds it, so take the name out of the text (say what the cited sources say instead). "
                "If staff should look at it, raise a flag that names it.")

    def _unused(self, sections: list[DraftSection]) -> list[Finding]:
        """Findings gathered for this group whose section no block of the group cites."""
        cited = {c.section_ref for s in sections for b in s.blocks for c in b.citations}
        seen, rows = set(), []
        for finding in self.own_findings():
            if finding.section_ref not in cited and finding.section_ref not in seen:
                seen.add(finding.section_ref)
                rows.append(finding)
        return rows

    def _take(self, sections: list, flags: list, tool_context: ToolContext | None) -> str:
        """Check one submission. With problems and a try left, it is kept and only the blocks named need
        sending again. On the last try what stands is accepted: failed citations stay marked for staff."""
        self.attempts += 1
        self._say("checking")
        last = self.attempts >= SUBMISSIONS
        sections = [_plain(s) for s in sections]
        flags = [_plain(f) for f in flags]
        built, kept_flags, problems = build_group(self.group.numbers, sections, flags, self.plan, self.kit, last)
        checked: list[DraftSection] = []
        unused: list[Finding] = []
        if not problems:
            checked, check_problems = self._check(built)
            unused = self._unused(checked)
            problems = [] if last else check_problems
        self.problems.append(problems + ([f"not cited: {', '.join(f.finding_id for f in unused)}"] if unused else []))
        if not last and (problems or len(unused) >= UNUSED_SENT_BACK):
            self.pending = (sections, flags)
            self.state.returned = (self.state.returned or 0) + 1  # code sends the sections back to be fixed
            self._say("working", sum(len(b.citations) for s in checked for b in s.blocks) or None)  # back to the writer
            lines = []
            if problems:
                lines.append("Not accepted yet. Fix each item below:\n" + "\n".join(problems))
            if unused:
                lines.append("These findings belong to your sections and no block cites them:\n"
                             + "\n".join(f"- {f.finding_id}: {f.point}" for f in unused[:12])
                             + "\nWhere one supports what a block already says, send that block again with it added "
                               "to finding_ids: that costs no words. Add one short block only for a requirement of "
                               "this work that no block states. Leave out only what governs something else.")
            lines.append("Your sections are kept. Call fix_blocks once with only the blocks that change (same block "
                         "ids; a new block gets a new id) and any flags to add. If nothing needs to change, call "
                         "fix_blocks with no blocks.")
            return "\n\n".join(lines)
        if problems:  # the last try could not be built at all
            if tool_context is not None:
                tool_context.agent.cancel(after_current_tools=True)
            return "The sections were not accepted a second time. Stop now."
        self._accept(checked, kept_flags, unused)
        if tool_context is not None:
            tool_context.agent.cancel(after_current_tools=True)
        return "Accepted. Stop now."

    def _hold(self, items: list) -> str:
        """Items for staff handed in with no blocks. Before the sections are accepted they wait for the next
        submission; after it they join the accepted items, on this writer's own blocks or on none."""
        if not self.done:
            self.held.extend(items)
            if self.pending is not None:
                return "Your items for staff are kept. Call fix_blocks with the blocks that change, as code asked."
            return "Your items for staff are kept. Now call submit_sections with your sections and their blocks."
        own = {block.block_id for section in self.sections for block in section.blocks}
        _, cleaned = _cleaned([], items)
        self.flags.extend(dict(f, raised_by="writer", block_id=f.get("block_id") if f.get("block_id") in own else None)
                          for f in cleaned)
        return "Accepted. Stop now."

    def _accept(self, sections: list[DraftSection], flags: list[dict], unused: list[Finding]) -> None:
        self.sections, self.flags, self.pending = sections, flags, None
        self.unused = [f.finding_id for f in unused]
        self._say("done", sum(len(b.citations) for s in sections for b in s.blocks))
        if self.on_ready:
            try:
                self.on_ready(self)
            except Exception:
                log.warning("the sections of %s could not be shown early", self.group.name, exc_info=True)

    # The agent ---------------------------------------------------------------------------------

    def _agent(self) -> Agent:
        kit, group = self.kit, self.group

        @tool(name="submit_sections", context=True)
        def submit_sections(sections: list[SectionIn], tool_context: ToolContext, flags: list[FlagIn] | None = None,
                            title: str | None = None) -> str:
            """Hand in your sections. Code checks the format and every citation at once and lists what to fix.

            Args:
                sections: Each of your template sections, by number, with its blocks.
                flags: Items for staff review that belong to your sections; leave it out when there are none.
                title: Only from the writer of section 1, and only to improve the working title: the procedure's name.
            """
            # A writer may call this twice in one turn (its sections, and its items in a call of their own), and
            # the two run at the same time: one at a time here, and a call with no blocks is only items for staff.
            with self._lock:
                plain, items = split_flags(sections, flags)
                # (Not for the writer of section 12, whose work is items only; and only once, so that a writer who
                # really has no blocks to write is checked as before.)
                if (items and not group.review and not self.held_once
                        and not any(section.get("blocks") for section in plain)):
                    self.held_once = True
                    return self._hold(items)
                if self.done:
                    return "Your sections were already accepted. Stop now."
                if self.attempts >= SUBMISSIONS:
                    return "Nothing more is accepted. Stop now."
                if title and 1 in group.numbers and one_line(clean(title)):
                    self.title = one_line(clean(title))
                held, self.held = self.held, []
                return self._take(plain, [*items, *held], tool_context)

        @tool(name="fix_blocks", context=True)
        def fix_blocks(blocks: list[BlockIn], tool_context: ToolContext, flags: list[FlagIn] | None = None,
                       remove: list[str] | None = None) -> str:
            """After code sent problems back: send only the blocks that change, and any flags to add.

            Args:
                blocks: The fixed blocks, each with the block_id the problem named. A new block gets a new id.
                flags: Flags to add.
                remove: Ids of blocks to take out, for example when several are merged into one.
            """
            with self._lock:
                if self.done:
                    return "Your sections were already accepted. Stop now."
                if self.attempts >= SUBMISSIONS:
                    return "Nothing more is accepted. Stop now."
                if self.pending is None:
                    return "There is nothing to fix yet. Use submit_sections with your sections."
                sections, kept_flags = self.pending
                gone = {str(block_id).strip() for block_id in remove or []} - {_plain(b).get("block_id") for b in blocks}
                if gone:
                    sections = [dict(_plain(sec), blocks=[b for b in _plain(sec).get("blocks", []) if _plain(b).get("block_id") not in gone])
                                for sec in sections]
                    kept_flags = [f for f in kept_flags if f.get("block_id") not in gone]
                sections = merge_blocks(sections, [_plain(b) for b in blocks], group.numbers)
                held, self.held = self.held, []
                return self._take(sections, kept_flags + [_plain(f) for f in flags or []] + held, tool_context)

        label = f"writer: {group.name}"
        return Agent(
            model=kit.make_model(self.seat, label),
            system_prompt=[{"text": prompts.system_prompt("writer")}, {"cachePoint": {"type": "default"}}],
            tools=[submit_sections, fix_blocks],
            hooks=[Guard(LIMITS, ("submit_sections", "fix_blocks")), kit.tracer("writer", label), kit.live("Writer")],
            retry_strategy=RetryModelErrors(),
            callback_handler=self._heard,
            name=f"writer-{group.numbers[0]}",
        )

    def _heard(self, **event) -> None:
        """The model has begun to answer: from now on the shared part of the prompt is in Bedrock's cache."""
        if "event" in event or "data" in event or "current_tool_use" in event:  # a piece of the model's answer
            self.answering.set()

    def _prompt(self) -> list[dict]:
        """The shared part of the run, a cache point, then this writer's own part. Every writer sends the
        same first block, so only the writers that start first pay to have it read."""
        group = self.group
        own = self.own_findings()
        if group.review:
            yours = ("You write section 12 (For staff review). It has no blocks: hand in section 12 with no blocks, "
                     "and the flags that concern the whole procedure (see \"The writer of section 12\" in your "
                     "playbook). Other writers are writing sections 1 to 11 at the same time from the same findings; "
                     "they raise the flags about their own blocks.")
        else:
            yours = (f"You write only {group.titles()}. Other writers are writing the other sections at the same "
                     "time from the same findings, so do not write their content. Raise only the flags that belong "
                     "to your own blocks.")
        parts = [yours]
        recipe = self.kit.run.request.setup
        if not group.review and step_on(recipe, "budgets"):
            sizes = "; ".join(f"section {n}: at most {review.SECTION_LIMITS[n][0]} blocks and about "
                              f"{review.SECTION_LIMITS[n][1] // 6:,} words" for n in group.numbers if n in review.SECTION_LIMITS)
            parts.append(f"How much to write: {sizes}. Most procedures need well under that. Finding ids go in "
                         "finding_ids and nowhere in the text.")
        if own and not step_on(recipe, "one_home"):
            parts.append(f"These {len(own)} findings were gathered for your sections. Cite each one that bears on "
                         "the procedure: " + ", ".join(f.finding_id for f in own) + ". Cite any other finding "
                         "where it supports what you write.")
        elif own:
            parts.append(f"These {len(own)} findings belong to your sections: " + ", ".join(f.finding_id for f in own)
                         + ". You are the one writer who states what they require; use each one this procedure "
                         "needs and leave out what it does not. A finding marked as belonging to another section is "
                         "stated there in full: where your text depends on it, point to that section in one "
                         "sentence and cite the finding, and do not tell it again. A finding marked \"background "
                         "only\" governs something else: build nothing on it.")
        if self.brief.steps and 7 in group.numbers:
            parts.append("Write the steps of section 7 from the plan above, in that order. You may join two planned "
                         "steps or split one, and you choose the words; do not change the order or leave out a step "
                         "the work needs.")
        elif self.brief.steps and not group.review:
            parts.append("The plan above shows what section 7's steps do. Do not describe those steps again in your "
                         "sections: where your text depends on one, say \"as the steps of section 7 set out\".")
        parts.append("Write your sections and call submit_sections.")
        return [{"text": self.brief.shared}, {"cachePoint": {"type": "default"}}, {"text": "\n\n".join(parts)}]

    def write(self) -> "GroupWriter":
        """Write the group. Always returns: a group that could not be written has `sections` None and, when the
        model service failed, `failure` set. One group failing never stops the others."""
        deadline = time.monotonic() + LIMITS.seconds
        self._say("working")
        try:
            run_agent(self.agent, self._prompt(), deadline)
            if not self.done and self.attempts == 0:
                run_agent(self.agent, "You stopped without calling submit_sections. Call it now with your sections.",
                          deadline)
            elif not self.done and self.pending is not None and self.attempts < SUBMISSIONS:
                run_agent(self.agent, "Your sections were sent back and you stopped. Call fix_blocks now with the "
                                      "blocks that change, or with no blocks if nothing needs to change.", deadline)
            if not self.done and self.pending is not None and self.attempts < SUBMISSIONS:
                self._take_pending()  # no fix came: what was handed in stands, with its failures marked
        except ModelFailed as error:
            self.failure = error.code
            if not self.done and self.pending is not None and self.attempts < SUBMISSIONS:
                self._take_pending()  # what was handed in before the model failed still counts
        except Exception:
            log.exception("the writer of %s crashed", self.group.name)
        finally:
            self.answering.set()
            self.kit.usage.add("writer", self.agent)
            if not self.done:
                self._say("failed")
        return self

    def _take_pending(self) -> None:
        """Accept what the writer handed in as it stands, when no fix came: failed citations stay marked."""
        self.attempts = SUBMISSIONS - 1
        sections, flags = self.pending
        held, self.held = self.held, []
        try:
            self._take(sections, [*flags, *held], None)
        except Exception:
            log.exception("the pending sections of %s could not be kept", self.group.name)


def merge_blocks(sections: list[dict], blocks: list[dict], numbers: tuple[int, ...]) -> list[dict]:
    """The submitted sections with blocks replaced by id. A block with a new id is added to the section its
    id names (a step after the last step, anything else at the end)."""
    sections, unknown = replace_raw_blocks(sections, blocks)
    by_id = {b.get("block_id"): b for b in blocks}
    for block_id in unknown:
        number = str(block_id or "").partition(".")[0]
        target = next((s for s in sections if str(s.get("number")) == number), None)
        if target is None and number.isdigit() and int(number) in numbers:
            target = {"number": int(number), "blocks": []}
            sections.append(target)
        if target is None:
            continue
        rows = list(target.get("blocks", []))
        new = by_id[block_id]
        steps = [i for i, row in enumerate(rows) if _plain(row).get("kind") == "step"]
        if new.get("kind") == "step" and steps:
            rows.insert(steps[-1] + 1, new)
        else:
            rows.append(new)
        target["blocks"] = rows
    return sections


# All the groups at once -----------------------------------------------------------------------

WAIT_FOR_FIRST = 8.0  # seconds the other writers wait for the first to begin answering


def write_groups(brief: Brief, on_ready: Callable[[GroupWriter], None] | None = None,
                 groups: tuple[Group, ...] | None = None,
                 on_state: Callable[[WriterStatus], None] | None = None) -> list[GroupWriter]:
    """Write every group. Returns the writers in template order, each done or not.

    Every writer's prompt begins with the same long part (the request, the held draft, the findings). When all
    six started in the same instant, Bedrock read that part six times at the full price. The writer with the
    most to write (section 7) now starts first; the others start when it begins to answer, about two seconds
    later, and read that part from the cache at a tenth of the price. How many start first is a setting
    (TB_WRITERS_FIRST): 2 also starts the first sections staff see at once, 0 starts everyone together.
    A cache holds one model's reading, so when a recipe gives some groups a model of their own this is done for
    each model apart: the first writers of each model start at once, and the others of that model start when
    one of those begins to answer."""
    setting = getattr(brief.kit.run, "fan_out", None) or fan_out()
    groups = groups or groups_now(setting)
    writers = [GroupWriter(group, brief, on_ready, on_state) for group in groups]
    for writer in writers:
        writer._say("waiting")  # every writer is on the status from the moment writing is planned
    threads = {writer: threading.Thread(target=writer.write, name=f"writer-{writer.group.numbers[0]}", daemon=True)
               for writer in writers}
    ladder = getattr(brief.kit.make_model, "ladder", None)
    model_of = {w: ladder.model_for(w.seat) if ladder is not None else w.seat for w in writers}
    longest_first = sorted(writers, key=lambda w: (7 not in w.group.numbers, 1 not in w.group.numbers))
    count = setting.writers_first
    first: list[GroupWriter] = []
    for model in dict.fromkeys(model_of.values()):
        same = [w for w in longest_first if model_of[w] == model]
        first += same[:count] if count else same
    for writer in first:
        threads[writer].start()
    rest = [w for w in writers if w not in first]
    deadline = time.monotonic() + WAIT_FOR_FIRST
    while rest:
        late = time.monotonic() >= deadline
        for writer in list(rest):
            if late or any(w.answering.is_set() for w in first if model_of[w] == model_of[writer]):
                threads[writer].start()
                rest.remove(writer)
        if rest:
            time.sleep(0.02)
    for thread in threads.values():
        thread.join(LIMITS.seconds + 60)
    return writers


def not_written_flag(group: Group) -> dict:
    return {"type": "open_question", "block_id": None, "raised_by": "code",
            "text": f"{group.titles()[0].upper()}{group.titles()[1:]} could not be written on this run: the writer "
                    "did not hand in text in the required format. Write "
                    f"{'it' if len(group.numbers) == 1 else 'them'} by hand, or run the request again."}


def assemble(writers: list[GroupWriter], brief: Brief) -> Draft:
    """One draft from the groups that were written. A group that was not written leaves its sections empty,
    with a flag saying so. Raises DraftFailed when no group was written at all."""
    done = [w for w in writers if w.done and not w.group.review]
    if not any(section.blocks for w in done for section in w.sections):
        raise DraftFailed("no writer handed in sections in the required format")
    sections = [section for w in done for section in w.sections]
    flags: list[dict] = []
    for writer in writers:
        if writer.done:
            flags += writer.flags
        elif not writer.group.review:
            flags.append(not_written_flag(writer.group))
    title = next((w.title for w in writers if w.title), None) or brief.title
    return make_draft(title, sections, flags, brief.plan, brief.kit)


def write_draft(plan: Plan, findings: list[Finding], kit: Kit, gaps: list[str] = ()) -> Draft:
    """Write the whole draft with every group, without the pipeline (used by tests and dry runs)."""
    brief = Brief(plan, findings, kit, list(gaps))
    return assemble(write_groups(brief), brief)
