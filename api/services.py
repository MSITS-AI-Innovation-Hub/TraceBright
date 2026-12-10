"""What the routes need from outside: files, the library, the key, models, starting a run, downloads, lessons."""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

from core.draft import Lesson
from core.files import Files
from core.runs import RunRequest
from core.sources import SourceStore

from api.model_check import ModelCheck


RUNS_PER_DAY = 40  # runs started in one day (UTC); each costs model time
RUNS_AT_ONCE = 3   # runs in progress at the same time


class Failure(Exception):
    """A problem to show staff in plain words, with the HTTP status to send."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class StartFailed(Exception):
    """Starting the agent run did not work. The message is plain words for staff."""


class Blobs(Protocol):
    def put(self, run_id: str, name: str, data: bytes, content_type: str) -> None: ...
    def link(self, run_id: str, name: str, filename: str, seconds: int) -> str: ...


class LessonPort(Protocol):
    def list_all(self) -> list[Lesson]: ...
    def remember(self, lesson: Lesson) -> Any: ...
    def forget(self, lesson_id: str) -> Any: ...


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class Services:
    files: Files                              # holds runs/<id>/...
    library: SourceStore
    access_key: Callable[[], str]
    models: ModelCheck
    start_run: Callable[[RunRequest], None]
    blobs: Blobs
    lessons: LessonPort | None
    gaps: list[dict] = field(default_factory=list)
    now: Callable[[], datetime] = utc_now
    runs_per_day: int = RUNS_PER_DAY
    runs_at_once: int = RUNS_AT_ONCE
    outside_allowed: bool = False             # the deployment may use models outside AWS (api/settings_routes.py)
    outside_papers: str = "leave_out"         # "send" when MDRS's working papers may go to them
