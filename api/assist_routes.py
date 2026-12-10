"""Help on open items: POST /runs/{id}/assist with {block_id, kind: "find_source"} looks for stored sections that
support a part of a ready draft. It answers {suggestions, sections_read, notice, model} within about 20 seconds.

The search and the model turn run on the agent runtime (agents/assist.py, the "assist" action), not here. A warm
runtime session already holds the library in memory and may search the Knowledge Base by meaning; this
function's role may not, and loading the 21 MB library bundle and building a keyword index here would add
about three seconds to every new instance. The call costs one round trip to the session the API keeps loaded
(about a second, measured with the check_access action).

Nothing the runtime sends is trusted as checked: every suggested quote is checked again here, against the same
store a draft save checks (the library and what the run saved from the web), and dropped if it fails. Staff add
a suggestion with the normal draft save, which checks it once more and marks the part as edited by staff.
Every call is recorded with the run in assist.json: what was suggested, the model, the seconds and the tokens.
"""
import importlib
import json
import logging
import re
import time
import urllib.parse
import urllib.request

from core.draft import Citation
from core.errors import message_for
from core.modes import HAIKU_55
from core.runs import RunFiles, now as stamp

from api.model_routes import offered
from api.services import Failure, Services

log = logging.getLogger(__name__)

KIND = "find_source"
SECONDS = 18        # what the runtime may spend on one call
WAIT_SECONDS = 24   # how long this function waits for its answer
MAX_SUGGESTIONS = 3
BLOCK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,40}$")
RECORD = "assist"   # runs/<id>/assist.json
RECORD_KEPT = 200

UNKNOWN_KIND = "TraceBright can only look for a source for a part of the draft."
NO_PART = "That part of the draft was not found. Reload the page and try again."
NO_WORDS = "That part has no words to look for a source for."
NOT_AVAILABLE = "Looking for a source did not work just now. Nothing was changed. Try again in a minute."
NONE_FOUND = "No stored source supports this step. It stays marked for staff."


# -- the runtime ---------------------------------------------------------------------------------------------

def ask_runtime(services: Services, payload: dict, seconds: float) -> dict | None:
    """The runtime's answer to one action, or None when runs start in this process (the local API). Raises when
    the runtime cannot be reached or does not answer within `seconds`."""
    runtime = services.start_run
    ask = getattr(runtime, "ask", None)
    if callable(ask):
        return ask(payload, seconds)
    from api.aws import AgentRuntime
    if not isinstance(runtime, AgentRuntime):
        return None
    data = json.dumps(payload).encode("utf-8")
    session = runtime.session() if callable(getattr(runtime, "session", None)) else "tracebright-helper".ljust(33, "-")
    env = runtime.env
    if env.get("TB_RUNTIME_AUTH", "jwt") == "iam":
        if runtime.agentcore is None:
            import boto3
            from botocore.config import Config
            runtime.agentcore = boto3.client("bedrock-agentcore", region_name=env.get("TB_REGION", "us-east-1"),
                                             config=Config(read_timeout=max(seconds, 60)))
        answer = runtime.agentcore.invoke_agent_runtime(
            agentRuntimeArn=env["TB_RUNTIME_ARN"], runtimeSessionId=session, payload=data, qualifier="DEFAULT",
            contentType="application/json")
        body = answer["response"].read()
    else:
        url = (f"https://bedrock-agentcore.{env.get('TB_REGION', 'us-east-1')}.amazonaws.com/runtimes/"
               + urllib.parse.quote(env["TB_RUNTIME_ARN"], safe="") + "/invocations?qualifier=DEFAULT")
        call = urllib.request.Request(url, data=data, headers={
            "Authorization": "Bearer " + runtime._access_token(), "Content-Type": "application/json",
            "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": session})
        with runtime.urlopen(call, timeout=seconds) as answer:
            body = answer.read()
    found = json.loads(body.decode("utf-8") or "null")
    return found if isinstance(found, dict) else {}


def _here(services: Services, payload: dict, store) -> dict:
    """The local API: the same help in this process. The function's package does not hold the agent code, so
    it is loaded by name, and only where runs also start in this process."""
    assist = importlib.import_module("agents.assist")
    return assist.answer_locally(payload, services.library, store, services.files)


# -- the route -----------------------------------------------------------------------------------------------

OUTSIDE_MODEL = HAIKU_55  # help through OpenRouter: Claude Haiku 5.5


def models_for(services: Services, run_model: str | None) -> list[str]:
    """The models to ask, in order, all of the provider in force: Claude Haiku 5.5 alone while the newer models
    are on (OpenRouter); else, on AWS, the run's own model unless it has reached today's limit or is not an AWS
    model, then every other AWS model that answers, as the page offers them."""
    from api.settings_routes import outside_on
    if services.outside_allowed and outside_on(services):
        return [OUTSIDE_MODEL]
    order = [m.model_id for m in offered(services)]
    if run_model in order:
        order.remove(run_model)
        order.insert(0, run_model)
    return order


def _part(draft, block_id: str, hidden: list[str]) -> dict:
    for section in draft.sections:
        for block in section.blocks:
            if block.block_id != block_id:
                continue
            if not block.text.strip():
                raise Failure(400, NO_WORDS)
            verified = [c for c in block.citations if c.check == "verified"]
            return {
                "run_id": draft.run_id, "block_id": block.block_id, "text": block.text, "kind": block.kind,
                "heading": block.heading, "actor": block.actor, "section": section.title, "title": draft.title,
                "flags": [flag.text for flag in draft.flags if flag.block_id == block_id and not flag.resolved],
                "cited": [c.section_ref for c in verified], "quotes": [c.quote for c in verified],
                "labels": [c.label for c in block.citations], "block_ids": [b.block_id for b in draft.blocks()],
                "hidden": hidden}
    raise Failure(404, NO_PART)


def _sentence(text) -> str:
    text = " ".join(str(text or "").split())[:300]
    return text if text.endswith((".", "!", "?")) else (text + "." if text else "This section bears on the step.")


def found_word_for_word(section, quote: str) -> bool:
    """The draft check's rules for a quote (checks/citation_check.check_quote): long enough, and its words stand
    in the section in order. The check's search of the source's other sections only names where a failed quote
    is; it never passes one, so it is not made here."""
    from checks.citation_check import quote_in
    from core.draft import quote_chars
    from core.settings import QUOTE_MIN_CHARS
    return section is not None and quote_chars(quote) >= QUOTE_MIN_CHARS and quote_in(quote, section.text)


def rechecked(answer: dict, store, part: dict) -> tuple[list[dict], int]:
    """The runtime's suggestions that pass the citation check here, best first, and how many were dropped. The
    label, heading and status come from the stored section, never from the answer."""
    kept, dropped, seen = [], 0, set(part["cited"])
    for item in (answer.get("suggestions") or [])[:MAX_SUGGESTIONS * 2]:
        citation = item.get("citation") if isinstance(item, dict) else None
        ref = citation.get("section_ref") if isinstance(citation, dict) else None
        quote = citation.get("quote") if isinstance(citation, dict) else None
        if not isinstance(ref, str) or not isinstance(quote, str) or ref in seen \
                or ref.partition("#")[0] in part["hidden"]:
            dropped += 1
            continue
        section = store.get(ref)
        if not found_word_for_word(section, quote):
            log.warning("a suggested quote from %s was not found word for word here; it was dropped", ref)
            dropped += 1
            continue
        seen.add(ref)
        checked = Citation(section_ref=ref, quote=quote, label=section.citation, check="verified")
        kept.append({"citation": checked.model_dump(mode="json"), "heading": section.heading,
                     "status": section.status, "why": _sentence(item.get("why"))})
        if len(kept) == MAX_SUGGESTIONS:
            break
    return kept, dropped


def _record(runs: RunFiles, entry: dict) -> None:
    """Keep what this call suggested and cost with the run. Failing to save it changes nothing staff see."""
    try:
        data = runs.read(RECORD)
        calls = data.get("calls") if isinstance(data, dict) and isinstance(data.get("calls"), list) else []
        runs.write(RECORD, {"calls": [*calls, entry][-RECORD_KEPT:]})
    except Exception:
        log.warning("help on run %s could not be recorded", runs.run_id, exc_info=True)


def assist(services: Services, request, run_id: str) -> dict:
    """POST /runs/{id}/assist. `model` names the model that answered (null when none was asked)."""
    from api import run_routes
    began = time.monotonic()
    body = request.json()
    if body.get("kind") != KIND:
        raise Failure(400, UNKNOWN_KIND)
    block_id = body.get("block_id")
    if not isinstance(block_id, str) or not BLOCK_ID.match(block_id):
        raise Failure(404, NO_PART)
    runs, status = run_routes._run(services, run_id)
    if status.state == "finalized":
        raise Failure(409, run_routes.LOCKED)
    if status.state != "ready":
        raise Failure(409, run_routes.NOT_READY)
    draft = run_routes.current_draft(runs, status)
    if draft is None:
        raise Failure(409, run_routes.NOT_READY)
    asked = runs.read("request") or {}
    hidden = [item for item in asked.get("hidden") or [] if isinstance(item, str)]
    part = _part(draft, block_id, hidden)
    models = models_for(services, status.model or draft.model)
    if not models:
        raise Failure(503, message_for("model_error"))
    store = run_routes._store_for(services, runs)
    payload = {"action": "assist", "kind": KIND, "part": part, "models": models, "seconds": SECONDS}
    try:
        answer = ask_runtime(services, payload, WAIT_SECONDS)
        if answer is None:
            answer = _here(services, payload, store)
    except Exception:
        log.exception("help on run %s did not answer", run_id)
        raise Failure(503, NOT_AVAILABLE)
    if not isinstance(answer, dict) or ("suggestions" not in answer and "failed" not in answer):
        log.error("help on run %s got an answer it does not know: %s", run_id, str(answer)[:300])
        raise Failure(503, NOT_AVAILABLE)  # a runtime still on code from before this help existed
    suggestions, dropped = ([], 0) if answer.get("failed") else rechecked(answer, store, part)
    notice = answer.get("notice") if isinstance(answer.get("notice"), str) else None
    if not suggestions and not answer.get("failed"):
        notice = NONE_FOUND
    usage = answer.get("usage") if isinstance(answer.get("usage"), dict) else {}
    _record(runs, {
        "time": stamp(), "kind": KIND, "block_id": block_id, "model": answer.get("model"),
        "models_tried": answer.get("models_tried") or [], "limited": answer.get("limited") or [],
        "seconds": round(time.monotonic() - began, 2), "runtime_seconds": answer.get("seconds"),
        "searched_seconds": answer.get("searched_seconds"), "search": answer.get("search"),
        "tokens": {"input": int(usage.get("input_tokens") or 0), "output": int(usage.get("output_tokens") or 0)},
        "sections_read": int(answer.get("sections_read") or 0), "retried": bool(answer.get("retried")),
        "suggested": [{"section_ref": s["citation"]["section_ref"], "quote": s["citation"]["quote"]} for s in suggestions],
        "dropped": dropped, "failed": answer.get("failed"), "notice": notice})
    if answer.get("failed") in ("kind", "request"):
        raise Failure(400, notice or UNKNOWN_KIND)
    if answer.get("failed"):
        if answer["failed"] == "model":
            services.models.check_again()  # so the page stops offering a model that is refusing
        raise Failure(503, notice or NOT_AVAILABLE)
    return {"suggestions": suggestions, "sections_read": int(answer.get("sections_read") or 0), "notice": notice,
            "model": answer.get("model")}
