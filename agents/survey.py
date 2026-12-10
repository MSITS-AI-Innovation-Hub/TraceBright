"""What the library holds for a request, found by code before any model is asked.

The lead used to spend six model turns searching, listing and reading before it could plan. Code now runs
those searches itself, all at the same time (the request against each kind of source the library holds), and
lists the contents of the sources that came up. The lead reads the result and plans in one turn.
"""
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from agents.trail import citations_in
from core.runs import RunContext, RunRequest
from core.search import SearchHit, Searcher
from core.sources import Section

log = logging.getLogger(__name__)

# The kinds of source the library holds (toolsets/library/SKILL.md), each searched with the request.
KINDS = [
    ("mdrs", "practice", "MDRS drafts of procedures"),
    ("mdrs", "manual", "MDRS manuals and checklists"),
    ("federal", "law", "federal regulations and statutes"),
    ("mississippi", "rule", "the Mississippi Administrative Code"),
    ("mississippi", "law", "the Mississippi Code"),
    ("federal", "standard", "GAO audit and internal control standards"),
    ("professional", "standard", "professional standards"),
    ("federal", "guidance", "federal guidance"),
    ("mississippi", "standard", "State Personnel Board manuals"),
    ("mississippi", "guidance", "Mississippi guidance"),
    ("mdrs", "guidance", "MDRS state plans and reports"),
    ("federal", "rule", "Federal Register rules"),
]
HITS_PER_KIND = 5
CONTENTS_SOURCES = 6     # sources whose contents (section headings) the lead is shown
CONTENTS_SECTIONS = 120  # headings shown per source
OPENING_CHARS = 1200     # the start of an MDRS draft, so the lead can tell whether it is this procedure
SNIPPET_CHARS = 130
POINTED_FROM = 40        # an MDRS source this short is read for the sources it names


@dataclass
class Group:
    jurisdiction: str
    kind: str
    label: str
    hits: list[SearchHit] = field(default_factory=list)


@dataclass
class Survey:
    """The search results, grouped by kind of source, and the contents of the sources that came up most."""
    query: str
    groups: list[Group] = field(default_factory=list)
    contents: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # source id -> (section id, heading)
    titles: dict[str, str] = field(default_factory=dict)
    openings: dict[str, str] = field(default_factory=dict)  # MDRS draft source id -> its opening text
    own: list[tuple[str, str, str, list[str]]] = field(default_factory=list)  # MDRS's documents: id, title, kind, headings
    failed: bool = False

    def hits(self) -> list[SearchHit]:
        seen: dict[str, SearchHit] = {}
        for group in self.groups:
            for hit in group.hits:
                seen.setdefault(hit.section_ref, hit)
        return list(seen.values())

    def refs(self) -> set[str]:
        return {hit.section_ref for hit in self.hits()}


def query_for(request: RunRequest) -> str:
    """The request, with the staff notes when they are short enough to be part of the question."""
    parts = [request.request.strip()]
    if request.notes and len(request.notes) < 400:
        parts.append(request.notes.strip())
    return " ".join(parts)[:900]


def _source_ids(hits: list[SearchHit]) -> list[str]:
    return list(dict.fromkeys(hit.section_ref.partition("#")[0] for hit in hits))


def _manuals(groups: list[Group]) -> list[str]:
    """The MDRS manuals or checklists that matched best: the documents staff do this work from."""
    return [source_id for group in groups if (group.jurisdiction, group.kind) == ("mdrs", "manual")
            for source_id in _source_ids(group.hits[:4])][:2]


def _named_by(source_ids: list[str], run: RunContext) -> list[str]:
    """The sources that these (short) MDRS documents name as their authority, most named first. A checklist
    whose items end "Authority: 34 CFR 361.41" points at the regulation the lead must plan around."""
    count: dict[str, int] = {}
    for source_id in source_ids:
        rows = run.store.list_source(source_id)
        if len(rows) > POINTED_FROM:
            continue
        for section_id, _heading in rows:
            section = run.store.get(f"{source_id}#{section_id}")
            for citation in citations_in(section.text) if section else []:
                named = run.store.find_by_citation(citation)
                if named is not None and named.source_id not in source_ids:
                    count[named.source_id] = count.get(named.source_id, 0) + 1
    return sorted(count, key=lambda s: -count[s])


def _rank_sources(groups: list[Group], run: RunContext) -> list[str]:
    """Whose contents the lead is shown: the MDRS manuals for this work, the sources they name, then the
    sources that came up most in the search."""
    count: dict[str, int] = {}
    first: dict[str, int] = {}
    position = 0
    for group in groups:
        if (group.jurisdiction, group.kind) == ("mdrs", "practice"):
            continue  # drafts are shown by how they begin, not by their contents
        for hit in group.hits:
            source_id = hit.section_ref.partition("#")[0]
            count[source_id] = count.get(source_id, 0) + 1
            first.setdefault(source_id, position)
            position += 1
    manuals = _manuals(groups)
    named = _named_by(manuals, run)[:3]
    others = sorted((s for s in count if count[s] >= 2), key=lambda s: (-count[s], first[s]))
    return list(dict.fromkeys([*manuals, *named, *others]))


OWN_KINDS = ("manual", "practice")
OWN_HEADINGS = 14


def own_documents(run: RunContext) -> list[tuple[str, str, str, list[str]]]:
    """MDRS's own manuals and practice documents in the library: (source id, title, kind, section headings).
    There are only a handful, and a search by the request's words can miss the ones that describe the office
    itself, so the lead is shown them all."""
    found: dict[str, tuple[str, list[str]]] = {}
    files = run.store.files
    for key in files.keys("sections"):
        data = files.read(key)
        if not data or data.get("jurisdiction") != "mdrs" or data.get("kind") not in OWN_KINDS:
            continue
        found.setdefault(data["source_id"], (data["kind"], []))[1].append(data.get("heading", ""))
    rows = []
    for source_id, (kind, headings) in found.items():
        record = run.store.get_source(source_id)
        rows.append((source_id, record.title if record else source_id, kind, headings))
    return rows


def survey(request: RunRequest, run: RunContext, searcher: Searcher | None) -> Survey:
    """Search the library for the request, once per kind of source, at the same time. Never raises: a search
    that fails leaves its group empty, and the lead plans from what was found."""
    from toolsets._shared.lookup import LazySearcher
    finder = LazySearcher(run, searcher).get()
    result = Survey(query=query_for(request))

    def one(kind: tuple[str, str, str]) -> Group:
        jurisdiction, source_kind, label = kind
        group = Group(jurisdiction, source_kind, label)
        try:
            group.hits = finder.search(result.query, jurisdiction=jurisdiction, kind=source_kind,
                                       max_results=HITS_PER_KIND)
        except Exception:
            log.warning("the search of %s failed", label, exc_info=True)
            result.failed = True
        return group

    with ThreadPoolExecutor(max_workers=len(KINDS), thread_name_prefix="survey") as pool:
        result.groups = list(pool.map(one, KINDS))

    store = run.store
    try:
        result.own = own_documents(run)
    except Exception:
        log.warning("MDRS's own documents could not be listed", exc_info=True)
    for source_id in _rank_sources(result.groups, run)[:CONTENTS_SOURCES]:
        rows = store.list_source(source_id)
        if rows:
            result.contents[source_id] = rows
            record = store.get_source(source_id)
            result.titles[source_id] = record.title if record else source_id
    drafts = next((g for g in result.groups if (g.jurisdiction, g.kind) == ("mdrs", "practice")), None)
    for source_id in _source_ids(drafts.hits if drafts else [])[:3]:
        rows = result.contents.get(source_id) or store.list_source(source_id)
        text, shown = [], 0
        for section_id, _heading in rows:
            section = store.get(f"{source_id}#{section_id}")
            if section is None or shown >= OPENING_CHARS:
                break
            piece = section.text[:OPENING_CHARS - shown]
            text.append(piece)
            shown += len(piece)
        if text:
            result.openings[source_id] = "\n".join(text)
    return result


def hit_line(hit: SearchHit) -> str:
    heading = f" ({hit.heading})" if hit.heading and hit.heading.casefold() not in hit.citation.casefold() else ""
    snippet = " ".join(hit.snippet.split())[:SNIPPET_CHARS]
    return f"- {hit.citation}{heading} [ref {hit.section_ref}] status: {hit.status}\n    {snippet}"


def survey_text(found: Survey) -> str:
    """The survey as the lead reads it."""
    parts = []
    for group in found.groups:
        if group.hits:
            parts.append(f"### {group.label[0].upper()}{group.label[1:]} (jurisdiction {group.jurisdiction}, kind {group.kind})\n"
                         + "\n".join(hit_line(hit) for hit in group.hits))
    if not parts and not found.own:
        return "The search of the library found nothing for this request."
    text = "## What a search of the library found for the request\n\n" + ("\n\n".join(parts) or "Nothing matched.")
    if found.own:
        text += "\n\n## MDRS's own documents in the library (all of them)\n"
        for source_id, title, kind, headings in found.own:
            shown = "; ".join(h for h in headings[:OWN_HEADINGS] if h)
            more = f"; and {len(headings) - OWN_HEADINGS} more" if len(headings) > OWN_HEADINGS else ""
            text += f"- {source_id}: {title} ({kind}, {len(headings)} sections). Headings: {shown}{more}\n"
    if found.openings:
        text += "\n\n## How the MDRS drafts found begin\n"
        for source_id, opening in found.openings.items():
            text += f"\n### {found.titles.get(source_id, source_id)} (source {source_id})\n{opening}\n"
    if found.contents:
        text += "\n\n## Contents of the sources that came up most (ref: heading)\n"
        for source_id, rows in found.contents.items():
            listed = "\n".join(f"{source_id}#{section_id}: {heading}" for section_id, heading in rows[:CONTENTS_SECTIONS])
            more = f"\n... and {len(rows) - CONTENTS_SECTIONS} more." if len(rows) > CONTENTS_SECTIONS else ""
            text += f"\n### {found.titles.get(source_id, source_id)} (source {source_id}, {len(rows)} sections)\n{listed}{more}\n"
    return text


def said(found: Survey, say) -> None:
    """Show staff what the search found: one line per kind of source that matched, with its best match."""
    for group in found.groups:
        if not group.hits:
            continue
        best = group.hits[0]
        heading = f" ({best.heading})" if best.heading and best.heading.casefold() not in best.citation.casefold() else ""
        count = len(group.hits)
        say("search", "TraceBright",
            f"Searched {group.label}: {count} section{'s' if count != 1 else ''} may bear on this, "
            f"such as {best.citation}{heading}",
            section_ref=best.section_ref, citation=best.citation)
    if not found.hits():
        say("search", "TraceBright", "Searched the library for this request: nothing matched")


def sections_for(refs: list[str], run: RunContext) -> list[Section]:
    """The held sections for these refs or citations, in order, each once. Unknown ones are left out."""
    found: dict[str, Section] = {}
    for wanted in refs:
        wanted = (wanted or "").strip()
        if not wanted:
            continue
        section = run.store.get(wanted) if "#" in wanted else run.store.find_by_citation(wanted)
        if section is not None:
            found.setdefault(section.ref, section)
    return list(found.values())
