"""SSA Program Operations Manual System (POMS): the stored page first, the official page on request."""
import re

from strands import tool

from core.errors import message_for
from core.runs import RunContext
from toolsets._shared.capture import ToolError, fetch_official, page_text, save_capture, to_text, tool_result
from toolsets._shared.lookup import find_stored, guarded, nearest_citations, suggestions_text

BASE = "https://secure.ssa.gov/poms.nsf/lnx"
REFERENCE = re.compile(r"^(?:POMS\s+)?(DI|GN|RS|SI)\s*(\d{5})(?:\.(\d{3}))?$", re.IGNORECASE)
PREFIX = {"GN": "02", "RS": "03", "DI": "04", "SI": "05"}
TITLE = re.compile(r"POMS:\s*\S+\s+\S+\s*-\s*(.+?)(?:\s+-\s+(\d{2}/\d{2}/\d{4}))?$")


def poms_address(reference: str) -> tuple[str, str] | None:
    """(citation, official address) for a reference such as "DI 30001.001", or None if it does not parse."""
    match = REFERENCE.match(reference.strip())
    if not match:
        return None
    kind, chapter, section = match.group(1).upper(), match.group(2), match.group(3)
    number = f"{chapter}.{section}" if section else chapter
    return f"POMS {kind} {number}", f"{BASE}/{PREFIX[kind]}{chapter}{section or '000'}"


def make_tools(run: RunContext, searcher=None) -> list:
    @tool
    @guarded
    def poms_section(reference: str, refresh: bool = False, start: int = 0) -> str:
        """Read one SSA POMS section, for example "DI 30001.001". Uses the stored copy when the library has it, otherwise the official ssa.gov page.

        Args:
            reference: The POMS reference: DI, GN, RS or SI, five digits, a dot and three digits.
            refresh: Optional. True to fetch the official page even when the library has a copy.
            start: Optional. Character to start from, when an earlier answer said the text continues.
        """
        parsed = poms_address(reference)
        if parsed is None:
            return ("The POMS reference must look like DI 30001.001: DI, GN, RS or SI, then five digits, "
                    "a dot and three digits.")
        citation, address = parsed
        stored = find_stored(run, citation, citation.removeprefix("POMS "))
        if stored and not refresh:
            return to_text(tool_result(stored, run, start=start))
        try:
            fetched = fetch_official(address)
        except ToolError as error:
            if error.code == "not_found":
                near = nearest_citations(run, citation, containing=("poms",))
                return f"SSA has no POMS page for {citation}. " + (suggestions_text(citation, near) if near else "")
            if stored:
                return to_text(tool_result(stored, run, start=start,
                                           notice=message_for("source_unreachable", site="ssa.gov", date=stored.retrieved)))
            raise
        title, text = page_text(fetched, ("class", "poms"))
        if not text:
            return f"The SSA page for {citation} had no text."
        found = TITLE.search(title)
        heading = found.group(1) if found else citation
        effective = found.group(2) if found and found.group(2) else None
        captured = save_capture(
            run, fetched, "ssa-poms", citation, heading, text=text, url=address, kind="guidance",
            jurisdiction="federal", status="in_force",
            status_note=(f"POMS page dated {effective}. " if effective else "") + "POMS changes often; this is the page as retrieved.")
        notice = ("The library copy was replaced by the official page, saved and shown below."
                  if stored else "Not in the library. The official page is saved and shown below.")
        return to_text(tool_result(captured, run, start=start, notice=notice))

    return [poms_section]
