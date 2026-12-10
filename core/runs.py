"""A run: the request, the plan, its status while in progress, and its files."""
import statistics
import threading
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, model_validator

from core.draft import Draft, Finding, Lesson
from core.errors import CODES, message_for
from core.files import Files
from core.settings import MAX_ANGLES, MIN_ANGLES, SEARCH_BUDGET_PER_RUN, fan_out_for
from core.sources import SourceStore


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def now_exact() -> str:
    """The time to the millisecond, for events that arrive several a second."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


ROLES = ("lead", "researcher", "writer")
# The optional steps and whether each runs when a recipe does not say. The editor is the one step that costs a
# model call, so it is off unless a recipe asks for it.
STEPS = {"one_home": True, "said_once": True, "budgets": True, "editor": False, "scope_check": True,
         "outline": False, "claim_check": False}


def step_on(setup, name: str) -> bool:
    """Whether an optional step runs for a draft with this recipe (None: the usual recipe)."""
    asked = getattr(setup, name, None) if setup is not None else None
    return STEPS[name] if asked is None else bool(asked)


class Setup(BaseModel):
    """The recipe for one draft: everything about its making that can vary. A model for each role and how hard
    it thinks, how widely the research and the writing fan out, and each optional step on or off. Every part
    is optional; a part left out is the usual one. Any recipe can be sent with one draft (POST /runs, `recipe`
    or its older name `setup`), so a combination is tried without a deploy; a mode is a named recipe
    (core/modes.py). `used` is the whole recipe a draft was really made with, saved with it."""
    lead: str | None = None                # a model id for the one planning turn
    researcher: str | None = None          # a model id for the researchers
    writer: str | None = None              # a model id for the writers
    researcher_sections: int | None = None  # sections one researcher reads before a reading is shared out; 0 never shares out
    researcher_parts: int | None = None    # the most researchers one reading is shared between
    writers: int | None = None             # 6 writers, or 4
    # How hard each role's model thinks before it answers, where the model lets it be set (the outside models):
    # "low", "medium" or "high". None leaves the model as it comes. Thinking is paid for and waited for as output.
    lead_effort: str | None = None
    researcher_effort: str | None = None
    writer_effort: str | None = None
    editor_effort: str | None = None       # the editor's own; low unless said (measured: high ran out of time)
    editor_model: str | None = None        # a model id for the editor's seat alone, which the claim check shares; None: the writers' model
    # A model, and how hard it thinks, for the writer of one group of sections, named by any section the group
    # writes (see writer_seat). A group not named here uses `writer` and `writer_effort`.
    writer_models: dict[int, str] | None = None
    writer_efforts: dict[int, str] | None = None
    writers_first: int | None = None       # writers that start before the rest; 0 starts all at once
    editor: bool | None = None             # one reader goes over the whole draft before staff see it (agents/editor.py)
    scope_check: bool | None = None        # the editor may take a citation off a block its passage does not govern
    one_home: bool | None = None           # each finding belongs to one section, which states it; the others point to it
    said_once: bool | None = None          # code takes out blocks that only tell again what another section says
    budgets: bool | None = None            # each writer is told how much its sections should hold
    outline: bool | None = None            # before writing, one call gives each finding a home and orders the steps (agents/outline.py)
    claim_check: bool | None = None        # each part is checked alone against the passages it cites (agents/claims.py)

    def asked(self) -> dict:
        return {key: value for key, value in self.model_dump().items() if value is not None}


def seat_role(seat: str) -> str:
    """The role a seat belongs to. A writer whose group has a model or effort of its own sits in the seat
    "writer:N"; it is still a writer, and its tokens are counted with the writers'."""
    return seat.partition(":")[0]


def writer_seat(numbers, setup) -> str:
    """The seat of the writer of these template sections: "writer:N" when the recipe names a model or an effort
    for section N (the first of the group's sections it names), else "writer". Naming one section of a group is
    enough; name every section of a group alike, since the first named one decides."""
    named = set((getattr(setup, "writer_models", None) or {})) | set((getattr(setup, "writer_efforts", None) or {}))
    first = next((number for number in numbers if number in named), None)
    return "writer" if first is None else f"writer:{first}"


def seats(setup: dict | None) -> dict[str, dict]:
    """Every writer's seat a recipe (as a dict) names, with the model it names for it (None: the writers') and
    how hard that model thinks (the section's own effort, else the writers')."""
    setup = setup or {}
    models = {int(n): m for n, m in (setup.get("writer_models") or {}).items()}
    efforts = {int(n): e for n, e in (setup.get("writer_efforts") or {}).items()}
    return {f"writer:{n}": {"model": models.get(n),
                            "effort": efforts.get(n) or setup.get("writer_effort")}
            for n in sorted({*models, *efforts})}


class RunRequest(BaseModel):
    run_id: str
    request: str
    notes: str | None = None
    attachment_text: str | None = None
    model: str | None = None  # a model id, or None for the best one that answers
    hidden: list[str] = []    # source ids left out of this run, as if not held (to run a request as new)
    requested: str | None = None  # when staff asked, so times are counted from the request
    procedure_id: str | None = None  # the procedure on the board this run drafts (api/procedures.json), if any
    setup: Setup | None = None       # models by role and fan-out for this one draft; None is the usual way
    mode: str | None = None          # professional or expert (core/modes.py); None when the setup was given by hand

    @model_validator(mode="after")
    def _has_request(self):
        if not self.request.strip():
            raise ValueError("the request is empty")
        return self


class Search(BaseModel):
    """One search code runs for a researcher before it starts."""
    query: str
    jurisdiction: str | None = None
    kind: str | None = None
    source: str | None = None  # a source id or name: search inside that source only


class Angle(BaseModel):
    name: str
    question: str
    toolsets: list[str] = []
    # What code reads for the researcher before it starts (empty on plans saved before this):
    sections: list[str] = []    # section refs
    sources: list[str] = []     # source ids read whole
    searches: list[Search] = []


class Plan(BaseModel):
    procedure_kind: Literal["new", "existing"]
    held_draft_ref: str | None = None
    angles: list[Angle]
    lessons: list[Lesson] = []
    title: str | None = None  # the procedure's working title; None on plans saved before this

    @model_validator(mode="after")
    def _angle_count(self):
        if not MIN_ANGLES <= len(self.angles) <= MAX_ANGLES:
            raise ValueError(
                f"a plan has {MIN_ANGLES} to {MAX_ANGLES} research angles; this one has {len(self.angles)}"
            )
        if self.procedure_kind == "existing" and not self.held_draft_ref:
            raise ValueError("an existing procedure names the MDRS draft it is based on (held_draft_ref)")
        return self


class ResearcherStatus(BaseModel):
    angle: str
    state: Literal["waiting", "working", "done", "failed"] = "waiting"
    sections_read: int = 0
    findings: int = 0
    note: str | None = None
    started: str | None = None  # when it began to work; None while waiting and on older runs
    ended: str | None = None    # when it was done or failed
    # The three below are None on runs saved before they were kept; a new run starts them at 0 and [] (fresh()).
    refused: int | None = None           # quotes it handed in that code refused, one for each refusal
    read_refs: list[str] | None = None   # the sections read for it, in the order read (as many as sections_read)
    found_refs: list[str] | None = None  # the sections it has a quote from that code found word for word, in order

    @classmethod
    def fresh(cls, angle: str, **fields) -> "ResearcherStatus":
        """A researcher's row on a new run, its counts at zero rather than unknown."""
        return cls(angle=angle, **{"refused": 0, "read_refs": [], "found_refs": [], **fields})


STAGES = ("search", "plan", "read", "write", "check")


class Stage(BaseModel):
    """One of the five stages of a run, for the page to draw: nothing is drawn that the status does not say."""
    name: Literal["search", "plan", "read", "write", "check"]
    state: Literal["waiting", "working", "done"] = "waiting"
    started: str | None = None
    ended: str | None = None
    detail: str | None = None  # one plain phrase, such as "12 searches" or "17 researchers"


class WriterStatus(BaseModel):
    """One writer of a group of sections, present from the moment writing is planned."""
    name: str
    sections: list[int]
    state: Literal["waiting", "working", "checking", "done", "failed"] = "waiting"
    citations: int = 0          # how many of its citations code has checked
    started: str | None = None
    ended: str | None = None
    returned: int | None = None  # times code sent its sections back to be fixed; None on runs saved before this


class Notice(BaseModel):
    """A problem that did not stop the run. Staff see every one of these."""
    time: str
    level: Literal["info", "warning"] = "warning"
    message: str


class RunError(BaseModel):
    code: str
    message: str
    saved: str       # what was kept, in plain words
    next_step: str   # what the user can do

    @model_validator(mode="after")
    def _known_code(self):
        if self.code not in CODES:
            raise ValueError(f"unknown failure code: {self.code}")
        return self


ActivityKind = Literal["plan", "search", "read", "finding", "wrote", "checked", "notice"]
ACTIVITY_KEPT = 60     # the status carries the latest events only
ACTIVITY_CHARS = 140   # one plain sentence
ACTIVITY_QUOTE_CHARS = 200
SECTIONS_TOTAL = 12


def short(text: str, limit: int) -> str:
    """One line of at most `limit` characters, cut at a word and ended with "..." when it was longer."""
    text = " ".join(str(text).split())
    if len(text) <= limit:
        return text
    cut = text[:limit - 3].rsplit(" ", 1)[0].rstrip(" ,;:(")
    return (cut or text[:limit - 3]) + "..."


def quote_start(quote: str, limit: int = ACTIVITY_QUOTE_CHARS) -> str:
    """The first words of a quote, cut at a word and never changed, so they are still found word for word."""
    quote = quote.strip()
    if len(quote) <= limit:
        return quote
    return quote[:limit + 1].rsplit(None, 1)[0].rstrip()[:limit]


class Activity(BaseModel):
    """One thing that just happened in a run, shown to staff as it happens. Every one is true: code writes
    it when the thing has been done."""
    time: str
    kind: ActivityKind
    who: str                        # a researcher's angle name, or Lead, Writer, TraceBright
    text: str                       # one plain sentence, no ids
    section_ref: str | None = None  # the section it concerns, so the page can open it
    source_id: str | None = None    # that section's source, matching `sources` on the status
    citation: str | None = None     # that section's citation as staff read it
    quote: str | None = None        # for a finding: the quoted words, already found word for word by code


def received(request_text: str, when: str) -> Activity:
    """The first thing staff see: their request was received, in their own words. The API writes it the moment
    it accepts the request, before any agent has started, and the run keeps it as the first event."""
    return Activity(time=when, kind="plan", who="TraceBright",
                    text=short(f"Received the request: \u201c{' '.join(request_text.split())}", ACTIVITY_CHARS - 1) + "\u201d")


class SourceProgress(BaseModel):
    """How much of one source a run has read. The page draws the source as a strip of its sections: greyed
    when read, lit when a quote from it has been found and checked by code."""
    source_id: str
    title: str             # short, as staff read it, for example "34 CFR Part 361"
    status: str            # in_force, old_edition, unknown, synthetic and so on
    section_count: int     # sections the source has in the library (for a page saved in this run: saved so far)
    read: list[int] = []   # positions (0-based, in the order the library lists the source) of sections read
    found: list[int] = []  # positions of sections where a quote has been found and checked
    read_refs: list[str] = []   # the section ref for each position in `read`, in the same order
    found_refs: list[str] = []  # the section ref for each position in `found`, in the same order


class Review(BaseModel):
    """The last check while it runs: the claim check's parts read so far and in all, and whether the editor has
    finished; when the check ends, what it changed. Each number is counted when the thing has happened."""
    parts: int | None = None   # parts the claim check reads, each alone against its passages; None: no claim check
    parts_checked: int = 0     # of those, the parts whose reader has handed in its answer
    editor: Literal["off", "reading", "done"] = "off"
    # Set together when the check ends; None until then.
    parts_taken_out: int | None = None      # parts told twice or not needed, taken out by code and by the editor
    citations_taken_off: int | None = None  # citations taken off a part their passage does not govern
    items_raised: int | None = None         # open items the check added: the claim check's and code's own doubts
    items_dropped: int | None = None        # open items taken out as repeats, answered by the draft, or noise


RunState = Literal["queued", "planning", "researching", "writing", "checking", "ready", "finalized", "failed"]
FINISHED = ("ready", "finalized", "failed")


class RunStatus(BaseModel):
    run_id: str
    request: str
    state: RunState = "queued"
    model: str | None = None   # the model working on the run now (it changes when a run moves to another model)
    models: list[str] = []     # every model that has written any part of this run, in order of first use
    mode: str | None = None    # the mode the draft is made in (core/modes.py); None on runs saved before modes
    # The short names of the draft's models, the writers' first (core/modes.py model_names): while it runs, those asked
    # for; when it ends, those that really answered. None on runs saved before this.
    model_names: list[str] | None = None
    recipe: dict | None = None  # the whole recipe it is made with (agents/pipeline.py recipe_used); None on older runs
    procedure_kind: Literal["new", "existing"] | None = None
    researchers: list[ResearcherStatus] = []
    notices: list[Notice] = []
    error: RunError | None = None
    citations_checked: int = 0
    citations_verified: int = 0
    typical_seconds: float | None = None  # how long a draft usually takes now; None on runs saved before this
    sections_total: int = SECTIONS_TOTAL
    sections_ready: list[int] = []        # sections written and checked, in the order they finished
    activity: list[Activity] = []         # what just happened, oldest first, the latest 60
    sources: list[SourceProgress] = []    # every source read so far, in the order first read; kept at the end
    stages: list[Stage] = []              # search, plan, read, write, check; empty on runs saved before this
    usage: dict | None = None             # set when the run ends: seconds, estimated cost and tokens (agents/pipeline.py)
    writers: list[WriterStatus] = []      # one a writer, from the moment writing is planned
    # Quotes code has found word for word, and refused, so far in this run: the researchers' rows added up, with the
    # writers' own quotes (from an MDRS draft in front of them). 0 from the start of a run; None on runs saved before.
    quotes_found: int | None = None
    quotes_refused: int | None = None
    search_hits: list[str] | None = None  # every section the first searches reached, once each; None until they ran
    review: Review | None = None          # the last check (see Review); None until it starts and on older runs
    started: str
    updated: str

    @model_validator(mode="after")
    def _failed_has_error(self):
        if self.state == "failed" and self.error is None:
            raise ValueError("a failed run says why (error)")
        if self.state != "failed" and self.error is not None:
            raise ValueError("only a failed run carries an error")
        return self


class RunFiles:
    """The files of one run, in a folder or in S3."""

    def __init__(self, files: Files, run_id: str):
        self.data = files  # the folder that holds every run, and what runs share (how long drafts take)
        self.files = files.child(f"runs/{run_id}")
        self.run_id = run_id

    def write(self, name: str, value: BaseModel | list | dict) -> None:
        if isinstance(value, BaseModel):
            value = value.model_dump()
        elif isinstance(value, list):
            value = [item.model_dump() if isinstance(item, BaseModel) else item for item in value]
        self.files.write(f"{name}.json", value)

    def read(self, name: str) -> Any | None:
        return self.files.read(f"{name}.json")

    def create(self, name: str, value: BaseModel) -> bool:
        """Write a file that must be written only once, such as final.json. False if it already exists."""
        return self.files.create(f"{name}.json", value.model_dump())

    def status(self) -> RunStatus | None:
        data = self.read("status")
        return RunStatus.model_validate(data) if data else None

    def save_status(self, status: RunStatus) -> None:
        status.updated = now()
        self.write("status", status)

    def draft(self) -> Draft | None:
        data = self.read("draft")
        return Draft.model_validate(data) if data else None

    def findings(self) -> list[Finding]:
        return [Finding.model_validate(item) for item in self.read("findings") or []]

    def kept(self) -> str:
        """What a run that stops has kept, in plain words: the plan, the checked findings, and the sections that
        were written and checked before the stop. Those sections can still be opened (GET /runs/{id})."""
        labels = {"plan": "the research plan", "findings": "the checked findings"}
        kept = [label for name, label in labels.items() if self.read(name)]
        partial = self.read("partial")
        rows = partial.get("sections") if isinstance(partial, dict) else None
        numbers = sorted({row["number"] for row in rows or [] if isinstance(row, dict) and isinstance(row.get("number"), int)})
        text = f"Saved: {joined(kept)}." if kept else ""
        if numbers:
            many = len(numbers) > 1
            text += (f" Section{'s' if many else ''} {joined([str(n) for n in numbers])} {'were' if many else 'was'} "
                     "written and checked before the draft stopped, and can still be opened.")
        return text.strip() or "Nothing was saved."

    def fail(self, status: RunStatus, code: str, saved: str, next_step: str = "Try again.", **details) -> RunStatus:
        """Close a run as failed with a plain reason. A run always ends."""
        status.state = "failed"
        status.error = RunError(code=code, message=message_for(code, **details), saved=saved, next_step=next_step)
        self.save_status(status)
        return status


def joined(names: list[str]) -> str:
    """"a", "a and b", "a, b and c"."""
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"


# How long a draft usually takes ----------------------------------------------------------------

TIMES_KEY = "stats/run-times.json"
TIMES_KEPT = 9          # the median of this many latest drafts
TYPICAL_DEFAULT = 85    # seconds, used until a draft has been timed
TYPICAL_BY_MODEL = {"us.anthropic.claude-opus-4-6-v1": 140}  # a slower model starts from a longer guess


def typical_seconds(files: Files, model_id: str | None) -> float:
    """The median time of the latest finished drafts with this model, from request to ready. A storage
    problem or no drafts yet gives the default: this number only words the wait."""
    default = TYPICAL_BY_MODEL.get(model_id or "", TYPICAL_DEFAULT)
    try:
        times = ((files.read(TIMES_KEY) or {}).get("by_model") or {}).get(model_id or "") or []
        return round(statistics.median(times)) if times else default
    except Exception:
        return default


def record_seconds(files: Files, model_id: str | None, seconds: float) -> None:
    """Remember how long one finished draft took. Two runs ending together may lose one of the two times."""
    data = files.read(TIMES_KEY) or {}
    by_model = data.setdefault("by_model", {})
    by_model[model_id or ""] = [*by_model.get(model_id or "", []), round(seconds, 1)][-TIMES_KEPT:]
    files.write(TIMES_KEY, data)


def seconds_since(stamp: str) -> float | None:
    try:
        then = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - then).total_seconds()


class SearchBudget:
    """A shared count of web searches for one run. Researchers run in parallel, so it locks."""

    def __init__(self, limit: int = SEARCH_BUDGET_PER_RUN):
        self.limit = limit
        self.used = 0
        self._lock = threading.Lock()

    def take(self) -> bool:
        with self._lock:
            if self.used >= self.limit:
                return False
            self.used += 1
            return True


class ReadLog:
    """Every section a tool returned in this run. A citation to anything else is refused."""

    def __init__(self):
        self._refs: set[str] = set()
        self._lock = threading.Lock()

    def add(self, section_ref: str) -> None:
        with self._lock:
            self._refs.add(section_ref)

    def __contains__(self, section_ref: str) -> bool:
        return section_ref in self._refs

    def __len__(self) -> int:
        return len(self._refs)


class RunContext:
    """What every agent and tool in one run shares."""

    def __init__(self, request: RunRequest, store: SourceStore, runs: RunFiles, model_id: str):
        self.request = request
        self.run_id = request.run_id
        self.store = store
        self.runs = runs
        self.model_id = model_id
        self.read_log = ReadLog()
        self.search_budget = SearchBudget()
        self.on_notice = None  # set by the pipeline: shows a plain notice on the run's status
        self.switched_off: set[str] = set()  # services found unavailable during this run
        self.fan_out = fan_out_for(request.setup)  # how widely this run fans out: the settings, or its own setup
        self._lock = threading.Lock()

    def switch_off(self, service: str, notice: str) -> bool:
        """Mark a service as unavailable for the rest of the run. The first time, show the notice.
        Returns True if this call switched it off."""
        with self._lock:
            if service in self.switched_off:
                return False
            self.switched_off.add(service)
        if self.on_notice:
            self.on_notice(notice)
        return True
