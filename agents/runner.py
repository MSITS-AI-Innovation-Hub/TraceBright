"""What the lead, researchers and writer share: limits, model retries, token counts and plain tool errors."""
import itertools
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from pydantic import ValidationError
from strands import Agent, ModelRetryStrategy
from strands.hooks import AfterToolCallEvent, BeforeToolCallEvent, HookProvider, HookRegistry
from strands.models.model import Model
from strands.types.exceptions import ContextWindowOverflowException, ModelThrottledException

from agents.ladder import DraftStopped, Stop
from agents.progress import Live, Progress
from agents.trace import FIELDS, Trace, TraceLog
from core.draft import Finding
from core.runs import RunContext
from core.search import Searcher
from toolsets._shared.capture import set_deadline

log = logging.getLogger(__name__)

MODEL_ATTEMPTS = 3          # the first call and two retries
THROTTLE_ATTEMPTS = 5       # when the model service says the account is over its request rate
MODEL_RETRY_PAUSE = 5       # seconds before the first retry; doubles for the second
EXTRA_CALLS_AFTER_LIMIT = 4  # refused calls allowed past the limit before the agent is stopped

ModelFactory = Callable[[str, str], Model]  # (role, label) -> a model for one agent


class ModelFailed(Exception):
    """The model service failed after its retries. `stop` says why the draft stopped, when it did (agents/ladder.py)."""

    def __init__(self, *args, stop: Stop | None = None):
        super().__init__(*args)
        self.stop = stop

    @property
    def code(self) -> str:
        """The stop's own code when the draft stopped; else model_limit when the account's daily token allowance is
        used up, else model_error."""
        if self.stop is not None:
            return self.stop.code
        return "model_limit" if "per day" in str(self).lower() else "model_error"


def stopped_by(error: BaseException | None) -> Stop | None:
    """The stop behind an error, found through the errors that wrapped it, or None."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, DraftStopped):
            return error.stop
        inner = next((arg for arg in getattr(error, "args", ()) if isinstance(arg, DraftStopped)), None)
        error = inner or error.__cause__ or error.__context__
    return None


@dataclass
class Limits:
    seconds: float
    tool_calls: int




class Usage:
    """Tokens used by every agent of one run, added up as each agent finishes."""

    def __init__(self):
        self.by_role: dict[str, dict[str, int]] = {}
        self._seen: dict[int, dict[str, int]] = {}
        self._lock = threading.Lock()

    def add(self, role: str, agent: Agent) -> None:
        """Add what the agent used since it was last added."""
        used = agent.event_loop_metrics.accumulated_usage
        now = {key: used.get(name, 0) for key, name in FIELDS.items()}
        with self._lock:
            before = self._seen.get(id(agent), dict.fromkeys(FIELDS, 0))
            self._seen[id(agent)] = now
            row = self.by_role.setdefault(role, dict.fromkeys(FIELDS, 0))
            for key in row:
                row[key] += now[key] - before[key]

    def totals(self) -> dict[str, int]:
        with self._lock:
            return {key: sum(row[key] for row in self.by_role.values()) for key in FIELDS}


@dataclass
class Kit:
    """One run's shared parts: the run, how to get a model, the searcher, token counts and finding ids."""
    run: RunContext
    make_model: ModelFactory
    searcher: Searcher | None = None
    usage: Usage = field(default_factory=Usage)
    trace: TraceLog = field(default_factory=TraceLog)
    stages: dict[str, float] = field(default_factory=dict)  # seconds from the start of the run to each stage's end
    findings: dict[str, Finding] = field(default_factory=dict)
    progress: Progress | None = None  # the run's status; None when an agent runs on its own (tests)
    run_usage: dict | None = None     # what the run took, worked out once when it ends (agents/pipeline.py)
    _counter: itertools.count = field(default_factory=lambda: itertools.count(1))
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def stage(self, name: str) -> None:
        self.stages[name] = self.trace.clock()

    def tracer(self, role: str, label: str) -> Trace:
        return Trace(self.trace, role, label)

    def say(self, kind: str, who: str, text: str, **about) -> None:
        """Show staff one thing that has just happened (see agents/progress.py)."""
        if self.progress is not None:
            self.progress.say(kind, who, text, **about)

    def live(self, who: str) -> Live:
        """A hook that shows an agent's searches and readings as they happen."""
        return Live(self.progress, who)

    def keep(self, finding: Finding, once: bool = False) -> Finding:
        """Give a checked finding its id and remember it, so the writers can cite it. With `once`, a finding
        with the same section and quote as one already kept gets that one back (two writers adding the same
        words at the same time share one id)."""
        with self._lock:
            if once:
                for kept in self.findings.values():
                    if kept.section_ref == finding.section_ref and kept.quote == finding.quote:
                        return kept
            finding = finding.model_copy(update={"finding_id": f"f-{next(self._counter):02d}"})
            self.findings[finding.finding_id] = finding
        return finding


class RetryModelErrors(ModelRetryStrategy):
    """Retry a failed model call twice with a pause. Only model calls are retried.
    Throttling (the account's request limit, often hit when several runs research at once) gets more tries,
    with the pause doubling each time."""

    def __init__(self):
        super().__init__(max_attempts=THROTTLE_ATTEMPTS, initial_delay=MODEL_RETRY_PAUSE, max_delay=60)

    def is_retryable(self, exception: Exception) -> bool:
        if "per day" in str(exception).lower() or isinstance(exception, DraftStopped):
            return False  # the daily allowance is used up, or the draft has stopped; waiting does not help
        return not isinstance(exception, ContextWindowOverflowException)

    async def _handle_after_model_call(self, event) -> None:
        error = event.exception
        if (error is not None and not event.retry and not isinstance(error, ModelThrottledException)
                and self._current_attempt + 1 >= MODEL_ATTEMPTS):
            return
        await super()._handle_after_model_call(event)


def plain_errors(error: ValidationError) -> str:
    """Every bad field of a submission, one per line, without library jargon."""
    lines = []
    for item in error.errors():
        where = ".".join(str(part) for part in item["loc"]) or "submission"
        message = item["msg"].removeprefix("Value error, ")
        lines.append(f"- {where}: {message}")
    return "\n".join(lines)


class Guard(HookProvider):
    """Counts tool calls and refuses them past the limit, so the agent submits what it has.
    The submit tool is always allowed. Malformed submissions come back as a plain list of bad fields."""

    def __init__(self, limits: Limits, submit_names: tuple[str, ...], on_result: Callable[[str], None] | None = None,
                 wrap_up_at: float | None = None, deadline: float | None = None):
        self.limits = limits
        self.deadline = deadline  # time.monotonic() when the agent's time is up; web fetches end by then
        self.submit_names = submit_names
        self.on_result = on_result
        self.wrap_up_at = wrap_up_at  # time.monotonic() after which only the submit tool runs
        self.calls = 0
        self.refused = 0

    def register_hooks(self, registry: HookRegistry, **kwargs) -> None:
        registry.add_callback(BeforeToolCallEvent, self._before)
        registry.add_callback(AfterToolCallEvent, self._after)

    def _before(self, event: BeforeToolCallEvent) -> None:
        if event.tool_use["name"] in self.submit_names:
            return
        if self.deadline is not None:
            set_deadline(self.deadline)
        self.calls += 1
        late = self.wrap_up_at is not None and time.monotonic() >= self.wrap_up_at
        if self.calls > self.limits.tool_calls or late:
            self.refused += 1
            used = "time is nearly up" if late else f"you have used all {self.limits.tool_calls} tool calls"
            event.cancel_tool = f"Not run: {used}. Call {self.submit_names[0]} now with what you have."
            if self.refused > EXTRA_CALLS_AFTER_LIMIT:
                event.agent.cancel()

    def _after(self, event: AfterToolCallEvent) -> None:
        cause = event.exception.__cause__ if event.exception else None
        if isinstance(cause, ValidationError):
            event.result = {**event.result, "status": "error", "content": [{"text": (
                "The submission was not accepted. Fix every item below and call the tool again:\n"
                + plain_errors(cause))}]}
            return
        if self.on_result:
            text = " ".join(part.get("text", "") for part in event.result.get("content", []))
            self.on_result(text)


SECTION_REF = re.compile(r"Section ref: (\S+)")


def refs_in(text: str) -> list[str]:
    return SECTION_REF.findall(text)


@dataclass
class Outcome:
    timed_out: bool = False
    stop_reason: str | None = None
    text: str = ""


def run_agent(agent: Agent, prompt: str, deadline: float) -> Outcome:
    """Invoke an agent until it stops or the deadline (time.monotonic) passes.
    A model failure after retries raises ModelFailed."""
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        return Outcome(timed_out=True)
    timed_out = threading.Event()

    def stop():
        timed_out.set()
        agent.cancel()

    timer = threading.Timer(seconds, stop)
    timer.daemon = True
    timer.start()
    try:
        result = agent(prompt)
    except Exception as error:
        if timed_out.is_set():
            return Outcome(timed_out=True, stop_reason="cancelled")
        log.warning("the model call of %s failed after its retries: %s: %s", agent.name, type(error).__name__,
                    str(error)[:300])
        raise ModelFailed(str(error), stop=stopped_by(error)) from error
    finally:
        timer.cancel()
    text = " ".join(part.get("text", "") for part in result.message.get("content", []) if "text" in part)
    return Outcome(timed_out=timed_out.is_set(), stop_reason=str(result.stop_reason), text=text)
