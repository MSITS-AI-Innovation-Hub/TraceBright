"""The Lambda function. Event format: function URL, payload version 2.0."""
import base64
import json
import logging
import os
import threading
import time
import urllib.error
from pathlib import Path

from core.files import READ_WORKERS, S3Files
from core.layers import open_library
from core.sources import SourceStore

from api.aws import MIN_SESSION_CHARS, START_FAILED, AgentRuntime, CachedParameter
from api.blobs import S3Blobs
from api.model_check import ModelCheck, bedrock_answers
from api.router import Api, Request
from api.services import RUNS_AT_ONCE, RUNS_PER_DAY, Services, StartFailed
from api.settings_routes import outside_rules
from api.wire import lambda_result

log = logging.getLogger(__name__)
GAPS = Path(__file__).with_name("gaps.json")

_api: Api | None = None


SESSION_HOURS = 4    # runs started in the same four hours share one runtime session
WARM_EVERY = 240     # seconds between reminders that keep that session loaded while the page is in use


class SharedRuntime(AgentRuntime):
    """Starts runs on a runtime session that stays up between runs, so a run does not wait for a new one.

    A new session takes about five seconds to start and then loads the library. Runs started within the same
    four hours, on the same agent code, share one session: the first pays that wait and the rest start at once.
    A session lives at most eight hours (infra/deploy.py), so a run always has four hours or more left. Any
    request to the API reminds the session to stay loaded, at most every few minutes."""

    def __init__(self, env, ssm, clock=time.time, **more):
        super().__init__(env, ssm, clock=clock, **more)
        self._reminded = 0.0
        self._reminding = threading.Lock()

    def session(self) -> str:
        slot = int(self.clock() // (SESSION_HOURS * 3600))
        code = (self.env.get("TB_CODE_VERSION") or "code")[:12]
        return f"tracebright-shared-{code}-{slot}".ljust(MIN_SESSION_CHARS, "-")

    def _send(self, payload: dict) -> None:
        data = json.dumps(payload).encode("utf-8")
        if self.env.get("TB_RUNTIME_AUTH", "jwt") == "iam":
            self._invoke_signed(data, self.session())
        else:
            self._invoke_with_token(data, self.session())

    def __call__(self, request) -> None:
        try:
            self._send(request.model_dump(mode="json"))
            self._reminded = self.clock()
        except StartFailed:
            raise
        except Exception as error:
            body = error.read()[:500] if isinstance(error, urllib.error.HTTPError) else b""
            log.error("starting run %s failed: %r %s", request.run_id, error, body)
            raise StartFailed(START_FAILED) from error

    def remind(self) -> None:
        """Ask the shared session to load what a run needs, in the background, if it was not asked lately.
        Never raises and never waits: a reminder that fails is tried again with a later request."""
        if self.clock() - self._reminded < WARM_EVERY or not self._reminding.acquire(blocking=False):
            return
        self._reminded = self.clock()

        def work():
            try:
                self._send({"action": "warm"})
            except Exception as error:
                self._reminded = 0.0
                log.warning("the runtime session could not be reminded: %r", error)
            finally:
                self._reminding.release()

        threading.Thread(target=work, name="remind", daemon=True).start()


def load_lessons(files, env=os.environ):
    """The lesson store from the memory package, or None when it is not there or cannot start."""
    try:
        from memory.store import open_lesson_store
    except ImportError:
        log.warning("memory.store.open_lesson_store not found; lessons are off")
        return None
    try:
        return open_lesson_store(files, memory_id=env.get("TB_MEMORY_ID"))
    except Exception:
        log.exception("the lesson store could not start; lessons are off")
        return None


def library_locations(env=os.environ) -> list[str]:
    """The public library and MDRS's private one, as the agent reads them (agents/stores.py)."""
    data = (env.get("TB_DATA") or f"s3://{env['TB_DATA_BUCKET']}").rstrip("/")
    return [env.get("TB_LIBRARY") or f"{data}/library", env.get("TB_PRIVATE_LIBRARY") or f"{data}/private/library"]


def run_limits(env=os.environ) -> tuple[int, int]:
    """Runs a day and runs at once, from TB_RUNS_PER_DAY and TB_RUNS_AT_ONCE when set."""
    return (int(env.get("TB_RUNS_PER_DAY") or RUNS_PER_DAY), int(env.get("TB_RUNS_AT_ONCE") or RUNS_AT_ONCE))


def build_api(env=os.environ) -> Api:
    """Everything the routes need. One S3 client serves the run files and both libraries, so they share
    connections; the Bedrock client for the model check is made when the check first runs."""
    import boto3
    from botocore.config import Config
    region = env.get("TB_REGION", "us-east-1")
    bucket = env["TB_DATA_BUCKET"]
    prefix = env.get("TB_DATA_PREFIX", "")
    ssm = boto3.client("ssm", region_name=region)
    s3 = boto3.client("s3", region_name=region, config=Config(max_pool_connections=READ_WORKERS))
    files = S3Files(bucket, prefix, s3)
    library: SourceStore = open_library(library_locations(env), client=s3)
    services = Services(
        files=files, library=library,
        access_key=CachedParameter(ssm, env["TB_KEY_PARAM"]),
        models=ModelCheck(bedrock_answers()),
        start_run=SharedRuntime(env, ssm),
        blobs=S3Blobs(bucket, prefix),
        lessons=load_lessons(files),
        gaps=json.loads(GAPS.read_text(encoding="utf-8")),
    )
    services.runs_per_day, services.runs_at_once = run_limits(env)
    services.outside_allowed, services.outside_papers = outside_rules(env)
    return Api(services)


def warm_up(api: Api) -> None:
    """While a new instance starts: what most first requests need, read in the background, so the first request (the
    page's GET /start, or a list) finds it in memory. The run routes (now light), the run list's saved rows and the
    library list; and the first note of changes when there is none, so the lists made are kept. Never raises; a request that comes first simply does the same work itself."""
    def work():
        try:
            from api import run_routes  # noqa: F401  loaded here rather than in the first request
            from api.catalogue import catalogue_for
            from api import changes
            from api.run_index import index_for
            changes.begin(api.services.files)  # without a note nothing made is kept
            index_for(api.services.files).load()
            catalogue_for(api.services.library).rows(api.services.library, api.services.files)
        except Exception:
            log.warning("warming up the new instance failed; the first requests do it themselves", exc_info=True)

    threading.Thread(target=work, name="warm-up", daemon=True).start()


def to_request(event: dict) -> Request:
    http = event.get("requestContext", {}).get("http", {})
    body = event.get("body") or ""
    raw = base64.b64decode(body) if event.get("isBase64Encoded") else body.encode("utf-8")
    return Request(
        method=http.get("method", "GET"), path=event.get("rawPath") or http.get("path") or "/",
        headers={name.lower(): value for name, value in (event.get("headers") or {}).items()},
        body=raw, query=event.get("queryStringParameters") or {})


def handler(event, context):
    global _api
    if _api is None:
        _api = build_api()
    remind = getattr(_api.services.start_run, "remind", None)
    if remind:
        remind()
    request = to_request(event)
    return lambda_result(request, _api.handle(request))  # compact JSON, an ETag, 304 when unchanged, gzip


# In Lambda the API is built while the function starts, when the function has its full processor share,
# instead of during the first request.
if os.environ.get("AWS_LAMBDA_FUNCTION_NAME") and os.environ.get("TB_DATA_BUCKET") and os.environ.get("TB_KEY_PARAM"):
    try:
        _api = build_api()
        warm_up(_api)
    except Exception:
        log.exception("the API could not be built at start; it is built with the first request")
