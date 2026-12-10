"""The current official text of Code of Federal Regulations sections, from the eCFR."""
import json
import re
import threading
import weakref
import xml.etree.ElementTree as ET

from strands import tool

from core.errors import message_for
from core.runs import RunContext
from toolsets._shared.capture import ToolError, build_url, fetch_official, save_capture, to_text, tool_result, unreachable
from toolsets._shared.lookup import find_stored, guarded
from toolsets._shared.text import ecfr_xml_to_text, squash

API = "https://www.ecfr.gov/api"
SECTION_PATTERN = re.compile(r"^[0-9]+(?:\.[0-9A-Za-z-]+)+$")


def same_text(stored: str, live: str) -> bool:
    """Equal after white space is collapsed, or one holds the other and they are nearly the same length."""
    a, b = squash(stored), squash(live)
    if a == b:
        return True
    short, long = sorted((a, b), key=len)
    return bool(short) and short in long and len(short) / len(long) >= 0.9


class _RunMemo:
    """What one run already learned from the eCFR: the titles' dates, each section's check, and whether the site
    stopped responding. Researchers in parallel then check a section once, and stop waiting on a site that is down."""

    def __init__(self):
        self.dates: dict = {}
        self.sections: dict[str, tuple] = {}
        self.down = False
        self.lock = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}

    def lock_for(self, key: str) -> threading.Lock:
        with self.lock:
            return self._locks.setdefault(key, threading.Lock())


_memos: "weakref.WeakKeyDictionary[RunContext, _RunMemo]" = weakref.WeakKeyDictionary()
_memos_lock = threading.Lock()


def _memo(run: RunContext) -> _RunMemo:
    with _memos_lock:
        if run not in _memos:
            _memos[run] = _RunMemo()
        return _memos[run]


def _titles(memo: _RunMemo | None = None) -> list[dict]:
    """The eCFR's list of titles with their dates, fetched once per run."""
    if memo is not None:
        with memo.lock_for("titles"):
            if "titles" not in memo.dates:
                memo.dates["titles"] = _titles()
            return memo.dates["titles"]
    try:
        return json.loads(fetch_official(f"{API}/versioner/v1/titles.json").text).get("titles", [])
    except (ValueError, AttributeError):
        raise unreachable("www.ecfr.gov") from None  # an error page instead of the list


def _titles_date(title: int | None = None, memo: _RunMemo | None = None) -> str:
    """The date the eCFR is up to date as of, for one title or (with none given) for all of them."""
    dates = [entry.get("up_to_date_as_of") for entry in _titles(memo) if title in (None, entry.get("number"))]
    dates = [date for date in dates if date]
    if not dates:
        raise ToolError("not_found", f"eCFR has no title {title}.")
    return min(dates)


def _title_amended(title: int, memo: _RunMemo) -> str | None:
    """The last date eCFR shows any amendment to a title, from the titles list read once per run."""
    found = [entry.get("latest_amended_on") for entry in _titles(memo) if entry.get("number") == title]
    return found[0] if found and found[0] else None


def _strip_tags(text: str) -> str:
    return squash(re.sub(r"<[^>]+>", "", text or ""))


def _check(run: RunContext, memo: _RunMemo, title: int, number: str, citation: str) -> tuple:
    """("section", ref, notice) for the text to show, or ("text", message). Raises ToolError for other problems."""
    stored = find_stored(run, citation)
    try:
        if memo.down:
            raise unreachable("www.ecfr.gov")
        # One call per title tells whether anything in it changed after the stored copy was saved. If not,
        # the stored copy is current and the slow per-section fetch is skipped (a cloud trace showed
        # researchers waiting 30 to 35 seconds on these fetches).
        amended = _title_amended(title, memo)
        if stored and stored.origin == "library" and amended and amended <= stored.retrieved[:10]:
            return "section", stored.ref, (f"Current: the eCFR shows no change to title {title} since {amended}, "
                                           f"before this copy was saved on {stored.retrieved[:10]}.")
        date = _titles_date(title, memo)
        part = number.split(".")[0]
        fetched = fetch_official(build_url(f"{API}/versioner/v1/full/{date}/title-{title}.xml",
                                           {"part": part, "section": number}))
        try:
            heading, text = ecfr_xml_to_text(fetched.text)
        except ET.ParseError:
            raise unreachable("www.ecfr.gov") from None
    except ToolError as error:
        if error.code == "source_unreachable":
            memo.down = True
        if error.code == "source_unreachable" and stored:
            return "section", stored.ref, message_for("source_unreachable", site="eCFR", date=stored.retrieved)
        if error.code == "not_found":
            return "text", f"eCFR has no current text for {citation}. Check the number, or search with ecfr_search."
        raise
    if stored and same_text(stored.text, text):
        return "section", stored.ref, f"Checked against the current eCFR text (as of {date}); the stored copy matches."
    shown_heading = re.sub(r"^§\s*\S+\s*", "", heading).rstrip(".") or heading
    human_url = f"https://www.ecfr.gov/current/title-{title}/section-{number}"
    captured = save_capture(
        run, fetched, "ecfr", citation, shown_heading, text=text, url=human_url, kind="law",
        jurisdiction="federal", status="in_force",
        status_note=f"Current text from the eCFR, up to date as of {date}.")
    notice = ("The stored copy may be out of date: the current eCFR text differs from it. "
              "The current text is saved and shown below."
              if stored else "This section is not in the library. The current eCFR text is saved and shown below.")
    return "section", captured.ref, notice


def make_tools(run: RunContext, searcher=None) -> list:
    @tool
    @guarded
    def ecfr_section(title: int, section: str, start: int = 0) -> str:
        """Get the current official text of one CFR section from the eCFR, for example title 34, section "361.47".

        If the stored library copy differs from the current text, the current text is saved and the answer says the stored copy may be out of date.

        Args:
            title: The CFR title number, for example 34.
            section: The section number, for example "361.47".
            start: Optional. Character to start from, when an earlier answer said the text continues.
        """
        number = section.strip().lstrip("§").strip()
        if title < 1 or title > 50:
            return "The CFR title must be a number from 1 to 50."
        if not SECTION_PATTERN.match(number):
            return "The section must look like 361.47: the part number, a dot, then the section."
        citation = f"{title} CFR {number}"
        memo = _memo(run)
        with memo.lock_for(citation):
            if citation not in memo.sections:
                memo.sections[citation] = _check(run, memo, title, number, citation)
            outcome = memo.sections[citation]
        if outcome[0] == "text":
            return outcome[1]
        _, ref, notice = outcome
        return to_text(tool_result(run.store.get(ref), run, start=start, notice=notice))

    @tool
    @guarded
    def ecfr_search(query: str, title: int | None = None) -> str:
        """Search the current eCFR for sections by words. Results are not citable until read with ecfr_section.

        Args:
            query: Words to look for, for example "record of services".
            title: Optional. Limit the search to one CFR title, for example 34.
        """
        params = [("query", query[:200]), ("per_page", "20"), ("date", _titles_date(title, _memo(run)))]
        if title:
            params.append(("hierarchy[title]", str(title)))
        fetched = fetch_official(build_url(f"{API}/search/v1/results", params))
        results = json.loads(fetched.text).get("results", [])
        rows = []
        for item in results:
            hierarchy = item.get("hierarchy", {})
            if item.get("ends_on") or item.get("type") != "Section" or not hierarchy.get("section"):
                continue
            heading = _strip_tags(item.get("headings", {}).get("section", "")).rstrip(".")
            excerpt = _strip_tags(item.get("full_text_excerpt", ""))[:300]
            rows.append(f"{len(rows) + 1}. {hierarchy['title']} CFR {hierarchy['section']} ({heading})\n   {excerpt}")
            if len(rows) == 8:
                break
        if not rows:
            return "No current eCFR sections matched. Try different words."
        return "\n".join([f"{len(rows)} current eCFR sections matched. Read one with ecfr_section before citing it."] + rows)

    return [ecfr_section, ecfr_search]
