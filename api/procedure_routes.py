"""The procedures board: MDRS's audit procedures by division, each with its current version and newer draft.

The list is a data file kept with the API (procedures.json): names and one-line requests, never text from
MDRS's documents. A run counts for a procedure when it was started with that procedure's id, which POST /runs
keeps on the run's request. The board reads the same row of each run as the run list (api/run_routes.py
_summary), kept in the fast run list (api/run_index.py) until the run's files change, so a warm answer costs one
listing of the newest runs.

Which run a procedure's row shows (`choose`): its current version is the draft finalized most recently that is not
archived; a newer draft beside it is the newest one started after it that is neither finalized, failed nor
archived. With no finalized draft, the row shows the newest draft that did not fail, else the newest that failed.

Each procedure's current version and shown run are also remembered in cache/procedures.json, so a procedure whose
runs are older than the newest runs the list keeps still shows them; those runs alone are then read again.
History (GET /procedures/{id}/history) looks at every run ever made, using a lasting note of which procedure each
run drafts (cache/run-procedures.json: a run's request never changes). The list of every run's folder and the rows
of runs older than the newest are kept while the note of changes keeps its token (api/changes.py), for at most a
minute, so a warm history costs one small read."""
import json
import logging
import re
import threading
import time
import weakref
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from core.runs import FINISHED, RunFiles

from api import changes
from api.run_index import KEPT, every_run, finished_summary, index_for
from api.services import Failure, Services

log = logging.getLogger(__name__)

LIST_FILE = Path(__file__).with_name("procedures.json")
REMEMBERED_KEY = "cache/procedures.json"
OWNERS_KEY = "cache/run-procedures.json"
FIELD = "summary"  # the same row the run list keeps for each run
PROCEDURE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,60}$")
UNKNOWN = "That procedure is not on the list of MDRS procedures. Reload the page and pick it again."

_lock = threading.Lock()
_loaded: dict = {}
_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="procedures")
_readers = ThreadPoolExecutor(max_workers=16, thread_name_prefix="run-procedures")


def procedure_list(path: Path | None = None) -> dict:
    """The divisions and their procedures, read from the data file once per process."""
    path = path or LIST_FILE
    with _lock:
        if path not in _loaded:
            _loaded[path] = json.loads(path.read_text(encoding="utf-8"))
        return _loaded[path]


def procedure_ids() -> set[str]:
    return {item["procedure_id"] for division in procedure_list()["divisions"] for item in division["procedures"]}


def name_of(procedure_id: str) -> str:
    for division in procedure_list()["divisions"]:
        for item in division["procedures"]:
            if item["procedure_id"] == procedure_id:
                return item["name"]
    return "this procedure"


def checked_procedure(value) -> str | None:
    """The procedure id sent with a new run, or None when none was sent. An id not on the list is refused."""
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not PROCEDURE_ID.match(value) or value not in procedure_ids():
        raise Failure(400, UNKNOWN)
    return value


def procedure_of(runs: RunFiles) -> str | None:
    """The procedure a run was started for, from its request; None for an own request or an older run."""
    try:
        request = runs.read("request")
    except Exception:  # an unreadable request drafts no procedure
        return None
    value = request.get("procedure_id") if isinstance(request, dict) else None
    return value if isinstance(value, str) and value else None


# -- each run's row, and the choice -------------------------------------------------------------------------

def _row(services: Services, run_id: str) -> dict | None:
    """The run's row as the run list has it, or None when it cannot be read."""
    from api import run_routes  # the run routes bring the Word export; imported on first use like the router does
    return run_routes._summary(services, run_id)


def _version(row: dict | None) -> dict | None:
    """{run_id, state, title, open_flags, updated, finalized} as the board gives a run; `finalized` is the date
    (YYYY-MM-DD, UTC) it was finalized, or null."""
    if not row:
        return None
    return {"run_id": row["run_id"], "state": row["state"], "title": row["title"], "open_flags": row["open_flags"],
            "updated": row["updated"], "finalized": row["updated"][:10] if row["state"] == "finalized" else None}


def choose(rows: list[dict]) -> tuple[dict | None, dict | None, dict | None]:
    """Of one procedure's runs: (its current version, a newer draft beside it, the run its row shows).

    The current version is the run finalized most recently (its status time is when it was finalized), not archived.
    The newer draft is the newest run started after it that is not finalized, failed or archived. With no finalized
    run there is no current version and the row shows the newest run that did not fail, else the newest."""
    live = sorted((row for row in rows if not row.get("archived")), key=lambda row: row["started"], reverse=True)
    finalized = [row for row in live if row["state"] == "finalized"]
    current = max(finalized, key=lambda row: (row["updated"], row["started"]), default=None)
    if current:
        draft = next((row for row in live if row["started"] > current["started"]
                      and row["state"] not in ("finalized", "failed")), None)
        return current, draft, current
    return None, None, next((row for row in live if row["state"] != "failed"), live[0] if live else None)


# -- each procedure's runs, remembered ---------------------------------------------------------------------

def _remembered(services: Services) -> dict[str, dict[str, str]]:
    """{"latest": the run each row showed, "current": each current version}, by procedure."""
    try:
        data = services.files.read(REMEMBERED_KEY)
    except Exception:
        log.warning("%s could not be read", REMEMBERED_KEY, exc_info=True)
        data = None
    data = data if isinstance(data, dict) else {}
    return {name: {key: value for key, value in (data.get(name) or {}).items() if isinstance(value, str)}
            if isinstance(data.get(name), dict) else {} for name in ("latest", "current")}


def _remember(services: Services, changed: dict[str, str | None], current: dict[str, str | None] | None = None) -> None:
    """Save the runs the board now shows and the current versions, keeping what other instances saved for other
    procedures. A run of None is forgotten."""
    try:
        saved = _remembered(services)
        latest, kept = ({key: value for key, value in {**saved[name], **news}.items() if value}
                        for name, news in (("latest", changed), ("current", current or {})))
        services.files.write(REMEMBERED_KEY, {"latest": dict(sorted(latest.items())), "current": dict(sorted(kept.items()))})
    except Exception:  # only a shortcut: the board is still answered from the run list
        log.warning("%s could not be saved", REMEMBERED_KEY, exc_info=True)


class _Memory:
    """What this process last read from a small cache file, so a warm answer does not read it."""

    def __init__(self, read):
        self.read = read
        self.lock = threading.Lock()
        self.by_files: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()

    def get(self, services: Services):
        with self.lock:
            found = self.by_files.get(services.files)
        if found is None:
            found = self.read(services)
            with self.lock:
                self.by_files[services.files] = found
        return json.loads(json.dumps(found))

    def put(self, services: Services, value) -> None:
        with self.lock:
            self.by_files[services.files] = json.loads(json.dumps(value))


_memory = _Memory(_remembered)


# -- which procedure each run drafts, for history ----------------------------------------------------------

def _owners_saved(services: Services) -> dict[str, str | None]:
    try:
        data = services.files.read(OWNERS_KEY)
    except Exception:
        log.warning("%s could not be read", OWNERS_KEY, exc_info=True)
        return {}
    runs = data.get("runs") if isinstance(data, dict) else None
    return {key: value for key, value in (runs or {}).items() if value is None or isinstance(value, str)}


_owners_memory = _Memory(_owners_saved)


def _owners(services: Services, run_ids: list[str], known: dict[str, str | None]) -> dict[str, str | None]:
    """The procedure of each run (None for an own request). A run's request never changes, so what was read once is
    kept for good; only runs not seen before are read, at the same time. `known` are rows already in hand."""
    owners = _owners_memory.get(services)
    new = {run_id: procedure for run_id, procedure in known.items() if owners.get(run_id, "?") != procedure}
    unread = [run_id for run_id in run_ids if run_id not in owners and run_id not in known]

    def read(run_id: str):
        try:
            request = RunFiles(services.files, run_id).read("request")
        except Exception:
            return run_id, "?"
        if not isinstance(request, dict):
            return run_id, "?"  # not written yet: asked again next time
        value = request.get("procedure_id")
        return run_id, value if isinstance(value, str) and value else None

    for run_id, procedure in _readers.map(read, unread):
        if procedure != "?":
            new[run_id] = procedure
    if new:
        owners.update(new)
        _owners_memory.put(services, owners)
        try:
            saved = _owners_saved(services)
            services.files.write(OWNERS_KEY, {"runs": dict(sorted({**saved, **owners}.items()))})
        except Exception:  # only a shortcut: the requests are read again next time
            log.warning("%s could not be saved", OWNERS_KEY, exc_info=True)
    return owners


class _WhileUnchanged:
    """Values made from many files, kept while the note of changes has the same token, for at most a minute."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.by_files: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()

    def get(self, services: Services, token: str | None, key: str, make):
        if not token:
            return make()
        now = self.clock()
        with self.lock:
            kept = self.by_files.get(services.files)
            if not kept or kept[0] != token or now - kept[1] >= changes.REUSE_SECONDS:
                kept = self.by_files[services.files] = (token, now, {})
            if key in kept[2]:
                return kept[2][key]
        value = make()
        with self.lock:
            if self.by_files.get(services.files) is kept:
                kept[2][key] = value
        return value


_while_unchanged = _WhileUnchanged()


def _newest(services: Services) -> list[tuple[str, dict | None]]:
    return index_for(services.files).values(KEPT, FIELD, lambda run_id: _row(services, run_id), finished_summary)


def runs_of(services: Services, procedure_id: str) -> list[dict]:
    """Every run made for one procedure, as rows, in no particular order."""
    newest = _pool.submit(_newest, services)  # reads the note of changes itself, while this one is read
    token = changes.token(services.files)  # before anything is listed or read, so a change made meanwhile is seen
    folders = _pool.submit(lambda: _while_unchanged.get(services, token, "folders", lambda: every_run(services.files)))
    listed = dict(newest.result())
    rows = [row for row in listed.values() if row and row.get("procedure_id") == procedure_id]
    older = [run_id for run_id in folders.result() if run_id not in listed]
    # A finished run's request is surely written; one just started may not be yet, so it is not noted from its row.
    owners = _owners(services, older, {run_id: row.get("procedure_id") for run_id, row in listed.items()
                                       if row and row.get("state") in FINISHED})
    mine = [run_id for run_id in older if owners.get(run_id) == procedure_id]
    # Runs older than the newest have long finished: their rows are kept while nothing changes through the API.
    older_rows = _pool.map(lambda run_id: _while_unchanged.get(services, token, f"row:{run_id}",
                                                               lambda: _row(services, run_id)), mine)
    rows += [row for row in older_rows if row and row.get("procedure_id") == procedure_id]
    return rows


def current_run(services: Services, procedure_id: str) -> str | None:
    """The run id of a procedure's current version, from every run made for it."""
    current, _, _ = choose(runs_of(services, procedure_id))
    return current["run_id"] if current else None


# -- the routes ----------------------------------------------------------------------------------------------

def list_procedures(services: Services, request) -> dict:
    """GET /procedures: {divisions: [{name, procedures: [{procedure_id, name, request, described_in, run, current,
    draft}]}]}. `current` is the current version (finalized) or null; `draft` a newer draft not yet finalized, or
    null; `run` what the row shows: the current version, else the newest draft that did not fail. Each is null or
    {run_id, state, title, open_flags, updated, finalized}; `finalized` is the date (YYYY-MM-DD, UTC) or null."""
    board = procedure_list()
    wanted = procedure_ids()
    by_procedure: dict[str, list[dict]] = {}
    seen = set()
    for run_id, row in _newest(services):  # newest first
        seen.add(run_id)
        if isinstance(row, dict) and row.get("procedure_id") in wanted:
            by_procedure.setdefault(row["procedure_id"], []).append(row)

    remembered = _memory.get(services)
    again: dict[str, str] = {}  # runs that have left the newest runs, read again: run id -> procedure
    for procedure_id in wanted:
        rows = [row for row in by_procedure.get(procedure_id, []) if not row.get("archived")]
        current = remembered["current"].get(procedure_id)
        if current and current not in seen and not any(row["state"] == "finalized" for row in rows):
            again[current] = procedure_id
        latest = remembered["latest"].get(procedure_id)
        if latest and latest not in seen and all(row["state"] == "failed" for row in rows):
            again[latest] = procedure_id
    gone = set()  # remembered runs that are no longer there, to forget
    if again:  # each read again, at the same time
        for (run_id, procedure_id), row in zip(again.items(), _pool.map(lambda run_id: _row(services, run_id), again)):
            if row and row.get("procedure_id") == procedure_id:
                by_procedure.setdefault(procedure_id, []).append(row)
            else:
                gone.add(run_id)

    chosen = {procedure_id: choose(rows) for procedure_id, rows in by_procedure.items()}
    # What to remember now: the run shown and the current version; a run that is gone is forgotten (None). A run
    # archived is kept in mind, so it shows again if staff bring it back.
    changed, currents = {}, {}
    for procedure_id in wanted:
        current, _, shown = chosen.get(procedure_id, (None, None, None))
        for news, name, run in ((changed, "latest", shown), (currents, "current", current)):
            before = remembered[name].get(procedure_id)
            if run and run["run_id"] != before:
                news[procedure_id] = run["run_id"]
            elif before in gone:
                news[procedure_id] = None
    if changed or currents:
        _remember(services, changed, currents)
        _memory.put(services, {name: {key: value for key, value in {**remembered[name], **news}.items() if value}
                               for name, news in (("latest", changed), ("current", currents))})

    def entry(item: dict) -> dict:
        current, draft, shown = chosen.get(item["procedure_id"], (None, None, None))
        return {"procedure_id": item["procedure_id"], "name": item["name"], "request": item["request"],
                "described_in": item["described_in"], "run": _version(shown), "current": _version(current),
                "draft": _version(draft)}

    return {"divisions": [{"name": division["name"], "procedures": [entry(item) for item in division["procedures"]]}
                          for division in board["divisions"]]}


def history(services: Services, request, procedure_id: str) -> dict:
    """GET /procedures/{id}/history: {procedure_id, name, drafts: [{run_id, title, state, open_flags, mode, started,
    updated, finalized, archived, current}]}, every draft made for the procedure, archived ones included, newest
    first. `finalized` is the date (YYYY-MM-DD, UTC) or null; `current` marks its current version."""
    if not isinstance(procedure_id, str) or procedure_id not in procedure_ids():
        raise Failure(404, UNKNOWN)
    rows = runs_of(services, procedure_id)
    current, _, _ = choose(rows)
    rows.sort(key=lambda row: row["started"], reverse=True)
    return {"procedure_id": procedure_id, "name": name_of(procedure_id), "drafts": [
        {"run_id": row["run_id"], "title": row["title"], "state": row["state"], "open_flags": row["open_flags"],
         "mode": row.get("mode"), "started": row["started"], "updated": row["updated"],
         "finalized": row["updated"][:10] if row["state"] == "finalized" else None,
         "archived": bool(row.get("archived")), "current": bool(current) and row["run_id"] == current["run_id"]}
        for row in rows]}
