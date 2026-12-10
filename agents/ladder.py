"""Each role of a draft calls its model through one ladder that every agent of the draft shares.

Since 2026-11-28 (the owner's decision) no role moves to another model, and a draft never moves between
OpenRouter and AWS. When a model call fails, the same call is made once more on the same model; when that fails
too, the draft stops as failed with a short reason. When the account itself is out (OpenRouter says the credit has
run out or refuses its key, or AWS refuses the model for its daily limit), nothing is tried again: the draft stops
at once. Once it has stopped, every later call of any of its agents is refused before it is sent, so nothing more
is spent. The service asking to slow down for a moment (throttling) is still waited out, on the same model.

The ladder before this is kept behind one deployment setting, TB_HAND_OVER=on (core/settings.hand_over), so it
can be restored cleanly. With it, when a call is refused for the daily limit, or a model gives no answer after
its short retries, the ladder steps to the next model and the same call is made again there, so the agent goes
on where it was; every model that wrote any part is recorded, and one plain notice says what happened. A model
outside AWS then gets no second chance (except for a tool call it wrote as broken JSON): the first call it
refuses moves the role to the AWS model named for it (`after`).
"""
import logging
import threading
from typing import Any, Callable

from dataclasses import dataclass

from strands.models.model import Model
from strands.types.exceptions import ContextWindowOverflowException, ModelThrottledException

from core.runs import seat_role
from core.settings import is_outside

log = logging.getLogger(__name__)

_TOKEN_NAMES = {"input": "inputTokens", "output": "outputTokens", "cache_read": "cacheReadInputTokens",
                "cache_write": "cacheWriteInputTokens"}
TRIES_BEFORE_STEPPING = 3  # with hand-over: failed calls in a row by one agent on one model before the next model is tried
TRIES_ON_ONE_MODEL = 2     # without: the first try of a call and one more on the same model, then the draft stops
THROTTLE_TRIES = 5         # calls the service asked to slow down for, in a row, before the draft stops (runner.THROTTLE_ATTEMPTS)


def daily_limit(error: Exception) -> bool:
    """Whether the model service said the account's daily allowance for this model is used up."""
    return "per day" in str(error).lower()


def garbled(error: Exception) -> bool:
    """Whether the call failed because the model wrote a tool call that is not valid JSON."""
    return "unable to parse tool parameter json" in str(error).lower()


def account_out(error: Exception) -> str | None:
    """Why trying again cannot help, as a failure code (core/errors.py), or None: "daily_limit" when AWS refuses
    the model for the account's daily allowance; for OpenRouter, the code its model put on the error
    (agents/openrouter.py: "credit_out", "key_refused", "papers_held")."""
    if daily_limit(error):
        return "daily_limit"
    return getattr(error, "account", None)


def throttled(error: Exception) -> bool:
    """Whether the service only asked to slow down for a moment (not the daily limit)."""
    return isinstance(error, ModelThrottledException) or "throttl" in type(error).__name__.lower()


@dataclass(frozen=True)
class Stop:
    """Why a draft stopped: a failure code (core/errors.py) and the model whose call failed."""
    code: str
    model: str


class DraftStopped(RuntimeError):
    """A model failed and no other takes over, so the draft stops. Raised by every call of the draft after that."""

    def __init__(self, stop: Stop):
        super().__init__(f"The draft stopped ({stop.code}) on {stop.model}.")
        self.stop = stop


class Ladder:
    """The models one run may use and the one each role is using now. Shared by every agent of the run.

    A role (lead, researcher, writer) may be asked to use a model of its own (`wanted`); the others use the
    run's model, the first of `model_ids`. `closed` are models that cannot be used at all this time (an outside
    model with no key).

    Without hand-over (the default) a role only ever uses its own model. `stopped` says why the draft stopped,
    once a call has failed twice or the account is out; a closed model stops it before it starts. `limited` is
    not used: a model refused within the hour may answer again, and if it does not the draft stops at once.

    With hand-over, a model that is refused for the day, or stops answering, is out for every role for the rest
    of the run. A role whose model is out uses the model named to come after it (`after`, by role) while that is
    in, else the first model of the list that is still in. Models `limited` or `closed`: the run starts past them."""

    def __init__(self, model_ids: list[str], limited: set[str] | frozenset[str] = frozenset(),
                 wanted: dict[str, str] | None = None, hand_over: bool = False,
                 after: dict[str, str] | None = None, closed: set[str] | frozenset[str] = frozenset()):
        self.hand_over = hand_over  # False: a model that fails is not replaced; the draft stops (`stopped`)
        self.stopped: Stop | None = None
        self.wanted = {role: model for role, model in (wanted or {}).items() if model}
        self.after = {role: model for role, model in (after or {}).items() if model}
        self.model_ids = list(dict.fromkeys([*model_ids, *self.wanted.values(), *self.after.values()]))
        self.wrote: list[str] = []                     # every model that answered a call, in order of first use
        self.steps: list[tuple[str, str, str]] = []    # (from, to, "limit" or "silent")
        self.on_step: Callable[[str, str, str], None] | None = None
        self.tokens: dict[tuple[str, str], dict[str, int]] = {}  # (role, model) -> tokens by kind, as Bedrock reports them
        self.out: set[str] = set()
        self._lock = threading.Lock()
        asked: dict[str, str] = {}  # each model asked for, with a role that asked for it
        for role in ("", *self.wanted):
            asked.setdefault(self.wanted.get(role, self.model_ids[0]), role)
        if not hand_over:
            blocked = [model_id for model_id in asked if model_id in closed]
            if blocked:  # a model it asked for cannot be used here, and none other takes its place
                self.stopped = Stop("outside_closed", blocked[0])
            return
        for model_id in self.model_ids:  # models already known to be refused or closed: the run starts past them
            if model_id in (*limited, *closed) and any(m not in self.out and m != model_id for m in self.model_ids):
                self.out.add(model_id)
        for model_id, role in asked.items():
            if model_id in self.out:
                self.steps.append((model_id, self.model_for(role), "closed" if model_id in closed else "limit"))

    def _first_in(self) -> str | None:
        """The first model still in. A model outside AWS is never fallen back on while an AWS model is in."""
        still_in = [model_id for model_id in self.model_ids if model_id not in self.out]
        return next((model_id for model_id in still_in if not is_outside(model_id)), still_in[0] if still_in else None)

    def model_for(self, role: str = "") -> str:
        """The model this role uses now: the one asked for it while that is in, then the one named to come
        after it, else the first still in. A seat of a role ("writer:7", core/runs.py writer_seat) that was asked
        for no model of its own, or no model to come after, takes its role's."""
        base = seat_role(role)
        wanted = self.wanted.get(role) or self.wanted.get(base) or self.model_ids[0]
        if wanted not in self.out:
            return wanted
        after = self.after.get(role) or self.after.get(base)
        if after and after not in self.out:
            return after
        return self._first_in() or wanted

    @property
    def current(self) -> str:
        """The model of a role that was asked for none of its own: the run's model, or what replaced it."""
        return self.model_for("")

    def answered(self, model_id: str) -> None:
        with self._lock:
            if model_id not in self.wrote:
                self.wrote.append(model_id)

    def used(self, role: str, model_id: str, usage: dict) -> None:
        """Add the tokens of one answered call, so a run that used two models is priced at each one's rate."""
        with self._lock:
            row = self.tokens.setdefault((role, model_id), dict.fromkeys(_TOKEN_NAMES, 0))
            for kind, name in _TOKEN_NAMES.items():
                row[kind] += int(usage.get(name) or 0)

    def stop(self, code: str, model_id: str) -> Stop:
        """Stop the draft: the first reason given is kept, and every later call is refused before it is sent."""
        with self._lock:
            first = self.stopped is None
            if first:
                self.stopped = Stop(code, model_id)
            stop = self.stopped
        if first:
            log.warning("the draft stops: %s on %s", code, model_id)
        return stop

    def step(self, failed: str, reason: str, role: str = "") -> str | None:
        """Take a model that failed out of the run. Returns the model the role uses now, or None when none is
        left. When another agent has already taken it out, the role's present model is returned and nothing
        else changes."""
        if not self.hand_over:
            return None
        with self._lock:
            if failed in self.out:
                return self.model_for(role)
            if not any(model_id != failed and model_id not in self.out for model_id in self.model_ids):
                return None
            self.out.add(failed)
            step = (failed, self.model_for(role), reason)
            self.steps.append(step)
        log.warning("%s %s; the run goes on with %s", failed,
                    "reached the daily limit" if reason == "limit" else "stopped answering", step[1])
        # (The reason is "limit", "silent", or "outside" for a model outside AWS that refused or did not answer.)
        if self.on_step:
            try:
                self.on_step(*step)
            except Exception:
                log.warning("the change of model could not be shown", exc_info=True)
        return step[1]


class Switching(Model):
    """One agent's model: calls the role's model on the ladder. Without hand-over, a failed call is made once more
    on the same model and then stops the draft; with it, the next model is tried when one fails."""

    def __init__(self, ladder: Ladder, make: Callable[[str], Model], role: str = ""):
        self.ladder = ladder
        self.role = role
        self._make = make
        self._models: dict[str, Model] = {}
        self._failed: dict[str, int] = {}
        self._throttled: dict[str, int] = {}

    def _model(self, model_id: str | None = None) -> Model:
        model_id = model_id or self.ladder.model_for(self.role)
        if model_id not in self._models:
            self._models[model_id] = self._make(model_id)
        return self._models[model_id]

    @property
    def config(self) -> Any:
        return self._model().get_config()

    def update_config(self, **model_config: Any) -> None:
        self._model().update_config(**model_config)

    def get_config(self) -> Any:
        return self._model().get_config()

    def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        return self._model().structured_output(output_model, prompt, system_prompt=system_prompt, **kwargs)

    def _failed_again(self, model_id: str, error: Exception) -> Exception:
        """Without hand-over: what a failed call raises. The error itself the first time, so that the agent's own
        retry makes the same call once more on the same model (a call the service asked to slow down for is
        waited out a few times); after that, or at once when the account is out, the draft stops."""
        log.warning("%s failed for the %s: %s", model_id, self.role or "run", str(error)[:200])
        out = account_out(error)
        if out:
            return DraftStopped(self.ladder.stop(out, model_id))
        count, most = (self._throttled, THROTTLE_TRIES) if throttled(error) else (self._failed, TRIES_ON_ONE_MODEL)
        count[model_id] = count.get(model_id, 0) + 1
        if count[model_id] < most:
            return error
        return DraftStopped(self.ladder.stop("model_failed", model_id))

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        while True:
            if self.ladder.stopped is not None:  # another agent's call stopped the draft: nothing more is sent
                raise DraftStopped(self.ladder.stopped)
            model_id = self.ladder.model_for(self.role)
            started = False
            try:
                async for event in self._model(model_id).stream(messages, tool_specs, system_prompt, **kwargs):
                    started = True
                    if isinstance(event, dict) and "metadata" in event:  # counted by role: a seat's with its role's
                        self.ladder.used(seat_role(self.role), model_id, event["metadata"].get("usage") or {})
                    yield event
                self._failed[model_id] = self._throttled[model_id] = 0
                self.ladder.answered(model_id)
                return
            except (ContextWindowOverflowException, DraftStopped):
                raise
            except Exception as error:
                if not self.ladder.hand_over:
                    problem = self._failed_again(model_id, error)
                    if problem is error:
                        raise
                    raise problem from error
                if is_outside(model_id):
                    # A model outside AWS gets no second try: the role moves to its AWS model at once, so a
                    # draft never waits on, or fails for, a service the agency does not run. One exception: a
                    # tool call the model itself wrote as broken JSON. The service answered, and the next try
                    # almost always comes back whole, so the agent's own retry makes the call once more on the
                    # same model before anything moves.
                    log.warning("%s did not answer for the %s: %s", model_id, self.role or "run", str(error)[:200])
                    if garbled(error) and not self._failed.get(model_id):
                        self._failed[model_id] = 1
                        raise
                    if self.ladder.step(model_id, "outside", self.role) is None or started:
                        raise
                    continue
                limit = daily_limit(error)
                self._failed[model_id] = self._failed.get(model_id, 0) + 1
                if not limit and self._failed[model_id] < TRIES_BEFORE_STEPPING:
                    raise  # the agent's own short retries come first
                if self.ladder.step(model_id, "limit" if limit else "silent", self.role) is None or started:
                    raise  # no model left; or part of an answer was already passed on, so the agent retries
                # the same call, now on the next model


def with_fallback(model_ids: list[str], make: Callable[[str, str, str], Model],
                  limited: set[str] | frozenset[str] = frozenset(), wanted: dict[str, str] | None = None,
                  hand_over: bool = False, after: dict[str, str] | None = None,
                  closed: set[str] | frozenset[str] = frozenset()):
    """A model factory (role, label) for the pipeline whose agents share one ladder. `make(model_id, role,
    label)` builds one model for one agent. `wanted` names the model a role is asked to use, when not the
    run's own, and `after` the model it moves to when that one is out. The ladder is on the factory as
    `.ladder`. `hand_over` (TB_HAND_OVER=on) restores moving to another model when one fails."""
    ladder = Ladder(model_ids, limited, wanted, hand_over, after, closed)

    def factory(role: str, label: str) -> Model:
        return Switching(ladder, lambda model_id: make(model_id, role, label), role)

    factory.ladder = ladder
    return factory
