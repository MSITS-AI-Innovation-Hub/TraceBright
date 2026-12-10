"""Models refused for the account's daily token limit, as the API and the agent both record them.

Bedrock's daily token limit behaves like a rolling 24 hours, not a reset at midnight: Claude Sonnet 4.6 was
refused from 20:19 to 20:52 UTC one evening and again at 00:05 UTC, and Claude Opus 4.6 at 05:57 and again at
06:45. So the time of the latest refusal is kept, one small file per model under model-limits/refused/, and a
model counts as limited for HOLD after it. Refusals were seen to repeat for up to 48 minutes, and small calls
passed again 30 to 35 minutes after one, so the hold is an hour. After that the API asks the model once with a
cheap call (api/limits.py) instead of letting a draft find out; if a run's model is refused anyway, the run hands
over to the next model (agents/ladder.py) and the refusal is recorded again.

Older records, one file per model and day (model-limits/<day>/...), carry no time and are not read."""
import re
from datetime import datetime, timedelta, timezone

from core.files import Files

FOLDER = "model-limits/refused"
HOLD = timedelta(hours=1)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def moment(value) -> datetime | None:
    """A time from a datetime or an ISO string, in UTC; None when it cannot be read."""
    if isinstance(value, datetime):
        found = value
    else:
        try:
            found = datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            return None
    return found if found.tzinfo else found.replace(tzinfo=timezone.utc)


def _key(model_id: str) -> str:
    return f"{FOLDER}/{re.sub(r'[^A-Za-z0-9._-]', '_', model_id)}.json"


def record(files: Files, model_id: str) -> dict | None:
    data = files.read(_key(model_id))
    return data if isinstance(data, dict) and data.get("model_id") == model_id else None


def remember_limit(files: Files, model_id: str, when=None) -> None:
    """Record that the model was refused for its daily limit at `when` (now when not given). An older time never
    replaces a newer one."""
    refused = moment(when) if when is not None else utc_now()
    refused = refused or utc_now()
    known = record(files, model_id)
    before = moment((known or {}).get("refused"))
    if before is not None and before >= refused:
        return
    files.write(_key(model_id), {"model_id": model_id, "refused": refused.isoformat(timespec="seconds")})


def remember_answer(files: Files, model_id: str, when=None) -> None:
    """Record that the model accepted a call after its hold, so it is offered again."""
    known = record(files, model_id)
    if known is None:
        return
    answered = moment(when) if when is not None else utc_now()
    files.write(_key(model_id), {**known, "answered": answered.isoformat(timespec="seconds")})


def records(files: Files) -> dict[str, dict]:
    """Every model's record, by model id. A storage problem gives none: a run then finds out from Bedrock."""
    found = {}
    try:
        for key in files.keys(FOLDER):
            data = files.read(key)
            if isinstance(data, dict) and isinstance(data.get("model_id"), str) and moment(data.get("refused")):
                found[data["model_id"]] = data
    except Exception:
        return {}
    return found


def state(data: dict, now: datetime) -> str:
    """"held" within HOLD of the latest refusal, "answered" when a call passed after it, else "lapsed"."""
    refused = moment(data.get("refused"))
    answered = moment(data.get("answered"))
    if refused is None or (answered is not None and answered >= refused):
        return "answered"
    return "held" if now - refused < HOLD else "lapsed"


def limited_now(files: Files, now: datetime | None = None) -> set[str]:
    """The models refused within the hold. A run starts past these; after the hold it tries the model again."""
    now = now or utc_now()
    return {model_id for model_id, data in records(files).items() if state(data, now) == "held"}
