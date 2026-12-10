"""The newest runs, found with one listing and remembered between requests.

The Recent drafts list used to list every file of every run and then read each run's status and draft on
every request: 109 reads and about 2 s in the cloud with 32 runs, growing with each run. Now one listing of
the newest run folders gives each run's files with their ETags (S3), or times and sizes (a folder). A value
made for a run (its summary, or the lessons its draft used) is kept with a fingerprint of those files and
made again only when one of them changes. Summaries of runs still in progress are always made again,
because a run can stall with time alone.

What is kept is also saved in cache/runs.json in the data files, so a new Lambda instance starts with it.
It is only a shortcut: every entry is checked against the listing before it is used, and a cache written by
other code is ignored.

The listing itself is kept too, with the token of the note of changes (api/changes.py) read before it was made,
and used again while the token is the same, for at most a minute. Only a run whose kept row says it has finished
is then taken from what is kept; every other run is read again, as before, so a run in progress, or one that has
just finished, is always shown as its own files say. A new run, an edit, a finalized draft or an archived one
changes the token, and the next request lists again."""
import hashlib
import json
import logging
import re
import threading
import time
import weakref
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from core.files import Files, LocalFiles, S3Files
from core.runs import FINISHED

from api import changes

log = logging.getLogger(__name__)

RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")  # the same pattern as api.run_routes.RUN_ID
CACHE_KEY = "cache/runs.json"
KEPT = 100         # runs remembered; the run list and the board show them, lessons look at 60
READ_WORKERS = 8
PART = 25          # runs one listing call covers when many runs are listed at the same time
PART_PAGE = 400    # keys a page of such a call holds: a run has about 13 files
STATUS = "status.json"
STORE = "/store/"
_ROOT = Path(__file__).resolve().parent.parent
# What a kept value depends on besides the run's own files. A change to any of these files makes a new cache.
_CODE = ["api/run_index.py", "api/run_routes.py", "api/archive.py", "api/lesson_routes.py", "api/stalled.py",
         "core/runs.py", "core/draft.py"]

_pool = ThreadPoolExecutor(max_workers=READ_WORKERS, thread_name_prefix="run-index")
_code_version: str | None = None


def code_version() -> str:
    global _code_version
    if _code_version is None:
        digest = hashlib.sha256()
        for name in _CODE:
            try:
                digest.update((_ROOT / name).read_bytes())
            except OSError:
                digest.update(f"missing {name}".encode())
        _code_version = digest.hexdigest()[:24]
    return _code_version


def _fingerprint(items: list) -> str:
    return hashlib.sha256(json.dumps(sorted(items)).encode("utf-8")).hexdigest()[:24]


# -- listing --------------------------------------------------------------------------------------------

def _s3_root(files: S3Files) -> str:
    return f"{files.prefix}/runs/" if files.prefix else "runs/"


def _s3_objects(files: S3Files, start_after: str | None, stop_at: str | None = None) -> dict[str, list]:
    """The files of the run folders whose keys come after `start_after` and, with `stop_at`, not after it. What a
    run saved from the web (store/) comes back as one folder per run, not file by file: nothing kept depends on it."""
    root = _s3_root(files)
    args = {"Bucket": files.bucket, "Prefix": root, "Delimiter": STORE}
    if start_after:
        args["StartAfter"] = root + start_after
    if stop_at:
        args["PaginationConfig"] = {"PageSize": PART_PAGE}
    objects: dict[str, list] = {}
    for page in files.client.get_paginator("list_objects_v2").paginate(**args):
        for item in page.get("Contents", []):
            if stop_at and item["Key"] > root + stop_at:
                return objects
            run_id, slash, name = item["Key"][len(root):].partition("/")
            if slash and name:
                objects.setdefault(run_id, []).append((name, item.get("ETag", ""), item.get("Size", 0)))
    return objects


def _s3_runs(files: S3Files, start_after: str | None, parts: list[str] = ()) -> dict[str, str]:
    """Run id to fingerprint, for every run folder after `start_after` that holds a status file. `parts` are run ids
    after it, oldest first, where the listing is cut into parts listed at the same time. Every key falls between two
    cuts, so the parts together list exactly what one listing would, however the ids sort."""
    cuts = [start_after, *parts]
    if len(cuts) == 1:
        pieces = [_s3_objects(files, start_after)]
    else:
        pieces = list(_pool.map(lambda n: _s3_objects(files, cuts[n], cuts[n + 1] if n + 1 < len(cuts) else None),
                                range(len(cuts))))
    objects: dict[str, list] = {}
    for piece in pieces:
        for run_id, items in piece.items():
            objects.setdefault(run_id, []).extend(items)
    return {run_id: _fingerprint(items) for run_id, items in objects.items()
            if any(name == STATUS for name, _, _ in items)}


def _s3_folders(files: S3Files) -> list[str]:
    root = _s3_root(files)
    folders = []
    for page in files.client.get_paginator("list_objects_v2").paginate(Bucket=files.bucket, Prefix=root, Delimiter="/"):
        folders += [item["Prefix"][len(root):].rstrip("/") for item in page.get("CommonPrefixes", [])]
    return folders


def _top(runs: dict[str, str | None], limit: int) -> list[tuple[str, str | None]]:
    return [(run_id, runs[run_id]) for run_id in sorted(runs, reverse=True)[:limit]]


def _s3_newest(files: S3Files, limit: int, known: list[str]) -> list[tuple[str, str | None]]:
    # Keys are listed in order, so starting after the limit-th newest run lists only the newest runs' files.
    # Every run newer than that one is listed, so when there are enough of them they are the newest. Many runs are
    # listed in parts of about PART runs at the same time, cut at runs seen before.
    if len(known) >= limit:
        oldest_first = sorted(known[:limit])
        runs = _s3_runs(files, known[limit - 1], oldest_first[PART::PART] if limit >= 2 * PART else [])
        if len(runs) >= limit:
            return _top(runs, limit)
    folders = sorted(_s3_folders(files), reverse=True)
    start = folders[limit - 1] if len(folders) > limit else None
    runs = _s3_runs(files, start)
    if start and len(runs) < limit:  # some of those folders have no status file yet
        runs = _s3_runs(files, None)
    return _top(runs, limit)


def _local_fingerprint(folder: Path) -> str | None:
    items = []
    for path in folder.rglob("*"):
        try:
            if path.is_file() and path.relative_to(folder).parts[0] != STORE.strip("/"):
                stat = path.stat()
                items.append((path.relative_to(folder).as_posix(), stat.st_mtime_ns, stat.st_size))
        except OSError:  # a file replaced while it was listed
            return None
    return _fingerprint(items)


def _local_newest(files: LocalFiles, limit: int) -> list[tuple[str, str | None]]:
    root = files.root / "runs"
    if not root.is_dir():
        return []
    found = []
    for folder in sorted((path for path in root.iterdir() if path.is_dir()), key=lambda path: path.name, reverse=True):
        if (folder / STATUS).is_file():
            found.append((folder.name, _local_fingerprint(folder)))
            if len(found) == limit:
                break
    return found


def newest(files: Files, limit: int, known: list[str] = ()) -> list[tuple[str, str | None]]:
    """(run id, fingerprint of its files) for the newest runs that have a status, newest first. The
    fingerprint is None when the files cannot say what changed. `known` are run ids seen before, newest
    first, used to list less."""
    if isinstance(files, S3Files):
        return _s3_newest(files, limit, list(known))
    if isinstance(files, LocalFiles):
        return _local_newest(files, limit)
    ids = {parts[1] for parts in (key.split("/") for key in files.keys("runs")) if len(parts) == 3 and parts[2] == STATUS}
    return [(run_id, None) for run_id in sorted(ids, reverse=True)[:limit]]


def every_run(files: Files) -> list[str]:
    """Every run folder, newest first, with one listing of the folders and not of their files. A folder without a
    status yet is included; reading it finds no run."""
    if isinstance(files, S3Files):
        folders = _s3_folders(files)
    elif isinstance(files, LocalFiles):
        root = files.root / "runs"
        folders = [path.name for path in root.iterdir() if path.is_dir()] if root.is_dir() else []
    else:
        folders = {parts[1] for parts in (key.split("/") for key in files.keys("runs")) if len(parts) == 3}
    return sorted((name for name in folders if RUN_ID.match(name)), reverse=True)


# -- what is kept -------------------------------------------------------------------------------------

def _sound(entry: Any) -> bool:
    """A saved entry in the shape this code writes: a summary is a row, what a draft used is three items."""
    if not isinstance(entry, dict) or not isinstance(entry.get("fingerprint"), str):
        return False
    summary, applied = entry.get("summary"), entry.get("applied")
    if "summary" in entry and not (isinstance(summary, dict) and isinstance(summary.get("started"), str)):
        return False
    return "applied" not in entry or applied is None or (isinstance(applied, list) and len(applied) == 3)


class RunIndex:
    def __init__(self, files: Files):
        self.files = files
        self._lock = threading.Lock()
        self._entries: dict[str, dict] = {}  # run id -> {"fingerprint": ..., field: value, ...}
        self._known: list[str] = []
        self._loaded = False
        self._listings: dict[int, tuple[str, float, list]] = {}  # limit -> (token, when, the listing)
        self.clock = time.monotonic

    def load(self) -> None:
        """Read what an earlier instance saved now, if it has not been read yet (a new instance warming up)."""
        with self._lock:
            if not self._loaded:
                self._load()

    def _load(self) -> None:
        """Once per process: what an earlier instance saved, if this code wrote it."""
        self._loaded = True
        try:
            saved = self.files.read(CACHE_KEY)
        except Exception:
            log.warning("%s could not be read; making the run list from the runs", CACHE_KEY, exc_info=True)
            return
        if isinstance(saved, dict) and saved.get("version") == code_version() and isinstance(saved.get("runs"), dict):
            self._entries = {run_id: entry for run_id, entry in saved["runs"].items() if _sound(entry)}
            known = [run_id for run_id in saved.get("known") or [] if isinstance(run_id, str)]
            self._known = sorted(set(known) | set(self._entries), reverse=True)[:KEPT]

    def _save(self, entries: dict[str, dict], known: list[str]) -> None:
        try:
            self.files.write(CACHE_KEY, {"version": code_version(), "runs": entries, "known": known})
        except Exception:  # only a shortcut: the next request makes what it needs
            log.warning("%s could not be saved", CACHE_KEY, exc_info=True)

    def _listing(self, limit: int, known: list[str]) -> tuple[list[tuple[str, str | None]], bool]:
        """The newest runs as listed, and whether that listing was kept from an earlier request. The token is read
        before listing, so a change made while listing gives a new token and the next request lists again."""
        token = changes.token(self.files)
        now = self.clock()
        with self._lock:
            kept = self._listings.get(limit)
        if token and kept and kept[0] == token and now - kept[1] < changes.REUSE_SECONDS:
            return kept[2], True
        listed = newest(self.files, limit, known)
        with self._lock:
            if token:
                self._listings[limit] = (token, now, listed)
            else:
                self._listings.pop(limit, None)
        return listed, False

    def values(self, limit: int, field: str, make: Callable[[str], Any],
               keep: Callable[[Any], bool]) -> list[tuple[str, Any]]:
        """(run id, value) for the newest runs, newest first. `make(run_id)` makes a value; one that `keep`
        accepts is kept until the run's files change."""
        with self._lock:
            if not self._loaded:
                self._load()
            known = list(self._known)
        listed, reused = self._listing(limit, known)
        found: dict[str, Any] = {}
        todo = []
        with self._lock:
            for run_id, fingerprint in listed:
                entry = self._entries.get(run_id)
                settled = not reused or finished_summary((entry or {}).get("summary"))
                if fingerprint and entry and entry.get("fingerprint") == fingerprint and field in entry and settled:
                    found[run_id] = entry[field]
                else:
                    todo.append((run_id, fingerprint))
        made = list(_pool.map(lambda item: make(item[0]), todo)) if len(todo) > 1 else [make(run_id) for run_id, _ in todo]
        changed = False
        with self._lock:
            for (run_id, fingerprint), value in zip(todo, made):
                found[run_id] = value
                if fingerprint and keep(value):
                    entry = self._entries.get(run_id)
                    if not entry or entry.get("fingerprint") != fingerprint:
                        entry = self._entries[run_id] = {"fingerprint": fingerprint}
                    entry[field] = value
                    changed = True
            self._known = sorted(set(self._known) | {run_id for run_id, _ in listed}, reverse=True)[:KEPT]
            if changed:
                self._entries = {run_id: self._entries[run_id] for run_id in sorted(self._entries, reverse=True)[:KEPT]}
                snapshot = json.loads(json.dumps(self._entries)), list(self._known)
        if changed:
            self._save(*snapshot)
        return [(run_id, found[run_id]) for run_id, _ in listed]


_indexes: "weakref.WeakKeyDictionary[Files, RunIndex]" = weakref.WeakKeyDictionary()
_indexes_lock = threading.Lock()


def index_for(files: Files) -> RunIndex:
    with _indexes_lock:
        if files not in _indexes:
            _indexes[files] = RunIndex(files)
        return _indexes[files]


def finished_summary(row: dict | None) -> bool:
    return bool(row) and row.get("state") in FINISHED


def summaries(files: Files, limit: int, summarize: Callable[[str], dict | None]) -> list[dict]:
    """The rows of the Recent drafts list for the newest runs, newest first, leaving out runs that cannot be read."""
    return [row for _, row in index_for(files).values(limit, "summary", summarize, finished_summary) if row]


def drafts_used(files: Files, limit: int, read: Callable[[str], Any]) -> list[Any]:
    """What `read` found in each of the newest runs' files, newest first. Kept for any run whose files say
    what changed, because it depends on those files alone."""
    return [value for _, value in index_for(files).values(limit, "applied", read, lambda value: True)]
