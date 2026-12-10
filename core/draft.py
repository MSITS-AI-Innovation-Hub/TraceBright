"""The draft procedure: what the writer submits, what code checks, and what the web page shows."""
import re
from typing import Any, Literal

from pydantic import BaseModel, field_validator, model_validator

from core.errors import CITATION_CODES
from core.settings import QUOTE_MAX_CHARS, QUOTE_MIN_CHARS

# The 12 sections of the MDRS procedure template, in order.
TEMPLATE_SECTIONS = [
    "Title and owner",
    "Purpose and scope",
    "Authority",
    "Roles and responsibilities",
    "Accountability and standards",
    "Review types",
    "Procedure",
    "Escalation",
    "Reporting and feedback",
    "Training and updates",
    "Records",
    "For staff review",
]


_UNPRINTABLE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")


def printable(value: Any) -> Any:
    """Text with no control characters (tabs and line breaks stay) and no lone surrogates, at any depth of
    lists and dicts. Word files and JSON writers fail on them."""
    if isinstance(value, str):
        return _UNPRINTABLE.sub("", value)
    if isinstance(value, list):
        return [printable(item) for item in value]
    if isinstance(value, dict):
        return {printable(key): printable(item) for key, item in value.items()}
    return value


def quote_chars(quote: str) -> int:
    """The length of a quote for the minimum: spaces do not count."""
    return len(re.sub(r"\s", "", quote))


class Finding(BaseModel):
    """What a researcher hands to the writer: a point and the exact words that support it."""
    finding_id: str
    angle: str
    point: str
    section_ref: str
    quote: str
    sections: list[int] = []  # the template sections it bears on, most relevant first; empty on older runs
    who: str = ""      # whom the passage puts the duty on, in the source's own words ("internal audit director"); "" if nobody
    governs: str = ""  # what the passage governs, in a few words ("internal audits of state agencies"); "" on older runs
    # "direct": the passage governs the work asked for. "background": it governs something else (another program,
    # facility, kind of audit, or a report to someone else) and is kept only in case staff ask about it.
    bears: Literal["direct", "background"] = "direct"

    @model_validator(mode="after")
    def _quote_length(self):
        if quote_chars(self.quote) < QUOTE_MIN_CHARS or len(self.quote.strip()) > QUOTE_MAX_CHARS:
            raise ValueError(f"quote must be {QUOTE_MIN_CHARS} to {QUOTE_MAX_CHARS} characters, not counting spaces "
                             "for the minimum")
        return self


class Citation(BaseModel):
    section_ref: str
    quote: str
    label: str
    check: Literal["verified", "not_verified"]
    reason: str | None = None

    @model_validator(mode="after")
    def _reason_matches_check(self):
        if self.check == "verified" and self.reason is not None:
            raise ValueError("a verified citation has no failure reason")
        if self.check == "not_verified" and self.reason not in CITATION_CODES:
            raise ValueError("a citation that is not verified needs a reason from the citation check codes")
        return self


class Block(BaseModel):
    block_id: str
    kind: Literal["step", "paragraph", "bullet"]
    heading: str | None = None
    actor: str | None = None
    text: str
    citations: list[Citation] = []
    basis: Literal["cited", "practice_lesson", "none_identified"]
    edited_by_staff: bool = False
    lesson_id: str | None = None    # practice_lesson only: the lesson the block follows
    lesson_date: str | None = None  # the date of the staff edit that taught it

    @property
    def practice_label(self) -> str | None:
        """How a block that follows a lesson is labelled. Never a legal citation."""
        if self.basis != "practice_lesson":
            return None
        return "MDRS practice, from a staff edit" + (f" on {self.lesson_date}" if self.lesson_date else "")

    @model_validator(mode="after")
    def _basis_matches_citations(self):
        if self.basis == "cited" and not self.citations:
            raise ValueError(f"block {self.block_id}: basis is 'cited' but it has no citations")
        if self.basis != "cited" and self.citations:
            raise ValueError(f"block {self.block_id}: basis is '{self.basis}' so it must not carry citations")
        if self.lesson_id and self.basis != "practice_lesson":
            raise ValueError(f"block {self.block_id}: only a block with basis 'practice_lesson' names a lesson")
        if self.kind == "step" and not self.actor:
            raise ValueError(f"block {self.block_id}: a step names who does it (actor)")
        return self


FlagType = Literal[
    "missing_reference", "outdated_reference", "conflicting_reference", "open_question",
    "citation_not_verified", "number_not_in_quote", "thin_coverage",
]


class Flag(BaseModel):
    flag_id: str
    type: FlagType
    block_id: str | None = None
    text: str
    raised_by: Literal["writer", "code"]
    resolved: bool = False
    resolution_note: str | None = None


class DraftSection(BaseModel):
    number: int
    title: str
    blocks: list[Block] = []


class Draft(BaseModel):
    run_id: str
    title: str
    procedure_kind: Literal["new", "existing"]
    sections: list[DraftSection]
    flags: list[Flag] = []
    lessons_applied: list[str] = []
    model: str | None = None  # the model that wrote it; when more than one did, the one that finished it
    models: list[str] = []    # every model that wrote any part of the run, in order of first use; empty on older drafts
    mode: str | None = None   # the mode it was made in (core/modes.py); None on drafts made before modes
    # The short names of the models that made it, the writers' first (core/modes.py model_names); None on older drafts
    model_names: list[str] | None = None
    state: Literal["draft", "finalized"] = "draft"

    @field_validator("title")
    @classmethod
    def _one_line_title(cls, value: str) -> str:
        """One trimmed line: it heads the page and the Word file and names the download."""
        value = re.sub(r"\s+", " ", printable(value)).strip()
        if not value:
            raise ValueError("the draft has no title")
        return value

    @model_validator(mode="after")
    def _follows_template(self):
        got = {section.number: section.title for section in self.sections}
        missing = [f"{n} {title}" for n, title in enumerate(TEMPLATE_SECTIONS, 1) if n not in got]
        if missing:
            raise ValueError("draft is missing template section(s): " + "; ".join(missing))
        if [section.number for section in self.sections] != list(range(1, len(TEMPLATE_SECTIONS) + 1)):
            raise ValueError("draft sections must be numbered 1 to 12 in template order, with no extras")
        block_ids = [block.block_id for section in self.sections for block in section.blocks]
        repeated = sorted({b for b in block_ids if block_ids.count(b) > 1})
        if repeated:
            raise ValueError("block ids are used more than once: " + ", ".join(repeated))
        unknown = sorted({f.block_id for f in self.flags if f.block_id and f.block_id not in block_ids})
        if unknown:
            raise ValueError("flags point to blocks that do not exist: " + ", ".join(unknown))
        return self

    def blocks(self) -> list[Block]:
        return [block for section in self.sections for block in section.blocks]


def partial_draft(run_id: str, title: str, procedure_kind: str, sections: list[DraftSection], flags: list[Flag] = (),
                  model: str | None = None, lessons_applied: list[str] = ()) -> dict:
    """A draft while it is being written: the same shape as Draft, holding only the sections that are written
    and checked, in number order. Flags may be incomplete. It is shown read-only until the run is ready."""
    ready = sorted(sections, key=lambda section: section.number)
    known = {block.block_id for section in ready for block in section.blocks}
    return {"run_id": run_id, "title": title, "procedure_kind": procedure_kind,
            "sections": [section.model_dump() for section in ready],
            "flags": [flag.model_dump() for flag in flags if flag.block_id is None or flag.block_id in known],
            "lessons_applied": list(lessons_applied), "model": model, "state": "draft"}


class Lesson(BaseModel):
    """One thing learned from a staff edit. It is MDRS practice, never a legal citation.

    A lesson is used only by later drafts of the procedure it came from: the board procedure when there is one
    (code decides), else a typed request the lead judges to be the same procedure. The fields after `run_id` are
    absent on lessons saved before them."""
    lesson_id: str
    procedure: str                  # the title of the draft it came from
    block_id: str
    before: str
    after: str
    staff_note: str | None = None   # staff's own notes on the part, from the open items they decided
    date: str
    run_id: str
    procedure_id: str | None = None  # the board procedure (api/procedures.json); None for a typed request
    where: str | None = None         # the part as staff find it: "Step 7.3", "Section 7, Sampling process"
    cited: list[str] = []            # what the edited part cited when staff finalized it
    doubt: str | None = None         # code's warning: its quote was not found, or the edit states a number it does not hold
    replaces: list[str] = []         # lessons this edit replaces: the part followed them and staff changed it again
