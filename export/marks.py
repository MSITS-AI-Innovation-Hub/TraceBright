"""The words the Word file shares with the web page: the draft's status, the marks, the groups of items for
staff review, the status of a source, and where each part of the draft sits.

They are copied from the page so the file and the screen say the same thing:
- the marks and their words: web/src/desk/Block.tsx (stepMark, the citation ticks, the practice and no-source
  marks) and web/src/desk/RunDesk.tsx (what no source and MDRS practice mean);
- the summary that is also the key to the marks: web/src/desk/light/Summary.tsx;
- section 12 and who raised an item: web/src/desk/Sheet.tsx;
- item groups, source status words and the edited mark: web/src/api/messages.ts (FLAG_GROUPS,
  statusQualifier, STATUS_NAMES, editedWords); places of parts: web/src/lib/draft.ts (places).
The word a person reads for a found quote is "found word for word" (brand/DESIGN-LANGUAGE.md), never "verified".
"""
import re
from datetime import date
from typing import NamedTuple
from urllib.parse import urlparse

from core.draft import Block, Draft, Flag
from core.modes import recorded_names

ADVISORY = "Advisory draft · not yet finalized"

# The marks, as the page names them.
FOUND = "Found word for word"
NEEDS_REVIEW = "Needs review"
NO_AUTHORITY = "No authority identified"
PRACTICE = "MDRS practice"
EDITED = "Edited by staff"
RECHECKED = "Edited by staff · re-checked"
STAFF_NOTE = "Staff note"

# (mark, what it means). Found keeps the file's longer sentence; the others are the page's words.
MARKS = [
    (FOUND, "Code found the quoted words in the cited section. It shows the words are there, not that the step "
            "is right or that the source is current. That judgement is yours."),
    (NEEDS_REVIEW, "Not found in the cited section, or a number the quote does not hold. Check before relying on "
                   "the step."),
    (NO_AUTHORITY, "TraceBright found no source for this part. It may be fine as MDRS practice. Staff decide."),
    (PRACTICE, "This wording comes from an earlier staff edit. It is practice, not law, and has no citation."),
    (EDITED, "Staff changed the words. TraceBright checks the citations again when the change is saved: "
             "“re-checked” means they still pass, and any that no longer pass show Needs review with the reason."),
]


class Group(NamedTuple):
    type: str
    title: str
    one: str
    many: str
    hint: str
    first: bool


# The groups of items for staff review, in the order staff should work through them (messages.ts FLAG_GROUPS).
FLAG_GROUPS = [
    Group("citation_not_verified", "Citations that need review", "citation needs review", "citations need review",
          "The quoted words were not found where the draft says. Open the citation and check the source before "
          "relying on the step.", True),
    Group("number_not_in_quote", "Numbers not in the quoted words", "number not in the quote",
          "numbers not in the quote",
          "The step states a number, such as a deadline, that the quoted source text does not contain. Confirm the "
          "number.", True),
    Group("conflicting_reference", "Conflicting references", "conflicting reference", "conflicting references",
          "Two sources say different things. Decide which one applies.", True),
    Group("outdated_reference", "Outdated references", "outdated reference", "outdated references",
          "A source may be out of date. Confirm the current version before relying on it.", True),
    Group("missing_reference", "Missing references", "missing reference", "missing references",
          "TraceBright found no source for these. Add one, or keep the step as MDRS practice.", False),
    Group("open_question", "Open questions", "open question", "open questions",
          "Decisions only MDRS staff can make. Answer them, or note who will.", False),
    Group("thin_coverage", "Little found", "topic with little found", "topics with little found",
          "The library held little on these topics. The steps that cover them rest on fewer sources.", False),
]

# The status of a source, as the source panel names it (messages.ts STATUS_NAMES).
STATUS_NAMES = {
    "in_force": "In force",
    "proposed": "Proposed, not in force",
    "repealed": "Repealed",
    "old_edition": "Older edition",
    "synthetic": "Synthetic example",
    "unknown": "Status not confirmed",
}

# What the small words after a citation mean (MarksKey.tsx NOTES), keyed by status.
STATUS_MEANS = {
    "old_edition": "an older edition; the current text may differ",
    "unknown": "TraceBright could not confirm the source is in force, often an MDRS working draft",
    "synthetic": "a made-up example for the prototype, not a real document",
    "proposed": "proposed, not yet in force",
    "repealed": "no longer in force",
    "web_found": "not part of the saved library; confirm it is current",
}

SITE_NAMES = {
    "ecfr.gov": "eCFR",
    "sos.ms.gov": "Mississippi Secretary of State",
    "law.resource.org": "Public.Resource.Org",
    "federalregister.gov": "Federal Register",
    "govinfo.gov": "GovInfo",
    "ssa.gov": "Social Security Administration",
}

LONG_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
               "November", "December"]


def pretty_date(value: str) -> str:
    """ "2026-11-26" or an ISO time -> "Nov 26, 2026". Anything else is returned as it is."""
    try:
        parsed = date.fromisoformat(value[:10])
    except (ValueError, TypeError):
        return value
    return f"{parsed:%b} {parsed.day}, {parsed.year}"


def plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def series(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + f" and {items[-1]}"


def model_names_of(draft: Draft, usage: dict | None = None) -> list[str]:
    """The short names of the models that made the draft, the writers' first ("Sonnet 5.5", "Haiku 5.5"), as the
    draft keeps them. A draft from before they were kept is named the same way (core/modes.py) from the run's usage
    by role when it was kept, else from the models the draft records. Empty when it records none."""
    return list(draft.model_names) if draft.model_names else recorded_names(draft.model, draft.models, usage)


def open_flags(draft: Draft) -> list[Flag]:
    return [f for f in draft.flags if not f.resolved]


def is_note(block: Block) -> bool:
    return block.kind == "paragraph" and block.heading == STAFF_NOTE


def step_numbers(draft: Draft) -> dict[str, str]:
    """Step numbers as the page shows them: by position among the section's steps."""
    numbers = {}
    for section in draft.sections:
        steps = [b for b in section.blocks if b.kind == "step"]
        for n, block in enumerate(steps, 1):
            numbers[block.block_id] = f"{section.number}.{n}"
    return numbers


AUTHORITY_SECTION = 3


def authority_labels(block: Block) -> list[str]:
    """The sections an entry of section 3 lists, as code built it (agents/authority.py): each citation's label once,
    in order. Empty when the entry is not that list (a staff note, an entry staff rewrote)."""
    labels = list(dict.fromkeys(c.label for c in block.citations))
    return labels if labels and block.kind == "bullet" and block.text.startswith("; ".join(labels)) else []


def authority_name(labels: list[str]) -> tuple[str, int]:
    """What the citations of one source share, as its name, and how many leading parts (split at ", ") that is:
    ("Miss. Admin. Code, Title 32, Part 21", 3) before "Rule 2.1". One citation alone is named by its first part.
    ("", 0) when nothing is shared."""
    parts = [label.partition(" (")[0].split(", ") for label in labels]
    shared = 0
    while len(parts) > 1 and all(len(p) > shared + 1 and p[shared] == parts[0][shared] for p in parts):
        shared += 1
    if len(parts) == 1 and len(parts[0]) > 1:
        shared = 1
    return ", ".join(parts[0][:shared]), shared


def places(draft: Draft) -> dict[str, str]:
    """Where each part sits, as staff find it on paper: "Step 7.3", "Section 4, item 2", "Section 8"."""
    numbers = step_numbers(draft)
    out = {}
    for section in draft.sections:
        others = [b for b in section.blocks if b.kind != "step"]
        for block in section.blocks:
            if block.block_id in numbers:
                out[block.block_id] = f"Step {numbers[block.block_id]}"
                continue
            if is_note(block):
                notes = [b for b in others if is_note(b)]
                count = f" {notes.index(block) + 1}" if len(notes) > 1 else ""
                out[block.block_id] = f"Section {section.number}, staff note{count}"
            elif section.number == AUTHORITY_SECTION and authority_labels(block):
                labels = authority_labels(block)  # on paper section 3 has no numbered items: name the source
                name = authority_name(labels)[0] if len(labels) > 1 else ""
                out[block.block_id] = f"Section {section.number}, {name or labels[0].partition(' (')[0]}"
            elif block.heading:
                out[block.block_id] = f"Section {section.number}, {block.heading}"
            elif len(others) == 1:
                out[block.block_id] = f"Section {section.number}"
            else:
                same = [b for b in others if b.kind == block.kind]
                word = "item" if block.kind == "bullet" else "paragraph"
                out[block.block_id] = f"Section {section.number}, {word} {same.index(block) + 1}"
    return out


def place_of(flag: Flag, where: dict[str, str]) -> str:
    return where.get(flag.block_id, "Whole draft") if flag.block_id else "Whole draft"


def banner(draft: Draft, finalized: str | None = None) -> str:
    """The first line of the file and its footer: the draft's state."""
    if draft.state != "finalized":
        return ADVISORY
    count = len(open_flags(draft))
    still = ("no items were" if count == 0 else "1 item was" if count == 1 else f"{count} items were") + " still open"
    when = f"Finalized on {pretty_date(finalized)}" if finalized else "Finalized"
    return f"{when} by staff review · {still}"


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def still_open(draft: Draft) -> str | None:
    """What was still open when the draft was finalized, and where. None when nothing was."""
    flags = open_flags(draft)
    if draft.state != "finalized" or not flags:
        return None
    where = places(draft)
    parts = []
    for group in FLAG_GROUPS:
        items = [f for f in flags if f.type == group.type]
        if not items:
            continue
        spots = list(dict.fromkeys(_lower_first(where[f.block_id]) for f in items if f.block_id in where))
        if any(f.block_id not in where for f in items):
            spots.append("the whole draft")
        parts.append(f"{len(items)} {group.one if len(items) == 1 else group.many} ({series(spots)})")
    return f"Still open: {'; '.join(parts)}. They are listed in section 12, For staff review."


RAISED_BY = {"code": "Raised by the citation check", "writer": "Raised while writing"}


def practice_words(block: Block) -> str:
    """The page's practice mark: "MDRS practice, from a staff edit on Nov 24, 2026"."""
    return f"{PRACTICE}, from a staff edit" + (f" on {pretty_date(block.lesson_date)}" if block.lesson_date else "")


def edited_words(block: Block) -> str:
    """The page's edited mark. The server checks an edit's citations again on save, so a saved edit has been
    checked: "re-checked" when every citation still passes."""
    if block.citations and all(c.check == "verified" for c in block.citations):
        return RECHECKED
    return EDITED


def status_words(status: str, note: str, origin: str, retrieved: str) -> str:
    """The small words the page puts after a citation whose source is not confirmed in force. Empty when in force."""
    if origin == "web_found":
        return f"found on the web, {pretty_date(retrieved)}"
    if status == "old_edition":
        year = re.search(r"\b(?:19|20)\d{2}\b", note or "")
        return f"{year.group()} edition" if year else "older edition"
    return {"proposed": "proposed, not in force", "repealed": "repealed", "synthetic": "synthetic",
            "unknown": "status not confirmed"}.get(status, "")


def status_meaning(status: str, origin: str) -> str:
    return STATUS_MEANS.get("web_found" if origin == "web_found" else status, "")


def site_name(url: str) -> str | None:
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    host = parsed.hostname.removeprefix("www.")
    return SITE_NAMES.get(host, host)


def came_from(status: str, origin: str, jurisdiction: str, url: str) -> str:
    """Where a source's text came from, in the source panel's words."""
    if origin == "web_found":
        return "Found on the web"
    if status == "synthetic":
        return "Made for the prototype"
    return site_name(url) or ("MDRS document" if jurisdiction == "mdrs" else "TraceBright library")


def friendly_dates(text: str) -> str:
    """ISO dates inside a message as words: "2026-11-26" -> "November 26, 2026"."""
    def words(match: re.Match) -> str:
        month = int(match.group(2))
        if not 1 <= month <= 12:
            return match.group()
        return f"{LONG_MONTHS[month - 1]} {int(match.group(3))}, {match.group(1)}"
    return re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", words, text)


_IDS = r"f-[\w-]+(?:(?:,|\s+and)\s*f-[\w-]+)*"


def flag_words(text: str) -> str:
    """An item as staff should read it: dates in words, and without the writer's finding numbers."""
    text = friendly_dates(text)
    text = re.sub(rf"\s*\((?:findings?|see)\s+{_IDS}\)", "", text, flags=re.IGNORECASE)
    text = re.sub(rf",\s*findings?\s+{_IDS}(?=\))", "", text, flags=re.IGNORECASE)
    return re.sub(r"\s+([.,;])", r"\1", text)

