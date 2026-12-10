"""What code reads for each researcher before it starts, so a researcher needs one model turn instead of eight.

The lead names sections, short sources and searches for each angle. Code resolves them all at the same time
and gives each researcher the full text of its sections in its prompt, recorded as read exactly as if a tool
had returned them. Sections those texts name as their authority (a checklist item ending "Authority: 34 CFR
361.41(b)(1)") go to follow-up researchers that start with the others, not after them.
"""
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from agents import trail
from agents.researcher import SECTION_CHARS
from core.runs import Angle, Plan, RunContext, Search
from core.search import KeywordSearcher, Searcher
from core.settings import fan_out
from core.sources import Section, citation_key
from toolsets._shared.lookup import LazySearcher, stored_citations

log = logging.getLogger(__name__)

ANGLE_CHARS = 60000         # of section text in one researcher's prompt
WHOLE_SOURCE_SECTIONS = 40  # a source this short may be read whole
SHORT_SOURCE_SECTIONS = 25  # a source this short is read whole for an angle that names
WHOLE_IF_NAMED = 2          # this many of its sections
WHOLE_IF_FOUND = 3          # or whose searches and named sections together reach this many of its sections
HITS_PER_SEARCH = 5
HITS_IN_SOURCE = 6
HELD_ANGLE = "MDRS draft of this procedure"


@dataclass
class Reading:
    """One angle and the sections code read for it."""
    angle: Angle
    sections: list[Section] = field(default_factory=list)
    minimum: int | None = None  # fewest findings expected; None for the usual minimum
    part: bool = False          # one part of an angle shared between researchers: it keeps to its own sections

    def chars(self) -> int:
        return sum(min(len(section.text), SECTION_CHARS) for section in self.sections)


def resolve_source(name: str, run: RunContext) -> str | None:
    """The id of the source a lead named, by id ("34-cfr-361") or by citation ("34 CFR Part 361")."""
    name = (name or "").strip()
    if not name:
        return None
    if run.store.list_source(name):
        return name
    wanted = citation_key(name).replace(" part ", " ") if " cfr " in f" {citation_key(name)} " else citation_key(name)
    count: dict[str, int] = {}
    for key, ref in stored_citations(run).items():
        if key.startswith(wanted) and key[len(wanted):len(wanted) + 1] in ("", ".", ",", " ", "-"):
            source_id = ref.partition("#")[0]
            count[source_id] = count.get(source_id, 0) + 1
    return max(count, key=count.get) if count else None


def _source_sections(source_id: str, run: RunContext) -> list[Section]:
    sections = [run.store.get(f"{source_id}#{section_id}") for section_id, _ in run.store.list_source(source_id)]
    return [section for section in sections if section is not None]


def _search(search: Search, run: RunContext, finder: Searcher) -> list[Section]:
    """The sections one search finds: inside one source by words, else across the library."""
    try:
        source_id = resolve_source(search.source, run) if search.source else None
        if source_id:
            hits = KeywordSearcher(_source_sections(source_id, run)).search(search.query, max_results=HITS_IN_SOURCE)
        else:
            hits = finder.search(search.query, jurisdiction=search.jurisdiction, kind=search.kind,
                                 max_results=HITS_PER_SEARCH)
    except Exception:
        log.warning("a search for a researcher failed: %s", search.query, exc_info=True)
        return []
    sections = [run.store.get(hit.section_ref) for hit in hits]
    return [section for section in sections if section is not None]


def held_reading(plan: Plan, run: RunContext) -> Reading | None:
    """For an existing procedure: one researcher reads MDRS's own draft of it, so the writers can cite what
    the draft says as MDRS practice without each reading it again."""
    if plan.procedure_kind != "existing" or not plan.held_draft_ref:
        return None
    source_id = plan.held_draft_ref.partition("#")[0]
    sections = _source_sections(source_id, run)
    if not sections:
        return None
    angle = Angle(name=HELD_ANGLE, toolsets=["library"], question=(
        "MDRS already holds a draft of this procedure; its parts are below. The writers will keep what it says, "
        "and can cite only what you quote. Make one finding for every practice it sets, part by part, leaving "
        "none out: purpose and scope, roles and who reports to whom, how cases are sampled and how many, what "
        "the auditor checks, the tools used, who submits what to whom and when, reporting and follow-up, "
        "escalation, training, records. Up to 18 findings, each with a short quote. Say in each point that it is MDRS practice from that "
        "draft. It is not law."))
    return Reading(angle, sections, minimum=1)


def gather(plan: Plan, run: RunContext, searcher: Searcher | None) -> list[Reading]:
    """Read for every angle of the plan what the lead named. Each section goes to one researcher only: the
    first angle that names it. Never raises; an angle with nothing read still researches with its tools."""
    finder = LazySearcher(run, searcher).get()
    taken: set[str] = set()
    readings: list[Reading] = []
    held = held_reading(plan, run)
    if held is not None:
        taken.update(section.ref for section in held.sections)
    planned = [Reading(angle) for angle in plan.angles]

    def add(reading: Reading, section: Section | None) -> None:
        if section is None or section.ref in taken:
            return
        if reading.chars() + min(len(section.text), SECTION_CHARS) > ANGLE_CHARS:
            return
        taken.add(section.ref)
        reading.sections.append(section)

    for reading in planned:  # sections named one by one come first: they are the lead's surest picks
        for wanted in reading.angle.sections:
            wanted = wanted.strip()
            add(reading, run.store.get(wanted) if "#" in wanted else run.store.find_by_citation(wanted))
    for reading in planned:  # a short source the lead picked from is read whole: the rest of it rarely costs much,
        named: dict[str, int] = {}  # and a section left out of a short statute was a whole authority missing
        for section in reading.sections:
            named[section.source_id] = named.get(section.source_id, 0) + 1
        for source_id, count in named.items():
            rest = _source_sections(source_id, run) if count >= WHOLE_IF_NAMED else []
            if 0 < len(rest) <= SHORT_SOURCE_SECTIONS:
                for section in rest:
                    add(reading, section)
    later: list[tuple[Reading, Search]] = []
    for reading in planned:
        for name in reading.angle.sources:
            source_id = resolve_source(name, run)
            sections = _source_sections(source_id, run) if source_id else []
            if 0 < len(sections) <= WHOLE_SOURCE_SECTIONS:
                for section in sections:
                    add(reading, section)
            elif sections:  # too long to read whole: search inside it for the angle's question
                later.append((reading, Search(query=reading.angle.question, source=source_id)))
        later += [(reading, search) for search in reading.angle.searches]
    if later:
        with ThreadPoolExecutor(max_workers=min(12, len(later)), thread_name_prefix="reading") as pool:
            found = list(pool.map(lambda item: _search(item[1], run, finder), later))
        for (reading, _), sections in zip(later, found):
            for section in sections:
                add(reading, section)
    for reading in planned:  # a short law that searches kept landing in is read whole too. A plan once reached five
        found_in: dict[str, int] = {}  # sections of a short statute by search and missed the two that set its deadlines
        for section in reading.sections:
            if section.jurisdiction != "mdrs":
                found_in[section.source_id] = found_in.get(section.source_id, 0) + 1
        for source_id, count in found_in.items():
            rest = _source_sections(source_id, run) if count >= WHOLE_IF_FOUND else []
            if 0 < len(rest) <= SHORT_SOURCE_SECTIONS:
                for section in rest:
                    add(reading, section)
    if held is not None:
        readings.append(held)
    return split(readings + planned, getattr(run, "fan_out", None))


SEARCH_TOP = 3     # the best matches of each search of the library that must be read by someone
SEARCH_MOST = 10   # at most this many sections are added that way
FOUND_ANGLE = "Sections the search found"


def search_found(readings: list[Reading], found, run: RunContext) -> list[Reading]:
    """Readings for the sections the first searches of the library ranked highest and no researcher was given.

    One plan decides what is read, and a plan once left out a federal section that the searches had reached:
    the draft then could not cite it. Now the best matches of every search are read by someone whatever the
    plan says. A section of a source that a researcher already reads goes to that researcher; the rest go to
    one more. MDRS's own papers are left to the plan: a draft of another procedure is not authority for this
    one. Never raises."""
    try:
        given = {section.ref for reading in readings for section in reading.sections}
        wanted: list[Section] = []
        for group in getattr(found, "groups", []) or []:
            if group.jurisdiction == "mdrs":
                continue
            for hit in group.hits[:SEARCH_TOP]:
                section = run.store.get(hit.section_ref)
                if section is not None and section.ref not in given and section.jurisdiction != "mdrs":
                    given.add(section.ref)
                    wanted.append(section)
        open_to = [reading for reading in readings if not reading.part and reading.angle.name != HELD_ANGLE]

        def fits(reading: Reading, section: Section) -> bool:
            return reading.chars() + min(len(section.text), SECTION_CHARS) <= ANGLE_CHARS

        extra: list[Section] = []
        for section in wanted[:SEARCH_MOST]:
            same_source = [r for r in open_to if fits(r, section) and any(o.source_id == section.source_id for o in r.sections)]
            same_kind = [r for r in open_to if fits(r, section)
                         and any((o.jurisdiction, o.kind) == (section.jurisdiction, section.kind) for o in r.sections)]
            roomy = sorted((r for r in open_to if fits(r, section)), key=lambda r: len(r.sections))
            home = next(iter(same_source or same_kind or roomy), None)
            if home is not None:
                home.sections.append(section)
            else:
                extra.append(section)
        if not extra:
            return []
        angle = Angle(name=FOUND_ANGLE, toolsets=["library"],
                      question="What do these sections require that bears on the request? Leave out any that govern "
                               "something else.")
        return [Reading(angle, extra, minimum=1)]
    except Exception:
        log.warning("the sections the search found could not be added to the reading", exc_info=True)
        return []


def split(readings: list[Reading], setting=None) -> list[Reading]:
    """Share a long reading between two or three researchers working at the same time, each with the same
    question and its own part of the sections. One researcher with twenty sections took twice as long as
    the rest and held up the writers; sections of one source stay together where they can."""
    result = []
    setting = setting or fan_out()
    for reading in readings:
        count = len(reading.sections)
        size = setting.researcher_sections
        parts = min(setting.researcher_parts, -(-count // size)) if size and count > size + 1 else 1
        if parts == 1:
            result.append(reading)
            continue
        ordered = sorted(reading.sections, key=lambda section: section.source_id)  # stable: keeps the lead's order
        size = -(-count // parts)
        for number in range(parts):
            angle = reading.angle.model_copy(update={"name": f"{reading.angle.name} ({number + 1} of {parts})"})
            result.append(Reading(angle, ordered[number * size:(number + 1) * size], 1, part=True))  # a part is small
    return result


def follow_ups(readings: list[Reading], run: RunContext) -> list[Reading]:
    """Follow-up researchers for the held sections that the sections read name as their authority and that
    nobody is reading yet."""
    reading_now = {section.ref for reading in readings for section in reading.sections}
    pointed = trail.pointed_from(
        [section for reading in readings for section in reading.sections], run.store, reading_now)
    result = []
    for angle, sections in trail.follow_up_angles(pointed):
        result.append(Reading(angle, sections, minimum=1))
    return result
