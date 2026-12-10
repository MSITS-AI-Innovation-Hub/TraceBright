"""Which models answer right now: one tiny test call each, in parallel, remembered for ten minutes.

The test calls take about a second, and the page's first click often lands on a new Lambda instance. So the
answer is also kept in cache/model-check.json in the data files, where every instance finds it. The menu of
models may use an answer up to an hour old; starting a run uses one ten minutes old at most, so a model that
stopped answering is refused there with a plain message. After a run fails on a model, the kept answer is
marked out of date (check_again), so no instance takes it up again."""
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Callable

from core.files import Files
from core.settings import AWS_MODELS, MODELS, REGION, ModelChoice

log = logging.getLogger(__name__)

TTL_SECONDS = 600
MENU_SECONDS = 3600
RETRY_SECONDS = 60  # when nothing answered, look again sooner
CHECK_SECONDS = 6   # a model that has not answered one word by then is not answering (a usual answer takes 1 s)
SHARED_KEY = "cache/model-check.json"


def bedrock_answers(client=None) -> Callable[[str], bool]:
    """A test that sends one word to a model through Bedrock converse."""
    holder = {"client": client}

    def answers(model_id: str) -> bool:
        if holder["client"] is None:
            import boto3
            holder["client"] = boto3.client("bedrock-runtime", region_name=REGION)
        try:
            holder["client"].converse(
                modelId=model_id, messages=[{"role": "user", "content": [{"text": "Hi"}]}],
                inferenceConfig={"maxTokens": 5})
            return True
        except Exception:
            return False

    return answers


class ModelCheck:
    def __init__(self, answers: Callable[[str], bool], clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time):
        self._answers = answers
        self._clock = clock
        self._wall = wall
        self._lock = threading.Lock()
        self._found: list[ModelChoice] | None = None
        self._checked = 0.0       # by clock
        self._checked_at = 0.0    # by wall clock, to compare with other instances
        self._shared: Files | None = None
        self._marked = 0.0

    def share(self, files: Files | None) -> None:
        """Keep the answer where other instances find it."""
        self._shared = files

    @staticmethod
    def _within(found: list | None, age: float, max_age: float) -> bool:
        return found is not None and age < (max_age if found else min(max_age, RETRY_SECONDS))

    def _read_shared(self) -> dict | None:
        if self._shared is None:
            return None
        try:
            data = self._shared.read(SHARED_KEY)
        except Exception:
            log.warning("%s could not be read", SHARED_KEY, exc_info=True)
            return None
        return data if isinstance(data, dict) else None

    def _write_shared(self, data: dict) -> None:
        if self._shared is None:
            return
        try:
            self._shared.write(SHARED_KEY, data)
        except Exception:
            log.warning("%s could not be saved", SHARED_KEY, exc_info=True)

    def _adopt(self, shared: dict | None) -> None:
        """Take another instance's answer when it is newer than this one's, or forget this one's when a failed
        run marked answers out of date since."""
        if not shared:
            return
        marked = float(shared.get("out_of_date") or 0)
        if marked >= self._checked_at:
            self._found = None
        checked = float(shared.get("checked") or 0)
        if checked > self._checked_at and checked > marked and isinstance(shared.get("available"), list):
            ids = set(shared["available"])
            self._found = [m for m in sorted(AWS_MODELS, key=lambda m: m.rank) if m.model_id in ids]
            self._checked_at = checked
            self._checked = self._clock() - max(0.0, self._wall() - checked)

    def available(self, max_age: float = TTL_SECONDS) -> list[ModelChoice]:
        """The models that answer, best first, from an answer no older than `max_age` seconds."""
        with self._lock:
            if self._within(self._found, self._clock() - self._checked, min(max_age, TTL_SECONDS)):
                return list(self._found)
            self._adopt(self._read_shared())
            if self._within(self._found, self._clock() - self._checked, max_age):
                return list(self._found)
            ranked = sorted(AWS_MODELS, key=lambda m: m.rank)  # only AWS models are tested here
            pool = ThreadPoolExecutor(max_workers=len(ranked), thread_name_prefix="model-check")
            asked = [pool.submit(self._answers, m.model_id) for m in ranked]
            wait(asked, timeout=CHECK_SECONDS)
            pool.shutdown(wait=False)  # a call still waiting is left to finish on its own
            self._found = [m for m, future in zip(ranked, asked)
                           if future.done() and not future.exception() and future.result()]
            self._checked, self._checked_at = self._clock(), self._wall()
            self._write_shared({"checked": self._checked_at, "available": [m.model_id for m in self._found]})
            return list(self._found)

    def check_again(self) -> None:
        """Forget what was found, so the next request tests every model again (after a run hit a limit). Other
        instances are told through the kept answer, at most once a minute."""
        with self._lock:
            self._found = None
            now = self._wall()
            if self._shared is not None and now - self._marked >= RETRY_SECONDS:
                self._marked = now
                self._write_shared({"checked": 0, "available": [], "out_of_date": now})

    def listing(self) -> list[dict]:
        return [{**m.model_dump(), "default": position == 0} for position, m in enumerate(self.available())]

    def label(self, model_id: str) -> str:
        return next((m.label for m in MODELS if m.model_id == model_id), model_id)
