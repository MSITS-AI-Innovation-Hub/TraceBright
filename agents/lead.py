"""The lead: turns the request into a plan of research angles in one model turn, and picks the staff lessons
that apply. Code searches the library first (agents/survey.py), so the lead plans from what is held."""
import logging
import time
from typing import Literal

from pydantic import BaseModel, Field, ValidationError
from strands import Agent, tool
from strands.types.tools import ToolContext

import toolsets
from agents import prompts
from agents.runner import Guard, Kit, Limits, RetryModelErrors, plain_errors, run_agent
from agents.survey import Survey, survey_text
from core.draft import Lesson
from core.runs import Angle, Plan, RunRequest, Search
from memory.lessons import for_procedure, in_force
from core.settings import MAX_ANGLES

LIMITS = Limits(seconds=120, tool_calls=4)
SECTIONS_PER_ANGLE = 14
SEARCHES_PER_ANGLE = 3
SUBMISSIONS = 2
RECALL_LIMIT = 5
log = logging.getLogger(__name__)


class PlanFailed(Exception):
    """The lead did not hand in a usable plan."""


class SearchIn(BaseModel):
    query: str = Field(description="A full-sentence question.")
    jurisdiction: str | None = Field(default=None, description="federal, mississippi, mdrs or professional.")
    kind: str | None = Field(default=None, description="law, rule, guidance, standard, practice, manual or template.")
    source: str | None = Field(default=None, description="To search inside one source: its id or its citation.")


class AngleIn(BaseModel):
    name: str = Field(description="Two to five words.")
    question: str = Field(description="What the researcher must find, in one or two sentences.")
    toolsets: list[str] = Field(default_factory=list, description="Official-site toolset names from the list given.")
    sources: list[str] = Field(default_factory=list, description="Ids of short sources code reads whole for this researcher.")
    sections: list[str] = Field(default_factory=list, description="Section refs code reads for this researcher.")
    searches: list[SearchIn] = Field(default_factory=list, description="Up to 3 searches code runs for this researcher.")


def recall_lessons(store, request: RunRequest) -> tuple[list[Lesson], str | None]:
    """The lessons this draft may follow, and a plain notice when they could not be read. A lesson store that
    fails never stops the run.

    A draft of a procedure on the board gets the lessons of that procedure and no other: code decides, by the
    procedure's id, and the lead is not asked (make_plan is given none to choose from). A typed request gets
    lessons from typed requests whose words are closest to it, and the lead keeps only those about the same
    procedure. Either way a lesson a later staff edit replaced, or one with no words to follow, is left out."""
    if store is None:
        return [], None
    text = " ".join(part for part in (request.request, request.notes or "") if part)
    try:
        everything = list(store.list_all()) if hasattr(store, "list_all") else None
        if request.procedure_id:
            recalled = for_procedure(everything or [], request.procedure_id)
        else:
            standing = {lesson.lesson_id for lesson in in_force(everything)} if everything is not None else None
            recalled = [lesson for lesson in store.recall(text, limit=RECALL_LIMIT * 2)
                        if not lesson.procedure_id and lesson.after.strip()
                        and (standing is None or lesson.lesson_id in standing)][:RECALL_LIMIT]
    except Exception:
        log.exception("recalling lessons failed")
        return [], "Lessons from earlier staff edits could not be read, so this draft does not use them."
    if not request.hidden:
        return recalled, None
    hidden = set(request.hidden)
    kept = []
    for lesson in recalled:
        cited = cited_sources(store, lesson.run_id)
        if cited is not None and not cited & hidden:
            kept.append(lesson)
    return kept, None


def cited_sources(store, run_id: str) -> set[str] | None:
    """The sources an earlier run's draft cited, or None when its draft cannot be read. A lesson from a run that
    cited a source hidden now could carry that source's words, so it is used only when this is known."""
    files = getattr(store, "files", None)
    if files is None:
        return None
    for name in ("final", "draft"):
        try:
            data = files.read(f"runs/{run_id}/{name}.json")
        except Exception:
            log.warning("the draft of run %s could not be read", run_id, exc_info=True)
            return None
        if data:
            return {citation.get("section_ref", "").partition("#")[0] for section in data.get("sections", [])
                    for block in section.get("blocks", []) for citation in block.get("citations", [])}
    return None


def lesson_lines(lessons: list[Lesson]) -> str:
    """The lessons as the lead and the writers read them, newest first."""
    rows = []
    for lesson in sorted(lessons, key=lambda lesson: (lesson.date, lesson.lesson_id), reverse=True):
        rows.append(f"- {lesson.lesson_id} (staff edit on {lesson.date}, procedure \"{lesson.procedure}\", "
                    f"{lesson.where or 'block ' + lesson.block_id})\n  before: {lesson.before or '(new block)'}"
                    f"\n  after: {lesson.after or '(removed)'}"
                    + (f"\n  the edited part cited: {'; '.join(lesson.cited)}" if lesson.cited else "")
                    + (f"\n  staff note: {lesson.staff_note}" if lesson.staff_note else ""))
    return "\n".join(rows)


def _chosen(offered: list[Lesson], lesson_ids: list[str] | None) -> tuple[list[Lesson], list[str]]:
    if not offered:
        return [], []
    if lesson_ids is None:
        return [], ["- lesson_ids: say which of the lessons listed apply to this procedure, or [] if none does"]
    known = {lesson.lesson_id: lesson for lesson in offered}
    unknown = [i for i in lesson_ids if i not in known]
    if unknown:
        return [], [f"- lesson_ids: {', '.join(unknown)} were not offered; use only: {', '.join(known)}"]
    return [known[i] for i in dict.fromkeys(lesson_ids)], []


def _searches(angle: dict) -> list[Search]:
    rows = []
    for item in angle.get("searches") or []:
        query = str((item or {}).get("query") or "").strip()
        if query:
            rows.append(Search(query=query, jurisdiction=item.get("jurisdiction") or None,
                               kind=item.get("kind") or None, source=(item.get("source") or "").strip() or None))
    return rows[:SEARCHES_PER_ANGLE]


def _problems(kind: str, angles: list[dict], held_draft_ref: str | None, kit: Kit,
              title: str | None = None) -> tuple[Plan | None, list[str]]:
    """The plan, or every problem that stops it. What the lead asks code to read is tidied without sending
    the plan back: unknown sections and sources are left out (the researcher can still search for them)."""
    problems = []
    for number, angle in enumerate(angles, 1):
        unknown = [name for name in angle.get("toolsets", []) if name not in toolsets.TOOLSETS]
        if unknown:
            problems.append(f"- angles.{number - 1}.toolsets: unknown toolset(s) {', '.join(unknown)}; "
                            f"use only: {', '.join(toolsets.TOOLSETS)}")
        if not angle.get("name", "").strip() or not angle.get("question", "").strip():
            problems.append(f"- angles.{number - 1}: needs a name and a question")
    names = [a.get("name", "").strip().casefold() for a in angles]
    if len(set(names)) != len(names):
        problems.append("- angles: each angle needs a different name")
    held = (held_draft_ref or "").strip() or None
    held_section = kit.run.store.get(held) if held else None
    if held and held_section is None:
        problems.append(f"- held_draft_ref: {held} is not a section in the library; use the section ref a tool "
                        "showed, or leave it empty for a new procedure")
    elif held_section is not None and held_section.kind != "practice":
        problems.append(f"- held_draft_ref: {held} is a {held_section.kind}, not an MDRS draft of a procedure "
                        "(kind practice). Without such a draft the procedure is new.")
    if kind == "new" and held:
        problems.append("- held_draft_ref: a new procedure has no held MDRS draft; leave it empty or use 'existing'")
    plan = None
    try:
        plan = Plan(procedure_kind=kind, held_draft_ref=held, title=" ".join((title or "").split()) or None,
                    angles=[Angle(name=a["name"].strip(), question=a["question"].strip(),
                                  toolsets=list(dict.fromkeys(["library", *a.get("toolsets", [])])),
                                  sections=[str(ref).strip() for ref in (a.get("sections") or [])[:SECTIONS_PER_ANGLE]
                                            if str(ref).strip()],
                                  sources=[str(name).strip() for name in (a.get("sources") or [])[:3] if str(name).strip()],
                                  searches=_searches(a))
                            for a in angles])
    except ValidationError as error:
        problems.append(plain_errors(error))
    except KeyError:
        pass
    return (None if problems else plan), problems


def _lessons_text(lessons: list[Lesson]) -> str:
    if not lessons:
        return "Lessons from earlier staff edits: none."
    return ("Lessons from earlier staff edits that may fit this request (MDRS practice, not law). In submit_plan, "
            "list in lesson_ids the ones that are about this same procedure; leave out the rest:\n"
            + lesson_lines(lessons))


def make_plan(request: RunRequest, kit: Kit, lessons: list[Lesson] = (), found: Survey | None = None) -> Plan:
    """Ask the lead for a plan. `lessons` are the recalled ones; the plan keeps those the lead says apply.
    `found` is what code's search of the library found; the lead plans from it in one turn.
    Raises PlanFailed or runner.ModelFailed."""
    accepted: list[Plan] = []
    attempts = [0]

    @tool(name="submit_plan", context=True)
    def submit_plan(procedure_kind: Literal["new", "existing"], angles: list[AngleIn],
                    tool_context: ToolContext, held_draft_ref: str | None = None,
                    lesson_ids: list[str] | None = None, title: str | None = None) -> str:
        """Hand in the research plan. Code checks it and lists every problem.

        Args:
            procedure_kind: "existing" if the library holds an MDRS draft of this procedure, else "new".
            angles: 3 to 6 research angles, each with a name, a question, and what code should read for it.
            held_draft_ref: For an existing procedure, the section ref of the MDRS draft. Empty for a new one.
            lesson_ids: The ids of the staff lessons listed in the prompt that apply to this procedure; [] if none.
            title: A plain working title for the procedure.
        """
        attempts[0] += 1
        plan, problems = _problems(procedure_kind, angles, held_draft_ref, kit, title)
        chosen, lesson_problems = _chosen(list(lessons), lesson_ids)
        problems += lesson_problems
        # A lesson the lead names wrongly is never worth the plan: on the last try the plan stands without it.
        if plan is not None and (not lesson_problems or attempts[0] >= SUBMISSIONS):
            accepted.append(plan.model_copy(update={"lessons": chosen}))
            tool_context.agent.cancel(after_current_tools=True)
            return "Plan accepted."
        if attempts[0] >= SUBMISSIONS:
            tool_context.agent.cancel(after_current_tools=True)
        return "The plan was not accepted. Fix every item and call submit_plan again:\n" + "\n".join(problems)

    agent = Agent(
        model=kit.make_model("lead", "lead"),
        system_prompt=prompts.system_prompt("lead"),
        tools=[submit_plan],
        hooks=[Guard(LIMITS, ("submit_plan",)), kit.tracer("lead", "lead")],
        retry_strategy=RetryModelErrors(),
        callback_handler=None,
        name="lead",
    )
    held = survey_text(found) if found is not None else "No search of the library was made for this request."
    prompt = (f"{prompts.request_text(request)}\n\n"
              f"{_lessons_text(list(lessons))}\n\n"
              f"Toolsets the researchers can use:\n{prompts.toolset_lines()}\n\n"
              f"The template the procedure must follow:\n\n{prompts.template()}\n\n"
              f"{held}\n\n"
              "Make the research plan and call submit_plan.")
    deadline = time.monotonic() + LIMITS.seconds
    try:
        run_agent(agent, prompt, deadline)
        if not accepted and attempts[0] == 0:
            run_agent(agent, "You stopped without calling submit_plan. Call it now.", deadline)
    finally:
        kit.usage.add("lead", agent)
    if not accepted:
        raise PlanFailed("the lead did not hand in a usable plan")
    return accepted[0]


def plan_from_search(request: RunRequest, found: Survey | None) -> Plan | None:
    """A plan made by code from the search alone, for when the lead does not hand one in: one angle per kind
    of source that matched, reading the sections found. None when the search found nothing to read."""
    groups = [group for group in (found.groups if found else [])
              if group.hits and (group.jurisdiction, group.kind) != ("mdrs", "practice")]
    if len(groups) < 2:
        return None
    angles = [Angle(name=group.label[0].upper() + group.label[1:], toolsets=["library"],
                    question=f"What do {group.label} require that bears on this request?",
                    sections=[hit.section_ref for hit in group.hits])
              for group in groups[:MAX_ANGLES]]
    return Plan(procedure_kind="new", angles=angles)
