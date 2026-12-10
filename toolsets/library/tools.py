"""Search and read the stored library."""
from strands import tool

from core.runs import RunContext
from core.search import Searcher
from core.sources import Section, citation_key
from toolsets._shared.capture import to_text, tool_result
from toolsets._shared.lookup import LazySearcher, guarded, nearest_citations, stored_citations, suggestions_text

JURISDICTIONS = ("federal", "mississippi", "mdrs", "professional")
KINDS = ("law", "rule", "guidance", "standard", "practice", "manual", "template")
LIST_LIMIT = 150


def make_tools(run: RunContext, searcher: Searcher | None = None) -> list:
    finder = LazySearcher(run, searcher)

    @tool
    @guarded
    def search_library(query: str, jurisdiction: str | None = None, kind: str | None = None) -> str:
        """Search the stored library by meaning and by words. Returns citations, references and short snippets, not full text.

        Args:
            query: What to look for, in plain words, for example "record of services".
            jurisdiction: Optional. One of federal, mississippi, mdrs, professional.
            kind: Optional. One of law, rule, guidance, standard, practice, manual, template.
        """
        if jurisdiction and jurisdiction not in JURISDICTIONS:
            return f"jurisdiction must be one of: {', '.join(JURISDICTIONS)}."
        if kind and kind not in KINDS:
            return f"kind must be one of: {', '.join(KINDS)}."
        hits = finder.get().search(query, jurisdiction=jurisdiction, kind=kind, max_results=8)
        if not hits:
            return "No stored section matched. Try different words, or leave out the filters."
        lines = [f"{len(hits)} stored sections matched. Read one with read_section before citing it."]
        for number, hit in enumerate(hits, 1):
            lines.append(f"{number}. {hit.citation} ({hit.heading}) [ref {hit.section_ref}] status: {hit.status}\n"
                         f"   {hit.snippet[:300]}")
        return "\n".join(lines)

    @tool
    @guarded
    def read_section(citation_or_ref: str, start: int = 0) -> str:
        """Read the full exact text of one stored section, with its status and retrieved date.

        Args:
            citation_or_ref: A citation such as "34 CFR 361.47", or a section reference such as "34-cfr-361#361.47".
            start: Optional. Character to start from, when an earlier answer said the text continues.
        """
        wanted = citation_or_ref.strip()
        found: Section | None = run.store.get(wanted) if "#" in wanted else run.store.find_by_citation(wanted)
        if found is None:
            return suggestions_text(wanted, nearest_citations(run, wanted.replace("#", " "), finder.get()))
        return to_text(tool_result(found, run, start=start))

    @tool
    @guarded
    def list_source(source_id: str) -> str:
        """List the section numbers and headings of one stored source, for example "34-cfr-361".

        Args:
            source_id: The source identifier, the part of a section reference before the "#".
        """
        rows = run.store.list_source(source_id.strip())
        if not rows:
            known = sorted({ref.split("#")[0] for ref in stored_citations(run).values()})
            near = [name for name in known if citation_key(source_id) in name or name in citation_key(source_id)]
            near = (near or known)[:5]
            return f"No source named '{source_id}'. Known sources include: {', '.join(near) or 'none'}."
        record = run.store.get_source(source_id.strip())
        head = f"{record.title} (status: {record.status})" if record else source_id
        lines = [f"{head}: {len(rows)} sections. Read one with read_section."]
        lines += [f"{source_id}#{section_id}: {heading}" for section_id, heading in rows[:LIST_LIMIT]]
        if len(rows) > LIST_LIMIT:
            lines.append(f"... and {len(rows) - LIST_LIMIT} more.")
        return "\n".join(lines)

    return [search_library, read_section, list_source]
