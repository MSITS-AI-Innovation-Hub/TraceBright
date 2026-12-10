"""Archiving a draft: a flag kept with the run. Nothing is ever deleted; the trail matters in an audit office.

The flag is the run's archived.json: {"archived": true or false, "at": when, "changes": [{"archived", "at"}, ...]},
every change kept. A run without the file was never archived. An archived draft is left out of the procedures board
and the run list (GET /runs?archived=1 brings it back into the list), and staff can bring it back for good.

A draft still being written cannot be archived, and neither can a procedure's current version (api/procedure_routes.py)
unless the request also says "withdraw_current": true, for a version finalized by mistake.
A draft finalized after it was archived counts as not archived: finalizing it is staff choosing it."""
from datetime import datetime

from core.runs import FINISHED, RunFiles, RunStatus, now as stamp

from api.services import Failure, Services

FILE = "archived"
BAD_BODY = "Say whether to archive the draft: archived is true or false."
STILL_WRITING = "This draft is still being written. It can be archived once it has finished or stopped."
CURRENT = ("This is the current version of {name}, so it stays on the board. Once a newer draft is finalized, this one "
           "can be archived.")


def flag(runs: RunFiles) -> dict | None:
    """The run's archive file as saved, or None when it has none or it cannot be read."""
    try:
        data = runs.read(FILE)
    except Exception:  # a file that cannot be read archives nothing
        return None
    return data if isinstance(data, dict) and isinstance(data.get("archived"), bool) else None


def _later(first: str, second: str) -> bool:
    try:
        return datetime.fromisoformat(first) > datetime.fromisoformat(second)
    except (TypeError, ValueError):
        return False


def is_archived(runs: RunFiles, status: RunStatus) -> bool:
    saved = flag(runs)
    if not saved or not saved["archived"]:
        return False
    # Finalized after it was archived: staff chose it, so it is back.
    return not (status.state == "finalized" and _later(status.updated, str(saved.get("at") or "")))


def archive_run(services: Services, request, run_id: str) -> dict:
    """PUT /runs/{id}/archive with {"archived": true | false}: answers {run_id, archived}."""
    from api import procedure_routes, run_routes  # imported on first use, as the router does
    runs, status = run_routes._run(services, run_id)
    wanted = request.json().get("archived")
    if not isinstance(wanted, bool):
        raise Failure(400, BAD_BODY)
    if wanted == is_archived(runs, status):
        return {"run_id": run_id, "archived": wanted}
    if wanted and status.state not in FINISHED:
        raise Failure(409, STILL_WRITING)
    # A current version stays on the board unless the request says plainly that it is to be withdrawn
    # ({"archived": true, "withdraw_current": true}): a version finalized by mistake must not be stuck there.
    # The page offers it as "Withdraw this version", with a short confirmation; the version finalized before it, if
    # any, becomes current again.
    if wanted and status.state == "finalized" and request.json().get("withdraw_current") is not True:
        procedure_id = procedure_routes.procedure_of(runs)
        if procedure_id and procedure_routes.current_run(services, procedure_id) == run_id:
            raise Failure(409, CURRENT.format(name=procedure_routes.name_of(procedure_id)))
    at = stamp()
    changes = [change for change in (flag(runs) or {}).get("changes") or [] if isinstance(change, dict)]
    runs.write(FILE, {"archived": wanted, "at": at, "changes": [*changes, {"archived": wanted, "at": at}]})
    return {"run_id": run_id, "archived": wanted}
