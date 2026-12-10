"""Times the page's read routes in this process against the live data, read-only.

The API is built as the function builds it (api/handler.py), with the function's own settings read from AWS,
but no S3 write reaches the bucket: each is kept in a folder on this computer instead (an overlay, kept between
runs of this script), and a read of a key the overlay holds is answered from it, so the shortcuts the code saves
(the cache/ files) work as they would once deployed. Without a note of changes in the bucket (api/changes.py), one
is put in the overlay, as after the first staff action. No run is ever started and the runtime is never reminded.
Each route is asked once in a fresh process ("first", as a new instance answers it) and then several times
("warm", the median). The times are this computer's, so each S3 call costs a round trip to us-east-1 from here; in
the cloud a call costs a few milliseconds instead. Compare before and after on the same computer.

    AWS_PROFILE=tracebright .venv/bin/python -m eval.api_speed [--repeat 5] [--preflight]

Nothing is printed that is private: no key, no bucket, no request or draft text. Run and source ids are not
printed either; routes are named by their shape.
"""
import argparse
import io
import json
import os
import statistics
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEPLOYED = ROOT / "infra" / ".build" / "deployed.json"
WRITES = ("put_object", "delete_object", "delete_objects", "copy_object", "upload_file", "upload_fileobj")


OVERLAY = Path(os.environ.get("TB_SPEED_OVERLAY") or Path(tempfile.gettempdir()) / "tracebright-speed-overlay")


class ReadOnly:
    """An S3 client that reads as usual, keeps every write in the overlay folder instead of the bucket (counting
    it), and answers a read of a key the overlay holds from there."""

    def __init__(self, client, dropped: list):
        self._client, self._dropped = client, dropped

    def __getattr__(self, name):
        if name in WRITES:
            def dropped(**kwargs):
                self._dropped.append((name, kwargs.get("Key", "")))
                if name == "put_object" and isinstance(kwargs.get("Body"), (bytes, bytearray)):
                    path = OVERLAY / kwargs["Key"]
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(kwargs["Body"])
                return {}
            return dropped
        if name == "get_object":
            def read(**kwargs):
                path = OVERLAY / kwargs.get("Key", "")
                if path.is_file():
                    try:  # the same round trip the bucket would take, so the times stay true
                        self._client.head_object(Bucket=kwargs["Bucket"], Key=kwargs["Key"])
                    except Exception:
                        pass
                    return {"Body": io.BytesIO(path.read_bytes())}
                return self._client.get_object(**kwargs)
            return read
        return getattr(self._client, name)


def note_of_changes(api) -> str:
    """A note of changes as there is one once a staff action has been made after deploying; in the overlay."""
    from api import changes
    if changes.token(api.services.files):
        return "in place"
    path = OVERLAY / changes.KEY
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"token": uuid.uuid4().hex, "at": "2026-11-29T00:00:00+00:00"}))
    return "put in the overlay"


def function_settings() -> dict:
    import boto3
    deployed = json.loads(DEPLOYED.read_text())
    lam = boto3.client("lambda", region_name="us-east-1")
    name = os.environ.get("TB_FUNCTION", "tracebright-api")
    env = lam.get_function_configuration(FunctionName=name)["Environment"]["Variables"]
    env.setdefault("TB_DATA_BUCKET", deployed["bucket"])
    return env


def build(dropped: list):
    import boto3
    real = boto3.client

    def client(service, *args, **kwargs):
        made = real(service, *args, **kwargs)
        return ReadOnly(made, dropped) if service == "s3" else made

    boto3.client = client
    began = time.perf_counter()
    from api import handler
    imported = time.perf_counter() - began
    began = time.perf_counter()
    api = handler.build_api()
    built = time.perf_counter() - began
    runtime = api.services.start_run

    class NoStart(type(runtime)):
        """The same runtime for the check before a demo, which only asks it questions; it never starts a run."""

        def __call__(self, request):
            raise RuntimeError("the speed check never starts a run")

        def remind(self):  # never wake the runtime from here
            pass

    runtime.__class__ = NoStart
    return api, imported, built


def ask(api, path: str, key: str, query: dict | None = None):
    from api.router import Request
    from api.wire import encode
    request = Request(method="GET", path=path, headers={"x-access-key": key, "accept-encoding": "gzip"},
                      query=query or {})
    began = time.perf_counter()
    response = api.handle(request)
    status, _, body = encode(request, response)
    return time.perf_counter() - began, status, response.body, len(body)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--preflight", action="store_true", help="also time GET /preflight (asks the runtime)")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    os.environ.update({name: value for name, value in function_settings().items()
                       if name.startswith("TB_") or name.startswith("PYDANTIC")})
    os.environ.pop("AWS_LAMBDA_FUNCTION_NAME", None)
    dropped: list = []
    api, imported, built = build(dropped)
    key = api.services.access_key()
    print(f"import api.handler {imported * 1000:.0f} ms, build_api {built * 1000:.0f} ms")
    try:
        print(f"note of changes: {note_of_changes(api)}")
    except ImportError:
        print("note of changes: none in this code")

    # The ids to ask for, found from the routes themselves (never printed).
    _, _, runs, _ = ask(api, "/runs", key)
    ready = next((row["run_id"] for row in runs if row["state"] in ("ready", "finalized")), None)
    timed = None
    for row in runs:
        if row["state"] in ("ready", "finalized") and ask(api, f"/runs/{row['run_id']}/timeline", key)[1] == 200:
            timed = row["run_id"]
            break
    _, _, board, _ = ask(api, "/procedures", key)
    counts = {}
    for row in runs:
        if row.get("procedure_id"):
            counts[row["procedure_id"]] = counts.get(row["procedure_id"], 0) + 1
    busiest = max(counts, key=counts.get) if counts else board["divisions"][0]["procedures"][0]["procedure_id"]
    _, _, library, _ = ask(api, "/library", key)
    source = max(library["sources"], key=lambda s: s["section_count"])["source_id"]
    _, _, sections, _ = ask(api, f"/library/{source}", key)
    section = sections["sections"][len(sections["sections"]) // 2]["section_id"]

    routes = [("/modes", "/modes", None), ("/settings", "/settings", None), ("/lessons", "/lessons", None),
              ("/procedures", "/procedures", None), ("/runs", "/runs", None),
              ("/runs?archived=1", "/runs", {"archived": "1"}),
              ("/procedures/{id}/history", f"/procedures/{busiest}/history", None),
              ("/library", "/library", None), ("/library/{source}", f"/library/{source}", None),
              ("/sections/{source}/{section}", f"/sections/{source}/{section}", None)]
    if ready:
        routes.append(("/runs/{id} (finished)", f"/runs/{ready}", None))
    if timed:
        routes.append(("/runs/{id}/timeline", f"/runs/{timed}/timeline", None))
    routes.append(("/start", "/start", None))  # answered from 2026-11-29; 404 before
    if args.preflight:
        routes.append(("/preflight", "/preflight", None))

    # A fresh process for the first asks: a new API, as a new instance has, with nothing in memory.
    first = {}
    for name, path, query in routes:
        fresh: list = []
        seconds, status, _, size = ask_fresh(path, query, fresh)
        first[name] = (seconds, status)
    rows = []
    for name, path, query in routes:
        times, size, status = [], 0, None
        for _ in range(args.repeat):
            seconds, status, _, size = ask(api, path, key, query)
            times.append(seconds)
        rows.append((name, first[name], statistics.median(times), status, size))
    print(f"\n{'route':34} {'first (new process)':>20} {'warm median':>12} {'status':>7} {'bytes on wire':>14}")
    for name, (first_s, first_status), warm, status, size in rows:
        shown = f"{first_s * 1000:.0f} ms" if first_status == 200 else f"({first_status})"
        print(f"{name:34} {shown:>20} {warm * 1000:>9.0f} ms {status:>7} {size:>14,}")
    print(f"\nS3 writes kept off the bucket: {len(dropped)} ({', '.join(sorted({k.rsplit('/', 1)[-1] for _, k in dropped})) or 'none'})")
    return 0


def ask_fresh(path: str, query: dict | None, dropped: list):
    """One ask in a new Python process, so nothing is kept in memory from the asks before it: as a new instance."""
    import subprocess
    code = (
        "import json,sys,time;sys.path.insert(0,%r);from eval import api_speed as s;d=[];"
        "api,_,_=s.build(d);k=api.services.access_key();"
        "t,st,_,n=s.ask(api,%r,k,%r);print(json.dumps([t,st,n]))" % (str(ROOT), path, query or {}))
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=os.environ, cwd=ROOT)
    try:
        seconds, status, size = json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return 0.0, "error", None, 0
    return seconds, status, None, size


if __name__ == "__main__":
    raise SystemExit(main())
