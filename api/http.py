"""A request and an answer as the routes see them, apart from the router so any route can import them."""
import json
from dataclasses import dataclass, field
from typing import Any

from core.draft import printable

from api.services import Failure

UNREADABLE = "TraceBright could not read that request. Reload the page and try again."


@dataclass
class Request:
    method: str
    path: str
    headers: dict[str, str] = field(default_factory=dict)  # names in lower case
    body: bytes = b""
    query: dict[str, str] = field(default_factory=dict)

    def json(self) -> dict:
        """The body as a JSON object, with control characters and lone surrogates taken out of its text."""
        try:
            data = json.loads(self.body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            raise Failure(400, UNREADABLE)
        if not isinstance(data, dict):
            raise Failure(400, UNREADABLE)
        return printable(data)


@dataclass
class Response:
    status: int
    body: Any = None  # a dict or list to send as JSON; None for an empty answer
    cache: str | None = None  # Cache-Control for a GET answer that may be kept without asking (api/wire.py)
