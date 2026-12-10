"""A run that has shown no sign of life for too long is closed as failed, and the page is told why.

Signs of life are the run's status time and the time of the newest file in the run's folder (findings,
captures, the trace, or a heartbeat the pipeline writes)."""
from datetime import datetime, timedelta, timezone

from core.runs import FINISHED, RunFiles, RunStatus

# Well above the longest stage: the writer may take 10 minutes, a revision 4 more, and a model answer that
# stalls up to 5 more before the stage notices. The shared setting (10 minutes) is shorter than that.
STALLED_AFTER_MINUTES = 30


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def last_sign_of_life(runs: RunFiles, status: RunStatus) -> datetime:
    updated = _utc(datetime.fromisoformat(status.updated))
    newest = getattr(runs.files, "newest", None)
    touched = newest() if newest else None
    return max(updated, _utc(touched)) if touched else updated


def close_if_stalled(runs: RunFiles, status: RunStatus, now: datetime) -> RunStatus:
    if status.state in FINISHED:
        return status
    limit = timedelta(minutes=STALLED_AFTER_MINUTES)
    if now - _utc(datetime.fromisoformat(status.updated)) < limit:
        return status
    if now - last_sign_of_life(runs, status) < limit:
        return status
    return runs.fail(status, "stalled", kept(runs))


def kept(runs: RunFiles) -> str:
    """What the run kept, in plain words, as the pipeline says it: the plan, the findings, and any sections
    written and checked before it stalled (core/runs.py)."""
    return runs.kept()
