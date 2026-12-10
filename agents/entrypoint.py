"""The agent's entry point on AgentCore Runtime.

The API calls it with {run_id, request, notes, attachment_text, model, hidden, requested}. It starts the run in
a background thread, registered with the runtime so the session stays alive while the run works, and answers at
once. The run writes status.json and the other run files to TB_DATA as it goes (see agents/stores.py).
{"action": "check_access"} answers which AWS services the agent's role may use (agents/access.py).
{"action": "assist"} looks for stored sections that support one part of a draft (agents/assist.py).
{"action": "check_outside"} says whether OpenRouter can be reached with the deployment's key (agents/openrouter.py).
{"action": "warm"} loads what a run needs (the library, the searcher, the access check) so the next run starts
at once. The same is done when the runtime starts, before the first request arrives.
"""
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from pydantic import ValidationError

from agents.stores import Settings, keyword_searcher, lesson_store, library_mirror, run_store, searcher_for
from core.files import open_files
from core.limits import limited_now
from core.runs import RunFiles, RunRequest, RunStatus, now

log = logging.getLogger("tracebright.entrypoint")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

app = BedrockAgentCoreApp()

_started: set[str] = set()
_lock = threading.Lock()


def _fail(runs: RunFiles, request: RunRequest, code: str, saved: str = "Nothing was saved.") -> None:
    status = runs.status()
    if status is None:
        stamp = now()
        status = RunStatus(run_id=request.run_id, request=request.request, model=request.model,
                           started=stamp, updated=stamp)
    runs.fail(status, code, saved)


def access_notices(access: dict[str, str]) -> tuple[list[str], set[str]]:
    """Notices for staff, and the toolsets to switch off, for the services the role may not use."""
    from agents.access import KB_NOTICE
    from toolsets import tools_module
    notices, off = [], set()
    if access.get("knowledge_base") not in ("ok", "not set"):
        notices.append(KB_NOTICE)
    if access.get("web_search") != "ok":
        web = tools_module("web-search")
        notices.append(web.NOTICE)
        off.add(web.SERVICE)
    return notices, off


ACCESS_SECONDS = 600  # the access check is remembered this long in one runtime process
_access: dict = {}
_access_lock = threading.Lock()


def remembered_access(settings: Settings, check) -> dict[str, str]:
    """The access check, made once and remembered for ten minutes: it costs about a second each time, and what
    the role may use does not change from run to run."""
    key = (settings.kb_id, settings.memory_id, check)
    with _access_lock:
        found = _access.get(key)
        if found and time.monotonic() - found[0] < ACCESS_SECONDS:
            return found[1]
    result = check(settings)
    with _access_lock:
        _access[key] = (time.monotonic(), result)
    return result


def prepare(settings: Settings, hidden: tuple[str, ...] = (), check=None):
    """What every run needs before it starts, fetched at the same time: the access check, the libraries in
    memory, the searcher. Returns (access, searcher). Safe to call again: everything is remembered."""
    if check is None:
        from agents.access import check_access as check
    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="prepare") as pool:
        access_job = pool.submit(remembered_access, settings, check)
        for place in settings.libraries:
            pool.submit(library_mirror, place)
        access = access_job.result()
    if access.get("knowledge_base") == "ok":
        searcher = searcher_for(settings.libraries, settings.kb_id, hidden)
    else:
        searcher = keyword_searcher(settings.libraries, hidden)
    return access, searcher


_warming = threading.Lock()


def warm(env=os.environ) -> None:
    """Load the code and data a run needs, so the first run on this runtime does not wait for them.
    One at a time: a second request while the first is loading waits and then finds everything loaded."""
    started = time.monotonic()
    try:
        settings = Settings.from_env(env)
        with _warming:
            import agents.pipeline  # noqa: F401  (the agent framework takes about a second to import)
            import agents.models
            agents.models.shared_session()  # the credentials every model call of this runtime will use
            prepare(settings)
            from agents import added  # keyword search over the library with the documents staff added, if any
            added.with_added(None, settings.libraries, (), added.documents(open_files(settings.data)))
        log.info("warm after %.1f s", time.monotonic() - started)
    except Exception:
        log.warning("warming up failed; the first run will load what it needs", exc_info=True)


def warm_in_background(env=os.environ) -> None:
    threading.Thread(target=warm, args=(env,), name="warm", daemon=True).start()


def run_in_background(request: RunRequest, settings: Settings, pipeline=None, factory=None, choose=None,
                      check=None, outside_make=None) -> None:
    """Everything a run needs, then the pipeline. Any failure ends the run as failed with a plain reason.
    `outside_make` replaces the real OpenRouter client in tests (agents/openrouter.door_for)."""
    if pipeline is None:
        from agents.pipeline import run_pipeline as pipeline
    if factory is None or choose is None:
        from agents.models import bedrock_factory, choose_model
        factory, choose = factory or bedrock_factory, choose or choose_model
    data = open_files(settings.data)
    runs = RunFiles(data, request.run_id)
    started = time.monotonic()
    try:
        model_id = request.model
        if not model_id:
            choice = choose(None)
            if choice is None:
                return _fail(runs, request, "model_error")
            model_id = choice.model_id
            request = request.model_copy(update={"model": model_id})
        from agents import added, openrouter  # here, not at the top: openrouter loads the agent framework
        from agents.models import factory_for
        papers = added.documents(data)  # the documents staff added; none, and nothing below changes
        # A role asked to use a model outside AWS: whether it may, and what is then left out of the whole draft.
        door = openrouter.door_for(request, settings.libraries, settings.extra, outside_make, added=papers)
        hidden, said = openrouter.without_papers(door, request.hidden)
        access, searcher = prepare(settings, hidden, check)
        papers = added.visible(papers, hidden)
        searcher = added.with_added(searcher, settings.libraries, hidden, papers)
        notices, switched_off = access_notices(access)
        notices = [*notices, *said]
        store = run_store(runs, settings.libraries, hidden, added.store_layers(papers))
        lessons = lesson_store(data, settings.memory_id) if openrouter.lessons_allowed(door) else None
        log.info("run %s ready to start after %.2f s; access %s", request.run_id, time.monotonic() - started, access)
        make_model = factory_for(request, model_id, door, limited_now(data),  # start past models refused within the hour
                                 factory)
        pipeline(request, store, runs, make_model, model_id, searcher, lessons=lessons,
                 notices=notices, switched_off=switched_off)
    except Exception:
        log.exception("run %s could not run", request.run_id)
        _fail(runs, request, "unexpected")


def start(payload: dict, env=os.environ, target=run_in_background) -> dict:
    """Check the payload, start the run's thread, and answer at once."""
    if payload.get("action") == "check_access":
        from agents import access
        return {"access": access.check_access(Settings.from_env(env))}
    if payload.get("action") == "warm":
        warm_in_background(env)
        return {"warm": True}
    if payload.get("action") == "check_outside":  # for GET /preflight: can OpenRouter be reached with the key
        from agents import openrouter
        return {"outside": openrouter.check(env)}
    if payload.get("action") == "assist":  # help on one open item of a draft; answers within about 20 s
        from agents import assist
        try:
            return assist.handle(payload, Settings.from_env(env), prepare)
        except Exception:
            log.exception("help on an open item failed")
            return {"failed": "unexpected", "notice": "Looking for a source did not work just now. Try again in a minute."}
    try:
        fields = {key: payload.get(key)
                  for key in ("run_id", "request", "notes", "attachment_text", "model", "requested", "procedure_id",
                              "setup", "mode")}
        request = RunRequest.model_validate({**fields, "hidden": payload.get("hidden") or []})
    except ValidationError:
        return {"started": False, "message": "The request to start a draft was not complete."}
    with _lock:
        if request.run_id in _started:
            return {"started": False, "run_id": request.run_id, "message": "This draft is already running."}
        _started.add(request.run_id)
    settings = Settings.from_env(env)
    task_id = app.add_async_task("tracebright_run", {"run_id": request.run_id})

    def work():
        try:
            target(request, settings)
        finally:
            app.complete_async_task(task_id)

    threading.Thread(target=work, name=f"run-{request.run_id}", daemon=True).start()
    return {"started": True, "run_id": request.run_id}


@app.entrypoint
def invoke(payload: dict) -> dict:
    return start(payload or {})


def serve() -> None:
    """Start the runtime's server, loading what a run needs while it starts."""
    if os.environ.get("TB_DATA") or os.environ.get("TB_DATA_BUCKET"):
        warm_in_background()
    app.run()


if __name__ == "__main__":
    serve()
