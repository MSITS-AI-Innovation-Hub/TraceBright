"""Which models the API offers while one is refused for the daily token limit (the record is core/limits.py).

A model refused within the last hour is not offered. After the hour it is asked once with a cheap call that asks
for as much room as a run's own calls do (32,000 tokens out; it answers one word and costs about 20 tokens). A
one-word call with little room was seen to pass while runs were refused. Whether Bedrock refuses the roomier
call at the limit has not been seen yet: no model was refused when this was written. If the cheap call is
refused for the day, the refusal is recorded again and the hold starts over; if it passes, the model is offered
again; if it cannot tell (a timeout), the model is offered, because a run refused on it hands over to the next
model at once. What the cheap call found is recorded with the model, so other instances do not ask again."""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime
from typing import Callable

from core.files import Files
from core.limits import FOLDER, HOLD, moment, records, remember_answer, remember_limit, state, utc_now  # noqa: F401
from core.settings import REGION, ModelChoice

log = logging.getLogger(__name__)

ROOM_TOKENS = 32000      # what a run's model calls ask for (agents/models.py MAX_OUTPUT_TOKENS)
CHECK_SECONDS = 6
UNSURE_SECONDS = 120     # a cheap call that could not tell is not made again for this long by one instance

Recheck = Callable[[str], bool | None]  # model id -> True: accepted, False: refused for the day, None: unknown


def bedrock_recheck(client=None) -> Recheck:
    holder = {"client": client}

    def recheck(model_id: str) -> bool | None:
        if holder["client"] is None:
            import boto3
            from botocore.config import Config
            holder["client"] = boto3.client("bedrock-runtime", region_name=REGION, config=Config(
                read_timeout=CHECK_SECONDS, connect_timeout=3, retries={"max_attempts": 1}))
        try:
            holder["client"].converse(
                modelId=model_id, messages=[{"role": "user", "content": [{"text": "Reply with the one word: ready"}]}],
                inferenceConfig={"maxTokens": ROOM_TOKENS})
            return True
        except Exception as error:
            if "per day" in str(error).lower():
                return False
            log.warning("the cheap check of %s could not tell: %s", model_id, type(error).__name__)
            return None

    return recheck


recheck: Recheck = bedrock_recheck()  # replaced in tests

_unsure: dict[tuple[str, str], float] = {}
_unsure_lock = threading.Lock()


def _ask(files: Files, lapsed: dict[str, dict], now: datetime, ask: Recheck) -> set[str]:
    """Ask each model whose hold has passed, at the same time. Returns the ones refused again."""
    todo = {}
    with _unsure_lock:
        for model_id, data in lapsed.items():
            mark = (model_id, str(data.get("refused")))
            if time.monotonic() - _unsure.get(mark, -UNSURE_SECONDS) >= UNSURE_SECONDS:
                todo[model_id] = mark
    if not todo:
        return set()
    pool = ThreadPoolExecutor(max_workers=len(todo), thread_name_prefix="limit-check")
    asked = {model_id: pool.submit(ask, model_id) for model_id in todo}
    wait(asked.values(), timeout=CHECK_SECONDS)
    pool.shutdown(wait=False)
    refused = set()
    for model_id, future in asked.items():
        answer = future.result() if future.done() and not future.exception() else None
        try:
            if answer is True:
                remember_answer(files, model_id, now)
            elif answer is False:
                remember_limit(files, model_id, now)
                refused.add(model_id)
            else:
                with _unsure_lock:
                    _unsure[todo[model_id]] = time.monotonic()
        except Exception:
            log.warning("what the cheap check of %s found could not be saved", model_id, exc_info=True)
    return refused


def limited_now(files: Files, now: datetime | None = None, ask: Recheck | None = None) -> dict[str, datetime]:
    """The models limited now, each with its latest refusal: those within the hold, and those past it that the
    cheap call finds still refused. Without `ask`, models past the hold count as not limited."""
    now = now or utc_now()
    found = records(files)
    held = {model_id: moment(data["refused"]) for model_id, data in found.items() if state(data, now) == "held"}
    lapsed = {model_id: data for model_id, data in found.items() if state(data, now) == "lapsed"}
    if ask is not None and lapsed:
        held.update({model_id: now for model_id in _ask(files, lapsed, now, ask)})
    return held


def last_refused(files: Files, since: datetime) -> dict[str, datetime]:
    """Each model's latest refusal after `since`, whether or not it is still held."""
    return {model_id: moment(data["refused"]) for model_id, data in records(files).items()
            if moment(data["refused"]) >= since}


def without_limited(files: Files, models: list[ModelChoice], now: datetime | None = None,
                    ask: Recheck | None = None) -> list[ModelChoice]:
    """The models not limited now; all of them if every one is."""
    limited = limited_now(files, now, ask)
    return [m for m in models if m.model_id not in limited] or models
