"""One researcher: answers one angle of the plan with findings that code has checked."""
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Literal

from pydantic import BaseModel, Field, ValidationError
from strands import Agent, tool
from strands.types.tools import ToolContext
from strands.vended_plugins.skills import AgentSkills

import toolsets
from agents import prompts
from agents.progress import read_label
from agents.runner import Guard, Kit, Limits, ModelFailed, RetryModelErrors, refs_in, run_agent
from checks import review
from checks.citation_check import check_finding, squeeze
from core.draft import TEMPLATE_SECTIONS, Finding
from core.errors import message_for
from core.runs import Angle, Notice, ResearcherStatus, now, now_exact
from core.settings import MODELS, MIN_FINDINGS_PER_ANGLE, RESEARCHER_MINUTES, RESEARCHER_TOOL_CALLS
from core.sources import Section
from toolsets._shared.capture import to_text, tool_result, unreachable_notice, unshown

SECTION_CHARS = 9000  # of one section code read for a researcher; the rest is read with read_section if needed


def shown_text(section: Section, run) -> str:
    """One section as a researcher is shown it in its prompt: the same lines a tool returns, and the same
    record of what was shown, so a quote from a part not shown is still refused."""
    return to_text(tool_result(section, run, max_chars=SECTION_CHARS))

LIMITS = Limits(seconds=RESEARCHER_MINUTES * 60, tool_calls=RESEARCHER_TOOL_CALLS)
SUBMISSIONS = 2
WRAP_UP = 0.6  # share of the time limit after which only submit_findings runs, leaving time to write it

FIX_HINTS = {
    "quote_not_found": "Read the section again and copy the words exactly as the tool returned them.",
    "quote_in_other_section": "Cite the section that holds these words instead.",
    "section_not_found": "Use the section ref exactly as a tool showed it after \"Section ref:\".",
    "not_read_this_run": "Read this section with a tool before citing it.",
    "quote_too_short": "Quote at least a full phrase, 20 characters or more.",
    "number_not_in_quote": "Remove that number from the point, or quote the words that contain it.",
}


class FindingIn(BaseModel):
    point: str = Field(description="What the source requires, in one plain sentence.")
    section_ref: str = Field(description='The section ref exactly as shown after "Section ref:", e.g. "34-cfr-361#361.47".')
    quote: str = Field(description="Exact words copied from that section, 20 to 1200 characters.")
    sections: list[int] = Field(default_factory=list,
                                description="Template sections (1 to 12) the finding bears on, most relevant first.")
    who: str = Field(default="", description="Whom the passage puts the duty on, in the source's own words, for example "
                                              "\"internal audit director\" or \"designated State unit\". Empty if it names nobody.")
    governs: str = Field(default="", description="What the passage governs, in ten words or fewer: whose work, which "
                                                  "program or which kind of audit.")
    bears: Literal["direct", "background"] = Field(
        default="direct", description="\"direct\" when the passage governs the work the request is about, the people who "
                                      "do it, or the program whose work is reviewed. \"background\" when it governs "
                                      "something else (another program or facility, another kind of audit, the audit "
                                      "organisation's own management, a report the State makes to a federal agency).")


@dataclass
class Rejection:
    section_ref: str
    reason: str
    message: str


@dataclass
class ResearchResult:
    angle: str
    state: Literal["done", "failed"]
    findings: list[Finding] = field(default_factory=list)
    rejected: list[Rejection] = field(default_factory=list)
    dropped: int = 0
    notices: list[Notice] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    thin: bool = False
    timed_out: bool = False
    note: str | None = None
    failure: str | None = None  # the failure code when the model service failed (model_error or model_limit)


class _Submissions:
    """The state behind submit_findings for one researcher."""

    def __init__(self, angle: Angle, kit: Kit, on_findings: Callable[[int], None],
                 minimum: int = MIN_FINDINGS_PER_ANGLE, reading: list[Section] = ()):
        self.minimum = minimum
        self.reading = list(reading)  # the sections code read for it: each should end with a finding or a reason
        self.angle = angle
        self.kit = kit
        self.on_findings = on_findings
        self.accepted: list[Finding] = []
        self.rejected: list[Rejection] = []
        self.gaps: list[str] = []
        self.attempts = 0
        self.last_rejected = 0
        self.lock = threading.Lock()

    def check(self, items: list[dict]) -> tuple[list[Finding], list[str]]:
        accepted, problems = [], []
        seen = {(f.section_ref, squeeze(f.quote)) for f in self.accepted}
        for number, item in enumerate(items, 1):
            ref = item.get("section_ref", "").strip()
            try:
                finding = Finding(finding_id="new", angle=self.angle.name, point=item["point"].strip(),
                                  section_ref=ref, quote=item["quote"].strip(), sections=_tags(item.get("sections")),
                                  who=one_phrase(item.get("who")), governs=one_phrase(item.get("governs"), 120),
                                  bears="background" if str(item.get("bears") or "").strip().casefold() == "background" else "direct")
            except ValidationError as error:
                reason = "quote_too_short" if len(item.get("quote", "").strip()) < 20 else "quote_length"
                self.rejected.append(Rejection(ref, reason, error.errors()[0]["msg"]))
                problems.append(f"Finding {number} ({ref}): the quote must be 20 to 1200 characters.")
                continue
            if (ref, squeeze(finding.quote)) in seen:
                continue
            if (word := review.cut_short(finding.quote)) and self.attempts < SUBMISSIONS:
                # "... within 60 days, unless": a writer given this writes the deadline without its exceptions
                self.rejected.append(Rejection(ref, "quote_cut_short", f"the quote stops at \"{word}\""))
                problems.append(f"Finding {number} ({ref}): quote_cut_short. The quote stops at \"{word}\", in the middle "
                                "of a condition. Copy on to the end of the sentence or list, so that the exception "
                                "or condition is in the quote.")
                continue
            result = check_finding(finding, self.kit.run.store, self.kit.run.read_log)
            if not result.ok:
                self.rejected.append(Rejection(ref, result.reason, result.message))
                problems.append(f"Finding {number} ({ref}): {result.reason}. {result.message} "
                                f"{FIX_HINTS.get(result.reason, '')}".strip())
                continue
            if (beyond := beyond_shown(self.kit.run, finding)):
                self.rejected.append(Rejection(ref, "not_read_this_run", beyond))
                problems.append(f"Finding {number} ({ref}): not_read_this_run. {beyond}")
                continue
            kept = self.kit.keep(finding)
            seen.add((ref, squeeze(kept.quote)))
            accepted.append(kept)
            said_finding(self.kit, kept)
        return accepted, problems

    def submit(self, findings: list[dict], gaps: list[str], tool_context: ToolContext) -> str:
        with self.lock:
            self.gaps += [gap.strip() for gap in gaps if gap.strip() and gap.strip() not in self.gaps]
            if self.attempts >= SUBMISSIONS:
                tool_context.agent.cancel(after_current_tools=True)
                return "Your findings were already submitted twice. Nothing more is accepted."
            self.attempts += 1
            accepted, problems = self.check(findings)
            self.last_rejected = len(problems)
            self.accepted += accepted
            self.on_findings(len(self.accepted))
            total = len(self.accepted)
            lines = []
            if accepted:
                lines.append(f"Accepted {len(accepted)} finding(s): {', '.join(f.finding_id for f in accepted)}.")
            if problems:
                lines.append("Not accepted:")
                lines += [f"- {p}" for p in problems]
            short = total < self.minimum
            if short:
                lines.append(f"You have {total} accepted finding(s); the minimum for an angle is {self.minimum}.")
            unread = self._without_a_finding()
            if unread and self.attempts < SUBMISSIONS:
                lines.append("Code read these sections for you and none of your findings is from them: "
                             + "; ".join(f"{section.citation} (ref {section.ref})" for section in unread[:20])
                             + ". Make one finding from each of them that governs the work the request is about. "
                               "Leave out a section that governs something else; if the question asked for it by "
                               "name, hand it in with `bears` \"background\".")
            periods = self._periods_left() if self.attempts < SUBMISSIONS else []
            if periods:
                lines.append("These sections set a period that none of your quotes holds. Where it bears on the "
                             "question, add a finding whose quote holds the period with its conditions:\n"
                             + "\n".join(f"- {citation} (ref {ref}): \"...{passage}...\"" for citation, ref, passage in periods))
            if (self._lost() or short or unread or periods) and self.attempts < SUBMISSIONS:
                lines.append("You may call submit_findings once more with fixed or new findings. "
                             "Accepted findings are kept; do not send them again. If you have nothing more, stop.")
            else:
                lines.append("Your research for this angle is complete.")
                tool_context.agent.cancel(after_current_tools=True)
            return "\n".join(lines)

    def _without_a_finding(self) -> list[Section]:
        """The sections code read for this researcher that none of its accepted findings cites. A researcher
        with twenty sections once stopped at ten findings and left three checklist items out; code now names
        what is left, once, so a section is skipped only on purpose."""
        covered = {finding.section_ref for finding in self.accepted}
        return [section for section in self.reading if section.ref not in covered]

    def _periods_left(self, limit: int = 5) -> list[tuple[str, str, str]]:
        """(citation, ref, passage) for sections this researcher made direct findings from, where the section
        sets a period (so many days, months, each year) that none of those findings quotes. A researcher who
        quotes a duty and stops before its deadline leaves the writers to say that no deadline was found."""
        by_ref: dict[str, list[str]] = {}
        for finding in self.accepted:
            if finding.bears == "direct":
                by_ref.setdefault(finding.section_ref, []).append(finding.quote)
        left = []
        for ref, quotes in by_ref.items():
            section = self.kit.run.store.get(ref)
            if section is None or section.jurisdiction == "mdrs":
                continue  # a law's deadlines; an MDRS paper's own numbers are for its writer to weigh
            for passage in review.periods_unquoted(section.text, quotes, limit=1):
                left.append((section.citation, ref, passage))
            if len(left) >= limit:
                break
        return left

    def _lost(self) -> bool:
        """Whether a refused finding was the only one from its section. Then the section would go uncited, so
        the researcher gets its second submission; a refused finding from a section that others already cover
        is let go, because fixing it costs every writer a wait."""
        covered = {finding.section_ref for finding in self.accepted}
        return any(rejection.section_ref not in covered for rejection in self.rejected)


def one_phrase(text, limit: int = 80) -> str:
    """A short phrase on one line, as a researcher gave it; "" for none, "n/a" and the like."""
    phrase = " ".join(str(text or "").split()).strip(" .\"'")
    return "" if phrase.casefold() in ("", "none", "n/a", "na", "nobody", "not stated", "unspecified") else phrase[:limit]


def _tags(given) -> list[int]:
    """The template sections a finding was tagged with, as numbers 1 to 12, each once."""
    tags = []
    for item in given or []:
        try:
            number = int(item)
        except (TypeError, ValueError):
            continue
        if 1 <= number <= len(TEMPLATE_SECTIONS) and number not in tags:
            tags.append(number)
    return tags


def said_finding(kit: Kit, finding: Finding) -> None:
    """Show staff a finding code has just accepted: its point, and the quote found word for word."""
    section = kit.run.store.get(finding.section_ref)
    citation = section.citation if section else None
    kit.say("finding", "Writer" if finding.angle == "writer" else finding.angle,
            f"{citation}: {finding.point}" if citation else finding.point,
            section_ref=finding.section_ref, citation=citation, quote=finding.quote)


def beyond_shown(run, finding: Finding) -> str | None:
    """A plain problem when the quote is in a part of its section that no tool has shown in this run."""
    section = run.store.get(finding.section_ref)
    where = unshown(run, section, finding.quote) if section else None
    if where is None:
        return None
    return (f"These words are in a part of the section no tool has shown you yet. Read it with read_section and "
            f"start={where} before citing it.")


OTHERS_LISTED = 80  # citations of sections other researchers are reading, named in the prompt


def _prompt(angle: Angle, kit: Kit, names: list[str], read: list[str] = (), others: list[str] = (),
            only: bool = False) -> str:
    template = "\n".join(f"{n}. {title}" for n, title in enumerate(TEMPLATE_SECTIONS, 1))
    parts = [prompts.request_text(kit.run.request),
             f"Your angle: {angle.name}\nQuestion: {angle.question}",
             f"The template's sections, for the `sections` of each finding:\n{template}",
             f"Toolsets you can use: {', '.join(names)}."]
    if read:
        parts.append(f"Code has read these {len(read)} sections for you. You may cite them as they are.\n\n"
                     + "\n\n---\n\n".join(read))
    if others and not (read and only):  # one that keeps to its own sections needs no list of the others'
        parts.append("Other researchers are reading these sections at this moment. Leave them to those researchers: "
                     "do not read or cite them.\n" + "; ".join(others[:OTHERS_LISTED]))
    if read and only:
        parts.append("This angle is shared between researchers, and the sections above are your part. Make your "
                     "findings from them alone and call submit_findings now. Do not search or read further: the "
                     "others cover the rest of the question.")
    elif read:
        parts.append("Make your findings from the sections above and call submit_findings now. Use other tools only "
                     "for what the question asks that these sections do not hold.")
    if read:
        most = len(read) + max(3, len(read) // 3)
        parts.append(f"Code read {len(read)} sections for you. Hand in one finding from each section that governs the "
                     f"work the request is about, and a second only where a section sets a separate requirement or a "
                     f"deadline: {most} at most, and fewer when sections govern something else.")
    else:
        parts.append("Find what the sources require on this question, then call submit_findings.")
    return "\n\n".join(parts)


def toolset_names(angle: Angle) -> list[str]:
    names = ["library"] + [n for n in angle.toolsets if n in toolsets.TOOLSETS and n != "library"]
    return list(dict.fromkeys(names))


def _agent(angle: Angle, kit: Kit, names: list[str], submissions: _Submissions, hooks: list) -> Agent:
    """One researcher agent. Its rules, playbook and tools are the same for every researcher with the same
    toolsets, so Bedrock keeps them once (see warm_up)."""

    @tool(name="submit_findings", context=True)
    def submit_findings(findings: list[FindingIn], tool_context: ToolContext, gaps: list[str] | None = None) -> str:
        """Hand your findings to code. Each quote is checked against its section at once; problems come back by finding.

        Args:
            findings: Every finding for this angle. Each has a point, the section ref, and an exact quote.
            gaps: What you looked for and could not find or cite, one plain sentence each, for staff to follow up.
        """
        return submissions.submit(findings, gaps or [], tool_context)

    return Agent(
        model=kit.make_model("researcher", angle.name),
        system_prompt=prompts.system_prompt("researcher"),
        tools=toolsets.all_tools(kit.run, kit.searcher, names) + [submit_findings],
        plugins=[AgentSkills(skills=toolsets.skill_dirs(names))],
        hooks=hooks,
        retry_strategy=RetryModelErrors(),
        callback_handler=None,
        name=f"researcher-{angle.name}",
    )


WARM_UP = "Warm-up"
WARM_UP_SECONDS = 20


def warm_up(kit: Kit) -> None:
    """One short call with the researchers' rules and tools, made while the lead plans.

    Fifteen researchers start in the same second. Each sent the same 2,700 tokens of rules and tools, and
    because none had finished, Bedrock read them fifteen times at the full price. After this call they are in
    its cache, and each researcher reads them at a tenth of the price. Never raises: without it the run only
    costs more."""
    angle = Angle(name=WARM_UP, question="", toolsets=["library"])
    try:
        agent = _agent(angle, kit, toolset_names(angle), _Submissions(angle, kit, lambda count: None, 1),
                       [kit.tracer("researcher", WARM_UP)])
        try:
            run_agent(agent, "This call only loads your rules and tools. Reply with the one word OK and call no tool.",
                      time.monotonic() + WARM_UP_SECONDS)
        finally:
            kit.usage.add("researcher", agent)
    except Exception:
        pass  # the researchers then pay full price for their rules, as before


def run_researcher(angle: Angle, kit: Kit,
                   on_status: Callable[[ResearcherStatus], None] | None = None,
                   limits: Limits | None = None, minimum: int | None = None,
                   reading: list[Section] = (), others: list[str] = (), only: bool = False,
                   refused_before: int = 0) -> ResearchResult:
    """Research one angle. `reading` holds the sections code read for it; their text goes in its prompt.
    `others` are the citations of sections other researchers are reading, so this one leaves them alone.
    `refused_before` is what code refused from an earlier try at the same angle, still counted on its row.
    Always returns; a failure is a state and a note, never an exception."""
    limits = limits or LIMITS
    minimum = MIN_FINDINGS_PER_ANGLE if minimum is None else minimum
    status = ResearcherStatus.fresh(angle.name, state="working", refused=refused_before)
    status_lock = threading.Lock()
    read: dict[str, None] = {}  # the sections read for it, in the order read
    read_lock = threading.Lock()

    def report(**changes) -> None:
        with status_lock:
            for key, value in changes.items():
                setattr(status, key, value)
            if status.started is None:
                status.started = now_exact()
            if status.state in ("done", "failed") and status.ended is None:
                status.ended = now_exact()
            snapshot = status.model_copy()
        if on_status:
            on_status(snapshot)

    def on_result(text: str) -> None:
        failed_site = unreachable_notice(text)
        if failed_site:
            kit.run.switch_off(*failed_site)
        with read_lock:  # the tool calls of one turn come back at the same time
            new = [ref for ref in dict.fromkeys(refs_in(text)) if ref not in read]
            if new:
                read.update(dict.fromkeys(new))
                report(sections_read=len(read), read_refs=list(read))

    def on_findings(count: int) -> None:  # after each hand-in: what code found, and what it refused
        report(findings=count, refused=refused_before + len(submissions.rejected),
               found_refs=list(dict.fromkeys(f.section_ref for f in submissions.accepted)))

    report()
    started = time.monotonic()
    submissions = _Submissions(angle, kit, on_findings, minimum, reading)
    shown = []
    for section in reading:  # the same text and the same record of reading as a tool call gives
        shown.append(shown_text(section, kit.run))
        read[section.ref] = None
        citation, label = read_label(shown[-1].partition("\n")[0].removeprefix("Citation: "))
        kit.say("read", angle.name, f"Read {label}", section_ref=section.ref, citation=citation)
    if shown:
        report(sections_read=len(read), read_refs=list(read))

    names = toolset_names(angle)
    agent = _agent(angle, kit, names, submissions,
                   [Guard(limits, ("submit_findings",), on_result, wrap_up_at=started + limits.seconds * WRAP_UP,
                          deadline=started + limits.seconds),
                    kit.tracer("researcher", angle.name), kit.live(angle.name)])
    deadline = started + limits.seconds
    timed_out = False
    failure = None
    try:
        outcome = run_agent(agent, _prompt(angle, kit, names, shown, list(others), only and bool(shown)), deadline)
        timed_out = outcome.timed_out
        if submissions.attempts == 0 and not timed_out:
            outcome = run_agent(agent, "You stopped without calling submit_findings. Call it now with every "
                                       "finding you have, or with an empty list if you found nothing.", deadline)
            timed_out = outcome.timed_out
    except ModelFailed as error:
        failure = error.code
    finally:
        kit.usage.add("researcher", agent)

    return _result(angle, submissions, timed_out, failure, report)


def _result(angle, submissions, timed_out, failure, report) -> ResearchResult:
    findings = submissions.accepted
    notices = []
    note = None
    if failure:
        label = next((m.label for m in MODELS if m.model_id == submissions.kit.run.model_id), None)
        note = message_for(failure, **({"model": label} if label else {}))
        notices.append(Notice(time=now(), message=f"The research on {angle.name} stopped: {note}"))
    elif timed_out:
        note = message_for("researcher_timeout", angle=angle.name)
        notices.append(Notice(time=now(), message=note))
    elif submissions.attempts == 0:
        note = f"The research on {angle.name} ended without handing in findings."
        notices.append(Notice(time=now(), message=note))
    thin = len(findings) < submissions.minimum
    if thin and findings:
        notices.append(Notice(time=now(), message=message_for("thin_coverage", angle=angle.name)))
    state = "done" if findings else "failed"
    if state == "failed" and note is None:
        note = f"No checked findings for {angle.name}."
    dropped = submissions.last_rejected
    report(state=state, findings=len(findings), note=note)
    return ResearchResult(angle=angle.name, state=state, findings=findings, rejected=submissions.rejected,
                          gaps=submissions.gaps,
                          dropped=dropped, notices=notices, thin=thin, timed_out=timed_out, note=note,
                          failure=failure)
