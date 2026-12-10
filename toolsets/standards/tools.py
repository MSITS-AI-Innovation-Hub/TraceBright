"""Professional and personnel standards held in the library: GAO Yellow Book and Green Book, State Personnel Board manuals, IIA index."""
import re

from strands import tool

from core.runs import RunContext
from toolsets._shared.capture import to_text, tool_result
from toolsets._shared.lookup import find_stored, guarded, nearest_citations, stored_citations, suggestions_text

STANDARDS = {
    "yellow-book": {
        "label": "GAO Government Auditing Standards (Yellow Book)",
        "names": ("yellow book", "gagas", "government auditing"),
        "citations": ("GAO Government Auditing Standards, ¶ {p}", "GAO Yellow Book, ¶ {p}"),
        "contains": ("government auditing standards", "yellow book"),
    },
    "green-book": {
        "label": "GAO Standards for Internal Control (Green Book)",
        "names": ("green book", "internal control"),
        "citations": ("GAO Standards for Internal Control, ¶ {p}", "GAO Green Book, ¶ {p}"),
        "contains": ("internal control", "green book"),
    },
    "mspb-handbook": {
        "label": "State Personnel Board State Employee Handbook",
        "names": ("handbook",),
        "citations": ("MSPB Handbook, § {p}", "MSPB State Employee Handbook, § {p}"),
        "contains": ("mspb handbook", "state employee handbook"),
    },
    "mspb-policy": {
        "label": "State Personnel Board Policy and Procedures Manual",
        "names": ("mspb", "personnel board", "policy and procedures"),
        "citations": ("MSPB Policy Manual, § {p}", "MSPB Policy and Procedures Manual, § {p}"),
        "contains": ("mspb policy", "policy and procedures manual"),
    },
    "iia": {"label": "IIA Global Internal Audit Standards", "names": ("iia", "institute of internal auditors"),
            "citations": (), "contains": ("iia",)},
}
PARAGRAPH = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]*$")
IIA_NOTE = ("Full text not held: the IIA Standards are licensed and are not stored in the library. "
            "This index entry gives numbers and titles only; do not quote requirements from it.")


def classify(standard: str) -> str | None:
    text = standard.casefold()
    for key in ("iia", "yellow-book", "green-book", "mspb-handbook", "mspb-policy"):
        if any(name in text for name in STANDARDS[key]["names"]):
            return key
    return None


def clean_paragraph(paragraph: str) -> str:
    return re.sub(r"(?i)^(paragraph|para\.?|¶|§|chapter|section)\s*", "", paragraph.strip()).strip()


def make_tools(run: RunContext, searcher=None) -> list:
    @tool
    @guarded
    def standard_paragraph(standard: str, paragraph: str, start: int = 0) -> str:
        """Read one paragraph or section of a professional or personnel standard held in the library: the GAO Yellow Book or Green Book, or the State Personnel Board policy manual or handbook. For the IIA standards, returns only the index entry.

        Args:
            standard: Which standard, for example "Yellow Book", "Green Book", "MSPB policy manual", "MSPB handbook" or "IIA".
            paragraph: The paragraph or section number, for example "8.01" or "5.1".
            start: Optional. Character to start from, when an earlier answer said the text continues.
        """
        key = classify(standard)
        if key is None:
            known = ", ".join(entry["label"] for entry in STANDARDS.values())
            return f"I do not know the standard '{standard}'. The library holds: {known}."
        number = clean_paragraph(paragraph)
        if not PARAGRAPH.match(number):
            return "The paragraph must be a number such as 8.01 or 5.1."
        info = STANDARDS[key]
        if key == "iia":
            return _iia(number, info)
        found = find_stored(run, *(template.format(p=number) for template in info["citations"]))
        if found:
            return to_text(tool_result(found, run, start=start))
        wanted = info["citations"][0].format(p=number)
        if not stored_citations(run, info["contains"]):
            return f"The library holds no text of the {info['label']}."
        near = nearest_citations(run, wanted, searcher, containing=info["contains"])
        return suggestions_text(wanted, near)

    def _iia(number: str, info: dict) -> str:
        pattern = re.compile(rf"(?<![0-9.]){re.escape(number.casefold())}(?![0-9])")
        refs = [ref for key, ref in stored_citations(run, info["contains"]).items() if pattern.search(key)]
        sections = [section for section in (run.store.get(ref) for ref in refs[:2]) if section]
        if not sections:
            return f"Full text not held: the IIA Standards are licensed. No index entry for '{number}' was found either."
        return "\n\n".join(to_text(tool_result(section, run, notice=IIA_NOTE)) for section in sections)

    return [standard_paragraph]
