"""Check before a demo: GET /preflight says in one answer whether a draft can be made right now.

{ready, checks: [{name, state, text}], runs_today, runs_limit}, `state` "ok", "warning" or "failed", each `text`
one short plain sentence. The checks run at the same time, each with its own short deadline, so the answer comes
in a few seconds even when something is down. The first row is the provider in force, and says so ("In use"):

- OpenRouter, while the newer models are on: reachable, key accepted, credit left (the runtime's check_outside);
- else "AWS models": the AWS models the modes use, answering or refused for their daily token limit and when
  (the shared model check, one tiny call per model at most once a minute, and the refusals in api/limits.py).

Then the agent runtime (reachable, and whether it may search by meaning), the library (loaded, with its sources
and sections), drafts started today against the daily limit and drafts being written now, and the last finished
run. A draft never moves to the other provider, so only the one in force is checked.

The last answer is kept (in cache/preflight.json, with the time it was made, `checked`). Asked
without `?fresh=1`, the route gives that answer at once when it is under ten minutes old, so the page shows it with
its time and asks again with `?fresh=1` behind it; with `?fresh=1`, or with no answer that recent, the checks run.

`ready` is false only when no draft could be made: the provider in force cannot write one (a model refused or not
answering, OpenRouter's credit run out or its key refused), a runtime that refuses, an empty library, or the
day's limit reached. Anything else is a warning.
"""
import logging
import threading
import time
import weakref
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

from core import modes
from core.files import LocalFiles, S3Files
from core.runs import FINISHED, RunFiles
from core.settings import AWS, short_name

from api.assist_routes import ask_runtime
from api.catalogue import catalogue_for
from api import limits
from api.services import Services

log = logging.getLogger(__name__)

MODEL_AGE = 60         # seconds: a model check older than this is made again
RUNTIME_KEPT = 60      # seconds the runtime's answer is kept
DEADLINES = {"models": 6.5, "outside": 7.0, "runtime": 6.0, "library": 4.0, "today": 3.0, "last": 3.0}
LAST_KEY = "cache/preflight.json"
LAST_SHOWN = 600       # seconds: a kept answer younger than this is given at once unless asked ?fresh=1
IN_USE = "In use."
SLOW = "did not answer within {seconds:g} seconds."

_pool = ThreadPoolExecutor(max_workers=10, thread_name_prefix="preflight")
_kept: "weakref.WeakKeyDictionary" = weakref.WeakKeyDictionary()
_kept_lock = threading.Lock()


def _check(name: str, state: str, text: str) -> dict:
    return {"name": name, "state": state, "text": text}


def _clock(stamp: str) -> str:
    """"14:05 UTC on 27 November" from an ISO time."""
    try:
        moment = datetime.fromisoformat(stamp)
    except (TypeError, ValueError):
        return "an unknown time"
    return f"{moment:%H:%M} UTC on {moment.day} {moment:%B}"


def _duration(seconds: float) -> str:
    seconds = round(seconds)
    return f"{seconds // 60} min {seconds % 60} s" if seconds >= 60 else f"{seconds} s"


# -- the checks ----------------------------------------------------------------------------------------------

def _refused_at(when: datetime, now: datetime) -> str:
    """"00:05 UTC", or "23:40 UTC on 27 November" when it was another day."""
    return f"{when:%H:%M} UTC" if when.date() == now.date() else f"{when:%H:%M} UTC on {when.day} {when:%B}"


def _series(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"


def aws_models() -> list[str]:
    """The AWS models the modes use, in the order they first appear (core/modes.py)."""
    return list(dict.fromkeys(model for setup in modes.SETUPS[AWS].values() for model in setup.values()))


def model_checks(services: Services) -> tuple[list[dict], bool]:
    """One line on the AWS models, while they are the provider in force. Failed, and no draft can be made, when a
    model the modes use does not answer or was refused for its daily limit within the hour (or again by the cheap
    check after it); Bedrock eases that limit over about a day, not at midnight. A refusal earlier in the day is
    said beside "answer"."""
    now = services.now()
    limited = _pool.submit(limits.limited_now, services.files, now, limits.recheck)
    recent = _pool.submit(limits.last_refused, services.files, now - timedelta(days=1))
    answering = {m.model_id for m in services.models.available(MODEL_AGE)}
    limited, recent = limited.result(), recent.result()
    needed = aws_models()
    refused = [m for m in needed if m in answering and m in limited]
    silent = [m for m in needed if m not in answering]
    problems = [f"{short_name(m)} reached its daily limit at {_refused_at(limited[m], now)}" for m in refused]
    problems += [f"{short_name(m)} is not answering" for m in silent]
    if problems:
        return [_check(NAMES["models"], "failed", f"{IN_USE} {'; '.join(problems)}.")], False
    earlier = [f"{short_name(m)} was refused for its daily limit at {_refused_at(recent[m], now)}" for m in needed if m in recent]
    text = f"{IN_USE} {_series([short_name(m) for m in needed])} answer" + (f"; {'; '.join(earlier)}" if earlier else "") + "."
    return [_check(NAMES["models"], "ok", text)], True


def _runtime_answer(services: Services) -> tuple[dict | None, float]:
    """The runtime's check_access answer and how long it took, kept for a minute. A failed call is not kept."""
    runtime = services.start_run
    with _kept_lock:
        found = _kept.get(runtime)
        if found and time.monotonic() - found[0] < RUNTIME_KEPT:
            return found[1], found[2]
    began = time.monotonic()
    answer = ask_runtime(services, {"action": "check_access"}, DEADLINES["runtime"])
    seconds = time.monotonic() - began
    with _kept_lock:
        try:
            _kept[runtime] = (time.monotonic(), answer, seconds)
        except TypeError:  # a runtime that cannot be held weakly is asked every time
            pass
    return answer, seconds


def runtime_checks(services: Services) -> tuple[list[dict], bool]:
    """The runtime and search by meaning. False when the runtime refused or failed (a slow one is a warning)."""
    try:
        answer, seconds = _runtime_answer(services)
    except Exception as error:
        log.warning("the runtime check failed: %r", error)
        timed_out = "timed out" in str(error).lower() or isinstance(error, TimeoutError)
        if timed_out:
            return [_check("The runtime", "warning", "It did not answer in time. It may be starting; check again "
                                                     "in a minute."),
                    _check("Search by meaning", "warning", "Not checked, because the runtime did not answer.")], True
        return [_check("The runtime", "failed", "It could not be reached, so a draft cannot start."),
                _check("Search by meaning", "warning", "Not checked, because the runtime could not be reached.")], False
    if answer is None:
        return [_check("The runtime", "ok", "Drafts run on this computer."),
                _check("Search by meaning", "warning", "Checked only in the cloud.")], True
    access = answer.get("access") if isinstance(answer.get("access"), dict) else None
    if access is None:
        return [_check("The runtime", "warning", "It answered, but not as expected. Check it again after the next "
                                                 "update."),
                _check("Search by meaning", "warning", "Not checked.")], True
    lines = [_check("The runtime", "ok", f"Reachable; it answered in {seconds:.1f} s.")]
    search = access.get("knowledge_base")
    if search == "ok":
        lines.append(_check("Search by meaning", "ok", "Working."))
    elif search == "not set":
        lines.append(_check("Search by meaning", "warning", "Not set up, so drafts search the library by its words."))
    else:
        lines.append(_check("Search by meaning", "warning", "Not working now, so drafts search the library by its "
                                                            "words and may miss sections worded differently."))
    return lines, True


def outside_check(services: Services) -> tuple[list[dict], bool]:
    """One line on OpenRouter, while the newer models are the provider in force: reachable, key accepted, credit
    left. The runtime asks, since only it may read the key. Failed when its key is refused or its credit has run
    out: no draft can be made, and none moves to AWS by itself."""
    answer = ask_runtime(services, {"action": "check_outside"}, DEADLINES["outside"])
    if answer is None:
        return [_check(NAMES["outside"], "warning", f"{IN_USE} Checked only in the cloud.")], True
    row = answer.get("outside") if isinstance(answer, dict) else None
    if not isinstance(row, dict) or row.get("state") not in ("ok", "warning", "failed"):
        return [_check(NAMES["outside"], "failed", f"{IN_USE} It is not set up on the runtime.")], False
    return [_check(NAMES["outside"], row["state"], f"{IN_USE} {row.get('text') or ''}".strip())], row["state"] != "failed"


def library_check(services: Services) -> tuple[list[dict], bool]:
    from api.added_routes import rows as added_rows
    rows = catalogue_for(services.library).rows(services.library, services.files)
    sections = sum(int(row.get("section_count") or 0) for row in rows)
    if not sections:
        return [_check("The library", "failed", "No sections are loaded, so a draft would have nothing to cite.")], False
    text = f"{sections:,} sections from {len(rows):,} sources are loaded."
    added = added_rows(services)  # the documents staff added, which every draft also searches
    if added:
        count = sum(int(row.get("section_count") or 0) for row in added)
        text = (f"{sections + count:,} sections from {len(rows) + len(added):,} sources are loaded, "
                f"{len(added):,} of them added by staff.")
    return [_check("The library", "ok", text)], True


def runs_started_today(services: Services) -> int:
    """Runs whose id says they started today (UTC), with one listing."""
    day = f"run-{services.now():%Y%m%d}-"
    files = services.files
    if isinstance(files, S3Files):
        root = f"{files.prefix}/runs/" if files.prefix else "runs/"
        found = set()
        for page in files.client.get_paginator("list_objects_v2").paginate(
                Bucket=files.bucket, Prefix=root + day, Delimiter="/"):
            found.update(item["Prefix"] for item in page.get("CommonPrefixes", []))
        return len(found)
    if isinstance(files, LocalFiles):
        folder = files.root / "runs"
        return sum(1 for path in folder.glob(f"{day}*") if (path / "status.json").is_file()) if folder.is_dir() else 0
    return len({key.split("/")[1] for key in files.keys("runs") if key.split("/")[1].startswith(day)})


def today_check(services: Services, count: int) -> tuple[list[dict], bool]:
    limit = services.runs_per_day
    if count >= limit:
        return [_check("Drafts today", "failed", f"{count} of {limit} started today, the most allowed in one day, "
                                                 "so a new one can start tomorrow (UTC).")], False
    state = "warning" if count >= limit * 0.8 else "ok"
    return [_check("Drafts today", state, f"{count} of {limit} started today.")], True


def last_run_check(services: Services) -> tuple[list[dict], bool]:
    from api import run_routes
    from api.run_index import summaries
    rows = summaries(services.files, run_routes.LIST_LIMIT, lambda run_id: run_routes._summary(services, run_id))
    rows.sort(key=lambda row: row["started"], reverse=True)
    lines = []
    busy = sum(1 for row in rows if row["state"] not in FINISHED)
    if busy >= services.runs_at_once:
        lines.append(_check("Drafts being written", "warning", f"{busy} are being written, the most at once, so a "
                                                               "new one can start when one finishes."))
    elif busy:
        lines.append(_check("Drafts being written", "ok", f"{busy} {'is' if busy == 1 else 'are'} being written now."))
    last = next((row for row in rows if row["state"] in FINISHED), None)
    if last is None:
        return [*lines, _check("The last run", "ok", "No draft has finished yet.")], True
    when = _clock(last["updated"])
    if last["state"] == "failed":
        status = RunFiles(services.files, last["run_id"]).status()
        why = status.error.message if status and status.error else "It did not finish."
        return [*lines, _check("The last run", "warning", f"Failed at {when}: {why}")], True
    usage = RunFiles(services.files, last["run_id"]).read("usage") or {}
    took = usage.get("seconds_from_request") or usage.get("seconds")
    done = "Finalized" if last["state"] == "finalized" else "Ready"
    after = f", {_duration(float(took))} after it was asked for" if isinstance(took, (int, float)) and took > 0 else ""
    return [*lines, _check("The last run", "ok", f"{done} at {when}{after}.")], True


# -- the route -----------------------------------------------------------------------------------------------

NAMES = {"models": "AWS models", "outside": "OpenRouter", "runtime": "The runtime", "library": "The library",
         "today": "Drafts today", "last": "The last run"}


def _kept_answer(services: Services) -> dict | None:
    """The last answer with its time, as any instance saved it, when it is recent enough to show."""
    try:
        found = services.files.read(LAST_KEY)
    except Exception:
        log.warning("%s could not be read", LAST_KEY, exc_info=True)
        return None
    if not isinstance(found, dict) or not isinstance(found.get("checks"), list) or not isinstance(found.get("checked"), str):
        return None
    try:
        age = (services.now() - datetime.fromisoformat(found["checked"])).total_seconds()
    except (TypeError, ValueError):
        return None
    return found if 0 <= age < LAST_SHOWN else None


def preflight(services: Services, request) -> dict:
    """GET /preflight: the last answer when it is recent, with the time it was made (`checked`); with ?fresh=1, or
    when there is none that recent, every check now."""
    if (request.query or {}).get("fresh") not in ("1", "true"):
        kept = _kept_answer(services)
        if kept is not None:
            return kept
    answer = {**run_checks(services), "checked": services.now().isoformat(timespec="seconds")}
    try:
        services.files.write(LAST_KEY, answer)
    except Exception:  # only a shortcut: the next ask runs the checks
        log.warning("%s could not be saved", LAST_KEY, exc_info=True)
    return answer


def run_checks(services: Services) -> dict:
    """Every check now. Each check is one job with its own deadline; one that does not answer in time is a
    warning, except the model check: without it no one can say a draft would be written."""
    from api.settings_routes import outside_on
    began = time.monotonic()
    counted = _pool.submit(runs_started_today, services)
    provider = "outside" if services.outside_allowed and outside_on(services) else "models"  # the one in force, first
    jobs = {provider: _pool.submit(outside_check if provider == "outside" else model_checks, services),
            "runtime": _pool.submit(runtime_checks, services),
            "library": _pool.submit(library_check, services),
            "today": _pool.submit(lambda: today_check(services, counted.result())),
            "last": _pool.submit(last_run_check, services)}
    checks, ready = [], True
    for key, future in jobs.items():
        try:
            lines, can_draft = future.result(timeout=max(0.0, began + DEADLINES[key] - time.monotonic()))
        except Exception as error:
            slow = not future.done()
            log.warning("the %s check %s: %r", key, "was too slow" if slow else "failed", error)
            state = "failed" if key == "models" else "warning"
            text = f"The check {SLOW.format(seconds=DEADLINES[key])}" if slow else "The check could not be made."
            text = f"{IN_USE} {text}" if key == provider else text
            lines, can_draft = [_check(NAMES[key], state, text)], key != "models"
        checks += lines
        ready = ready and can_draft
    runs_today = counted.result() if counted.done() and counted.exception() is None else 0
    return {"ready": ready, "checks": checks, "runs_today": runs_today, "runs_limit": services.runs_per_day}
