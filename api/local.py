"""The same routes on your own computer, for using the web page end to end without the cloud.

    python -m api.local --library build/library --library build/private --data runs-local/
    VITE_API_URL=http://localhost:8787 npm run dev      (in web/)

A random access key is made and printed at start-up unless you pass --key. Only the local web page
(http://localhost:5173) may call it from a browser, and Word downloads use signed links that expire. Runs start in this process by calling
agents.pipeline.run_pipeline, and call Bedrock with your AWS_PROFILE. Lessons are kept in the data folder
by the same lesson store the cloud uses (memory.store), so finalizing a draft here teaches the next run.
"""
import argparse
import json
import logging
import mimetypes
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from core.files import LocalFiles
from core.layers import open_library
from core.runs import RunFiles, RunRequest

from api.blobs import LocalBlobs
from api.model_check import ModelCheck, bedrock_answers
from api.router import Api, Request
from api.services import Services, StartFailed
from api.settings_routes import outside_rules
from api.wire import encode

PORT = 8787
WEB_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")  # the Vite dev server
GAPS = Path(__file__).with_name("gaps.json")
log = logging.getLogger("api.local")


def pipeline_status() -> str | None:
    """None when agents.pipeline can be imported, else the reason it cannot."""
    try:
        import agents.pipeline  # noqa: F401
    except Exception as error:
        return f"{type(error).__name__}: {error}"
    return None


def pipeline_starter(files: LocalFiles, libraries: list[Path] | Path, lessons=None, hidden: tuple[str, ...] = (),
                     kb_id: str | None = None):
    """Starts a run in a background thread of this process. Hidden sources are left out, as if not held.
    With a Knowledge Base id, search uses the Knowledge Base; else keyword search."""
    places = [str(path) for path in ([libraries] if isinstance(libraries, Path) else libraries)]

    def start(request: RunRequest) -> None:
        try:
            import agents.models
            from agents import added, openrouter
            from agents.pipeline import run_pipeline
            from agents.stores import run_store, searcher_for
        except Exception as error:
            raise StartFailed(f"The local agent code could not be loaded ({type(error).__name__}: {error}). "
                              "Runs cannot start until agents.pipeline imports.") from error
        runs = RunFiles(files, request.run_id)

        def work():
            try:
                # Models outside AWS work here as in the cloud, when this computer allows them (the same
                # TB_OUTSIDE_ settings, with the key in the file TB_OUTSIDE_KEY_FILE names).
                papers = added.documents(files)  # the documents staff added here, as in the cloud
                door = openrouter.door_for(request, places, os.environ, added=papers)
                hide, notices = openrouter.without_papers(door, [*hidden, *request.hidden])
                papers = added.visible(papers, hide)
                store = run_store(runs, places, hide, added.store_layers(papers))
                make_model = agents.models.factory_for(request, request.model, door, factory=agents.models.bedrock_factory)
                searcher = added.with_added(searcher_for(places, kb_id, hide), places, hide, papers)
                run_pipeline(request, store, runs, make_model, request.model, searcher,
                             lessons=lessons if openrouter.lessons_allowed(door) else None, notices=notices)
            except Exception:
                log.exception("run %s crashed", request.run_id)

        threading.Thread(target=work, name=request.run_id, daemon=True).start()

    return start


def find_kb_id() -> str | None:
    try:
        from agents.stores import find_kb_id as lookup
    except Exception:
        return None
    return lookup()


def local_lessons(files: LocalFiles):
    """Lessons as files under <data>/lessons/, matched to requests with Nova embeddings (or words if those fail)."""
    from memory.store import open_lesson_store
    return open_lesson_store(files)


def build_services(libraries: list[Path] | Path, data: Path, key: str, base_url: str,
                   hidden: tuple[str, ...] = (), kb_id: str | None = None) -> Services:
    libraries = [libraries] if isinstance(libraries, Path) else list(libraries)
    files = LocalFiles(data)
    lessons = local_lessons(files)
    services = Services(
        files=files, library=open_library([str(path) for path in libraries], hidden=hidden),
        access_key=lambda: key,
        models=ModelCheck(bedrock_answers()),
        start_run=pipeline_starter(files, libraries, lessons, hidden, kb_id),
        blobs=LocalBlobs(data, base_url),
        lessons=lessons,
        gaps=json.loads(GAPS.read_text(encoding="utf-8")),
    )
    services.outside_allowed, services.outside_papers = outside_rules(os.environ)
    return services


def choose_key(given: str | None) -> str:
    """The key given with --key, else a new random one for this session."""
    return given or secrets.token_urlsafe(24)


def make_server(services: Services, port: int = PORT, origins: tuple[str, ...] = WEB_ORIGINS) -> ThreadingHTTPServer:
    api = Api(services)
    blobs = services.blobs

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: bytes = b"", content_type: str = "application/json", extra: dict | None = None):
            self.send_response(status)
            extra = dict(extra or {})
            vary = [extra.pop("vary")] if "vary" in extra else []
            origin = self.headers.get("Origin")
            if origin in origins:
                self.send_header("Access-Control-Allow-Origin", origin)
                vary.insert(0, "Origin")
                self.send_header("Access-Control-Allow-Headers", "x-access-key, content-type")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
            if vary:
                self.send_header("Vary", ", ".join(vary))
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for name, value in extra.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _download(self, parts: list[str], query: dict) -> None:
            if len(parts) != 3 or ".." in parts[1] + parts[2]:
                return self._send(404, b'{"message": "That file was not found."}')
            if not blobs.signed(parts[1], parts[2], query.get("expires", [""])[0], query.get("signature", [""])[0]):
                return self._send(403, b'{"message": "That download link has expired. Download the file again."}')
            path = blobs.path(parts[1], parts[2])
            if not path.is_file():
                return self._send(404, b'{"message": "That file was not found."}')
            filename = query.get("filename", [path.name])[0].replace('"', "")
            self._send(200, path.read_bytes(), mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                       {"Content-Disposition": f'attachment; filename="{filename}"'})

        def _handle(self) -> None:
            url = urlsplit(self.path)
            parts = [unquote(part) for part in url.path.split("/") if part]
            if self.command == "GET" and parts[:1] == ["download"]:
                return self._download(parts, parse_qs(url.query))
            length = int(self.headers.get("Content-Length") or 0)
            request = Request(
                method=self.command, path=url.path,
                headers={name.lower(): value for name, value in self.headers.items()},
                body=self.rfile.read(length) if length else b"",
                query={name: values[0] for name, values in parse_qs(url.query).items()})
            status, headers, body = encode(request, api.handle(request))
            self._send(status, body, headers.pop("content-type", "application/json"), headers)

        do_GET = do_POST = do_PUT = do_DELETE = do_OPTIONS = _handle

        def log_message(self, format, *args):
            log.info("%s %s", self.command, self.path)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(prog="python -m api.local", description=__doc__.split("\n\n")[0])
    parser.add_argument("--library", required=True, action="append",
                        help="Library folder holding sources/ and sections/. Repeat to combine libraries.")
    parser.add_argument("--data", default="runs-local", help="Folder for run files and lessons.")
    parser.add_argument("--hide", action="append", default=[],
                        help="A source id to leave out, as if it were not held (for example to run a request as a "
                             "new procedure). Repeatable.")
    parser.add_argument("--keyword-search", action="store_true",
                        help="Search with keywords only, even when the Knowledge Base can be reached.")
    parser.add_argument("--key", default=None,
                        help="The access key the page must send. Without it, a random key is made and printed.")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")

    libraries = [Path(place) for place in args.library]
    for library in libraries:
        if not (library / "sections").is_dir():
            raise SystemExit(f"No library at {library}: expected a folder holding sections/.")
    Path(args.data).mkdir(parents=True, exist_ok=True)
    problem = pipeline_status()
    kb_id = None if args.keyword_search else find_kb_id()
    key = choose_key(args.key)
    services = build_services(libraries, Path(args.data), key, f"http://localhost:{args.port}", tuple(args.hide),
                              kb_id)
    server = make_server(services, args.port)
    print(f"TraceBright API on http://localhost:{args.port}   access key: {key}")
    print(f"Libraries: {', '.join(map(str, libraries))}   Data: {args.data}"
          + (f"   Hidden: {', '.join(args.hide)}" if args.hide else ""), flush=True)
    if problem:
        print(f"agents.pipeline is MISSING or broken, so starting a run will fail: {problem}")
    else:
        print("agents.pipeline found: runs start in this process and call Bedrock with your AWS profile.")
    print(f"Search: Knowledge Base {kb_id}" if kb_id else "Search: keywords (no Knowledge Base found)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
