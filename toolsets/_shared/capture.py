"""The one place that reaches the web, and the one place that saves what it finds.

fetch_official opens a page on an official site. save_capture stores the text as a Section with
its date. tool_result turns a Section into the short answer a tool gives the model and records the
read, so the citation check can later tell what this run actually saw.
"""
import contextlib
import contextvars
import hashlib
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import weakref
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Callable, NamedTuple

from core.errors import message_for
from core.runs import RunContext
from core.sources import Section
from toolsets._shared.text import html_to_text, pdf_to_text

TIMEOUT_SECONDS = 15
FETCH_SECONDS = 45  # one fetch, with its retries and waits, never takes longer than this
MAX_BYTES = 2_000_000
MAX_REDIRECTS = 5
RESULT_CHARS = 6000
USER_AGENT = "TraceBright/0.1 (audit procedure research)"
_SITES_FILE = Path(__file__).with_name("allowed_sites.txt")


class ToolError(Exception):
    """A problem a tool reports to the model as one plain sentence."""

    def __init__(self, code: str, message: str | None = None, **details: str):
        self.code = code
        self.message = message or message_for(code, **details)
        super().__init__(self.message)


class RawResponse(NamedTuple):
    status: int
    headers: dict
    body: bytes


@dataclass
class Fetched:
    url: str
    content_type: str
    body: bytes
    retrieved: str

    @property
    def text(self) -> str:
        return self.body.decode("utf-8-sig", errors="replace")

    @property
    def is_pdf(self) -> bool:
        return "pdf" in self.content_type.lower() or self.body[:5] == b"%PDF-"

    @property
    def host(self) -> str:
        return urllib.parse.urlparse(self.url).hostname or ""

    @property
    def file_name(self) -> str:
        return urllib.parse.unquote(urllib.parse.urlparse(self.url).path.rstrip("/").rsplit("/", 1)[-1])


def today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


@lru_cache(maxsize=1)
def _read_exact_hosts() -> frozenset[str]:
    lines = _SITES_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(line.strip().lower() for line in lines if line.strip() and not line.startswith("#"))


def _exact_hosts() -> frozenset[str]:
    return _read_exact_hosts()


def host_allowed(host: str | None) -> bool:
    host = (host or "").lower().rstrip(".")
    return bool(host) and (host.endswith(".gov") or host in _exact_hosts())


def url_allowed(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    return parsed.scheme in ("http", "https") and host_allowed(parsed.hostname)


def build_url(base: str, params: dict | list | None = None) -> str:
    """An address with its query parameters encoded."""
    if not params:
        return base
    pairs = params.items() if isinstance(params, dict) else params
    return f"{base}{'&' if '?' in base else '?'}{urllib.parse.urlencode(list(pairs))}"


def search_domains() -> list[str]:
    """The domain filter for web search: every .gov site, plus the listed exact hosts."""
    return ["gov", *sorted(_exact_hosts())]


def _unzip(body: bytes, max_bytes: int) -> bytes:
    unpacker = zlib.decompressobj(wbits=31)
    data = unpacker.decompress(body, max_bytes + 1)
    if len(data) > max_bytes:
        raise ToolError("too_large", "That page is larger than 2 MB, so TraceBright did not save it.")
    return data


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _read_until(response, max_bytes: int, deadline: float | None) -> bytes:
    """The body, read in pieces, so a site that trickles bytes is given up at the deadline."""
    chunks, size = [], 0
    while size <= max_bytes:
        if deadline is not None and time.monotonic() > deadline:
            raise unreachable(None)
        chunk = response.read(min(65536, max_bytes + 1 - size))
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
    return b"".join(chunks)


def _urllib_transport(url, method="GET", headers=None, data=None, timeout=TIMEOUT_SECONDS,
                      max_bytes=MAX_BYTES) -> RawResponse:
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("User-Agent", USER_AGENT)
    request.add_header("Accept-Encoding", "gzip")
    for name, value in (headers or {}).items():
        request.add_header(name, value)
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        response = opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        try:
            body = _read_until(response, max_bytes, _fetch_deadline.get())
        except ToolError:
            raise unreachable(urllib.parse.urlparse(url).hostname) from None
        response_headers = {key.lower(): value for key, value in response.headers.items()}
        status = response.status if hasattr(response, "status") else response.code
    if response_headers.get("content-encoding", "").lower() == "gzip":
        body = _unzip(body, max_bytes)
    return RawResponse(status, response_headers, body)


_transport: Callable[..., RawResponse] = _urllib_transport


def blocked_hosts() -> frozenset[str]:
    """Hosts treated as down, for testing how a run copes when an official site fails (TB_BLOCK_SITES, comma-separated)."""
    return frozenset(part.strip().lower() for part in os.environ.get("TB_BLOCK_SITES", "").split(",") if part.strip())


_NO_RESPONSE = re.compile(r"^(?:Notice: )?(?P<site>[^\n]+?) did not respond(?P<rest>[^\n]*)", re.MULTILINE)
_SAVED_ON = re.compile(r"used the copy saved on (?P<date>[^.\n]+)")
_CITATION = re.compile(r"^Citation: (?P<citation>[^\n(]+)", re.MULTILINE)


def unreachable_notice(tool_text: str) -> tuple[str, str] | None:
    """(key, staff notice) when a tool answer says an official site did not respond, else None.
    The notice names the site and what the run used instead. The key is one per site."""
    match = _NO_RESPONSE.search(tool_text or "")
    if not match:
        return None
    site = match.group("site").strip()
    saved = _SAVED_ON.search(match.group("rest"))
    if saved:
        cited = _CITATION.search(tool_text)
        what = f"the library's saved copy of {cited.group('citation').strip()}" if cited else "the library's saved copy"
        notice = (f"{site} did not respond during this run, so TraceBright used {what} (saved on "
                  f"{saved.group('date').strip()}) instead, and saved copies for any other section it needed from "
                  f"{site}. Check those sections against {site} before relying on them.")
    else:
        notice = (f"{site} did not respond during this run, so nothing new was taken from it. The draft uses the "
                  f"library's saved sources and the other official sites instead.")
    return f"unreachable:{site}", notice


def unreachable(site: str | None) -> ToolError:
    return ToolError("source_unreachable", f"{site or 'The site'} did not respond, so TraceBright could not get this page. "
                                           "Try again later or use another source.")


def _too_large() -> ToolError:
    return ToolError("too_large", "That page is larger than 2 MB, so TraceBright did not save it.")


def fetch_official(url: str, headers: dict | None = None, data: bytes | None = None,
                   max_bytes: int = MAX_BYTES) -> Fetched:
    """Open a page on an official site. A redirect off the official list is refused."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        parsed = urllib.parse.urlparse(current)
        if not url_allowed(current):
            raise ToolError("site_not_allowed", site=parsed.hostname or current)
        host = parsed.hostname
        if (host or "").lower() in blocked_hosts():
            raise unreachable(host)
        response = _request_with_retry(current, headers, data, max_bytes, host)
        if response.status in (301, 302, 303, 307, 308):
            location = response.headers.get("location") or response.headers.get("Location")
            if not location:
                raise unreachable(host)
            current = urllib.parse.urljoin(current, location)
            data = None if response.status in (301, 302, 303) else data
            continue
        if response.status == 404:
            raise ToolError("not_found", f"{host} has no page at that address.")
        if response.status in (401, 403):
            raise ToolError("source_blocked", f"{host} refused automated access, so TraceBright cannot open this page. "
                                              "Use another source, or flag it for a person to read.")
        if response.status >= 400:
            raise unreachable(host)
        if len(response.body) > max_bytes:
            raise _too_large()
        content_type = response.headers.get("content-type") or response.headers.get("Content-Type") or ""
        return Fetched(url=current, content_type=content_type, body=response.body, retrieved=today())
    raise unreachable(urllib.parse.urlparse(current).hostname or current)


# Official sites turn away bursts of requests (eCFR refused 4 of 12 parallel requests in a test), and
# researchers run in parallel. So each site gets a few requests at a time, and a "too many requests"
# answer is waited out instead of being reported as the site not responding.
PER_SITE_AT_ONCE = 2
BUSY_STATUSES = (429, 503)
BUSY_WAITS = (1.0, 2.0, 4.0, 8.0)
_site_slots: dict[str, threading.BoundedSemaphore] = {}
_slots_lock = threading.Lock()
_sleep = time.sleep


def _slot(host: str | None) -> threading.BoundedSemaphore:
    with _slots_lock:
        return _site_slots.setdefault((host or "").lower(), threading.BoundedSemaphore(PER_SITE_AT_ONCE))


def _wait_for(response: RawResponse, attempt: int) -> float:
    after = (response.headers or {}).get("retry-after") or (response.headers or {}).get("Retry-After")
    try:
        return min(max(float(after), 0.5), 15.0)
    except (TypeError, ValueError):
        return BUSY_WAITS[attempt]


_tool_deadline: contextvars.ContextVar[float | None] = contextvars.ContextVar("tool_deadline", default=None)
_fetch_deadline: contextvars.ContextVar[float | None] = contextvars.ContextVar("fetch_deadline", default=None)


@contextlib.contextmanager
def time_left(seconds: float):
    """Within this block, fetches end by the time given (an agent's remaining time), as well as by FETCH_SECONDS."""
    token = _tool_deadline.set(time.monotonic() + max(0.0, seconds))
    try:
        yield
    finally:
        _tool_deadline.reset(token)


def set_deadline(deadline: float | None) -> None:
    """Fetches made later in this context end by `deadline` (time.monotonic). For an agent's tool calls."""
    _tool_deadline.set(deadline)


def _deadline() -> float:
    deadline = time.monotonic() + FETCH_SECONDS
    tool = _tool_deadline.get()
    return min(deadline, tool) if tool is not None else deadline


def _request_with_retry(url, headers, data, max_bytes, host) -> RawResponse:
    deadline = _deadline()
    token = _fetch_deadline.set(deadline)
    try:
        return _requests(url, headers, data, max_bytes, host, deadline)
    finally:
        _fetch_deadline.reset(token)


def _requests(url, headers, data, max_bytes, host, deadline: float) -> RawResponse:
    method = "POST" if data is not None else "GET"
    network_tries = 0
    busy_tries = 0
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            raise unreachable(host)
        slot = _slot(host)
        if not slot.acquire(timeout=left):
            raise unreachable(host)
        try:
            response = _transport(url, method=method, headers=headers, data=data,
                                  timeout=min(TIMEOUT_SECONDS, max(0.1, deadline - time.monotonic())),
                                  max_bytes=max_bytes)
        except ToolError:
            raise
        except (OSError, urllib.error.URLError, zlib.error):
            network_tries += 1
            if network_tries == 2:
                raise unreachable(host) from None
            continue
        finally:
            slot.release()
        if response.status in BUSY_STATUSES and busy_tries < len(BUSY_WAITS):
            wait = _wait_for(response, busy_tries)
            if time.monotonic() + wait >= deadline:
                raise unreachable(host)
            _sleep(wait)
            busy_tries += 1
            continue
        return response


def page_text(fetched: Fetched, container: tuple[str, str] | None = None) -> tuple[str, str]:
    """(title, text) from a fetched page: HTML, PDF or plain text."""
    if fetched.is_pdf:
        return "", pdf_to_text(fetched.body)
    if "html" in fetched.content_type.lower() or fetched.text.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        return html_to_text(fetched.text, container)
    return "", fetched.text.strip()


def _slug(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


_ERROR_PAGE = re.compile(r"\b(?:page|file|document)\s+(?:was\s+)?not\s+found\b|could\s+not\s+be\s+found|\b404\b|"
                         r"no\s+longer\s+available|does\s+not\s+exist", re.I)
ERROR_PAGE_CHARS = 2000


def error_page(heading: str, text: str) -> bool:
    """A short page whose heading or opening says the page was not found: a site's error page sent as a success."""
    return len(text) < ERROR_PAGE_CHARS and bool(_ERROR_PAGE.search(f"{heading} {text[:400]}"))


def save_capture(run: RunContext, fetched: Fetched, toolset: str, citation: str, heading: str, *,
                 text: str | None = None, url: str | None = None, kind: str = "guidance",
                 jurisdiction: str = "federal", status: str = "unknown", status_note: str = "") -> Section:
    """Store what was found on an official site as a web-found Section, with today's date."""
    body = text if text is not None else page_text(fetched)[1]
    if error_page(heading, body):
        raise ToolError("not_found", f"{fetched.host} answered with a \"page not found\" message instead of the page, "
                                     "so nothing was saved. Try another address or source.")
    address = url or fetched.url
    section = Section(
        source_id=f"capture-{fetched.retrieved}",
        section_id=_slug(f"{citation}|{address}"),
        citation=citation, heading=heading, text=body, kind=kind, jurisdiction=jurisdiction,
        status=status,
        status_note=status_note or f"Found by the {toolset} tool on {fetched.retrieved}; not part of the reviewed library.",
        url=address, retrieved=fetched.retrieved, origin="web_found",
    )
    run.store.put(section)
    return section


_shown: "weakref.WeakKeyDictionary[RunContext, dict[str, list[tuple[int, int]]]]" = weakref.WeakKeyDictionary()
_shown_lock = threading.Lock()


def mark_shown(run: RunContext, ref: str, start: int, end: int) -> None:
    """Record that characters start to end of a section were shown in this run, and log the section as read."""
    run.read_log.add(ref)
    with _shown_lock:
        ranges = sorted(_shown.setdefault(run, {}).get(ref, []) + [(start, end)])
        merged = []
        for a, b in ranges:
            if merged and a <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
            else:
                merged.append((a, b))
        _shown[run][ref] = merged


def unshown(run: RunContext, section: Section, quote: str) -> int | None:
    """None when the quote lies in a part of the section shown in this run (or code logged the section as read
    without a part, meaning all of it); else the character to read on from."""
    from checks.citation_check import quote_in
    with _shown_lock:
        ranges = list(_shown.get(run, {}).get(section.ref, []))
    if not ranges and section.ref in run.read_log:
        return None
    if any(quote_in(quote, section.text[a:b]) for a, b in ranges):
        return None
    return ranges[0][1] if ranges and ranges[0][0] == 0 else 0


def tool_result(section: Section, run: RunContext, *, max_chars: int | None = None, start: int = 0,
                notice: str | None = None) -> dict:
    """The answer a tool gives the model for one section. Records the part shown in the run's read log."""
    max_chars = max_chars or RESULT_CHARS
    start = max(0, start)
    piece = section.text[start:start + max_chars]
    end = start + len(piece)
    mark_shown(run, section.ref, start, end)
    truncated = end < len(section.text)
    result = {
        "citation": section.citation, "section_ref": section.ref, "heading": section.heading,
        "status": section.status, "status_note": section.status_note, "retrieved": section.retrieved,
        "url": section.url, "text": piece, "total_chars": len(section.text), "start": start,
        "truncated": truncated, "next_start": end if truncated else None,
    }
    if notice:
        result["notice"] = notice
    return result


def to_text(result: dict) -> str:
    """The result as plain lines. No markup."""
    lines = [f"Citation: {result['citation']}"]
    if result.get("heading") and result["heading"] not in result["citation"]:
        lines[0] += f" ({result['heading']})"
    lines.append(f"Section ref: {result['section_ref']}")
    status = f"Status: {result['status']}"
    lines.append(status + (f". {result['status_note']}" if result.get("status_note") else ""))
    lines.append(f"Retrieved: {result['retrieved']}")
    if result.get("notice"):
        lines.append(f"Notice: {result['notice']}")
    if result["truncated"] or result["start"]:
        span = f"characters {result['start']} to {result['start'] + len(result['text'])} of {result['total_chars']}"
        more = f"; call again with start={result['next_start']} for the rest" if result["truncated"] else ""
        lines.append(f"Text ({span}{more}):")
    else:
        lines.append("Text:")
    lines.append(result["text"])
    return "\n".join(lines)
