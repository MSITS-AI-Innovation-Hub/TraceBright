"""Starting runs, reading them, saving and finalizing drafts, and the Word file.

The Word export, the checks of staff edits and learning from them are imported when a draft is saved, finalized or
downloaded, not with this module: the run list, the board and a draft's view are answered on a new instance without
them (python-docx and lxml alone take about a tenth of a second to load there)."""
import logging
import re
import threading
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from pydantic import ValidationError

from core import prices
from core.draft import Draft
from core.errors import message_for
from core.layers import LayeredFiles
from core.runs import FINISHED, RunFiles, RunRequest, RunStatus, now as stamp, received, typical_seconds
from core.runs import ROLES, STEPS, Setup
from core import modes
from core.settings import EFFORTS, PARTS_MOST, SECTIONS_MOST
from core.settings import MODELS, is_outside
from core.sources import SourceStore

from api import changes
from api.archive import is_archived
from api.http import Response
from api.wire import FINALIZED_DRAFT, FINISHED_TIMELINE
from api.attachments import attachment_text, checked_text
from api.limits import remember_limit
from api.model_routes import offered
from api.procedure_routes import checked_procedure, procedure_of
from api.services import Failure, Services, StartFailed
from api.settings_routes import outside_on
from api.stalled import STALLED_AFTER_MINUTES, close_if_stalled

log = logging.getLogger(__name__)

RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
SOURCE_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
MAX_HIDDEN = 5
BAD_HIDE = "The list of sources to leave out is not in the expected format."
MAX_REQUEST_CHARS = 4000
MAX_NOTES_CHARS = 8000
LIST_LIMIT = 30
LINK_SECONDS = 600
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
NOT_FOUND = "This draft was not found. It may have been removed."
LOCKED = "This procedure is finalized and can no longer be changed."
NOT_READY = "The draft is not ready yet."


def _dump(model) -> dict:
    return model.model_dump(mode="json")


def _run(services: Services, run_id: str) -> tuple[RunFiles, RunStatus]:
    if not RUN_ID.match(run_id) or ".." in run_id:
        raise Failure(404, NOT_FOUND)
    runs = RunFiles(services.files, run_id)
    status = runs.status()
    if status is None:
        raise Failure(404, NOT_FOUND)
    return runs, close_if_stalled(runs, status, services.now())


def current_draft(runs: RunFiles, status: RunStatus) -> Draft | None:
    """What staff see: the final draft, else their saved edits, else what the agent wrote."""
    if status.state not in ("ready", "finalized"):
        return None
    for name in ("final", "edited", "draft"):
        data = runs.read(name)
        if data:
            return Draft.model_validate(data)
    return None


_reads = ThreadPoolExecutor(max_workers=12, thread_name_prefix="run-view")


def _shown_draft(runs: RunFiles, status: RunStatus) -> Draft | None:
    """current_draft, with its three files read at the same time: one wait for the bucket instead of three."""
    if status.state not in ("ready", "finalized"):
        return None
    found = list(_reads.map(runs.read, ("final", "edited", "draft")))
    data = next((item for item in found if item), None)
    return Draft.model_validate(data) if data else None


class _Kept:
    """Answers about finished runs, kept in memory. A view is used again only while the note of changes keeps its
    token and the run's status is the same, for at most a minute (api/changes.py); a timeline, the run as it
    happened, while the run's status is the same."""

    def __init__(self, most: int, clock=time.monotonic):
        self.most, self.clock = most, clock
        self.lock = threading.Lock()
        self.items: OrderedDict = OrderedDict()

    def get(self, key, check) -> Any | None:
        with self.lock:
            item = self.items.get(key)
            if item is None or item[0] != check or self.clock() - item[1] >= changes.REUSE_SECONDS * item[2]:
                return None
            self.items.move_to_end(key)
            return item[3]

    def put(self, key, check, value, lasting: float = 1.0) -> None:
        with self.lock:
            self.items[key] = (check, self.clock(), lasting, value)
            self.items.move_to_end(key)
            while len(self.items) > self.most:
                self.items.popitem(last=False)


_views = _Kept(most=24)
_timelines = _Kept(most=8)
TIMELINE_KEPT = 60  # times REUSE_SECONDS, an hour: a finished run's timeline never changes


def partial_draft(runs: RunFiles, status: RunStatus) -> dict | None:
    """While the draft is being written: the sections that are written and checked so far, in the draft's
    shape. None until the first section is ready. The page shows it read-only. A draft that stopped keeps the
    sections it had shown, still read-only (its error.saved names them)."""
    if status.state not in ("writing", "checking", "failed") or not status.sections_ready:
        return None
    data = runs.read("partial")
    return data if isinstance(data, dict) and data.get("sections") else None


SETUP_PARTS = ("lead", "researcher", "writer", "researcher_sections", "researcher_parts", "writers",
               "lead_effort", "researcher_effort", "writer_effort", "editor_effort", "editor_model", "writers_first",
               "writer_models", "writer_efforts", *STEPS)
WRITTEN = [n for n in range(1, 13) if n != 3]  # the sections a writer writes (section 3 is built by code)
OUTSIDE_OFF = "Outside models are switched off, so a draft cannot use one. Pick a model from the list of models."
BAD_MODE = "That is not a mode TraceBright knows. Use one of: " + ", ".join(modes.NAMES) + "."
# A failure that may mean a model is refusing: the next GET of the run asks the models again.
MODEL_FAILURES = ("model_limit", "model_error", "daily_limit", "model_failed")


def _whole_number(value, least: int, most: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and least <= value <= most


def _by_section(value, name: str) -> dict[int, str]:
    """A part of a recipe named by section (writer_models, writer_efforts): section numbers a writer writes, each
    with one word. JSON gives the numbers as text, so "7" is taken as 7."""
    if not isinstance(value, dict):
        raise Failure(400, f"In the setup, {name} names sections by number, each with its value.")
    out = {}
    for key, word in value.items():
        number = int(key) if isinstance(key, str) and key.isdigit() else key
        if not isinstance(number, int) or isinstance(number, bool) or number not in WRITTEN or not isinstance(word, str):
            raise Failure(400, f"In the setup, {name} names sections a writer writes (1, 2 and 4 to 12), each with "
                               "one model id or effort.")
        out[number] = word
    return out


def checked_setup(services: Services, value) -> Setup | None:
    """The setup sent with a new run, or None when none was sent: a model for the lead, the researchers or the
    writers of this one draft, and how widely it fans out. Any part may be left out. A part that cannot be
    used is refused in plain words, so a test draft never runs on something other than what was asked."""
    if value is None or value == {}:
        return None
    if isinstance(value, str):  # a recipe by its name (core/modes.py RECIPES)
        if value not in modes.RECIPES:
            raise Failure(400, "That is not a recipe TraceBright knows by name. It knows: " + ", ".join(modes.RECIPES) + ".")
        value = dict(modes.RECIPES[value])
    if not isinstance(value, dict):
        raise Failure(400, "The recipe of a draft is a list of named parts, such as the model for the writer.")
    unknown = [str(key) for key in value if key not in SETUP_PARTS]
    if unknown:
        raise Failure(400, f"The setup has a part TraceBright does not know ({', '.join(unknown)[:80]}). It may hold: "
                           + ", ".join(SETUP_PARTS) + ".")
    value = {**value, **{name: _by_section(value[name], name) for name in ("writer_models", "writer_efforts")
                         if value.get(name) is not None}}
    answering = {m.model_id for m in services.models.available()}
    outside = None  # asked only when a role names an outside model
    if value.get("editor_model") is not None and value.get("editor") is not True:
        raise Failure(400, "In the setup, editor_model needs the editor turned on.")
    named = [(role, value.get(role)) for role in (*ROLES, "editor_model")]
    named += [(f"writer of section {n}", model) for n, model in (value.get("writer_models") or {}).items()]
    for role, asked in named:
        if asked is None:
            continue
        role = "editor" if role == "editor_model" else role
        if not isinstance(asked, str) or all(m.model_id != asked for m in MODELS):
            raise Failure(400, f"The setup names a model TraceBright does not know for the {role}. Use a model id "
                               "from the list of models.")
        if is_outside(asked):
            outside = outside_on(services) if outside is None else outside
            if not outside:
                raise Failure(400, OUTSIDE_OFF)
        elif asked not in answering:
            raise Failure(400, message_for("model_not_available", model=services.models.label(asked)))
    sections, parts, writers = value.get("researcher_sections"), value.get("researcher_parts"), value.get("writers")
    if sections is not None and not _whole_number(sections, 0, SECTIONS_MOST):
        raise Failure(400, f"In the setup, researcher_sections is a whole number from 0 to {SECTIONS_MOST}: the "
                           "sections one researcher reads before a reading is shared out (0 never shares out).")
    if parts is not None and not _whole_number(parts, 1, PARTS_MOST):
        raise Failure(400, f"In the setup, researcher_parts is a whole number from 1 to {PARTS_MOST}: the most "
                           "researchers one reading is shared between.")
    if writers is not None and writers not in (4, 6) or isinstance(writers, bool):
        raise Failure(400, "In the setup, writers is 4 or 6.")
    for role in (*ROLES, "editor"):
        effort = value.get(f"{role}_effort")
        if effort is not None and effort not in EFFORTS:
            raise Failure(400, f"In the setup, {role}_effort is one of: {', '.join(EFFORTS)}.")
    if any(effort not in EFFORTS for effort in (value.get("writer_efforts") or {}).values()):
        raise Failure(400, f"In the setup, each of writer_efforts is one of: {', '.join(EFFORTS)}.")
    if value.get("editor_effort") and value.get("editor") is not True:
        raise Failure(400, "In the setup, editor_effort needs the editor turned on.")
    first = value.get("writers_first")
    if first is not None and not _whole_number(first, 0, 6):
        raise Failure(400, "In the setup, writers_first is a whole number from 0 to 6: the writers that start before "
                           "the rest (0 starts all at once).")
    for step in STEPS:
        if value.get(step) is not None and not isinstance(value[step], bool):
            raise Failure(400, f"In the setup, {step} is true or false.")
    if value.get("scope_check") and value.get("editor") is not True:
        raise Failure(400, "In the setup, scope_check needs the editor: it is the editor that checks whether a cited "
                           "passage governs what a block says. Turn editor on, or leave scope_check out.")
    if first is not None and first > (writers or 6):
        raise Failure(400, "In the setup, writers_first cannot be more than the number of writers.")
    return Setup(**{key: value[key] for key in SETUP_PARTS if value.get(key) is not None})


def start_run(services: Services, request) -> dict:
    body = request.json()
    text = str(body.get("request") or "").strip()
    if not text:
        raise Failure(400, "Type what procedure you need first.")
    if len(text) > MAX_REQUEST_CHARS:
        raise Failure(400, f"That request is too long ({MAX_REQUEST_CHARS:,} characters at most). Shorten it and put the detail in the notes.")
    notes = str(body.get("notes") or "").strip() or None
    if notes and len(notes) > MAX_NOTES_CHARS:
        raise Failure(400, f"The notes are too long ({MAX_NOTES_CHARS:,} characters at most).")
    procedure_id = checked_procedure(body.get("procedure_id"))  # the procedure on the board, kept on the run
    if body.get("recipe") is not None and body.get("setup") is not None:
        raise Failure(400, "Send the recipe once: `recipe`, or its older name `setup`, not both.")
    # the recipe for this one draft, if asked: models by role, effort, fan-out and optional steps
    setup = checked_setup(services, body.get("recipe") if body.get("recipe") is not None else body.get("setup"))

    attached = None
    if body.get("attachment_base64"):
        attached = attachment_text(str(body.get("attachment_name") or ""), str(body["attachment_base64"]))
    elif body.get("attachment_text"):
        attached = checked_text(str(body["attachment_text"]))

    hide = body.get("hide") or []
    if (not isinstance(hide, list) or len(hide) > MAX_HIDDEN
            or not all(isinstance(item, str) and SOURCE_ID.match(item) and ".." not in item for item in hide)):
        raise Failure(400, BAD_HIDE)

    mode = body.get("mode")
    if mode is not None and not modes.known(mode):
        raise Failure(400, BAD_MODE)

    _within_limits(services)
    asked = body.get("model")
    outside = outside_on(services)  # the newer models through OpenRouter, else the AWS models
    if not (outside and not asked) and not offered(services):  # a draft on AWS needs an AWS model that answers
        raise Failure(503, message_for("model_error"))
    by_hand = bool(asked) or bool(setup and any(getattr(setup, role) for role in ROLES))
    if asked:
        if not isinstance(asked, str) or all(m.model_id != asked for m in MODELS):
            raise Failure(400, "That model is not available. Pick another model.")
        if is_outside(asked):
            if not outside_on(services):
                raise Failure(400, OUTSIDE_OFF)
        elif all(m.model_id != asked for m in services.models.available()):
            # A model that answers but has reached today's limit is not refused: the run is started asking for
            # it, and the agent starts on the next model with a notice that says so (agents/ladder.py).
            raise Failure(400, message_for("model_not_available", model=services.models.label(asked)))
        model, mode = asked, None  # a model named by hand wins over the mode
    else:
        # The mode's own model for each role (core/modes.py): Professional when none was asked for (an older id
        # is mapped), through OpenRouter while outside models are on. A role the setup names by hand keeps it.
        mode = modes.mode_for(mode, outside)
        named = setup.asked() if setup else {}
        # A recipe that names a model by hand takes only the mode's models for the roles it leaves out; one that
        # does not (only fan-out or steps) is the mode's whole recipe with those parts changed.
        base = modes.setup_for(mode, outside) if by_hand else modes.recipe_for(mode, outside)
        setup = Setup(**{**base, **named})
        model = setup.writer
        if by_hand:  # no longer the mode as it stands, so the draft does not claim it
            mode = None

    efforts = [(f"{role}_effort", role, getattr(setup, "editor_model" if role == "editor" else role, None),
                getattr(setup, f"{role}_effort")) for role in (*ROLES, "editor")] if setup is not None else []
    efforts += [(f"writer_efforts for section {n}", f"writer of section {n}",
                 (setup.writer_models or {}).get(n) or setup.writer, effort)
                for n, effort in (setup.writer_efforts or {}).items()] if setup is not None else []
    for part, role, used, effort in efforts:  # effort is a setting of the outside models; an AWS model cannot be told
        used = used or model
        if effort and not is_outside(used):
            raise Failure(400, f"In the setup, {part} cannot be set: the {role}'s model ({services.models.label(used)}) "
                               "runs on AWS, where TraceBright does not set how hard a model thinks. Leave it out, or "
                               "give that role a model outside AWS.")

    run_id = f"run-{services.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
    run_request = RunRequest(run_id=run_id, request=text, notes=notes, attachment_text=attached, model=model,
                             hidden=hide, procedure_id=procedure_id, setup=setup, mode=mode)
    runs = RunFiles(services.files, run_id)
    started = stamp()
    run_request.requested = started
    names = modes.asked_names(setup.asked() if setup else None, model)  # the models asked for, until it ends
    status = RunStatus(run_id=run_id, request=text, state="queued", model=model, mode=mode, model_names=names,
                       started=started, updated=started, quotes_found=0, quotes_refused=0,
                       typical_seconds=typical_seconds(services.files, model),
                       activity=[received(text, started)])  # on the page before the agent has started
    runs.save_status(status)  # before the agent starts, so the agent's own status always comes after it
    with ThreadPoolExecutor(max_workers=1) as pool:
        saved = pool.submit(runs.write, "request", run_request)  # while the agent is being started
        try:
            services.start_run(run_request)
        except Exception as error:
            log.exception("could not start run %s", run_id)
            message = str(error) if isinstance(error, StartFailed) else message_for("model_error")
            runs.fail(status, "model_error", "Nothing was saved.")
            raise Failure(502, message)
        finally:
            saved.result()
    return {"run_id": run_id}


def _started(run_id: str) -> datetime | None:
    """When a run was started, read from its id (run-YYYYMMDD-HHMMSS-xxxxxx)."""
    try:
        return datetime.strptime(run_id[4:19], "%Y%m%d-%H%M%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _in_progress(services: Services, run_id: str) -> bool:
    try:
        _, status = _run(services, run_id)
    except Failure:
        return False
    return status.state not in FINISHED


def _within_limits(services: Services) -> None:
    """Refuse a new run when too many were started today or too many are still in progress.
    Only runs started within the time a run may take can still be in progress, so only their statuses are
    read, at the same time."""
    ids = run_ids(services)
    now = services.now()
    today = f"run-{now:%Y%m%d}-"
    if sum(1 for run_id in ids if run_id.startswith(today)) >= services.runs_per_day:
        raise Failure(429, f"TraceBright has started {services.runs_per_day} drafts today, the most it allows in "
                           "one day. Try again tomorrow.")
    oldest = now - timedelta(minutes=STALLED_AFTER_MINUTES + 5)
    recent = [run_id for run_id in ids[:LIST_LIMIT] if (_started(run_id) or now) >= oldest]
    if not recent:
        return
    with ThreadPoolExecutor(max_workers=8) as pool:
        busy = sum(pool.map(lambda run_id: _in_progress(services, run_id), recent))
    if busy >= services.runs_at_once:
        raise Failure(429, f"{busy} drafts are already being written, the most TraceBright runs at once. "
                           "Wait for one to finish, then try again.")


def _summary(services: Services, run_id: str) -> dict | None:
    """One row of GET /runs, also what the procedures board chooses from. `mode` is the run's own (null on runs
    made before modes or with models named by hand), `procedure_id` the board's procedure it was started for (null
    for an own request), `archived` whether staff archived it (api/archive.py)."""
    try:
        runs, status = _run(services, run_id)
        draft = current_draft(runs, status)
    except (Failure, ValidationError):
        return None
    return {
        "run_id": run_id, "request": status.request,
        "title": draft.title if draft else None, "state": status.state,
        "open_flags": sum(1 for flag in draft.flags if not flag.resolved) if draft else 0,
        "model": status.model, "mode": status.mode, "procedure_id": procedure_of(runs),
        "archived": is_archived(runs, status), "started": status.started, "updated": status.updated,
    }


def run_ids(services: Services) -> list[str]:
    ids = {parts[1] for parts in (key.split("/") for key in services.files.keys("runs"))
           if len(parts) == 3 and parts[2] == "status.json"}
    return sorted(ids, reverse=True)


def list_runs(services: Services, request) -> list[dict]:
    """The newest runs (the 100 the run list keeps), newest first, without the archived ones unless asked with
    ?archived=1. A finished run is read again only when its files change (api/run_index.py)."""
    from api.run_index import KEPT, summaries
    rows = summaries(services.files, KEPT, lambda run_id: _summary(services, run_id))
    if request.query.get("archived") not in ("1", "true"):
        rows = [row for row in rows if not row.get("archived")]
    return sorted(rows, key=lambda row: row["started"], reverse=True)


def _recent(services: Services, stamp: str, minutes: int = 15) -> bool:
    try:
        return (services.now() - datetime.fromisoformat(stamp)).total_seconds() < minutes * 60
    except ValueError:
        return False


def get_run(services: Services, request, run_id: str) -> dict:
    """A run's status and its draft. The full view of a finished draft is kept for a minute while nothing changes
    through the API (api/changes.py): a draft being written, or one that stopped, is always read again."""
    full = request.query.get("part") != "status"
    token = _reads.submit(changes.token, services.files) if full else None  # read while the status is
    runs, status = _run(services, run_id)
    key = (id(services.files), run_id)
    check = (token.result() if token else None, status.state, status.updated)
    if full and check[0] and status.state in ("ready", "finalized"):
        kept = _views.get(key, check)
        if kept is not None:
            return _view(kept, status)
    if status.error and status.error.code in MODEL_FAILURES and _recent(services, status.updated):
        services.models.check_again()  # so the page stops offering a model that is refusing
        if status.error.code == "model_limit" and status.model:
            remember_limit(services.files, status.model, status.updated)  # when the run was refused
    shown = _dump(status)
    if shown.get("model_names") is None:  # a run saved before the names were kept
        shown["model_names"] = modes.recorded_names(status.model, status.models, status.usage)
    if not full:
        return {"status": shown, "draft": None}  # the cheap answer the page polls: one file read
    spent = _reads.submit(assist_cost, runs) if shown.get("usage") and status.state in FINISHED else None
    draft = _shown_draft(runs, status)
    if spent is not None:
        shown["usage"]["assist_cost_usd"] = spent.result()
    shown_draft = _dump(draft) if draft else partial_draft(runs, status)
    if shown_draft is not None and shown_draft.get("model_names") is None:
        shown_draft["model_names"] = shown["model_names"] if draft is None else modes.recorded_names(
            draft.model, draft.models, status.usage)
    answer = {"status": shown, "draft": shown_draft}
    if check[0] and status.state in ("ready", "finalized") and shown_draft is not None:
        _views.put(key, check, answer)
    return _view(answer, status)


def _view(answer: dict, status: RunStatus) -> Response:
    """A finalized draft never changes again, so the browser may keep it for a while without asking."""
    finalized = status.state == "finalized" and answer.get("draft") is not None
    return Response(200, answer, cache=FINALIZED_DRAFT if finalized else None)


def assist_cost(runs: RunFiles) -> float:
    """What the help calls on this run have cost so far, at the same list prices as the run, kept apart from
    the run's own cost. Help is recorded call by call in the run's assist.json (api/assist_routes.py)."""
    try:
        recorded = runs.read("assist")
    except Exception:
        return 0.0
    calls = recorded if isinstance(recorded, list) else (recorded or {}).get("calls", []) if isinstance(recorded, dict) else []
    spent = 0.0
    for call in calls:
        if isinstance(call, dict) and isinstance(call.get("tokens"), dict):
            spent += prices.cost(call["tokens"], call.get("model")) or 0.0
    return round(spent, 4)


NO_TIMELINE = "This run has no timeline, so it cannot be played back. Runs made before this was recorded have none."


def timeline(services: Services, request, run_id: str) -> dict:
    """A finished run as it happened, for the page to play back through the live screen: every activity of the
    run, and the status at each moment it was written. `snapshots[n].status` holds the whole status (without
    `activity`) for n = 0, and after that only the top-level fields that changed; the status at snapshot n is
    snapshots 0 to n merged in order. Its activity is the last 60 entries of `activity` up to its `updated`.
    `draft` is the draft the agent wrote; for a run that stopped, the sections it had shown, or null."""
    runs, status = _run(services, run_id)
    key, check = (id(services.files), run_id), (status.state, status.updated)
    kept = _timelines.get(key, check) if status.state in FINISHED else None
    if kept is not None:
        return Response(200, kept, cache=FINISHED_TIMELINE)
    data = runs.read("timeline")
    if not isinstance(data, dict) or not data.get("snapshots"):
        raise Failure(404, NO_TIMELINE)
    answer = {key: data.get(key) for key in ("run_id", "started", "finished", "activity", "snapshots")}
    # The draft as the agent wrote it, never staff's later edits (those are kept in other files). To show the
    # draft at a snapshot, the page takes the sections whose numbers are in that snapshot's sections_ready. A
    # draft that stopped gives the sections it had shown before the stop.
    answer["draft"] = runs.read("draft") or (partial_draft(runs, status) if status.state == "failed" else None)
    if status.state in FINISHED:
        _timelines.put(key, check, answer, lasting=TIMELINE_KEPT)
        return Response(200, answer, cache=FINISHED_TIMELINE)  # the run as it happened: it never changes
    return answer


def _read_draft(request, run_id: str) -> Draft:
    body = request.json()
    try:
        draft = Draft.model_validate(body)
    except ValidationError:
        raise Failure(400, "The draft could not be saved because it is not in the expected format. Reload the page to get the last saved copy.")
    if draft.run_id != run_id:
        raise Failure(400, "That draft belongs to a different run, so it was not saved.")
    return draft


def _check_open(runs: RunFiles, status: RunStatus, already: str) -> Draft:
    if status.state == "finalized" or runs.read("final"):
        raise Failure(409, already)
    if status.state != "ready":
        raise Failure(409, NOT_READY)
    original = runs.draft()
    if original is None:
        raise Failure(409, NOT_READY)
    return original


def _rechecked(services: Services, runs: RunFiles, original: Draft, sent: Draft) -> Draft:
    """The draft staff sent, with every changed block checked again by code. The page's own check results
    are never kept."""
    from checks.staff_check import EditRefused, recheck_edits
    try:
        return recheck_edits(original, sent, _store_for(services, runs))
    except EditRefused as refused:
        raise Failure(400, refused.message)


def save_draft(services: Services, request, run_id: str) -> dict:
    runs, status = _run(services, run_id)
    original = _check_open(runs, status, LOCKED)
    draft = _rechecked(services, runs, original, _read_draft(request, run_id))
    draft.state = "draft"
    runs.write("edited", draft)
    return {"saved": stamp(), "draft": _dump(draft)}


def _edits(original: Draft, final: Draft, finalized: str) -> dict[str, Any]:
    before = {b.block_id: b.text for b in original.blocks()}
    after = {b.block_id: b.text for b in final.blocks()}
    blocks = [{"block_id": block_id, "change": "removed" if block_id not in after else "added" if block_id not in before else "changed",
               "before": before.get(block_id), "after": after.get(block_id)}
              for block_id in [*before, *(b for b in after if b not in before)]
              if before.get(block_id) != after.get(block_id)]
    was_open = {f.flag_id for f in original.flags if not f.resolved}
    resolved = [{"flag_id": f.flag_id, "resolution_note": f.resolution_note}
                for f in final.flags if f.resolved and f.flag_id in was_open]
    return {"run_id": final.run_id, "finalized": finalized, "blocks": blocks, "flags_resolved": resolved}


def finalize(services: Services, request, run_id: str) -> dict:
    runs, status = _run(services, run_id)
    original = _check_open(runs, status, "This procedure is already finalized.")
    if request.body.strip():
        sent = _read_draft(request, run_id)
    else:
        sent = Draft.model_validate(runs.read("edited") or runs.read("draft"))
    final = _rechecked(services, runs, original, sent)
    final.state = "finalized"
    finalized = stamp()
    if not runs.create("final", final):
        raise Failure(409, "This procedure is already finalized.")
    runs.write("edits", _edits(original, final, finalized))
    status.state = "finalized"
    runs.save_status(status)

    lessons, notice = _learn(services, original, final, run_id, _procedure_of(runs))
    runs.write("lessons", lessons)
    result: dict[str, Any] = {"draft": _dump(final), "lessons": [_dump(lesson) for lesson in lessons], "finalized": finalized}
    if notice:
        result["notice"] = notice
    return result


def _learn(services: Services, original: Draft, final: Draft, run_id: str,
           procedure_id: str | None = None) -> tuple[list, str | None]:
    """The lessons made from staff's edits, kept for later drafts of the same procedure."""
    from checks.staff_check import warn_lessons
    from memory.lessons import lessons_from_edits
    if services.lessons is None:
        return [], "The draft is finalized. Lessons are not switched on yet, so nothing was learned from your edits."
    saved = []
    try:
        earlier = services.lessons.list_all()
        made = lessons_from_edits(original, final, final.title, run_id, procedure_id=procedure_id, earlier=earlier)
        for lesson in warn_lessons(made, final):
            services.lessons.remember(lesson)
            saved.append(lesson)
    except Exception:
        log.exception("could not save lessons for %s", run_id)
        return saved, "The draft is finalized, but TraceBright could not save what it learned from your edits."
    return saved, None


def _procedure_of(runs: RunFiles) -> str | None:
    """The board procedure the run drafts, or None for a typed request."""
    try:
        request = runs.read("request") or {}
    except Exception:
        log.warning("the request of %s could not be read", runs.run_id, exc_info=True)
        return None
    return request.get("procedure_id") if isinstance(request, dict) else None


def _store_for(services: Services, runs: RunFiles) -> SourceStore:
    """The library plus anything this run saved from the web, and the documents staff added (with any removed
    since, so a draft that quoted one keeps those words). An added document is read only when a citation names it."""
    from core.added import AddedFiles
    return SourceStore(LayeredFiles(runs.files.child("store"), [services.library.files,
                                                                AddedFiles(services.files, removed=True)]))


def word_link(services: Services, request, run_id: str) -> dict:
    from export.word import to_word  # loaded only when a Word file is made
    runs, status = _run(services, run_id)
    draft = current_draft(runs, status)
    if draft is None:
        raise Failure(409, NOT_READY)
    finalized = (runs.read("edits") or {}).get("finalized") or status.updated if draft.state == "finalized" else None
    services.blobs.put(run_id, "word.docx", to_word(draft, _store_for(services, runs), finalized, usage=status.usage),
                       DOCX)
    name = re.sub(r"[^A-Za-z0-9]+", "-", draft.title).strip("-")[:60] or "procedure"
    return {"url": services.blobs.link(run_id, "word.docx", f"{name}.docx", LINK_SECONDS)}
