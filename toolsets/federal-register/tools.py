"""Federal Register notices and rules: search them and read one by its document number."""
import json
import re

from strands import tool

from core.runs import RunContext
from toolsets._shared.capture import build_url, fetch_official, page_text, save_capture, to_text, tool_result, today
from toolsets._shared.lookup import guarded
from toolsets._shared.text import squash

API = "https://www.federalregister.gov/api/v1"
NUMBER = re.compile(r"^[A-Za-z0-9]{1,4}-[0-9]{3,7}$")
DATE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
FIELDS = ["title", "document_number", "type", "publication_date", "abstract", "agency_names", "html_url"]


def status_for(kind: str, effective_on: str | None) -> tuple[str, str]:
    if kind == "Proposed Rule":
        return "proposed", "Proposed rule: not in force."
    if kind == "Rule" and effective_on:
        if effective_on <= today():
            return "in_force", f"Final rule, effective {effective_on}. Later amendments were not checked."
        return "unknown", f"Final rule, not yet effective; starts {effective_on}."
    return "unknown", f"{kind or 'Document'} as published. Later changes were not checked."


def make_tools(run: RunContext, searcher=None) -> list:
    @tool
    @guarded
    def federal_register_search(query: str, since: str | None = None) -> str:
        """Search Federal Register rules, proposed rules and notices by words. Results are not citable until read with federal_register_document.

        Args:
            query: Words to look for, for example "vocational rehabilitation".
            since: Optional. Only documents published on or after this date, written 2024-01-31.
        """
        if since and not DATE.match(since):
            return "since must be a date written like 2024-01-31."
        params = [("conditions[term]", query[:200]), ("per_page", "8"), ("order", "relevance")]
        params += [("fields[]", name) for name in FIELDS]
        if since:
            params.append(("conditions[publication_date][gte]", since))
        data = json.loads(fetch_official(build_url(f"{API}/documents.json", params)).text)
        results = data.get("results", [])
        if not results:
            return "No Federal Register documents matched. Try different words or an earlier date."
        lines = [f"{len(results)} of {data.get('count', len(results))} Federal Register documents shown. "
                 "Read one with federal_register_document before citing it."]
        for number, item in enumerate(results, 1):
            agencies = ", ".join(item.get("agency_names") or [])
            summary = squash(item.get("abstract") or "")[:250]
            lines.append(f"{number}. {item['document_number']} | {item.get('type', '')} | "
                         f"{item.get('publication_date', '')} | {item.get('title', '')} ({agencies})"
                         + (f"\n   {summary}" if summary else ""))
        return "\n".join(lines)

    @tool
    @guarded
    def federal_register_document(number: str, start: int = 0) -> str:
        """Read the published text of one Federal Register document by its document number, for example "2026-23987".

        Args:
            number: The Federal Register document number, from federal_register_search.
            start: Optional. Character to start from, when an earlier answer said the text continues.
        """
        number = number.strip()
        if not NUMBER.match(number):
            return "The document number must look like 2024-12345."
        info = json.loads(fetch_official(build_url(f"{API}/documents/{number}.json")).text)
        text_url = info.get("raw_text_url")
        if not text_url:
            return f"Document {number} has no published text yet. It may only be on public inspection."
        fetched = fetch_official(text_url)
        text = page_text(fetched)[1]
        kind = info.get("type", "")
        status, note = status_for(kind, info.get("effective_on"))
        published = info.get("publication_date", "")
        citation = info.get("citation") or f"FR Doc. {number}"
        agencies = ", ".join(a.get("name", "") for a in info.get("agencies", []) if a.get("name"))
        captured = save_capture(
            run, fetched, "federal-register", citation, info.get("title", number), text=text,
            url=info.get("html_url") or fetched.url,
            kind="rule" if "Rule" in kind else "guidance", jurisdiction="federal", status=status,
            status_note=f"FR Doc. {number}, {kind}, published {published}"
                        f"{', ' + agencies if agencies else ''}. {note}")
        return to_text(tool_result(captured, run, start=start))

    return [federal_register_search, federal_register_document]
