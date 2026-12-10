"""Models outside the agency's AWS account, called through OpenRouter.

A deployment may allow them (TB_OUTSIDE_MODELS=allowed, with a key in the secret store), and staff then switch
them on or off on the page. A role asked to use one is given a model made here; every other model is made on
Bedrock as before (agents/models.py), and both sit on the run's one ladder (agents/ladder.py).

Four things are true of this path, on purpose:
- The key is read from the secret store into memory when the first such draft starts. It is never written to a
  file, a log, a run file, a status or an error message: every failure that leaves this module has the key
  taken out of its words first.
- A draft through OpenRouter stays there. A call it refuses or does not answer is made once more on the same
  model, and then the draft stops with a short reason (agents/ladder.py); when OpenRouter says the credit has
  run out or refuses the key, the draft stops at once. Each error that leaves here says which it was
  (`account`). Only where the deployment hands over (TB_HAND_OVER=on) does a role move to the same mode's
  AWS model instead.
- Unless the deployment says to send them (TB_OUTSIDE_MDRS_DOCS=send), MDRS's own working papers are left out
  of the whole draft: their sources are hidden from the run before it starts, and every prompt is searched for
  their words before it is sent. A prompt that holds any is not sent, and the draft stops.
- Where a draft was written is recorded with its usage (each model has a `provider`), not announced. A draft
  says one quiet thing only when working papers were left out, because then its content is different.
"""
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Callable, Mapping

from strands.models.model import Model
from strands.types.exceptions import ContextWindowOverflowException

from core import modes
from core.runs import ROLES, seat_role, seats
from core.settings import is_outside

log = logging.getLogger(__name__)

ADDRESS = "https://openrouter.ai/api"      # OpenRouter's address for Anthropic's own message format
KEY_ADDRESS = f"{ADDRESS}/v1/key"          # says whether a key is accepted and what credit it has left
MAX_OUTPUT_TOKENS = 32000
CONNECT_SECONDS = 10
SILENT_SECONDS = 180                       # no word at all for this long: the call is given up
TRIES = 3                                  # the first try and two more, a second apart, before a call fails
LOW_CREDIT = 0.5                           # US dollars: below this the check before a demo warns
OWN_KINDS = ("practice", "manual")         # MDRS's working papers: drafts of procedures, outlines, manuals
RUN_WORDS = 8                              # this many words in a row from a working paper are enough to know it
_WORD = re.compile(r"[a-z0-9]+")


def allowed(env: Mapping[str, str]) -> bool:
    """Whether this deployment was told it may use models outside AWS."""
    return env.get("TB_OUTSIDE_MODELS", "").strip().lower() == "allowed"


def papers_rule(env: Mapping[str, str]) -> str:
    """"send" when the deployment says MDRS's working papers may go outside, else "leave_out"."""
    return "send" if env.get("TB_OUTSIDE_MDRS_DOCS", "").strip().lower() == "send" else "leave_out"


# ---- the key -------------------------------------------------------------------------------------------------

KEY_SECONDS = 300  # the key is read again after this long, so a replaced key is picked up without a deploy
_key: dict[str, tuple[str, float]] = {}   # place -> (key, when read)
_seen: set[str] = set()                   # every key value this process has held, to take out of any words
_key_lock = threading.Lock()


def read_key(env: Mapping[str, str], client=None, fresh: bool = False) -> str | None:
    """The OpenRouter key, from the secret named in TB_OUTSIDE_KEY_SECRET (or, on one computer, the file named
    in TB_OUTSIDE_KEY_FILE). Kept in memory, and read again after a few minutes or at once with `fresh` (when
    OpenRouter says the key is not accepted), so that a key the owner replaces is taken up without a deploy.
    When it cannot be read again, the key already held is kept. None when the deployment has none."""
    name = env.get("TB_OUTSIDE_KEY_SECRET") or ""
    path = env.get("TB_OUTSIDE_KEY_FILE") or ""
    place = name or path
    if not place:
        return None
    with _key_lock:
        held = _key.get(place)
        if held and not fresh and time.monotonic() - held[1] < KEY_SECONDS:
            return held[0]
    try:
        if name:
            if client is None:
                from agents.models import shared_session
                client = shared_session().client("secretsmanager")
            value = client.get_secret_value(SecretId=name)["SecretString"].strip()
        else:
            with open(path, encoding="utf-8") as file:
                value = file.read().strip()
    except Exception as error:
        log.warning("the key for outside models could not be read (%s)", type(error).__name__)
        return held[0] if held else None
    if not value:
        return held[0] if held else None
    with _key_lock:
        _key[place] = (value, time.monotonic())
        _seen.add(value)
    return value


def forget_key() -> None:
    with _key_lock:
        _key.clear()


class OutsideFailed(RuntimeError):
    """OpenRouter refused a call or did not answer. The words never hold the key. `account` is set when trying
    again cannot help (account_problem)."""
    account: str | None = None


class MdrsTextRefused(RuntimeError):
    """A prompt held words of an MDRS working paper, so it was not sent."""
    account = "papers_held"


def _plain(error: Exception, key: str = "") -> str:
    words = f"{type(error).__name__}: {error}"
    for value in {key, *_seen}:
        if value:
            words = words.replace(value, "[key]")
    return words[:300]


def not_accepted(error: Exception) -> bool:
    """Whether OpenRouter said the key itself is not accepted (as against being busy, or out of credit)."""
    return getattr(error, "status_code", None) in (401, 403) or "authentication" in type(error).__name__.casefold()


def account_problem(error: Exception) -> str | None:
    """Why OpenRouter refused a call when trying again cannot help, as a failure code (core/errors.py):
    "credit_out" when the credit, or the key's own spending limit, has run out; "key_refused" when it does not
    accept the key. None for anything else. Credit held back for calls still in flight is not counted: OpenRouter
    says to wait (a 402 with a time to retry after), and the call is tried again as any other."""
    status = getattr(error, "status_code", None)
    words = f"{json.dumps(getattr(error, 'body', None), default=str)} {error}".lower()
    if status == 402:
        headers = getattr(getattr(error, "response", None), "headers", None) or {}
        waiting = "in_flight" in words or bool(headers.get("retry-after"))
        return None if waiting else "credit_out"
    if status == 403 and any(sign in words for sign in ("key_limit", "budget", "limit exceeded")):
        return "credit_out"
    if status == 401 or "authentication" in type(error).__name__.casefold():
        return "key_refused"
    return None


# ---- MDRS's own working papers -------------------------------------------------------------------------------

def is_own_paper(jurisdiction: str, kind: str, status: str) -> bool:
    """MDRS's own working paper: an MDRS draft, outline or manual that is not a made-up example. Public law,
    documents MDRS has published and the synthetic example manual are not."""
    return jurisdiction == "mdrs" and kind in OWN_KINDS and status != "synthetic"


def _field(section, name: str) -> str:
    return (section.get(name) if isinstance(section, dict) else getattr(section, name, "")) or ""


def words_of(text: str) -> list[str]:
    """The words of a text, in order, in small letters, without spacing or punctuation."""
    return _WORD.findall(text.lower())


def runs_of(words: list[str]):
    """Every run of RUN_WORDS words in a row, each as one number. Two texts that share a run share its number."""
    if len(words) < RUN_WORDS:
        return iter(())
    return map(hash, zip(*(words[start:] for start in range(RUN_WORDS))))


def fingerprints(text: str) -> set[int]:
    """What marks a passage: every run of eight words in a row. Any eight words copied from it give it away,
    however they are laid out or punctuated."""
    return set(runs_of(words_of(text)))


def holds(text: str, prints: set[int]) -> bool:
    """Whether this text holds any run of words the fingerprints mark."""
    return bool(prints) and not prints.isdisjoint(runs_of(words_of(text)))


def own_papers(sections, all_of_it: bool = False) -> tuple[list[str], set[int]]:
    """(source ids, fingerprints) of the MDRS working papers among these sections (objects or their saved
    form). `all_of_it` takes every section: MDRS's private library holds nothing else."""
    ids: list[str] = []
    prints: set[int] = set()
    for section in sections:
        if not (all_of_it or is_own_paper(_field(section, "jurisdiction"), _field(section, "kind"), _field(section, "status"))):
            continue
        source_id = _field(section, "source_id")
        if source_id and source_id not in ids:
            ids.append(source_id)
        prints |= fingerprints(_field(section, "text"))
    return ids, prints


_papers: dict[tuple, tuple[list[str], set[int]]] = {}
_papers_lock = threading.Lock()


def papers_of(libraries: list[str]) -> tuple[list[str], set[int]]:
    """The working papers held in these libraries, found once for the process: everything in MDRS's private
    library (every library after the first), and any working paper that sits in the public one.

    A working paper may quote a law, or use the words of the procedure template. Those words are public, and a
    prompt that holds them must not be taken for the paper. So every run of words that also stands in a
    document that is not a working paper is dropped from the fingerprints."""
    from agents.stores import library_mirror, library_sections
    key = tuple(libraries)
    with _papers_lock:
        if key in _papers:
            return _papers[key]
    started = time.monotonic()
    ids: list[str] = []
    prints: set[int] = set()
    held = []
    for position, place in enumerate(libraries):
        sections = list(library_mirror(place).sections.values()) or library_sections(place)
        more_ids, more_prints = own_papers(sections, all_of_it=position > 0)
        ids += [source_id for source_id in more_ids if source_id not in ids]
        prints |= more_prints
        held.append(sections)
    marked = len(prints)
    for sections in held:
        for section in sections:
            if _field(section, "source_id") not in ids:
                prints.difference_update(runs_of(words_of(_field(section, "text"))))
    log.info("%d working papers marked by %d runs of words (%d more are public words) in %.1f s", len(ids), len(prints),
             marked - len(prints), time.monotonic() - started)
    with _papers_lock:
        _papers[key] = (ids, prints)
    return ids, prints


def forget_papers() -> None:
    with _papers_lock:
        _papers.clear()
        _added.clear()


_added: dict[tuple, tuple[list[str], set[int]]] = {}
ADDED_KEPT = 4


def added_papers(libraries: list[str], documents) -> tuple[list[str], set[int]]:
    """(source ids, fingerprints) of the documents staff added (core/added.py): MDRS's own manuals, so working papers,
    marked as papers_of marks the others, with every run of words that also stands in a public document dropped
    (an added manual may quote a law). Found once for each set of documents in this process."""
    from agents.stores import library_mirror, library_sections
    key = (tuple(libraries), tuple(sorted(document.source_id for document in documents)))
    with _papers_lock:
        if key in _added:
            return _added[key]
    ids, prints = own_papers([section for document in documents for section in document.sections], all_of_it=True)
    papers, _ = papers_of(libraries)
    for place in libraries:
        for section in list(library_mirror(place).sections.values()) or library_sections(place):
            if _field(section, "source_id") not in papers:
                prints.difference_update(runs_of(words_of(_field(section, "text"))))
    with _papers_lock:
        while len(_added) >= ADDED_KEPT:
            _added.pop(next(iter(_added)))
        _added[key] = (ids, prints)
    return ids, prints


def _text_of(messages, system_prompt, more: dict) -> str:
    """Every word a call would send: the system prompt, the messages, and what tools gave back."""
    parts = [system_prompt or ""]
    for block in more.get("system_prompt_content") or []:
        parts.append(block.get("text", "") if isinstance(block, dict) else "")
    for message in messages or []:
        for block in message.get("content", []):
            parts.append(block.get("text", ""))
            used = block.get("toolUse") or {}
            if used:
                parts.append(json.dumps(used.get("input"), ensure_ascii=False, default=str))
            for inner in (block.get("toolResult") or {}).get("content", []):
                parts.append(inner.get("text", ""))
                if "json" in inner:
                    parts.append(json.dumps(inner["json"], ensure_ascii=False, default=str))
    return " ".join(part for part in parts if part)


# ---- the models ----------------------------------------------------------------------------------------------

class Spend:
    """What OpenRouter itself said each call cost, added up for one draft."""

    def __init__(self):
        self.usd = 0.0
        self.calls = 0
        self._lock = threading.Lock()

    def add(self, usd) -> None:
        if isinstance(usd, (int, float)) and not isinstance(usd, bool):
            with self._lock:
                self.usd += usd
                self.calls += 1


class Sealed(Model):
    """One agent's outside model. It is sent nothing that holds the words of an MDRS working paper, each call
    uses a connection of its own, and whatever goes wrong leaves here without the key in its words."""

    def __init__(self, inner: Model, prints: set[int] | frozenset = frozenset(), key: str = "",
                 new_client: Callable[[], object] | None = None, replaced: Callable[[], bool] | None = None):
        self.inner = inner
        self.prints = prints
        self._key = key
        self._new_client = new_client
        self._replaced = replaced  # reads the key again; True when it is now another key

    @property
    def config(self):
        return self.inner.get_config()

    def update_config(self, **model_config) -> None:
        self.inner.update_config(**model_config)

    def get_config(self):
        return self.inner.get_config()

    def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise OutsideFailed("Outside models are used for drafting only.")

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        if self.prints and holds(_text_of(messages, system_prompt, kwargs), self.prints):
            raise MdrsTextRefused("A prompt held words of an MDRS working paper, so it was not sent to OpenRouter.")
        # An agent may be called again on a new event loop, and a connection made on the last one cannot be
        # used there. So each call has a connection of its own, closed when the call ends.
        for attempt in (1, 2):
            client = self._new_client() if self._new_client else None
            if client is not None:
                self.inner.client = client
            begun = False
            try:
                async for event in self.inner.stream(messages, tool_specs, system_prompt, **kwargs):
                    begun = True
                    yield event
                return
            except (ContextWindowOverflowException, MdrsTextRefused):
                raise
            except Exception as error:
                # The owner may have replaced the key. Before the call fails, the key is read again, and if it is a
                # new one the same call is made once more with it.
                if attempt == 1 and not begun and not_accepted(error) and self._replaced is not None and self._replaced():
                    log.warning("OpenRouter did not accept the key; a new key was found and the call is made again")
                    continue
                failed = OutsideFailed(_plain(error, self._key))
                failed.account = account_problem(error)
                raise failed from None
            finally:
                if client is not None:
                    try:
                        await client.close()
                    except Exception:
                        pass


class _Watched:
    """A client whose answers are watched as they stream: OpenRouter says what a call cost in the event that
    closes the answer, which the model class does not pass on. Everything else is the client's own."""

    def __init__(self, inner, saw: Callable[[object], None]):
        self._inner, self._saw = inner, saw

    def __getattr__(self, name):
        return getattr(self._inner, name)

    @property
    def messages(self):
        return _WatchedMessages(self._inner.messages, self._saw)


class _WatchedMessages(_Watched):
    def stream(self, **request):
        return _WatchedStream(self._inner.stream(**request), self._saw)

    messages = None  # only the client has messages


class _WatchedStream:
    def __init__(self, manager, saw):
        self._manager, self._saw = manager, saw

    async def __aenter__(self):
        return _WatchedEvents(await self._manager.__aenter__(), self._saw)

    async def __aexit__(self, *problem):
        return await self._manager.__aexit__(*problem)


class _WatchedEvents(_Watched):
    messages = None

    def __aiter__(self):
        return self._each()

    async def _each(self):
        async for event in self._inner:
            if getattr(event, "type", "") == "message_delta":
                try:
                    self._saw(event)
                except Exception:
                    pass  # what a call cost is a record; it never stops the call
            yield event


def _cost_of(event) -> float | None:
    usage = getattr(event, "usage", None)
    return (usage.model_dump() if hasattr(usage, "model_dump") else {}).get("cost")


def _anthropic_model(model_id: str, role: str, key, spend: Spend, prints, effort: str | None = None,
                     replaced: Callable[[], bool] | None = None) -> Model:
    """`key` is the key, or a function that gives the key to use now (so a replaced key is taken up)."""
    current = key if callable(key) else (lambda: key)
    import anthropic
    from strands.models.anthropic import AnthropicModel
    from strands.models.model import CacheConfig

    def new_client():
        client = anthropic.AsyncAnthropic(base_url=ADDRESS, auth_token=current(), max_retries=TRIES - 1,
                                          timeout=anthropic.Timeout(SILENT_SECONDS, connect=CONNECT_SECONDS))
        return _Watched(client, lambda event: spend.add(_cost_of(event)))

    # No temperature, top_p or top_k, and thinking and effort left as the model has them: these models refuse the
    # first and decide the second for themselves. Writers and the lead place their own cache points, as on Bedrock.
    # `effort` says how hard the model thinks before it answers. These models think at medium unless told, and
    # thinking is output: paid for, and waited for. None leaves the model as it comes.
    more = {"params": {"extra_body": {"output_config": {"effort": effort}}}} if effort else {}
    inner = AnthropicModel(client=new_client(), model_id=model_id, max_tokens=MAX_OUTPUT_TOKENS,
                           cache_config=None if seat_role(role) in ("writer", "lead") else CacheConfig(strategy="auto"), **more)
    return Sealed(inner, prints, current(), new_client, replaced)


def without_papers(door, hidden=(), notices=()) -> tuple[tuple, list[str]]:
    """What a run through this door leaves out and says: the sources hidden from it (its own and the working
    papers), and its notices (with the door's, when it has one)."""
    opened = door is not None and door.open
    return (tuple(dict.fromkeys([*hidden, *(door.hidden if opened else ())])),
            [*notices, *([door.notice] if opened and door.notice else [])])


def lessons_allowed(door) -> bool:
    return door is None or not door.open or door.lessons


@dataclass
class Door:
    """How one draft uses outside models. `closed` holds the outside models it asked for but may not use (the
    deployment does not allow them, or has no key): the run starts past them, on AWS. When the door is open,
    `make` builds an outside model for one agent, `hidden` are the sources left out of the whole draft,
    `lessons` says whether lessons from earlier edits may be used, and `notice` is what the draft says, if anything."""
    make: Callable[[str, str, str], Model] | None = None
    closed: frozenset = frozenset()
    hidden: tuple = ()
    lessons: bool = True
    notice: str | None = None
    spend: Spend | None = None

    @property
    def open(self) -> bool:
        return self.make is not None


def door_for(request, libraries: list[str], env: Mapping[str, str],
             make: Callable[[str, str, str, list], Model] | None = None, added=()) -> Door | None:
    """The door for one draft, from its request (its model, and the model its setup names for each role), or
    None when it asked for no model outside AWS. `make(model_id, role, label, fingerprints)` replaces the real
    client in tests. `added` are the documents staff added: working papers like MDRS's own (added_papers)."""
    setup = request.setup.asked() if request.setup else {}
    outside = frozenset(model for model in (request.model, setup.get("editor_model"), *(setup.get(role) for role in ROLES),
                                            *(setup.get("writer_models") or {}).values())
                        if is_outside(model))
    if not outside:
        return None
    key = read_key(env) if allowed(env) else None
    if not allowed(env) or (key is None and make is None):
        log.warning("a draft asked for outside models, which are %s here; it stops unless hand-over is on",
                    "not allowed" if not allowed(env) else "without a key")
        return Door(closed=outside)
    rule = papers_rule(env)
    ids, prints = ([], set()) if rule == "send" else papers_of(libraries)
    if rule != "send" and added:
        more_ids, more_prints = added_papers(libraries, added)
        ids, prints = [*ids, *more_ids], prints | more_prints
    spend = Spend()
    efforts = {role: setup.get(f"{role}_effort") for role in ROLES}
    # The editor reads and marks. Told to think hard it took over 75 seconds on two drafts and handed in nothing in
    # time; thinking little it takes 10 to 20 seconds and its edits are sound. So low, unless a recipe says.
    efforts["editor"] = setup.get("editor_effort") or "low"
    efforts.update({seat: named["effort"] for seat, named in seats(setup).items()})  # writer groups of their own

    def replaced() -> bool:
        held = read_key(env)
        return read_key(env, fresh=True) not in (None, held)

    def build(model_id: str, role: str, label: str) -> Model:
        if make is not None:
            return Sealed(make(model_id, role, label, prints), prints)
        return _anthropic_model(model_id, role, lambda: read_key(env) or key, spend, prints, efforts.get(role), replaced)

    return Door(make=build, hidden=tuple(ids), lessons=rule == "send", notice=modes.OUTSIDE_NOTICE[rule], spend=spend)


# ---- the check before a demo ---------------------------------------------------------------------------------

def check(env: Mapping[str, str], fetch=None, again: bool = True) -> dict | None:
    """One line for GET /preflight: whether OpenRouter can be reached, takes the key, and has credit left. None
    when this deployment does not allow outside models. A key refused or credit run out is "failed": no draft
    through OpenRouter can be made, and none moves to AWS by itself."""
    if not allowed(env):
        return None
    name = "OpenRouter"
    key = read_key(env)
    if key is None:
        return {"name": name, "state": "failed", "text": "Its key could not be read."}
    own_fetch = fetch is None
    if fetch is None:
        def fetch():
            request = urllib.request.Request(KEY_ADDRESS, headers={"Authorization": f"Bearer {key}"})
            with urllib.request.urlopen(request, timeout=5) as answer:
                return json.loads(answer.read().decode("utf-8"))
    try:
        data = (fetch() or {}).get("data") or {}
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            if again and read_key(env, fresh=True) not in (None, key):
                return check(env, None if own_fetch else fetch, again=False)  # the key was replaced: look once more
            return {"name": name, "state": "failed", "text": "It did not accept the key."}
        return {"name": name, "state": "warning", "text": f"It answered with an error ({error.code})."}
    except Exception as error:
        log.warning("OpenRouter could not be reached: %s", _plain(error, key))
        return {"name": name, "state": "warning", "text": "It could not be reached."}
    limit, used, left = data.get("limit"), data.get("usage"), data.get("limit_remaining")
    if left is None and isinstance(limit, (int, float)) and isinstance(used, (int, float)):
        left = limit - used
    if not isinstance(left, (int, float)):
        return {"name": name, "state": "ok", "text": "Key accepted."}
    if left <= 0:
        return {"name": name, "state": "failed", "text": "Its credit has run out. Switch models in Settings."}
    if left < LOW_CREDIT:  # OpenRouter holds back credit for every call in flight, so a thin balance refuses calls
        return {"name": name, "state": "warning", "text": f"Only {left:.2f} USD of credit is left."}
    return {"name": name, "state": "ok", "text": f"Key accepted; {left:.2f} USD of credit left."}
