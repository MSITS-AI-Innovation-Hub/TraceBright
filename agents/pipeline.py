"""A run from request to checked draft: plan, research in parallel, write, check, save.

Code runs the stages, so time limits and failures are handled here and not by a model.
Every path ends with status ready or failed.
"""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout

from agents.access import KB_NOTICE
from agents.authority import AUTHORITY, with_authority
from agents.lead import PlanFailed, make_plan, plan_from_search, recall_lessons
from agents import survey, trail
from checks import known_gaps
from agents.progress import CODE, LEAD, WRITER, Progress
from agents.reading import Reading, follow_ups, gather, search_found
from agents.researcher import ResearchResult, run_researcher, warm_up
from agents.runner import Kit, Limits, ModelFactory, ModelFailed
from agents.writer import Brief, DraftFailed, GroupWriter, assemble, write_groups
from core.modes import model_names
from core.settings import RESEARCHER_MINUTES, provider_of, short_name
from checks import review
from checks.auto_flags import add_flags
from checks.citation_check import check_draft
from core.draft import TEMPLATE_SECTIONS, Draft, Flag, partial_draft
from core import prices
from core.errors import message_for
from core.limits import remember_limit
from core.runs import (ROLES, STEPS, Notice, Plan, ResearcherStatus, Review, RunContext, RunFiles, RunRequest, RunStatus,
                       now, received, record_seconds, seats, seconds_since, step_on, typical_seconds)
from core.search import Searcher
from core.sources import SourceStore

log = logging.getLogger(__name__)
FOLLOW_UP_LIMITS = Limits(seconds=90, tool_calls=8)  # a researcher that follows the trail: a few sections, read for it
LATE_SECTIONS = 8  # sections followed up after a researcher's own reading turned them up
PLANNED_BY_SEARCH = ("The planning step did not answer, so TraceBright planned this research from its search of the "
                     "library alone. Check the coverage of this draft with extra care.")
HEARTBEAT_SECONDS = 60  # status.json is saved at least this often while a stage works, so a live run never looks stalled
STUCK_AFTER_SECONDS = RESEARCHER_MINUTES * 60 + 120  # a researcher still running this long after it started is left behind


def _saved(runs: RunFiles) -> str:
    """What this run kept, in plain words: the plan, the findings, and any sections already shown."""
    return runs.kept()


def _research(readings: list[Reading], kit: Kit, progress: Progress) -> list[ResearchResult]:
    """Every researcher at the same time, each starting from the sections code read for it. When one finishes
    and its quotes name held sections that nobody has read, one short follow-up researcher reads them while
    the others go on."""
    progress.save(state="researching",
                  researchers=[ResearcherStatus.fresh(reading.angle.name) for reading in readings])
    results: list[ResearchResult] = []
    lock = threading.Lock()
    follow_up: list = []
    assigned = {section.ref for reading in readings for section in reading.sections}
    late = [0]

    ended = threading.Event()
    started: dict[str, float] = {}

    being_read = {section.ref: section.citation for reading in readings for section in reading.sections}

    def one(reading: Reading, limits=None):
        extra = {"limits": limits} if limits else {}
        own = {section.ref for section in reading.sections}
        with lock:
            others = [citation for ref, citation in being_read.items() if ref not in own]
        def research(refused=()):
            return run_researcher(reading.angle, kit, on_status=progress.researcher, minimum=reading.minimum,
                                  reading=reading.sections, others=others, only=reading.part,
                                  refused_before=len(refused), **extra)

        result = research()
        if result.failure == "model_error" and not result.findings and not ended.is_set() and _stopped(kit) is None:
            log.warning("the research on %s got no answer from the model; trying it once more", reading.angle.name)
            first = result.rejected  # what code refused on the first try still counts
            result = research(first)
            result.rejected = [*first, *result.rejected]
        with lock:
            if ended.is_set():
                return result  # left behind: the run has gone on without it
            results.append(result)
            findings = [f for r in results for f in r.findings]
            try:
                kit.run.runs.write("findings", findings)
            except Exception:
                log.warning("findings so far could not be saved; they are saved again when research ends", exc_info=True)
            pointed = [section for section in trail.pointed_to(findings, kit.run.store, known=assigned)
                       if section.ref not in kit.run.read_log][:max(0, LATE_SECTIONS - late[0])]
            late[0] += len(pointed)
            assigned.update(section.ref for section in pointed)
            being_read.update({section.ref: section.citation for section in pointed})
            count = sum(1 for r in progress.status.researchers if r.angle.startswith(trail.ANGLE_NAME))
            for angle, sections in trail.follow_up_angles(pointed, start=count + len(follow_up)):
                started[angle.name] = time.monotonic()
                follow_up.append((angle.name, pool.submit(one, Reading(angle, sections, minimum=1), FOLLOW_UP_LIMITS)))
        for notice in result.notices:
            progress.notice(notice)
        return result

    pool = ThreadPoolExecutor(max_workers=len(readings) + LATE_SECTIONS, thread_name_prefix="researcher")
    try:
        futures = []
        for reading in readings:
            started[reading.angle.name] = time.monotonic()
            limits = FOLLOW_UP_LIMITS if reading.angle.name.startswith(trail.ANGLE_NAME) else None
            futures.append(pool.submit(one, reading, limits))
        for future, reading in zip(futures, readings):
            _wait(future, reading.angle.name, progress, started[reading.angle.name])
        waited = 0
        while waited < len(follow_up):  # a follow-up may itself start another
            name, future = follow_up[waited]
            _wait(future, name, progress, started[name])
            waited += 1
        with lock:
            ended.set()
            done = list(results)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    order = {reading.angle.name: n for n, reading in enumerate(readings)}
    return sorted(done, key=lambda r: order.get(r.angle, len(order)))


def _fell_back(searcher) -> bool:
    """Whether search by meaning failed during the run, so keyword search answered instead."""
    while searcher is not None:
        if getattr(searcher, "failed", False):
            return True
        searcher = getattr(searcher, "searcher", None)
    return False


def _wait(future, name: str, progress: Progress, started: float) -> None:
    """Wait for one researcher. One still running well past its time limit (a tool that never returns) is
    left behind like one that crashed."""
    try:
        future.result(timeout=max(0.0, started + STUCK_AFTER_SECONDS - time.monotonic()))
    except Exception as error:
        if isinstance(error, FuturesTimeout):
            log.error("researcher for %s did not end in time; going on without it", name)
        else:
            log.exception("researcher for %s crashed", name)
        progress.researcher_failed(name, "This research stopped unexpectedly.")
        progress.notice(Notice(time=now(), message=f"The research on {name} stopped unexpectedly."))


def _checked(draft: Draft, kit: Kit) -> tuple[Draft, list[str]]:
    """check_draft, then section 3 rebuilt from the checked citations. Section 3 only lists the sources the
    other sections cite, so its citations carry the results they got where they are used."""
    draft, failed = check_draft(draft, kit.run.store, kit.run.read_log)
    draft = with_authority(draft, kit.run.store)
    return draft, [block_id for block_id in failed if not block_id.startswith(f"{AUTHORITY}.")]


def _label(model_id: str) -> str:
    from core.settings import label_of
    return label_of(model_id)


def count_citations(sections) -> tuple[int, int]:
    """Citations as the draft holds them, and how many of them passed the check. Every citation under every
    block counts, section 3's list of sources included, so the feed, the status and the draft give staff one
    number: the one they would get by counting the draft on the page."""
    citations = [c for section in sections for block in section.blocks for c in block.citations]
    return len(citations), sum(c.check == "verified" for c in citations)


def citation_counts(draft: Draft) -> tuple[int, int]:
    return count_citations(draft.sections)


def model_notice(old: str, new: str, reason: str, whole: bool = True) -> str:
    """What staff are told when a run moves to another model. `whole` is False when the model that stopped
    was doing one part of the work only (a draft set up with a model of its own for the lead or the
    researchers), and the draft's writers go on as they were."""
    why = {"limit": "reached this account's daily limit",
           "outside": "could not be reached",          # a model outside AWS refused a call or was silent
           "closed": "cannot be used here"}.get(reason, "stopped answering")
    if not whole:
        return f"{_label(old)} {why}, so {_label(new)} took over its part of this draft."
    return f"{_label(old)} {why}, so {_label(new)} finished this draft."


def _follow_models(ladder, run: RunContext, progress: Progress) -> None:
    """Keep the run's record of its model true when the ladder moves to the next one (agents/ladder.py): the
    status names the model that writes the draft now, one notice says why a model changed, and a model
    refused for the day is written down so the next run starts past it."""
    if ladder is None:
        return
    writing = [ladder.wanted.get("writer", ladder.model_ids[0])]  # the model asked to write, then what replaced it

    def moved(old: str, new: str, reason: str) -> None:
        was_writing = old == writing[-1]
        now_writing = ladder.model_for("writer")
        if now_writing != writing[-1]:
            writing.append(now_writing)
        run.model_id = now_writing
        # When the model that stopped was writing the draft, the notice names the model that writes it now
        # (a role may move to a model of its own: the researchers' next model is not always the writers').
        progress.notice(Notice(time=now(), message=model_notice(old, now_writing if was_writing else new, reason,
                                                                whole=was_writing)))
        progress.save(model=now_writing)
        if reason == "limit":
            try:
                remember_limit(run.runs.data, old)
            except Exception:
                log.warning("the daily limit of %s could not be recorded", old, exc_info=True)

    if writing[0] != run.model_id:  # a draft set up with a writer of its own: that is the model the draft names
        run.model_id = writing[0]
        progress.save(model=writing[0])
    for step in ladder.steps:  # models already known to be refused, passed over before the run began
        moved(*step)
    ladder.on_step = moved


def _stopped(kit: Kit):
    """Why the draft stopped, when a model failed and no other takes over (agents/ladder.py Stop), else None."""
    return getattr(getattr(kit.make_model, "ladder", None), "stopped", None)


def _halt(kit: Kit, progress: Progress) -> bool:
    """End the run as failed when the draft has stopped, with the short reason of the stop. True when it did.
    A model refused for its daily limit is written down, so the check before a demo can say so."""
    stop = _stopped(kit)
    if stop is None:
        return False
    if stop.code == "daily_limit":
        try:
            remember_limit(kit.run.runs.data, stop.model)
        except Exception:
            log.warning("the daily limit of %s could not be recorded", stop.model, exc_info=True)
    progress.fail(stop.code, _saved(kit.run.runs), model=short_name(stop.model))
    return True


def _names_asked(make_model, model_id: str) -> list[str]:
    """The names of the models each role was asked to use, while the draft runs."""
    asked = dict(getattr(make_model, "models", None) or {})
    return model_names(asked) if asked else model_names({"writer": model_id})


def _names_answered(kit: Kit) -> list[str]:
    """The names of the models that really answered for each role, when the draft ends (the writers' first)."""
    ladder = getattr(kit.make_model, "ladder", None)
    if ladder is not None and ladder.tokens:
        by_role: dict[str, list[str]] = {}
        for role, model in ladder.tokens:
            by_role.setdefault(role, []).append(model)
        return model_names(by_role)
    if ladder is not None:
        return model_names({"writer": ladder.wrote}) if ladder.wrote else []
    return _names_asked(kit.make_model, kit.run.model_id)


def _models_used(kit: Kit) -> list[str]:
    """Every model that wrote any part of this run, in order of first use."""
    ladder = getattr(kit.make_model, "ladder", None)
    return list(ladder.wrote) if ladder is not None and ladder.wrote else [kit.run.model_id]


def _first_status(request: RunRequest, runs: RunFiles, model_id: str, notices, names: list[str] | None = None) -> RunStatus:
    """The status this run starts from. It keeps the time staff asked (the API puts it on the request), so
    every time shown is counted from the request and not from when the agent started."""
    stamp = now()
    return RunStatus(run_id=request.run_id, request=request.request, state="planning", model=model_id,
                     mode=request.mode, model_names=names, started=request.requested or stamp, updated=stamp,
                     typical_seconds=typical_seconds(runs.data, model_id), quotes_found=0, quotes_refused=0,
                     activity=[received(request.request, request.requested or stamp)],
                     notices=[Notice(time=stamp, message=text) for text in notices])


def run_pipeline(request: RunRequest, store: SourceStore, runs: RunFiles, make_model: ModelFactory,
                 model_id: str, searcher: Searcher | None = None, lessons=None,
                 notices: list[str] = (), switched_off: tuple[str, ...] | set[str] = ()) -> Draft | None:
    """Run one request. Returns the draft, or None when the run failed (status.json says why).

    `lessons` is a memory.store.LessonStore (or None for no lessons). `notices` are problems found before
    the run started, such as a service that is not available; each is shown on the run's status.
    `switched_off` names the services (toolsets) found unavailable before the run; their tools say so."""
    started = time.monotonic()
    progress = Progress(runs, _first_status(request, runs, model_id, notices, _names_asked(make_model, model_id)),
                        heartbeat=HEARTBEAT_SECONDS, store=store)
    progress.save()
    run = RunContext(request, store, runs, model_id)
    run.switched_off.update(switched_off)
    kit = Kit(run, make_model, searcher, progress=progress)
    run.on_notice = lambda text: progress.notice(Notice(time=now(), message=text))
    _follow_models(getattr(make_model, "ladder", None), run, progress)
    try:
        progress.save(recipe=recipe_used(kit))
    except Exception:
        log.warning("the recipe of the run could not be put on its status", exc_info=True)
    draft = None
    try:
        if store.files.read(store.INDEX) is None:
            store.rebuild_index()  # once, before parallel tools would each try to build it
        runs.write("request", request)
        draft = None if _halt(kit, progress) else _stages(request, kit, progress, lessons)
    except ModelFailed as error:
        if not _halt(kit, progress):
            progress.fail(error.code, _saved(runs), model=_label(run.model_id))
        draft = None
    except Exception:
        log.exception("run %s failed unexpectedly", request.run_id)
        progress.fail("unexpected", _saved(runs))
        draft = None
    finally:
        if draft is None:  # a run that failed says what it took too, and which models answered
            try:
                kit.run_usage = run_usage(kit, progress.status)
                progress.status.usage = kit.run_usage
                progress.status.model_names = _names_answered(kit)
                runs.save_status(progress.status)
                progress._remember()
            except Exception:
                log.warning("what the failed run took could not be saved", exc_info=True)
        progress.close()
        try:  # the run as it happened, for playing back; failing to save it changes nothing
            runs.write("timeline", progress.timeline())
        except Exception:
            log.warning("the run's timeline could not be saved", exc_info=True)
        _diagnostics(runs, kit, model_id, started, progress.status if draft is not None else None)
    return draft


def counted(tokens: dict) -> int:
    """Tokens as AWS counts them against a model's allowance: input and cache writes, plus five times the
    output. Reads from the cache are not counted."""
    return tokens.get("input", 0) + tokens.get("cache_write", 0) + 5 * tokens.get("output", 0)


def run_usage(kit: Kit, status: RunStatus) -> dict:
    """What the run took, for the status and usage.json: seconds from the request, tokens by kind, and the
    estimated cost at list prices, in all and by role. Each role also says which model or models really
    answered for it, with the tokens and cost of each at that model's own price, so a draft set up with a
    model for each role (or one that moved to another model part-way) can be read truthfully afterwards.
    `counted` is each model's tokens as AWS counts them against its allowance. A cost is None when a model
    has no listed price."""
    ladder = getattr(kit.make_model, "ladder", None)
    by_role: dict[str, dict] = {}
    by_model: dict[str, dict] = {}

    def add(role: str, model: str, tokens: dict) -> None:
        row = by_role.setdefault(role, {**dict.fromkeys(prices.KINDS, 0), "cost_usd": 0.0, "models": {}})
        for kind in prices.KINDS:
            row[kind] += tokens.get(kind, 0)
        part = prices.cost(tokens, model)
        row["cost_usd"] = None if part is None or row["cost_usd"] is None else row["cost_usd"] + part
        row["models"][model] = {**{kind: tokens.get(kind, 0) for kind in prices.KINDS},
                                "cost_usd": None if part is None else round(part, 4), "counted": counted(tokens),
                                "label": _label(model), "provider": provider_of(model)}  # where it was called
        total = by_model.setdefault(model, dict.fromkeys(prices.KINDS, 0))
        for kind in prices.KINDS:
            total[kind] += tokens.get(kind, 0)

    if ladder is not None and ladder.tokens:
        for (role, model), tokens in ladder.tokens.items():
            add(role, model, tokens)
    else:
        for role, tokens in kit.usage.by_role.items():
            add(role, kit.run.model_id, tokens)
    for row in by_role.values():
        row["cost_usd"] = None if row["cost_usd"] is None else round(row["cost_usd"], 4)
    seconds = seconds_since(status.started)
    setup = kit.run.request.setup
    return {"seconds": round(seconds, 1) if seconds is not None else None,
            "cost_usd": prices.total([row["cost_usd"] for row in by_role.values()]) if by_role else None,
            "cost_basis": prices.COST_BASIS,
            "tokens": {kind: sum(row[kind] for row in by_role.values()) for kind in prices.KINDS},
            "by_role": by_role, "models": _models_used(kit), "assist_cost_usd": 0.0,
            "mode": kit.run.request.mode,                                 # the mode it was made in, if any
            "recipe": recipe_used(kit),                                   # everything about its making that could vary
            "setup": setup.asked() if setup else None,                    # what this draft was asked to use, if anything
            "asked": dict(getattr(kit.make_model, "models", None) or {}),  # the model each role was asked to use
            "counted": {model: counted(tokens) for model, tokens in by_model.items()},
            **_provider_cost(kit)}


def recipe_used(kit: Kit) -> dict:
    """The whole recipe this draft is made with, the usual parts filled in: the model each role was asked to use
    with where it runs and how hard it thinks, the fan-out, and each optional step on or off. Saved with the
    draft so that every result can be traced to what made it."""
    request, fan = kit.run.request, kit.run.fan_out
    setup = request.setup
    asked = dict(getattr(kit.make_model, "models", None) or {}) or dict.fromkeys(ROLES, kit.run.model_id)
    own = seats(setup.asked()) if setup else {}  # writer groups with a model or effort of their own ("writer:7")
    for seat in own:
        asked.setdefault(seat, asked.get("writer") or kit.run.model_id)
    return {"mode": request.mode,
            "models": {role: {"model": model, "label": _label(model), "provider": provider_of(model),
                              "effort": own[role]["effort"] if role in own
                              else getattr(setup, f"{role}_effort", None) if setup else None}
                       for role, model in asked.items()},
            "editor_effort": (setup.editor_effort or "low") if setup and step_on(setup, "editor") else None,
            "researcher_sections": fan.researcher_sections, "researcher_parts": fan.researcher_parts,
            "writers": fan.writers, "writers_first": fan.writers_first,
            "steps": {name: step_on(setup, name) for name in STEPS}}


def _provider_cost(kit: Kit) -> dict:
    """What OpenRouter itself said its calls of this run cost, when any were made through it. The AWS part of
    such a run is not in this figure; `cost_usd` prices every call, wherever it was made, at list prices."""
    told = getattr(kit.make_model, "provider_cost", None)
    return {"provider_cost_usd": told()} if callable(told) else {}


def _diagnostics(runs: RunFiles, kit: Kit, model_id: str, started: float, ready: RunStatus | None) -> None:
    """Save usage and trace, and for a ready draft how long it took from the request. They describe the run;
    failing to save them never changes how the run ended."""
    seconds = round(time.monotonic() - started, 1)
    from_request = seconds_since(ready.started) if ready is not None else None
    ladder = getattr(kit.make_model, "ladder", None)
    for name, value in (("usage", lambda: {**(kit.run_usage or {}), "seconds": seconds, "model": model_id,
                                           "models_by_role": getattr(kit.make_model, "models", None),
                                           "wrote": _models_used(kit),
                                           "model_changes": [list(step) for step in ladder.steps] if ladder else [],
                                           "seconds_from_request": round(from_request, 1) if from_request else None,
                                           "tokens": {**kit.usage.totals(), **((kit.run_usage or {}).get("tokens") or {})},
                                           "by_role": (kit.run_usage or {}).get("by_role") or kit.usage.by_role,
                                           "stages": kit.stages}),
                        ("trace", kit.trace.snapshot)):
        try:
            runs.write(name, value())
        except Exception:
            log.warning("the run's %s could not be saved", name, exc_info=True)
    if ready is not None:
        try:
            record_seconds(runs.data, model_id, max(seconds, from_request or 0))
        except Exception:
            log.warning("the time this draft took could not be recorded", exc_info=True)


def _research_notes(runs: RunFiles, readings: list[Reading], results: list[ResearchResult]) -> None:
    """Save what each researcher was given and what code refused, for working out why coverage varies.
    Reasons and section refs only, never source text. Failing to save it changes nothing."""
    given = {reading.angle.name: [section.ref for section in reading.sections] for reading in readings}
    try:
        runs.write("research", [{
            "angle": r.angle, "state": r.state, "read_for_it": given.get(r.angle, []),
            "findings": len(r.findings), "cited": sorted({f.section_ref for f in r.findings}),
            "rejected": [{"section_ref": x.section_ref, "reason": x.reason} for x in r.rejected],
            "timed_out": r.timed_out, "thin": r.thin, "failure": r.failure, "gaps": len(r.gaps)} for r in results])
    except Exception:
        log.warning("the research notes could not be saved", exc_info=True)


def _plan(request: RunRequest, kit: Kit, progress: Progress, recalled, found) -> Plan | None:
    """The lead's plan. If the lead does not hand one in, code plans from the search alone and says so: a run
    is stopped here only when there is nothing to plan from, or the model's daily limit is used up."""
    try:
        return make_plan(request, kit, recalled, found)
    except PlanFailed:
        failure = None
    except ModelFailed as error:
        if error.code == "model_limit" or _stopped(kit) is not None:
            raise  # nothing to plan with: the draft stops
        failure = error
    plan = plan_from_search(request, found)
    if plan is not None:
        progress.notice(Notice(time=now(), message=PLANNED_BY_SEARCH))
        return plan
    if failure is not None:
        raise failure
    progress.fail("plan_invalid", "Nothing was saved.", next_step="Reword the request and try again.")
    return None


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"


class _Publisher:
    """Shows each group of sections the moment its writer's text has passed the checks."""

    def __init__(self, brief: Brief, kit: Kit, progress: Progress):
        self.brief, self.kit, self.progress = brief, kit, progress
        self.done: list[GroupWriter] = []
        self.lock = threading.Lock()

    def __call__(self, writer: GroupWriter) -> None:
        if writer.group.review:
            return  # section 12 is built from every writer's flags, so it comes last
        numbers = [section.number for section in writer.sections]
        blocks = [b for section in writer.sections for b in section.blocks]
        names = _join([f"section {n} ({TEMPLATE_SECTIONS[n - 1]})" for n in numbers])
        self.progress.say("wrote", WRITER, f"Wrote {names}: {len(blocks)} block{'s' if len(blocks) != 1 else ''}")
        citations = [c for b in blocks for c in b.citations]
        if citations:
            verified = sum(c.check == "verified" for c in citations)
            where = f" in section{'s' if len(numbers) > 1 else ''} {_join([str(n) for n in numbers])}"
            self.progress.say("checked", CODE, _checked_text(len(citations), verified, where))
        with self.lock:
            self.done.append(writer)
            sections = [section for w in self.done for section in w.sections]
            flags = [Flag(flag_id=f"flag-{n}", type=f["type"], block_id=f.get("block_id"), text=f["text"],
                          raised_by=f.get("raised_by", "writer"))
                     for n, f in enumerate((f for w in self.done for f in w.flags), 1) if f.get("text", "").strip()]
            title = next((w.title for w in self.done if w.title), None) or self.brief.title
            self.kit.run.runs.write("partial", partial_draft(self.kit.run.run_id, title, self.brief.plan.procedure_kind,
                                                             sections, flags, self.kit.run.model_id))
            checked, verified = count_citations(sections)  # so far: what the draft on the page holds now
            self.progress.status.citations_checked, self.progress.status.citations_verified = checked, verified
            self.progress.sections_ready(numbers)


def _stages(request: RunRequest, kit: Kit, progress: Progress, lessons=None) -> Draft | None:
    runs = kit.run.runs
    progress.stage("search", "working")
    threading.Thread(target=warm_up, args=(kit,), name="warm-up", daemon=True).start()  # while the lead plans
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="lessons") as pool:  # the search and the lessons together
        recall = pool.submit(recall_lessons, lessons, request)
        found = survey.survey(request, kit.run, kit.searcher)
        survey.said(found, progress.say)
        progress.update(search_hits=[hit.section_ref for hit in found.hits()])  # every section reached, once
        progress.flush()
        recalled, problem = recall.result()
    kit.stage("searched")
    progress.stage("search", "done", f"{len(found.groups)} searches")
    progress.stage("plan", "working")
    if problem:
        progress.notice(Notice(time=now(), message=problem))
    # A board procedure's lessons are chosen by code (agents/lead.py recall_lessons); the lead chooses only for
    # a typed request. Either way a lesson never decides whether there is a plan.
    plan = _plan(request, kit, progress, [] if request.procedure_id else recalled, found)
    if plan is None:
        return None
    if request.procedure_id:
        plan = plan.model_copy(update={"lessons": recalled})
    if plan.lessons:
        count = len(plan.lessons)
        progress.say("plan", LEAD, f"Gave the writers {count} earlier staff edit{'s' if count != 1 else ''} of this "
                                   "procedure, to follow as MDRS practice where they fit")
    runs.write("plan", plan)
    kit.stage("planned")
    progress.say("plan", LEAD, f"Planned {len(plan.angles)} lines of research: "
                               + "; ".join(angle.name for angle in plan.angles))
    progress.stage("plan", "done", f"{len(plan.angles)} lines of research")
    progress.stage("read", "working")
    progress.save(procedure_kind=plan.procedure_kind)

    readings = gather(plan, kit.run, kit.searcher)
    readings += search_found(readings, found, kit.run)  # what the searches clearly reached is read whatever the plan says
    readings += follow_ups(readings, kit.run)
    kit.stage("read")
    progress.stage("read", "working", f"{len(readings)} researchers")
    results = _research(readings, kit, progress)
    if _halt(kit, progress):
        return None
    kit.stage("researched")
    progress.stage("read", "done", f"{len(results)} researcher{'s' if len(results) != 1 else ''}")
    if _fell_back(kit.searcher) or found.failed:
        progress.notice(Notice(time=now(), message=KB_NOTICE))
    findings = [f for r in results for f in r.findings]
    runs.write("findings", findings)
    _research_notes(runs, readings, results)
    if not findings:
        failures = [r.failure for r in results if r.failure]
        if failures:  # part of the research stopped on the model, so "nothing found" would not be true
            code = "model_limit" if "model_limit" in failures else failures[0]
            progress.fail(code, _saved(runs), model=_label(kit.run.model_id))
            return None
        progress.fail("no_sources_found", _saved(runs),
                      "Try naming the program or the type of review, then run it again.")
        return None

    gaps = [f"{r.angle}: {gap}" for r in results for gap in r.gaps]
    runs.write("gaps", gaps)
    steps: list[str] = []
    if step_on(request.setup, "outline"):  # one call decides where each finding is stated and the order of the steps
        try:
            from agents import outline
            steps, outlined = outline.make(kit)
            findings = [kit.findings.get(f.finding_id, f) for f in findings]
            runs.write("outline", {**outlined, "steps_planned": steps})
            if steps:
                progress.say("plan", LEAD, f"Planned the procedure's {len(steps)} steps and where each finding is stated")
        except Exception:
            log.warning("the outline was skipped", exc_info=True)
    brief = Brief(plan, findings, kit, gaps, steps=steps)
    progress.stage("write", "working", f"{kit.run.fan_out.writers} writers")
    progress.save(state="writing")
    writers = write_groups(brief, _Publisher(brief, kit, progress), on_state=progress.writer)
    runs.write("writer_problems", {w.group.name: w.problems for w in writers})
    if _halt(kit, progress):
        return None
    kit.stage("written")
    failures = [w.failure for w in writers if w.failure]
    if "model_limit" in failures:  # the rest could not be written today either; say so plainly
        progress.fail("model_limit", _saved(runs), model=_label(kit.run.model_id))
        return None
    try:
        draft = assemble(writers, brief)
    except DraftFailed:
        code = failures[0] if failures else "draft_invalid"
        progress.fail(code, _saved(runs), **({"model": _label(kit.run.model_id)} if failures else {}))
        return None
    for writer in writers:
        if not writer.done and not writer.group.review:
            names = _join([f"section {n} ({TEMPLATE_SECTIONS[n - 1]})" for n in writer.group.numbers])
            progress.notice(Notice(time=now(), message=(
                f"{names[0].upper()}{names[1:]} could not be written on this run. The rest of the draft is ready; "
                "write what is missing by hand, or run the request again.")))
        elif not writer.done:
            progress.notice(Notice(time=now(), message=(
                "The list of points for staff review could not be written on this run. The flags that code and the "
                "section writers raised are there; read the draft with extra care.")))

    progress.stage("write", "done", f"{sum(w.done for w in writers)} writers")
    progress.stage("check", "working")
    used = _models_used(kit)
    draft = draft.model_copy(update={"models": used, "mode": kit.run.request.mode, "model_names": _names_answered(kit),
                                     "model": kit.run.model_id if kit.run.model_id in used else used[-1]})
    progress.save(state="checking", models=used)
    tally: dict[str, int] = {}  # what the last check changed, counted as each part of it is applied
    draft = _said_once(draft, kit, tally)
    draft = _edited(draft, kit, progress, tally)
    if _halt(kit, progress):  # the editor's or the claim check's model failed twice, or its account is out
        return None
    draft, _failed = _checked(draft, kit)
    thin = [r.angle for r in results if r.thin]
    draft = _read_through(draft, kit, tally)
    draft = add_flags(draft, kit.run.store, thin)
    ended = {field: tally.get(key, 0) for field, key in REVIEW_COUNTS.items()}  # what the last check changed
    if (progress.status.review or Review()).editor == "reading":  # an editor that ended without being heard
        ended["editor"] = "done"
    progress.review(**ended)
    checked, verified = citation_counts(draft)
    progress.say("checked", CODE, _checked_text(checked, verified, " in the whole draft"))
    progress.status.citations_checked, progress.status.citations_verified = checked, verified  # with sections 3 and 12
    progress.stage("check", "done", f"{checked} citation{'s' if checked != 1 else ''} checked")
    _publish(draft, [s.number for s in draft.sections if s.number not in progress.status.sections_ready],
             kit, progress)
    names = _names_answered(kit)  # with the editor's, which answered after the draft was put together
    draft = draft.model_copy(update={"model_names": names})
    runs.write("draft", draft)
    kit.stage("checked")
    kit.run_usage = run_usage(kit, progress.status)
    progress.save(state="ready", citations_checked=checked, citations_verified=verified, usage=kit.run_usage,
                  model_names=names)
    return draft


def _said_once(draft: Draft, kit: Kit, tally: dict | None = None) -> Draft:
    """Take out the blocks that only tell again what another section says (checks/review.py). The writers work
    at the same time and cannot see each other's sections, so this is done when the draft is whole. No citation
    and no section is lost by it, and it never stops a run."""
    if not step_on(kit.run.request.setup, "said_once"):
        return draft
    try:
        from agents.writer import home_of
        by_quote = {(f.section_ref, f.quote): f for f in kit.findings.values()}

        def home(citation):
            finding = by_quote.get((citation.section_ref, citation.quote))
            return home_of(finding) if finding is not None else None

        draft, notes = review.without_restatements(draft, home)
        _count(tally, "taken_out", len(notes))
        if notes:
            kit.run.runs.write("said_once", {"taken_out": notes})
        return draft
    except Exception:
        log.warning("the draft could not be checked for parts told twice", exc_info=True)
        return draft


def _edited(draft: Draft, kit: Kit, progress: Progress, tally: dict | None = None) -> Draft:
    """Where the run's recipe asks for them, two readings of the finished draft, made at the same time: the
    editor reads it whole and hands back edits (agents/editor.py), and each part is checked alone against the
    passages it cites (agents/claims.py). Neither writes anything; code applies what they hand in, the claim
    check first. Whatever they do or fail to do never stops a run. The status says how many parts the claim
    check has read as each reader hands in, and when the editor has finished (core/runs.py Review)."""
    setup = kit.run.request.setup
    want_editor, want_claims = step_on(setup, "editor"), step_on(setup, "claim_check")
    try:
        from agents import claims, editor
        progress.review(parts=len(claims.parts(draft, kit.findings)) if want_claims else None,
                        editor="reading" if want_editor else "off")
    except Exception:
        log.warning("the last check could not be shown on the status", exc_info=True)
    if not (want_editor or want_claims):
        return draft
    try:
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="reading-again") as pool:
            edits = pool.submit(editor.read, draft, kit) if want_editor else None
            if edits is not None:
                edits.add_done_callback(lambda _done: progress.review(editor="done"))
            problems = (pool.submit(claims.read, draft, kit, lambda count: progress.review(checked=count))
                        if want_claims else None)
            found = problems.result() if problems else []
            handed, seconds = edits.result() if edits else (None, 0.0)
        took = [0, 0]
        if want_claims:
            draft, checked = claims.apply(draft, kit.findings, found)
            kit.run.runs.write("claims", {**checked, "problems": len(found)})
            _count(tally, "citations_off", len(checked.get("citations_off", [])))
            _count(tally, "raised", len(checked.get("items", [])))
        if want_editor:
            draft, done = editor.applied(draft, kit, handed, seconds, step_on(setup, "scope_check"))
            kit.run.runs.write("editor", done)
            took = [len(done.get("removed", [])), len(done.get("dropped", []))]
            _count(tally, "taken_out", took[0])
            _count(tally, "dropped", took[1])
            _count(tally, "citations_off", len(done.get("citations_off", [])))
            if any(took) or done.get("reordered") or done.get("attached"):
                progress.say("checked", CODE, "Read the whole draft once more: "
                             + _join([text for count, text in ((took[0], f"{took[0]} part{'s' if took[0] != 1 else ''} told twice or not needed taken out"),
                                                               (took[1], f"{took[1]} open item{'s' if took[1] != 1 else ''} dropped"),
                                                               (len(done.get("reordered", [])), "steps put in working order"),
                                                               (len(done.get("attached", [])), "sources attached"))
                                      if count]))
        return draft
    except Exception:
        log.warning("the second reading of the draft was skipped", exc_info=True)
        return draft


def _read_through(draft: Draft, kit: Kit, tally: dict | None = None) -> Draft:
    """What a careful reader would do to the open items before staff see them (checks/review.py): take out the
    ones that are noise, and add the doubts code can see in the whole draft. Never stops a run."""
    try:
        store = kit.run.store
        from checks.auto_flags import _outdated_sources
        superseded = [names for _block, _text, names in _outdated_sources(draft, store)]
        findings = list(kit.findings.values())
        made_up = any(source is not None and source.status == "synthetic"
                      for source in (store.get(c.section_ref) for b in draft.blocks() for c in b.citations))
        before = {flag.flag_id: flag.text for flag in draft.flags}
        request = kit.run.request
        known = known_gaps.items([request.request, request.notes or "", *(f"{f.point} {f.quote}" for f in findings),
                                  *(block.text for block in draft.blocks())])
        draft, gone = review.tidy_flags(draft, store, superseded, review.officers_named(draft, store, findings), made_up,
                                        [named for named, _text in known])
        gone = [f"{note} | {before.get(note.partition(':')[0], '')[:200]}" for note in gone]  # what went, for diagnosis
        raised = review.questions(draft, store, findings) + [(None, text) for _named, text in known]
        flags = list(draft.flags)
        number = max([int(f.flag_id.partition("-")[2]) for f in flags if f.flag_id.partition("-")[2].isdigit()], default=0)
        for block_id, text in raised:
            number += 1
            flags.append(Flag(flag_id=f"flag-{number}", type="open_question", block_id=block_id, text=text, raised_by="code"))
        kit.run.runs.write("read_through", {"taken_out": gone, "raised": [text for _, text in raised]})
        _count(tally, "dropped", len(gone))
        _count(tally, "raised", len(raised))
        return draft.model_copy(update={"flags": flags})
    except Exception:
        log.warning("the draft's open items could not be tidied", exc_info=True)
        return draft


# The counts the status gives when the last check ends (core/runs.py Review), from the tally of what it changed.
REVIEW_COUNTS = {"parts_taken_out": "taken_out", "citations_taken_off": "citations_off", "items_raised": "raised",
                 "items_dropped": "dropped"}


def _count(tally: dict | None, key: str, number: int) -> None:
    if tally is not None:
        tally[key] = tally.get(key, 0) + number


def _checked_text(checked: int, verified: int, where: str = "") -> str:
    """What the citation check found, in one sentence."""
    if not checked:
        return f"No citations to check{where}"
    if verified == checked:
        return f"Checked {checked} citation{'s' if checked != 1 else ''}{where}: every quote found word for word"
    return f"Checked {checked} citations{where}: {verified} found word for word, {checked - verified} marked for staff"


def _publish(draft: Draft, numbers: list[int], kit: Kit, progress: Progress) -> None:
    """Show these sections of the draft now: the partial draft is saved first, then the status names them.
    A storage problem here never stops the run; the whole draft is saved at the end."""
    try:
        ready = set(progress.status.sections_ready) | set(numbers)
        sections = [section for section in draft.sections if section.number in ready]
        kit.run.runs.write("partial", partial_draft(draft.run_id, draft.title, draft.procedure_kind, sections,
                                                    draft.flags, draft.model, draft.lessons_applied))
        progress.sections_ready(numbers)
    except Exception:
        log.warning("sections %s could not be shown early", numbers, exc_info=True)
