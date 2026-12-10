"""A fake web and a fake run for toolset tests. No network and no AWS."""
import json
from pathlib import Path

from core.files import LocalFiles
from core.runs import RunContext, RunFiles, RunRequest
from core.sources import Section, SourceStore
from toolsets._shared import capture


class FakeWeb:
    """Answers by exact address, or by the start of an address when the key ends in "*". An address maps to bytes, a dict (sent as JSON), a string, or
    a (status, headers, body) tuple. Every request is recorded in `calls`."""

    def __init__(self, pages: dict | None = None):
        self.pages = dict(pages or {})
        self.calls: list[dict] = []

    def add(self, url, body, content_type="text/html; charset=utf-8", status=200, headers=None):
        if isinstance(body, dict | list):
            body, content_type = json.dumps(body), "application/json"
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.pages[url] = (status, {"content-type": content_type, **(headers or {})}, body)

    def redirect(self, url, to, status=302):
        self.pages[url] = (status, {"location": to}, b"")

    def __call__(self, url, method="GET", headers=None, data=None, timeout=15, max_bytes=2_000_000):
        self.calls.append({"url": url, "method": method, "headers": headers or {}, "data": data})
        key = url if url in self.pages else next(
            (k for k in self.pages if k.endswith("*") and url.startswith(k[:-1])), None)
        if key is None:
            return capture.RawResponse(404, {}, b"not found")
        status, response_headers, body = self.pages[key]
        return capture.RawResponse(status, dict(response_headers), body)


def make_run(tmp_path: Path, sections: list[Section] = (), run_id: str = "run-test") -> RunContext:
    files = LocalFiles(tmp_path)
    store = SourceStore(files)
    for section in sections:
        store.put(section)
    store.rebuild_index()
    request = RunRequest(run_id=run_id, request="Write a procedure for routine case review")
    return RunContext(request, store, RunFiles(files, run_id), "test-model")


def load_fixture_sections() -> list[Section]:
    root = Path(__file__).parent / "fixtures" / "sections"
    return [Section.model_validate(json.loads(path.read_text(encoding="utf-8")))
            for path in sorted(root.rglob("*.json"))]


def tiny_pdf(lines: list[str]) -> bytes:
    """A one-page PDF whose text is the given lines, for testing PDF reading."""
    escaped = [line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") for line in lines]
    stream = "BT /F1 10 Tf 12 TL 40 760 Td " + " ".join(f"({line}) Tj T*" for line in escaped) + " ET"
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out
