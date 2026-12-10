"""The run's status while it works: its state, the researchers, notices, what just happened, and the sections
that are ready. Many threads report here; the status file is written about once a second however many do.

Nothing here is invented: an activity is added by the code that has just done the thing it says.
"""
import logging
import re
import threading
import time

from strands.hooks import AfterToolCallEvent, HookProvider, HookRegistry

from checks.citation_check import squeeze
from core.runs import (ACTIVITY_CHARS, ACTIVITY_KEPT, STAGES, Activity, Notice, ResearcherStatus, Review, RunFiles,
                       RunStatus, SourceProgress, Stage, WriterStatus, now_exact, quote_start, seconds_since, short)
from core.sources import SourceStore

log = logging.getLogger(__name__)

WRITE_EVERY = 1.0        # seconds between writes of status.json while events keep arriving
HEARTBEAT_SECONDS = 60   # status.json is saved at least this often while a stage works, so a live run never looks stalled
TICK = 0.1
_MISSING = object()
LEAD, WRITER, CODE = "Lead", "Writer", "TraceBright"


class Progress:
    """The run's status file. Changes of state are written at once; everything else within about a second."""

    def __init__(self, runs: RunFiles, status: RunStatus, write_every: float = WRITE_EVERY,
                 heartbeat: float | None = None, store: SourceStore | None = None):
        self.runs = runs
        self.status = status
        self.store = store  # to say where in its source each section read sits; None leaves `sources` empty
        self._order: dict[str, dict[str, int]] = {}  # source id -> section id -> position, built once a source
        # The run's timeline, for playing it back: every activity, and what changed in the status at each write.
        self.every_activity: list[Activity] = list(status.activity)
        self.snapshots: list[dict] = []
        self._snapshot: dict = {}
        self._began = time.monotonic() - (seconds_since(status.started) or 0.0)
        self.closed = False  # after the run ends, late updates (a researcher left behind) change nothing
        self._writer_found = 0                          # quotes the writers took themselves that code found
        self._writer_refused: set[tuple[str, str]] = set()  # and those it refused, each quote once
        self.write_every = write_every
        self.heartbeat = HEARTBEAT_SECONDS if heartbeat is None else heartbeat
        self._lock = threading.Lock()
        self._dirty = False
        self._written = 0.0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="status")
        self._thread.start()

    # Writing -----------------------------------------------------------------------------------

    def _write(self) -> None:
        """Save the status, trying once more if storage refuses the first write. Called with the lock held."""
        try:
            self.runs.save_status(self.status)
        except Exception:
            log.warning("saving the status failed; trying once more", exc_info=True)
            self.runs.save_status(self.status)
        self._dirty = False
        self._written = time.monotonic()
        self._remember()

    def _remember(self) -> None:
        """Add to the timeline what this write changed. The first snapshot holds the whole status (without its
        activity); each later one holds only the top-level fields whose value changed since the one before."""
        try:
            now = self.status.model_dump(mode="json", exclude={"activity"})
            changed = {key: value for key, value in now.items() if self._snapshot.get(key, _MISSING) != value}
            self._snapshot = now
            self.snapshots.append({"t": round(max(0.0, time.monotonic() - self._began), 2), "status": changed})
        except Exception:
            log.warning("a status could not be added to the timeline", exc_info=True)

    def timeline(self) -> dict:
        """The whole run for playing back: every activity, oldest first, and the status as it changed.
        The status at snapshot n is snapshots 0 to n merged in order, a later field replacing an earlier one."""
        with self._lock:
            return {"run_id": self.status.run_id, "started": self.status.started, "finished": self.status.updated,
                    "activity": [event.model_dump(mode="json") for event in self.every_activity],
                    "snapshots": list(self.snapshots)}

    def _loop(self) -> None:
        while not self._stop.wait(TICK):
            try:
                with self._lock:
                    if self.closed or self.status.state in ("ready", "failed"):
                        continue
                    waited = time.monotonic() - self._written
                    if (self._dirty and waited >= self.write_every) or waited >= self.heartbeat:
                        self._write()
            except Exception:
                self._written = time.monotonic()  # wait a full turn before trying storage again
                log.warning("the status could not be saved", exc_info=True)

    def flush(self) -> None:
        """Write now what has changed since the last write."""
        with self._lock:
            if not self.closed and self._dirty:
                self._write()

    def close(self) -> None:
        """Write what is left and stop. Later updates change nothing."""
        with self._lock:
            if not self.closed and self._dirty and self.status.state not in ("ready", "failed"):
                try:
                    self._write()
                except Exception:
                    log.warning("the last status could not be saved", exc_info=True)
            self.closed = True
        self._stop.set()

    # Changes -----------------------------------------------------------------------------------

    def save(self, **changes) -> None:
        """Set fields and write at once: for changes of state, which the page must not see late."""
        with self._lock:
            if self.closed:
                return
            for key, value in changes.items():
                setattr(self.status, key, value)
            self._write()

    def researcher(self, update: ResearcherStatus) -> None:
        with self._lock:
            if self.closed:
                return
            if all(r.angle != update.angle for r in self.status.researchers):
                self.status.researchers.append(update)
            else:
                self.status.researchers = [update if r.angle == update.angle else r for r in self.status.researchers]
            self._count_quotes()
            self._dirty = True

    def researcher_failed(self, angle: str, note: str) -> None:
        """Mark a researcher as failed, keeping what its row already counts (a researcher left behind)."""
        with self._lock:
            if self.closed:
                return
            rows = self.status.researchers
            row = next((r for r in rows if r.angle == angle), None)
            if row is None:
                self.status.researchers = [*rows, ResearcherStatus.fresh(angle, state="failed", note=note, ended=now_exact())]
            else:
                failed = row.model_copy(update={"state": "failed", "note": note, "ended": row.ended or now_exact()})
                self.status.researchers = [failed if r.angle == angle else r for r in rows]
            self._count_quotes()
            self._dirty = True

    def _count_quotes(self) -> None:
        """The run's totals of quotes found and refused: the researchers' rows added up, and the writers' own
        quotes. Worked out from the rows at every change, so the totals and the rows always agree. A status of a
        run saved before the totals were kept (None) is left as it is."""
        if self.status.quotes_found is None:
            return
        rows = self.status.researchers
        self.status.quotes_found = sum(r.findings for r in rows) + self._writer_found
        self.status.quotes_refused = sum(r.refused or 0 for r in rows) + len(self._writer_refused)

    def writer_refused(self, section_ref: str, quote: str) -> None:
        """Count a quote a writer took itself (from an MDRS draft in its prompt) that code refused. A writer's
        blocks are checked again when it fixes them, so the same quote counts once."""
        with self._lock:
            if self.closed:
                return
            self._writer_refused.add((section_ref, squeeze(quote)))
            self._count_quotes()
            self._dirty = True

    def update(self, **changes) -> None:
        """Set fields, written with the next write (within about a second)."""
        with self._lock:
            if self.closed:
                return
            for key, value in changes.items():
                setattr(self.status, key, value)
            self._dirty = True

    def review(self, **changes) -> None:
        """Move the last check on (core/runs.py Review): fields set as given, `checked` added to the parts
        checked. Never raises: the report must not stop the check it describes."""
        try:
            with self._lock:
                if self.closed:
                    return
                review = (self.status.review or Review()).model_copy()
                review.parts_checked += changes.pop("checked", 0)
                for key, value in changes.items():
                    setattr(review, key, value)
                self.status.review = review
                self._dirty = True
        except Exception:
            log.warning("the progress of the last check could not be shown", exc_info=True)

    def stage(self, name: str, state: str, detail: str | None = None) -> None:
        """Move one of the five stages on: it starts when it first works and ends when it is done."""
        with self._lock:
            if self.closed:
                return
            if not self.status.stages:
                self.status.stages = [Stage(name=item) for item in STAGES]
            stage = next(item for item in self.status.stages if item.name == name)
            stamp = now_exact()
            if state != "waiting" and stage.started is None:
                stage.started = stamp
            if state == "done" and stage.ended is None:
                stage.ended = stamp
            stage.state = state
            if detail is not None:
                stage.detail = detail
            self._dirty = True

    def writer(self, update: WriterStatus) -> None:
        with self._lock:
            if self.closed:
                return
            if all(w.name != update.name for w in self.status.writers):
                self.status.writers.append(update)
            else:
                self.status.writers = [update if w.name == update.name else w for w in self.status.writers]
            self._dirty = True

    def _add(self, kind: str, who: str, text: str, section_ref=None, citation=None, quote=None) -> None:
        source_id = section_ref.partition("#")[0] if section_ref and "#" in section_ref else None
        event = Activity(time=now_exact(), kind=kind, who=who, text=short(text, ACTIVITY_CHARS),
                         section_ref=section_ref, source_id=source_id, citation=citation,
                         quote=quote_start(quote) if quote else None)
        self.status.activity = [*self.status.activity, event][-ACTIVITY_KEPT:]
        self.every_activity.append(event)
        self._dirty = True
        if kind == "finding" and who == WRITER:  # a researcher's quotes are counted on its row
            self._writer_found += 1
            self._count_quotes()
        if kind in ("read", "finding") and source_id and self.store is not None:
            try:
                self._touch(section_ref, found=kind == "finding")
            except Exception:
                log.warning("the reading of %s could not be added to the sources", section_ref, exc_info=True)

    def _touch(self, section_ref: str, found: bool) -> None:
        """Mark one section of its source as read, or as holding a quote code has checked. A section's
        position is its place in the order the library lists the source, which does not change."""
        source_id, _, section_id = section_ref.partition("#")
        order = self._order.get(source_id)
        if order is None or section_id not in order:  # first sight of the source, or a page saved since
            order = {row[0]: n for n, row in enumerate(self.store.list_source(source_id))}
            self._order[source_id] = order
        if section_id not in order:
            return
        entry = next((item for item in self.status.sources if item.source_id == source_id), None)
        if entry is None:
            record = self.store.get_source(source_id)
            section = self.store.get(section_ref)
            title = record.title if record else (section.citation.split(",")[0] if section else source_id)
            status = record.status if record else (section.status if section else "unknown")
            entry = SourceProgress(source_id=source_id, title=short(title, 90), status=status, section_count=len(order))
            self.status.sources.append(entry)
        entry.section_count = len(order)
        position = order[section_id]
        if position not in entry.read:
            entry.read.append(position)
            entry.read_refs.append(section_ref)
        if found and position not in entry.found:
            entry.found.append(position)
            entry.found_refs.append(section_ref)

    def say(self, kind: str, who: str, text: str, section_ref: str | None = None, citation: str | None = None,
            quote: str | None = None) -> None:
        """Add one thing that has just happened. Never raises: the feed must not stop the work it describes."""
        try:
            with self._lock:
                if not self.closed:
                    self._add(kind, who, text, section_ref, citation, quote)
        except Exception:
            log.warning("an activity could not be added", exc_info=True)

    def notice(self, notice: Notice) -> None:
        with self._lock:
            if self.closed:
                return
            self.status.notices.append(notice)
            self._add("notice", CODE, notice.message)

    def sections_ready(self, numbers: list[int]) -> None:
        """Mark sections as written and checked, in the order they finished, and write at once."""
        with self._lock:
            if self.closed:
                return
            new = [n for n in numbers if n not in self.status.sections_ready]
            if new:
                self.status.sections_ready = [*self.status.sections_ready, *new]
                self._write()

    def fail(self, code: str, saved: str, next_step: str = "Try again.", **details) -> None:
        with self._lock:
            self.runs.fail(self.status, code, saved, next_step, **details)
            self._remember()


# What tools did, as activity ------------------------------------------------------------------

_READ = re.compile(r"^Citation: (?P<citation>.+)\nSection ref: (?P<ref>\S+)", re.M)
_HITS = re.compile(r"^(\d+) stored sections matched")
_LISTED = re.compile(r"^(?P<title>.+?)(?: \(status: [a-z_]+\))?: (?P<count>\d+) sections\. Read one")


def read_label(citation_line: str) -> tuple[str, str]:
    """("34 CFR 361.47", "34 CFR 361.47 (Record of services)") from a tool's Citation line."""
    label = citation_line.strip()
    return re.sub(r"\s*\([^()]*\)\s*$", "", label) or label, label


class Live(HookProvider):
    """Turns one agent's tool calls into activity: searches made and sections read, as the tools report them."""

    def __init__(self, progress: Progress | None, who: str):
        self.progress = progress
        self.who = who
        self._seen: set[str] = set()

    def register_hooks(self, registry: HookRegistry, **kwargs) -> None:
        registry.add_callback(AfterToolCallEvent, self._after)

    def _after(self, event: AfterToolCallEvent) -> None:
        if self.progress is None:
            return
        try:
            text = " ".join(part.get("text", "") for part in (event.result or {}).get("content", []))
            self.report(event.tool_use.get("name", ""), event.tool_use.get("input") or {}, text)
        except Exception:
            log.warning("a tool call could not be shown as activity", exc_info=True)

    def report(self, name: str, tool_input: dict, text: str) -> None:
        said = False
        for match in _READ.finditer(text):
            said = True
            if match["ref"] in self._seen:
                continue
            self._seen.add(match["ref"])
            citation, label = read_label(match["citation"])
            self.progress.say("read", self.who, f"Read {label}", section_ref=match["ref"], citation=citation)
        if said or not isinstance(tool_input, dict):
            return
        query = tool_input.get("query")
        if name == "search_library" and query:
            hits = _HITS.match(text)
            found = f": {hits[1]} sections matched" if hits else ": nothing matched"
            self.progress.say("search", self.who, f"Searched the library for \"{short(query, 80)}\"{found}")
        elif name == "list_source" and (listed := _LISTED.match(text)):
            self.progress.say("search", self.who, f"Looked through the {listed['count']} sections of {listed['title']}")
        elif query:
            self.progress.say("search", self.who, f"Searched an official site for \"{short(query, 80)}\"")
