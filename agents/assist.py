"""Help on one open item of a draft: stored sections whose words support a part that has no authority, or that
names a law it does not cite.

Code searches first, all at the same time: by meaning with several phrasings of the part, and a direct look-up
of any section the part or its flags name. The best sections go straight into one model turn, which picks the
words in each that support the part, or says none does. Code then checks every quote with the same check as a
draft's citations and drops any that fail. When the best one fails, the model is asked once more. At most three
suggestions come back, best first; none is a normal answer. Help never marks anything verified by itself: staff
add a suggestion with the normal draft save, which checks it again (checks/staff_check.py).

The runtime answers it as the "assist" action (agents/entrypoint.py), where the library is already in memory
and search by meaning is allowed. A local API runs it in its own process. The model is one of the provider in
force: Claude Haiku 5.5 through OpenRouter (openrouter_converse) when the newer models are in use, else the AWS
models as before (bedrock_converse); never the other provider.
"""
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Mapping

from pydantic import BaseModel, ValidationError

from agents import trail
from checks.citation_check import check_quote, missing_numbers, numbers_in
from checks.named import named_in, series
from core.layers import LayeredFiles
from core.runs import ReadLog, RunFiles
from core.search import Searcher, SearchHit
from core.sources import Section, SourceStore
from core.settings import QUOTE_MAX_CHARS

log = logging.getLogger(__name__)

KIND = "find_source"
MAX_SUGGESTIONS = 3
SECTIONS_SHOWN = 6        # sections read into the model's turn
WINDOW_CHARS = 5000       # of one section's text; a longer section is shown around the words that match the part
HITS_PER_SEARCH = 6
SECONDS = 18              # the whole call, searches and model turns; the API waits a little longer
MAX_SECONDS = 25
TURN_SECONDS_LEFT = 4     # a model turn is not started with less time than this left
RETRY_SECONDS_LEFT = 7    # nor the one retry
MAX_OUTPUT_TOKENS = 1200
OUTSIDE_OUTPUT_TOKENS = 4000  # through OpenRouter the model thinks a little first, and its thinking counts here
RRF = 10                  # rank fusion: a section's score is the sum of 1 / (RRF + rank) over the searches
MAX_STARTS = 120          # places a window may start in one long section

NONE_FOUND = "No stored source supports this step. It stays marked for staff."
NO_MODEL = "TraceBright could not reach a model just now, so it did not look. Try again in a minute."
WORDS_ONLY = "Search by meaning was not available, so the library was searched by its words alone."
SKIP_KINDS = {"template"}  # the MDRS template is the shape of a procedure, not an authority for one

# The kinds of source an audit step most often rests on (agents/survey.py lists them all).
FILTERS = [("federal", "law"), ("mississippi", "rule"), ("mississippi", "law"), ("mdrs", "manual"),
           ("federal", "guidance"), ("federal", "standard")]

SYSTEM = ("You help audit staff at a state agency find stored source text that supports one part of a draft "
          "procedure. Code checks every quote you give word for word against the stored text, so copy exactly. "
          "Staff decide what to cite; you only suggest.")

TOOL = {"toolSpec": {
    "name": "suggest",
    "description": "Hand in the sections that support the part, best first. An empty list means none does.",
    "inputSchema": {"json": {
        "type": "object",
        "properties": {"suggestions": {"type": "array", "maxItems": MAX_SUGGESTIONS, "items": {
            "type": "object",
            "properties": {
                "section": {"type": "integer", "description": "The number of the section, as in [2]."},
                "quote": {"type": "string", "description": "One passage copied word for word from that section."},
                "why": {"type": "string", "description": "One plain sentence: what the section says that supports the part."}},
            "required": ["section", "quote", "why"]}}},
        "required": ["suggestions"]}}}}


class Part(BaseModel):
    """What the API sends about the part staff asked about."""
    run_id: str
    block_id: str
    text: str
    kind: str = "step"
    heading: str | None = None
    actor: str | None = None
    section: str = ""          # the template section's title, for example "Procedure"
    title: str = ""            # the draft's title
    flags: list[str] = []      # the open flags on the part
    cited: list[str] = []      # section refs the part already cites
    quotes: list[str] = []     # the part's verified quotes: the number rule counts them with a new one
    labels: list[str] = []     # the part's citation labels and source notes
    block_ids: list[str] = []  # every block id of the draft, so "7.1" in the text is not read as a number
    hidden: list[str] = []     # sources the run left out


Converse = Callable[[str, str, list, float], dict]  # (model id, system, messages, seconds) -> Bedrock's answer


# -- code searches first -------------------------------------------------------------------------------------

def _plain(text: str, limit: int = 700) -> str:
    return " ".join(text.split())[:limit]


def searches(part: Part) -> list[tuple[str, str | None, str | None]]:
    """(query, jurisdiction, kind) for every search, run at the same time: the part's own words, the part with
    the draft's title, and the part against each kind of source a step most often rests on."""
    text = _plain(part.text)
    framed = _plain(f"{part.title}: {part.heading + '. ' if part.heading else ''}{part.text}") if part.title else None
    found = [(text, None, None)]
    if framed and framed != text:
        found.append((framed, None, None))
    found += [(text, jurisdiction, kind) for jurisdiction, kind in FILTERS]
    return found


def _only_match(named, index: dict[str, str]) -> str | None:
    """The one section whose citation matches a name the citation index does not hold as written ("§ 25-65-9"
    is held as "Mississippi Code § 25-65-9"). None when no section or more than one matches."""
    refs = {ref for key, ref in index.items() if re.search(named.wanted, key)}
    return refs.pop() if len(refs) == 1 else None


def named_sections(part: Part, store: SourceStore) -> list[Section]:
    """Held sections the part or its flags name, such as "34 CFR 361.41" or "§ 25-65-9", in the order named."""
    words = " ".join([part.text, *part.flags])
    found: dict[str, Section] = {}
    index = None
    for named in named_in(words):
        try:
            section = store.find_by_citation(named.name)
            if section is None:
                index = index if index is not None else (store.files.read(store.INDEX) or {})
                ref = _only_match(named, index)
                section = store.get(ref) if ref else None
        except Exception:
            log.warning("looking up %s failed", named.name, exc_info=True)
            section = None
        if section is not None:
            found.setdefault(section.ref, section)
    for name in trail.citations_in(words):
        section = store.find_by_citation(name)
        if section is not None:
            found.setdefault(section.ref, section)
    return list(found.values())


def candidates(part: Part, store: SourceStore, searcher: Searcher | None,
               pool: ThreadPoolExecutor) -> tuple[list[Section], bool]:
    """The sections to read into the model's turn, best first, and whether any search failed. Sections the
    part names come first; then sections by rank fusion over every search. Sections the part already cites,
    hidden sources and the template are left out."""
    skip = set(part.cited)
    hidden = set(part.hidden)
    failed = False

    def search(query) -> list[SearchHit]:
        nonlocal failed
        text, jurisdiction, kind = query
        try:
            return searcher.search(text, jurisdiction=jurisdiction, kind=kind, max_results=HITS_PER_SEARCH)
        except Exception:
            log.warning("a search for help on %s failed", part.block_id, exc_info=True)
            failed = True
            return []

    named = pool.submit(named_sections, part, store)
    results = list(pool.map(search, searches(part))) if searcher is not None else []
    score: dict[str, float] = {}
    for hits in results:
        for rank, hit in enumerate(hits):
            score[hit.section_ref] = score.get(hit.section_ref, 0.0) + 1.0 / (RRF + rank)
    ranked = sorted(score, key=lambda ref: -score[ref])
    sections: dict[str, Section] = {}
    for section in named.result():
        sections.setdefault(section.ref, section)
    wanted = [ref for ref in ranked if ref not in sections and ref not in skip and ref.partition("#")[0] not in hidden]
    for ref, section in zip(wanted, pool.map(store.get, wanted[:SECTIONS_SHOWN * 2])):
        if len(sections) >= SECTIONS_SHOWN:
            break
        if section is not None and section.kind not in SKIP_KINDS:
            sections.setdefault(ref, section)
    shown = [s for s in sections.values() if s.ref not in skip and s.source_id not in hidden][:SECTIONS_SHOWN]
    return shown, failed


_WORD = re.compile(r"[a-z]{4,}|\d+(?:\.\d+)*")


def window(section: Section, part: Part, size: int = WINDOW_CHARS) -> str:
    """The section's text, or for a long one the stretch of `size` characters, starting at a paragraph, that holds
    most of the part's words. Every word shown is the section's own, so a quote from it is found word for word."""
    text = section.text
    if len(text) <= size:
        return text
    wanted = set(_WORD.findall(part.text.casefold()))
    starts = [0] + [match.end() for match in re.finditer(r"\n\s*\n", text) if match.end() < len(text) - 200]
    if len(starts) > MAX_STARTS:
        starts = starts[::-(-len(starts) // MAX_STARTS)]

    def hits(start: int) -> int:
        return len(wanted & set(_WORD.findall(text[start:start + size].casefold())))

    best = max(starts, key=lambda start: (hits(start), -start))
    piece = text[best:best + size]
    if best + size < len(text):
        piece = piece[:piece.rfind(" ")] if " " in piece else piece
    return ("[earlier text not shown]\n" if best else "") + piece + ("\n[later text not shown]" if best + size < len(text) else "")


def _numbers(part: Part) -> list[str]:
    return list(dict.fromkeys(numbers_in(part.text, tuple(part.block_ids), tuple(part.labels))))


def prompt(part: Part, shown: list[Section]) -> str:
    """The model's one turn: the part, then the sections code found, each numbered."""
    who = f", done by {part.actor}" if part.actor else ""
    lines = [f"The draft procedure: {part.title or 'untitled'}",
             f"Template section: {part.section or 'not given'}",
             f"The part ({part.kind}{who}):", f"“{_plain(part.text, 2000)}”"]
    if part.flags:
        lines += ["Open points on this part:", *[f"- {_plain(flag, 400)}" for flag in part.flags]]
    named = [n.name for n in named_in(part.text)]
    if named:
        lines.append(f"The part names {series(named)}. A section that is one of these is the first place to look.")
    numbers = _numbers(part)
    if numbers:
        lines.append(f"The part states {series(numbers)}. A quote supports a number only if it contains it.")
    lines += ["", "Sections from TraceBright's library, found by search:"]
    for n, section in enumerate(shown, 1):
        note = f"; {section.status_note}" if section.status_note else ""
        lines += ["", f"[{n}] {section.citation} ({section.heading}). Status: {section.status}{note}. "
                      f"Jurisdiction: {section.jurisdiction}; kind: {section.kind}.", window(section, part)]
    lines += ["", (
        "Pick the sections whose words support what the part says, best first, at most three. A section supports "
        "the part only when its words require, allow or describe the same thing the part states. A section on a "
        "related topic that does not say it is not support, and neither is one that says something different "
        "(another time limit, another frequency, another person or another step): leave those out. If no "
        "section supports the part, hand in an empty list: that is a normal and useful answer."),
        ("For each section you pick, copy the one passage from it, word for word, that supports the part most "
         "directly: 20 to 400 characters, one continuous passage, no ellipses, nothing added, left out or "
         "changed, and never across a line marked as not shown."),
        ("For each, write why: one plain sentence of 25 words or fewer saying what the section says that "
         "supports the part. Do not call it verified or correct. When the section is one of MDRS's own "
         "documents, say it is MDRS practice, not law."),
        "Answer by calling the tool suggest."]
    return "\n".join(lines)


# -- one model turn, then code checks every quote --------------------------------------------------------

def per_day(error: Exception) -> bool:
    """The account's daily token allowance for the model is used up (as agents/runner.ModelFailed reads it)."""
    return "per day" in str(error).lower()


_clients: dict[float, object] = {}
_clients_lock = threading.Lock()


def bedrock_converse(model_id: str, system: str, messages: list, seconds: float) -> dict:
    """One Bedrock converse call that must answer within `seconds`, with the suggest tool required."""
    from botocore.config import Config
    from agents.models import shared_session
    wait = max(2.0, round(seconds))
    with _clients_lock:
        client = _clients.get(wait)
        if client is None:
            client = _clients[wait] = shared_session().client(
                "bedrock-runtime", config=Config(read_timeout=wait, connect_timeout=3, retries={"max_attempts": 1}))
    return client.converse(
        modelId=model_id, system=[{"text": system}], messages=messages,
        toolConfig={"tools": [TOOL], "toolChoice": {"tool": {"name": "suggest"}}},
        inferenceConfig={"maxTokens": MAX_OUTPUT_TOKENS, "temperature": 0})


# -- the same turn through OpenRouter ------------------------------------------------------------------------

def _anthropic_tool() -> dict:
    spec = TOOL["toolSpec"]
    return {"name": spec["name"], "description": spec["description"], "input_schema": spec["inputSchema"]["json"]}


def _to_anthropic(messages: list) -> list:
    """The conversation, in Bedrock's shape, in the shape OpenRouter's Anthropic messages take. An answer that came
    from OpenRouter goes back as it came (`raw`), its thinking included."""
    out = []
    for message in messages:
        if message.get("raw"):
            out.append({"role": message["role"], "content": message["raw"]})
            continue
        content = []
        for block in message.get("content") or []:
            if "text" in block:
                content.append({"type": "text", "text": block["text"]})
            elif "toolUse" in block:
                used = block["toolUse"]
                content.append({"type": "tool_use", "id": used["toolUseId"], "name": used["name"], "input": used["input"]})
            elif "toolResult" in block:
                result = block["toolResult"]
                content.append({"type": "tool_result", "tool_use_id": result["toolUseId"], "is_error": result.get("status") == "error",
                                "content": [{"type": "text", "text": part.get("text", "")} for part in result.get("content") or []]})
        out.append({"role": message["role"], "content": content})
    return out


def _from_anthropic(answer) -> dict:
    """OpenRouter's answer in the shape bedrock_converse gives, with the answer as it came kept for the retry."""
    content, raw = [], []
    for block in answer.content:
        kind = getattr(block, "type", "")
        if kind == "text":
            content.append({"text": block.text})
            raw.append({"type": "text", "text": block.text})
        elif kind == "tool_use":
            content.append({"toolUse": {"toolUseId": block.id, "name": block.name, "input": block.input}})
            raw.append({"type": "tool_use", "id": block.id, "name": block.name, "input": block.input})
        elif kind == "thinking":
            raw.append({"type": "thinking", "thinking": block.thinking, "signature": block.signature})
        elif kind == "redacted_thinking":
            raw.append({"type": "redacted_thinking", "data": block.data})
    used = answer.usage
    read = int(getattr(used, "cache_read_input_tokens", 0) or 0) + int(getattr(used, "cache_creation_input_tokens", 0) or 0)
    return {"output": {"message": {"role": "assistant", "content": content, "raw": raw}},
            "usage": {"inputTokens": int(used.input_tokens or 0) + read, "outputTokens": int(used.output_tokens or 0)}}


def openrouter_converse(env: Mapping[str, str], prints: set[int] | frozenset = frozenset(), client_for=None) -> Converse:
    """One turn through OpenRouter, answered in the shape bedrock_converse gives. The suggest tool is offered and
    the prompt asks for it; it is not forced, since these models think before they answer. The key is read as
    for a draft and never leaves in any words. A turn that holds words of an MDRS working paper (`prints`, where
    the deployment leaves them out) is not sent. `client_for(key, seconds)` replaces the real client in tests."""
    from agents import openrouter

    def converse(model_id: str, system: str, messages: list, seconds: float) -> dict:
        key = openrouter.read_key(env) if openrouter.allowed(env) else None
        if key is None:
            raise openrouter.OutsideFailed("OpenRouter is not set up here, or its key could not be read.")
        if prints and openrouter.holds(openrouter._text_of(messages, system, {}), prints):
            raise openrouter.MdrsTextRefused("A turn held words of an MDRS working paper, so it was not sent.")
        if client_for is None:
            import anthropic
            client = anthropic.Anthropic(base_url=openrouter.ADDRESS, auth_token=key, max_retries=0,
                                         timeout=anthropic.Timeout(max(2.0, seconds), connect=openrouter.CONNECT_SECONDS))
        else:
            client = client_for(key, seconds)
        try:
            answer = client.messages.create(
                model=model_id, max_tokens=OUTSIDE_OUTPUT_TOKENS, system=system, messages=_to_anthropic(messages),
                tools=[_anthropic_tool()], tool_choice={"type": "auto"}, extra_body={"output_config": {"effort": "low"}})
        except Exception as error:
            raise openrouter.OutsideFailed(openrouter._plain(error, key)) from None
        finally:
            try:
                client.close()
            except Exception:
                pass
        return _from_anthropic(answer)

    return converse


def _for_provider(models: list[str], env: Mapping[str, str], libraries: list[str], part: "Part",
                  converse: Converse, added=()) -> tuple[list[str], Converse, "Part"]:
    """The models, the way to call them and the part, for the provider in force. When the API asks for a model
    outside AWS, only such models are asked, through OpenRouter, and where the deployment leaves MDRS's working
    papers out their sources are hidden from the search and their words from every turn. Otherwise as asked."""
    from core.settings import is_outside
    if not any(is_outside(model) for model in models):
        return models, converse, part
    if converse is not bedrock_converse:  # tests give their own
        return [m for m in models if is_outside(m)], converse, part
    from agents import openrouter
    prints: set[int] = set()
    if openrouter.allowed(env) and openrouter.papers_rule(env) == "leave_out":
        ids, prints = openrouter.papers_of(libraries)
        if added:  # the documents staff added are MDRS's own papers too
            more_ids, more_prints = openrouter.added_papers(libraries, added)
            ids, prints = [*ids, *more_ids], prints | more_prints
        part = part.model_copy(update={"hidden": list(dict.fromkeys([*part.hidden, *ids]))})
    return [m for m in models if is_outside(m)], openrouter_converse(env, prints), part


def _tool_use(response: dict) -> dict | None:
    for part in ((response.get("output") or {}).get("message") or {}).get("content") or []:
        if "toolUse" in part and part["toolUse"].get("name") == "suggest":
            return part["toolUse"]
    return None


def _picked(tool_use: dict | None) -> list[dict]:
    items = ((tool_use or {}).get("input") or {}).get("suggestions") or []
    return [item for item in items if isinstance(item, dict)][:MAX_SUGGESTIONS * 2]


class _Turns:
    """The model turns of one call: the models tried in order, tokens used, the conversation so far."""

    def __init__(self, converse: Converse, models: list[str], deadline: float, on_limit: Callable[[str], None]):
        self.converse, self.models, self.deadline, self.on_limit = converse, models, deadline, on_limit
        self.model: str | None = None
        self.limited: list[str] = []
        self.tried: list[str] = []
        self.usage = {"input_tokens": 0, "output_tokens": 0}
        self.messages: list = []

    def left(self) -> float:
        return self.deadline - time.monotonic()

    def _count(self, response: dict) -> None:
        used = response.get("usage") or {}
        self.usage["input_tokens"] += int(used.get("inputTokens") or 0)
        self.usage["output_tokens"] += int(used.get("outputTokens") or 0)

    def first(self, text: str) -> dict | None:
        """The first turn, on the first model that answers in time."""
        for model_id in self.models:
            if self.left() < TURN_SECONDS_LEFT:
                break
            self.tried.append(model_id)
            messages = [{"role": "user", "content": [{"text": text}]}]
            try:
                response = self.converse(model_id, SYSTEM, messages, self.left())
            except Exception as error:
                if per_day(error):
                    self.limited.append(model_id)
                    try:
                        self.on_limit(model_id)
                    except Exception:
                        log.warning("the daily limit of %s could not be recorded", model_id, exc_info=True)
                log.warning("help from %s failed: %s: %s", model_id, type(error).__name__, str(error)[:300])
                continue
            self._count(response)
            used = _tool_use(response)
            if used is None:
                log.warning("help from %s came back without the suggest tool", model_id)
                continue
            self.model = model_id
            self.messages = [*messages, response["output"]["message"]]
            return used
        return None

    def again(self, tool_use: dict, feedback: str) -> dict | None:
        """The one retry, on the model that answered, told which quotes were not found."""
        if self.model is None or self.left() < RETRY_SECONDS_LEFT:
            return None
        messages = [*self.messages, {"role": "user", "content": [
            {"toolResult": {"toolUseId": tool_use["toolUseId"], "content": [{"text": feedback}], "status": "error"}}]}]
        try:
            response = self.converse(self.model, SYSTEM, messages, self.left())
        except Exception as error:
            log.warning("the retry of help from %s failed: %s", self.model, type(error).__name__)
            return None
        self._count(response)
        return _tool_use(response)


def _number_note(missing: list[str]) -> str:
    if not missing:
        return ""
    return (f"; it does not state {series(missing)}, so {'that number stays' if len(missing) == 1 else 'those numbers stay'}"
            " marked for staff")


def _sentence(text: str, limit: int = 240) -> str:
    text = " ".join(str(text).split()).strip()
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(",;:")
    return text.rstrip(".") if text else "This section bears on the step"


def checked(picked: list[dict], shown: list[Section], store: SourceStore, part: Part) -> tuple[list[dict], list[str]]:
    """The suggestions whose quotes code found word for word in their sections, best first, and a line for each
    one that failed. A suggestion that leaves a number of the part unsupported comes after those that do not,
    and says so."""
    read = ReadLog()
    for section in shown:
        read.add(section.ref)
    kept, failed, seen = [], [], set()
    for item in picked:
        number = item.get("section")
        quote = str(item.get("quote") or "").strip()
        if not isinstance(number, int) or not 1 <= number <= len(shown):
            failed.append(f"[{number}] is not one of the numbered sections.")
            continue
        section = shown[number - 1]
        if section.ref in seen:
            continue
        result = check_quote(section.ref, quote, store, read)
        if not result.ok or len(quote) > QUOTE_MAX_CHARS:
            failed.append(f"[{number}] “{_plain(quote, 300)}” was not found word for word in {section.citation}.")
            continue
        seen.add(section.ref)
        missing = missing_numbers(part.text, [*part.quotes, quote], tuple(part.block_ids),
                                  [*part.labels, section.citation, section.status_note])
        kept.append({
            "citation": {"section_ref": section.ref, "quote": quote, "label": section.citation, "check": "verified",
                         "reason": None},
            "heading": section.heading, "status": section.status,
            "why": _sentence(item.get("why") or "") + _number_note(missing) + ".",
            "_missing": bool(missing)})
    kept.sort(key=lambda item: item["_missing"])
    for item in kept:
        del item["_missing"]
    return kept[:MAX_SUGGESTIONS], failed


# -- the whole call ------------------------------------------------------------------------------------------

def find_source(part: Part, store: SourceStore, searcher: Searcher | None, models: list[str],
                converse: Converse = bedrock_converse, seconds: float = SECONDS,
                on_limit: Callable[[str], None] = lambda model_id: None) -> dict:
    """{suggestions, sections_read, notice, model, models_tried, limited, usage, seconds, searched}.
    `failed` is set, with a plain notice, when no model answered: then nothing was looked at."""
    started = time.monotonic()
    deadline = started + min(max(seconds, TURN_SECONDS_LEFT), MAX_SECONDS)
    with ThreadPoolExecutor(max_workers=len(FILTERS) + 3, thread_name_prefix="assist") as pool:
        shown, search_failed = candidates(part, store, searcher, pool)
    searched = round(time.monotonic() - started, 2)
    result = {"suggestions": [], "sections_read": len(shown), "notice": None, "model": None, "models_tried": [],
              "limited": [], "usage": {"input_tokens": 0, "output_tokens": 0}, "searched_seconds": searched}
    if not shown:
        result.update(notice=NONE_FOUND, seconds=round(time.monotonic() - started, 2))
        return result
    turns = _Turns(converse, models, deadline, on_limit)
    used = turns.first(prompt(part, shown))
    result.update(models_tried=turns.tried, limited=turns.limited)
    if used is None:
        result.update(failed="model", notice=NO_MODEL, usage=turns.usage, seconds=round(time.monotonic() - started, 2))
        return result
    picked = _picked(used)
    kept, failed = checked(picked, shown, store, part)
    best_failed = bool(picked) and (not kept or kept[0]["citation"]["section_ref"] != _ref_of(picked[0], shown))
    retried = False
    if failed and best_failed:
        again = turns.again(used, "Code did not find these quotes word for word:\n" + "\n".join(failed) + (
            "\nCopy the exact words from the section as shown, or leave that suggestion out. Call suggest again "
            "with your whole list, best first."))
        retried = again is not None
        if again is not None:
            more, _ = checked(_picked(again), shown, store, part)
            kept = _merged(more, kept)
    result.update(suggestions=kept, model=turns.model, usage=turns.usage, retried=retried,
                  notice=None if kept else NONE_FOUND, seconds=round(time.monotonic() - started, 2))
    if search_failed and kept:
        result["notice"] = WORDS_ONLY
    return result


def _ref_of(item: dict, shown: list[Section]) -> str | None:
    number = item.get("section")
    return shown[number - 1].ref if isinstance(number, int) and 1 <= number <= len(shown) else None


def _merged(first: list[dict], second: list[dict]) -> list[dict]:
    """The retry's suggestions, then any earlier ones it dropped, one per section."""
    seen, merged = set(), []
    for item in [*first, *second]:
        ref = item["citation"]["section_ref"]
        if ref not in seen:
            seen.add(ref)
            merged.append(item)
    return merged[:MAX_SUGGESTIONS]


# -- where it runs -------------------------------------------------------------------------------------------

class _Captures:
    """What one run saved from the web, read-only: its folder is listed once, then only files that are there are
    read. Anything the store writes (a rebuilt index) is kept in memory."""

    def __init__(self, files, names: set[str] | None = None, prefix: str = ""):
        self.files = files
        self.prefix = prefix
        self.names = set(files.keys("")) if names is None else names
        self.written: dict = {}

    def read(self, key: str):
        if key in self.written:
            return self.written[key]
        return self.files.read(key) if self.prefix + key in self.names else None

    def write(self, key: str, value) -> None:
        self.written[key] = value

    def keys(self, prefix: str = ""):
        wanted = prefix.strip("/")
        start = f"{self.prefix}{wanted}/" if wanted else self.prefix
        found = {name[len(self.prefix):] for name in self.names if name.startswith(start)}
        found |= {key for key in self.written if (self.prefix + key).startswith(start)}
        return iter(sorted(found))

    def child(self, prefix: str) -> "_Captures":
        return _Captures(self.files.child(prefix), self.names, f"{self.prefix}{prefix.strip('/')}/")


def run_store(runs: RunFiles, bases: list, hidden: tuple[str, ...] = ()) -> SourceStore:
    """The libraries with what this run saved from the web first, as the draft's own check and the save read
    them. Nothing is written to the run or the libraries."""
    try:
        captures = _Captures(runs.files.child("store"))
    except Exception:
        log.warning("what run %s saved could not be listed; using the libraries alone", runs.run_id, exc_info=True)
        captures = _Captures(runs.files.child("store"), set())
    return SourceStore(LayeredFiles(captures, list(bases), hidden))


def _part_and_models(payload: dict) -> tuple[Part, list[str], float]:
    part = Part.model_validate(payload.get("part") or {})
    models = [m for m in payload.get("models") or [] if isinstance(m, str)][:6]
    try:
        seconds = float(payload.get("seconds") or SECONDS)
    except (TypeError, ValueError):
        seconds = SECONDS
    return part, models, min(seconds, MAX_SECONDS)


def _fell_back(searcher) -> bool:
    while searcher is not None:
        if getattr(searcher, "failed", False):
            return True
        searcher = getattr(searcher, "searcher", None)
    return False


def handle(payload: dict, settings, prepare, converse: Converse = bedrock_converse) -> dict:
    """The runtime's "assist" action. `prepare` is agents.entrypoint.prepare: the access check, the libraries in
    memory and the searcher, all remembered once the runtime is warm."""
    from agents.stores import library_mirror
    from core.files import open_files
    from core.limits import remember_limit
    if payload.get("kind") != KIND:
        return {"failed": "kind", "notice": "TraceBright cannot help with that kind of item."}
    try:
        part, models, seconds = _part_and_models(payload)
    except ValidationError:
        return {"failed": "request", "notice": "The request for help was not complete."}
    from agents import added
    began = time.monotonic()
    data = open_files(settings.data)
    papers = added.documents(data)
    models, converse, part = _for_provider(models, settings.extra, settings.libraries, part, converse, papers)
    hidden = tuple(part.hidden)
    access, searcher = prepare(settings, hidden)
    papers = added.visible(papers, hidden)
    searcher = added.with_added(searcher, settings.libraries, hidden, papers)
    store = run_store(RunFiles(data, part.run_id),
                      [*(library_mirror(place) for place in settings.libraries), *added.store_layers(papers)], hidden)
    prepared = time.monotonic() - began
    result = find_source(part, store, searcher, models, converse, seconds - prepared,
                         lambda model_id: remember_limit(data, model_id))
    result["prepared_seconds"] = round(prepared, 2)
    result["search"] = "meaning" if access.get("knowledge_base") == "ok" and not _fell_back(searcher) else "words"
    return result


_local: dict = {}
_local_lock = threading.Lock()


def answer_locally(payload: dict, library: SourceStore, store: SourceStore, data_files,
                   converse: Converse = bedrock_converse) -> dict:
    """The same call in the API's own process, for the local API: search by meaning when the Knowledge Base can
    be found with the signed-in profile, else by words over the library folders."""
    from agents import added
    from agents.stores import find_kb_id, searcher_for
    from core.limits import remember_limit
    if payload.get("kind") != KIND:
        return {"failed": "kind", "notice": "TraceBright cannot help with that kind of item."}
    try:
        part, models, seconds = _part_and_models(payload)
    except ValidationError:
        return {"failed": "request", "notice": "The request for help was not complete."}
    bases = getattr(library.files, "bases", [library.files])
    places = [str(base.root) for base in bases if getattr(base, "root", None) is not None]
    import os
    papers = added.documents(data_files)
    models, converse, part = _for_provider(models, os.environ, places, part, converse, papers)
    hidden = tuple(part.hidden)
    with _local_lock:
        if "kb" not in _local:
            _local["kb"] = find_kb_id()
        key = (tuple(places), hidden)
        if key not in _local:
            _local[key] = searcher_for(places, _local["kb"], hidden) if places else None
        searcher = _local[key]
    searcher = added.with_added(searcher, places, hidden, added.visible(papers, hidden)) if places else searcher
    result = find_source(part, store, searcher, models, converse, seconds,
                         lambda model_id: remember_limit(data_files, model_id))
    result["search"] = "meaning" if _local["kb"] and not _fell_back(searcher) else "words"
    return result
