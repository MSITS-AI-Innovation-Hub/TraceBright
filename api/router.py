"""Routing, the access key and plain error answers. No AWS here: everything comes in through Services."""
import hmac
import logging
import re
from typing import Any, Callable
from urllib.parse import unquote

from core.errors import message_for

from api.http import Request, Response  # here too, where the routes and the tests have always found them
from api import archive, assist_routes, lesson_routes, library_routes, model_routes, preflight_routes, procedure_routes
from api import added_routes, changes, settings_routes, start_routes
from api.services import Failure, Services

log = logging.getLogger(__name__)

MAX_BODY_BYTES = 7 * 1024 * 1024  # a 5 MB attachment is about 6.7 MB once encoded
TOO_LARGE = "That is too much to send at once. Shorten the text or attach a smaller file, then try again."


Handler = Callable[..., Any]


def _run_route(name: str) -> Handler:
    """A run route, imported on first use. The run routes bring the Word export and the checks, which the
    other routes do not need, so a new instance answering /models or /library starts without them."""
    def handler(*args):
        from api import run_routes
        return getattr(run_routes, name)(*args)

    handler.__name__ = handler.__qualname__ = name
    return handler


ROUTES: list[tuple[str, re.Pattern, Handler]] = [
    (method, re.compile(f"^{pattern}$"), handler) for method, pattern, handler in [
        ("GET", r"/start", start_routes.start),
        ("GET", r"/models", model_routes.list_models),
        ("GET", r"/modes", settings_routes.get_modes),
        ("GET", r"/settings", settings_routes.get_settings),
        ("PUT", r"/settings", settings_routes.put_settings),
        ("GET", r"/procedures", procedure_routes.list_procedures),
        ("GET", r"/procedures/([^/]+)/history", procedure_routes.history),
        ("GET", r"/preflight", preflight_routes.preflight),
        ("POST", r"/runs", _run_route("start_run")),
        ("GET", r"/runs", _run_route("list_runs")),
        ("GET", r"/runs/([^/]+)", _run_route("get_run")),
        ("PUT", r"/runs/([^/]+)/draft", _run_route("save_draft")),
        ("POST", r"/runs/([^/]+)/finalize", _run_route("finalize")),
        ("GET", r"/runs/([^/]+)/word", _run_route("word_link")),
        ("GET", r"/runs/([^/]+)/timeline", _run_route("timeline")),
        ("PUT", r"/runs/([^/]+)/archive", archive.archive_run),
        ("POST", r"/runs/([^/]+)/assist", assist_routes.assist),
        ("GET", r"/sections/([^/]+)/([^/]+)", library_routes.get_section),
        ("GET", r"/library", library_routes.get_library),
        ("POST", r"/library", added_routes.add_document),
        ("GET", r"/library/([^/]+)", library_routes.get_library_source),
        ("DELETE", r"/library/([^/]+)", added_routes.remove_document),
        ("GET", r"/lessons", lesson_routes.list_lessons),
        ("DELETE", r"/lessons/([^/]+)", lesson_routes.remove_lesson),
    ]
]


class Api:
    def __init__(self, services: Services):
        self.services = services
        share = getattr(services.models, "share", None)
        if callable(share):
            share(services.files)  # every instance finds the latest model check in the data files

    def _allowed(self, request: Request) -> bool:
        given = request.headers.get("x-access-key", "")
        return bool(given) and hmac.compare_digest(given.encode("utf-8"), self.services.access_key().encode("utf-8"))

    def handle(self, request: Request) -> Response:
        method = request.method.upper()
        if method == "OPTIONS":
            return Response(204)
        writing = False
        try:
            if not self._allowed(request):
                return Response(401, {"message": "That key was not accepted."})
            if len(request.body) > MAX_BODY_BYTES:
                return Response(413, {"message": TOO_LARGE})
            # Anything but a read may change what the reads answer, even when it is refused part way: the note of
            # changes is written once it is done, so a read that starts after this answer makes its answer again.
            writing = method not in ("GET", "HEAD")
            path = request.path.rstrip("/") or "/"
            known = False
            for route_method, pattern, handler in ROUTES:
                match = pattern.match(path)
                if not match:
                    continue
                known = True
                if route_method != method:
                    continue
                parts = [unquote(group) for group in match.groups()]
                result = handler(self.services, request, *parts)
                return result if isinstance(result, Response) else Response(200, result)
            if known:
                return Response(405, {"message": "That action is not available here."})
            return Response(404, {"message": "TraceBright does not know that address."})
        except Failure as failure:
            return Response(failure.status, {"message": failure.message})
        except Exception:
            log.exception("%s %s failed", method, request.path)
            return Response(500, {"message": message_for("unexpected")})
        finally:
            if writing:
                changes.mark(self.services.files)
