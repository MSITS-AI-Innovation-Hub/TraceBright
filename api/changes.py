"""One small note in the data files that changes whenever staff change something through the API.

Every request that is not a read (starting a draft, saving, finalizing, archiving, help on an open item, the models
setting, removing a lesson) writes a new token to cache/changed.json once it has been answered or refused, on
whichever instance answered it. A read route that made an answer from many files (the run list, the board, a
procedure's history, a finished draft) may keep what it made with the token it read before making it, and use it
again while the token is the same, for at most a minute: within that minute only work the API itself did not do
could change it (a run in progress, which is always read again; a file changed by hand).

S3 reads its own writes, so a read that starts after a write has been answered sees the new token on any
instance. The note is only a shortcut: when it cannot be read, nothing kept is used."""
import logging
import uuid

from core.files import Files
from core.runs import now as stamp

log = logging.getLogger(__name__)

KEY = "cache/changed.json"
REUSE_SECONDS = 60  # what was made with a token is made again after this, even if the token is the same


def mark(files: Files) -> None:
    """Say that something may have changed. Never raises: a note that could not be written only means the next
    reads make their answers again, once its token has gone, or after a minute."""
    try:
        files.write(KEY, {"token": uuid.uuid4().hex, "at": stamp()})
    except Exception:
        log.warning("%s could not be written", KEY, exc_info=True)


def begin(files: Files) -> None:
    """Write the first note when there is none, so reads can keep their answers before anyone has changed anything
    (a new deployment, a new set of data files). Called while a new instance starts. Never raises."""
    try:
        if files.read(KEY) is None:
            mark(files)
    except Exception:
        log.warning("%s could not be read", KEY, exc_info=True)


def token(files: Files) -> str | None:
    """The token now; None when there is no note or it cannot be read, and then nothing kept may be used."""
    try:
        data = files.read(KEY)
    except Exception:
        log.warning("%s could not be read", KEY, exc_info=True)
        return None
    value = data.get("token") if isinstance(data, dict) else None
    return value if isinstance(value, str) and value else None
