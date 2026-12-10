"""One section of the United States Code: the stored text first, else the official copy from govinfo."""
import re

from strands import tool

from core.runs import RunContext
from toolsets._shared.capture import ToolError, build_url, fetch_official, save_capture, to_text, tool_result
from toolsets._shared.text import html_to_text
from toolsets._shared.lookup import find_stored, guarded, nearest_citations, suggestions_text

LINK = "https://www.govinfo.gov/link/uscode"
SECTION = re.compile(r"^[0-9]+[A-Za-z0-9-]*(?:\([A-Za-z0-9]+\))*$")


def parse_page(html_text: str) -> tuple[str, str, str, str]:
    """(heading, text, edition, current_through) from a govinfo U.S. Code section page."""
    _, text = html_to_text(html_text)
    heading = ""
    found = re.search(r"^Sec\. \S+ - (.+)$", text, re.MULTILINE)
    if found:
        heading = found.group(1).strip()
    body = text[text.index("§"):] if "§" in text else text
    edition = (re.search(r"United States Code, (\d{4}) Edition", text) or [None, ""])[1]
    date = re.search(r"currentthrough:(\d{4})(\d{2})(\d{2})", html_text)
    return heading, body.strip(), edition, "-".join(date.groups()) if date else ""


def make_tools(run: RunContext, searcher=None) -> list:
    @tool
    @guarded
    def usc_section(title: int, section: str, start: int = 0) -> str:
        """Get one section of the United States Code, for example title 29, section "794". Uses the stored text when the library has it, otherwise the official copy from govinfo.

        Args:
            title: The U.S. Code title number, for example 29.
            section: The section number, for example "794" or "722a".
            start: Optional. Character to start from, when an earlier answer said the text continues.
        """
        number = section.strip().lstrip("§").strip()
        if title < 1 or title > 54:
            return "The U.S. Code title must be a number from 1 to 54."
        if not SECTION.match(number):
            return "The section must be a number such as 794 or 722a."
        citation = f"{title} U.S.C. {number}"
        stored = find_stored(run, citation, f"{title} U.S.C. § {number}")
        if stored:
            return to_text(tool_result(stored, run, start=start))
        try:
            fetched = fetch_official(build_url(f"{LINK}/{title}/{number}", {"link-type": "html"}))
        except ToolError as error:
            if error.code == "not_found":
                near = nearest_citations(run, citation, containing=(f"{title} u.s.c", f"{title} usc"))
                return (f"govinfo has no section {number} in title {title} of the U.S. Code, and the library does not hold it. "
                        + (suggestions_text(citation, near) if near else ""))
            raise
        heading, text, edition, through = parse_page(fetched.text)
        if not text:
            return f"govinfo returned no text for {citation}."
        note = (f"U.S. Code{f', {edition} edition' if edition else ''}, from govinfo"
                f"{f', current through {through}' if through else ''}. Later amendments may not be included.")
        captured = save_capture(run, fetched, "us-code", citation, heading or f"Section {number}", text=text,
                                kind="law", jurisdiction="federal", status="in_force", status_note=note)
        return to_text(tool_result(captured, run, start=start,
                                   notice="Not in the library. The official copy is saved and shown below."))

    return [usc_section]
