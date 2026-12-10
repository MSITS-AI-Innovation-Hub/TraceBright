"""Mississippi law: the Administrative Code (stored first, Secretary of State PDF to refresh) and the Mississippi Code."""
import json
import re
from pathlib import Path

from strands import tool

from core.errors import message_for
from core.runs import RunContext
from toolsets._shared.capture import ToolError, fetch_official, page_text, save_capture, to_text, tool_result
from toolsets._shared.lookup import find_stored, guarded, nearest_citations, suggestions_text

ADDRESSES = Path(__file__).with_name("pdf_addresses.json")
RULE = re.compile(r"^\d+(?:\.\d+)*$")
CODE_SECTION = re.compile(r"^\d+-\d+(?:-\d+)*(?:\.\d+)?$")
HEADING = re.compile(r"^\d+(?:\.\d+)+\.?\s+[A-Z]")
LIST_LIMIT = 100
OLD_EDITION = ("This is the 2013 edition of the Mississippi Code. Later amendments are not reflected, "
               "so a draft that relies on it is flagged as possibly out of date.")


def pdf_addresses() -> dict:
    return json.loads(ADDRESSES.read_text(encoding="utf-8"))


def _is_inside(number: str, rule: str) -> bool:
    return number == rule or number.startswith(rule + ".")


def extract_rule(text: str, rule: str) -> tuple[str, str] | None:
    """(heading line, text) of a rule and its sub-rules from the text of a Secretary of State PDF.

    The table of contents lists every rule too, so the longest stretch that starts at the rule's number wins."""
    lines = text.splitlines()
    best = ""
    for start, line in enumerate(lines):
        if not re.match(rf"^{re.escape(rule)}\.?\s+\S", line.strip()):
            continue
        end = len(lines)
        for later in range(start + 1, len(lines)):
            candidate = lines[later].strip()
            if HEADING.match(candidate) and not _is_inside(candidate.split()[0].rstrip("."), rule):
                end = later
                break
        body = "\n".join(lines[start:end]).strip()
        if len(body) >= len(best):
            best = body
    if not best:
        return None
    return best.splitlines()[0].strip(), best


def make_tools(run: RunContext, searcher=None) -> list:
    @tool
    @guarded
    def ms_admin_code(title: int, part: int, rule: str | None = None, refresh: bool = False, start: int = 0) -> str:
        """Read one rule of the Mississippi Administrative Code, for example title 32, part 21, rule "1.1.4". Without a rule, lists the rules held for that part.

        Reads the library first. With refresh=True it downloads the Secretary of State PDF and saves the rule from it.

        Args:
            title: The title number, for example 32 (Rehabilitation) or 23 (Medicaid).
            part: The part number, for example 21.
            rule: Optional. The rule number, for example "1.1.4".
            refresh: Optional. True to take the rule from the Secretary of State PDF instead of the library.
            start: Optional. Character to start from, when an earlier answer said the text continues.
        """
        source_id = f"ms-admin-code-{title}-{part}"
        if rule is None:
            rows = run.store.list_source(source_id)
            if not rows:
                return (f"The library holds no rules for Title {title}, Part {part}. "
                        "Give a rule number and refresh=True to try the Secretary of State PDF.")
            lines = [f"Title {title}, Part {part}: {len(rows)} rules held. Read one by giving its rule number."]
            lines += [f"Rule {rule_id}: {heading}" for rule_id, heading in rows[:LIST_LIMIT]]
            if len(rows) > LIST_LIMIT:
                lines.append(f"... and {len(rows) - LIST_LIMIT} more.")
            return "\n".join(lines)
        rule = rule.strip().removeprefix("Rule").strip()
        if not RULE.match(rule):
            return "The rule must be a number such as 1.1.4."
        citation = f"Miss. Admin. Code, Title {title}, Part {part}, Rule {rule}"
        stored = find_stored(run, citation) or run.store.get(f"{source_id}#{rule}")
        if stored and not refresh:
            return to_text(tool_result(stored, run, start=start))
        entry = pdf_addresses().get(f"{title}-{part}")
        if not entry or not entry.get("url"):
            if stored:
                return to_text(tool_result(stored, run, start=start,
                                           notice="No Secretary of State PDF address is held for this part, so the stored copy is shown."))
            near = nearest_citations(run, citation, containing=("miss admin code",))
            return (f"The library does not hold {citation}, and no Secretary of State PDF address is held for "
                    f"Title {title}, Part {part}. " + (suggestions_text(citation, near) if near else ""))
        try:
            fetched = fetch_official(entry["url"])
        except ToolError as error:
            if error.code == "source_unreachable" and stored:
                return to_text(tool_result(stored, run, start=start,
                                           notice=message_for("source_unreachable", site="sos.ms.gov", date=stored.retrieved)))
            raise
        found = extract_rule(page_text(fetched)[1], rule)
        if found is None:
            if stored:
                return to_text(tool_result(stored, run, start=start,
                                           notice=f"Rule {rule} was not found in the PDF, so the stored copy is shown."))
            return f"The Secretary of State PDF for Title {title}, Part {part} has no Rule {rule}. Check the number."
        heading_line, text = found
        heading = re.sub(r"^\d+(?:\.\d+)*\.?\s+", "", heading_line)
        status = {"repealed": "repealed", "proposed": "proposed"}.get(entry.get("state"), "unknown")
        note = f"Secretary of State PDF retrieved {fetched.retrieved}. {entry.get('note', '')}".strip()
        captured = save_capture(run, fetched, "mississippi-code", citation, heading, text=text, url=entry["url"],
                                kind="rule", jurisdiction="mississippi", status=status, status_note=note)
        notice = ("The Secretary of State PDF text was saved and is shown below; it may differ from the stored copy."
                  if stored else "Not in the library. The Secretary of State PDF text is saved and shown below.")
        return to_text(tool_result(captured, run, start=start, notice=notice))

    @tool
    @guarded
    def ms_code_section(section: str, start: int = 0) -> str:
        """Read one section of the Mississippi Code from the library, for example "25-65-9". The stored text may be the 2013 edition.

        Args:
            section: The section number, for example "25-65-9".
            start: Optional. Character to start from, when an earlier answer said the text continues.
        """
        number = re.sub(r"(?i)^(mississippi code|miss\. code ann\.|miss\. code)\s*", "", section.strip()).lstrip("§").strip()
        if not CODE_SECTION.match(number):
            return "The section must look like 25-65-9."
        citation = f"Mississippi Code § {number}"
        stored = find_stored(run, citation)
        if stored is None:
            near = nearest_citations(run, citation, containing=("mississippi code",))
            return (f"The library does not hold {citation}. It holds only some chapters of the Mississippi Code. "
                    + (suggestions_text(citation, near) if near else ""))
        notice = OLD_EDITION if stored.status == "old_edition" else None
        return to_text(tool_result(stored, run, start=start, notice=notice))

    return [ms_admin_code, ms_code_section]
