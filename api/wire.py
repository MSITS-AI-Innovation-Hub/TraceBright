"""An answer as it goes on the wire: compact JSON, a validator so a repeat load costs no body, and gzip.

A GET answer carries an ETag and "Cache-Control: private, no-cache". The browser keeps the body and asks again
each time with If-None-Match; the request still carries the access key and is checked like any other, and an
unchanged answer comes back as 304 with no body. Bodies of 1 kB or more are gzipped when the caller accepts it
(the Library list shrinks from about 170 kB to about 30 kB).

A few answers that change only when the library is rebuilt, or never once a run has finished, say how long the
browser may keep them without asking (a route's Response.cache): a section's stored words and a source's sections
for an hour, the library list for five minutes, a finished run's timeline for a day and a finalized draft for an
hour, each then used while it is checked again. Always `private`; never an answer that staff change. Every GET
answer varies on the access key, so a browser never answers from what it kept under another key, or none."""
import base64
import gzip
import hashlib
import json

from api.http import Request, Response

GZIP_FROM_BYTES = 1024
GZIP_LEVEL = 6
NO_CACHE = "private, no-cache"
VARY = "accept-encoding, x-access-key"
# How long the browser may keep an answer without asking, by what it is (set by the routes).
LIBRARY_TEXT = "private, max-age=3600, stale-while-revalidate=86400"   # a section's words, a source's sections
LIBRARY_LIST = "private, max-age=300, stale-while-revalidate=86400"
FINISHED_TIMELINE = "private, max-age=86400"
FINALIZED_DRAFT = "private, max-age=3600"


def etag_of(body: bytes) -> str:
    return 'W/"' + hashlib.sha256(body).hexdigest()[:32] + '"'


def _matches(header: str, etag: str) -> bool:
    """If-None-Match holds this ETag (weak comparison) or "*"."""
    tags = [tag.strip() for tag in header.split(",") if tag.strip()]
    plain = etag.removeprefix("W/")
    return any(tag == "*" or tag.removeprefix("W/") == plain for tag in tags)


def encode(request: Request, response: Response) -> tuple[int, dict[str, str], bytes]:
    """Status, headers (lower case) and body bytes for one answer."""
    headers = {"content-type": "application/json"}
    if response.body is None:
        return response.status, headers, b""
    # ASCII escapes, as before: a stored text may hold an unpaired surrogate, which UTF-8 cannot carry
    body = json.dumps(response.body, separators=(",", ":")).encode("ascii")
    if request.method.upper() == "GET" and response.status == 200:
        etag = etag_of(body)
        headers["etag"] = etag
        headers["cache-control"] = response.cache or NO_CACHE
        headers["vary"] = VARY
        if _matches(request.headers.get("if-none-match", ""), etag):
            return 304, {"etag": etag, "cache-control": headers["cache-control"], "vary": VARY}, b""
    if len(body) >= GZIP_FROM_BYTES and "gzip" in request.headers.get("accept-encoding", "").lower():
        body = gzip.compress(body, compresslevel=GZIP_LEVEL, mtime=0)
        headers["content-encoding"] = "gzip"
        headers["vary"] = VARY
    return response.status, headers, body


def lambda_result(request: Request, response: Response) -> dict:
    """The answer in the function URL's format (payload version 2.0)."""
    status, headers, body = encode(request, response)
    if headers.get("content-encoding") == "gzip":
        return {"statusCode": status, "headers": headers, "isBase64Encoded": True,
                "body": base64.b64encode(body).decode("ascii")}
    return {"statusCode": status, "headers": headers, "body": body.decode("utf-8")}
