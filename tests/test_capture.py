import ast
import gzip
from pathlib import Path

import pytest

from tests.fakeweb import FakeWeb, make_run, tiny_pdf
from toolsets._shared import capture
from toolsets._shared.capture import ToolError, fetch_official, save_capture, tool_result


@pytest.fixture
def web(monkeypatch):
    fake = FakeWeb()
    monkeypatch.setattr(capture, "_transport", fake)
    monkeypatch.setattr(capture, "today", lambda: "2026-11-27")
    monkeypatch.setattr(capture, "_sleep", lambda seconds: None)
    return fake


def test_com_address_is_refused(web):
    web.add("https://example.com/page", "<p>hi</p>")
    with pytest.raises(ToolError) as error:
        fetch_official("https://example.com/page")
    assert error.value.code == "site_not_allowed"
    assert "example.com" in error.value.message
    assert web.calls == []


def test_gov_address_is_fetched(web):
    web.add("https://www.ecfr.gov/x", "<p>§ 361.47</p>")
    fetched = fetch_official("https://www.ecfr.gov/x")
    assert "§ 361.47" in fetched.text
    assert fetched.url == "https://www.ecfr.gov/x"


def test_look_alike_hosts_are_refused(web):
    for url in ("https://ecfr.gov.evil.com/x", "https://www.ecfr.gov" + "@" + "evil.com/x", "ftp://www.ecfr.gov/x",
                "https://notgov/x", "https://evilgov/x"):
        with pytest.raises(ToolError) as error:
            fetch_official(url)
        assert error.value.code == "site_not_allowed"


def test_listed_exact_host_is_allowed(web, monkeypatch):
    monkeypatch.setattr(capture, "_exact_hosts", lambda: frozenset({"billstatus.ls.state.ms.us"}))
    web.add("https://billstatus.ls.state.ms.us/a", "ok")
    assert fetch_official("https://billstatus.ls.state.ms.us/a").text == "ok"
    with pytest.raises(ToolError):
        fetch_official("https://other.ls.state.ms.us/a")


def test_redirect_to_com_is_refused(web):
    web.redirect("https://www.ssa.gov/old", "https://tracker.example.com/landing")
    web.add("https://tracker.example.com/landing", "bad")
    with pytest.raises(ToolError) as error:
        fetch_official("https://www.ssa.gov/old")
    assert error.value.code == "site_not_allowed"
    assert len(web.calls) == 1


def test_redirect_within_gov_is_followed(web):
    web.redirect("https://www.govinfo.gov/link/a", "/content/a.htm")
    web.add("https://www.govinfo.gov/content/a.htm", "final")
    fetched = fetch_official("https://www.govinfo.gov/link/a")
    assert fetched.text == "final"
    assert fetched.url == "https://www.govinfo.gov/content/a.htm"


def test_redirect_loop_gives_up(web):
    web.redirect("https://www.ssa.gov/a", "https://www.ssa.gov/b")
    web.redirect("https://www.ssa.gov/b", "https://www.ssa.gov/a")
    with pytest.raises(ToolError) as error:
        fetch_official("https://www.ssa.gov/a")
    assert error.value.code == "source_unreachable"


def test_large_answer_is_refused(web):
    web.add("https://www.ssa.gov/big", b"x" * 3_000_000)
    with pytest.raises(ToolError) as error:
        fetch_official("https://www.ssa.gov/big")
    assert error.value.code == "too_large"
    assert "2 MB" in error.value.message


def test_network_error_is_retried_once(web, monkeypatch):
    attempts = []

    def flaky(url, **kwargs):
        attempts.append(url)
        if len(attempts) == 1:
            raise OSError("connection reset")
        return capture.RawResponse(200, {"content-type": "text/plain"}, b"ok")

    monkeypatch.setattr(capture, "_transport", flaky)
    assert fetch_official("https://www.ssa.gov/a").text == "ok"
    assert len(attempts) == 2


def test_two_network_errors_give_source_unreachable(web, monkeypatch):
    def down(url, **kwargs):
        raise OSError("down")

    monkeypatch.setattr(capture, "_transport", down)
    with pytest.raises(ToolError) as error:
        fetch_official("https://www.ssa.gov/a")
    assert error.value.code == "source_unreachable"
    assert "www.ssa.gov" in error.value.message


def test_not_found_and_server_errors(web):
    web.add("https://www.ssa.gov/gone", "nope", status=404)
    web.add("https://www.ssa.gov/boom", "nope", status=503)
    web.add("https://www.ssa.gov/blocked", "Access Denied", status=403)
    with pytest.raises(ToolError) as gone:
        fetch_official("https://www.ssa.gov/gone")
    assert gone.value.code == "not_found"
    with pytest.raises(ToolError) as boom:
        fetch_official("https://www.ssa.gov/boom")
    assert boom.value.code == "source_unreachable"
    with pytest.raises(ToolError) as blocked:
        fetch_official("https://www.ssa.gov/blocked")
    assert blocked.value.code == "source_blocked" and "refused automated access" in blocked.value.message


def test_text_is_decoded_as_utf8(web):
    web.add("https://www.ecfr.gov/x", "§ 361.47 Record of services".encode("utf-8"), content_type="text/plain")
    assert fetch_official("https://www.ecfr.gov/x").text.startswith("§ 361.47")


def test_headers_and_post_data_are_passed(web):
    web.add("https://api.govinfo.gov/search", {"results": []})
    fetch_official("https://api.govinfo.gov/search", headers={"X-Api-Key": "k"}, data=b"{}")
    call = web.calls[0]
    assert call["method"] == "POST" and call["headers"]["X-Api-Key"] == "k" and call["data"] == b"{}"


def test_default_transport_unzips_and_caps(monkeypatch):
    body = gzip.compress(b"a" * 5000)
    assert capture._unzip(body, 10_000) == b"a" * 5000
    with pytest.raises(ToolError) as error:
        capture._unzip(body, 1000)
    assert error.value.code == "too_large"


def test_saved_capture_is_read_back_by_ref(web, tmp_path):
    run = make_run(tmp_path)
    web.add("https://www.ssa.gov/page", "<html><title>Rule page</title><body><p>Hello § 1.</p></body></html>")
    fetched = fetch_official("https://www.ssa.gov/page")
    section = save_capture(run, fetched, "web-search", "SSA Rule page", "Rule page")
    assert section.origin == "web_found"
    assert section.status == "unknown"
    assert section.retrieved == "2026-11-27"
    assert "Hello § 1." in section.text and "<p>" not in section.text
    assert run.store.get(section.ref).text == section.text
    assert run.store.find_by_citation("SSA Rule page").ref == section.ref


def test_capture_keeps_toolset_knowledge(web, tmp_path):
    run = make_run(tmp_path)
    web.add("https://www.ecfr.gov/x", "plain", content_type="text/plain")
    section = save_capture(run, fetch_official("https://www.ecfr.gov/x"), "ecfr", "34 CFR 361.47", "Record",
                           status="in_force", kind="law", status_note="Current eCFR text")
    assert section.status == "in_force" and section.kind == "law" and section.status_note == "Current eCFR text"


def test_tool_result_logs_the_read_and_shows_the_fields(web, tmp_path, section):
    run = make_run(tmp_path, [section])
    result = tool_result(section, run)
    assert result["section_ref"] == "34-cfr-361#361.47"
    assert result["citation"] == "34 CFR 361.47"
    assert result["status"] == "in_force"
    assert result["retrieved"] == "2026-11-26"
    assert "record of services" in result["text"]
    assert "34-cfr-361#361.47" in run.read_log


def test_tool_result_caps_text_and_pages(web, tmp_path, section):
    long = section.model_copy(update={"text": "".join(f"w{i:04d} " for i in range(3000))})
    run = make_run(tmp_path)
    first = tool_result(long, run, max_chars=100)
    assert len(first["text"]) <= 100 and first["truncated"] and first["next_start"] == 100
    rest = tool_result(long, run, max_chars=100, start=first["next_start"])
    assert rest["text"] != first["text"]
    assert "start=100" in capture.to_text(first)


def test_to_text_has_no_markup_and_names_the_status(tmp_path, section):
    run = make_run(tmp_path, [section])
    text = capture.to_text(tool_result(section, run, notice="Checked today."))
    for part in ("Citation: 34 CFR 361.47", "Section ref: 34-cfr-361#361.47", "Status: in_force",
                 "Retrieved: 2026-11-26", "Checked today."):
        assert part in text


def test_pdf_is_turned_into_text(web):
    web.add("https://www.sos.ms.gov/a.pdf", tiny_pdf(["Rule 1.1.4 Case File", "A case file must be kept."]),
            content_type="application/pdf")
    fetched = fetch_official("https://www.sos.ms.gov/a.pdf")
    assert fetched.is_pdf
    title, text = capture.page_text(fetched)
    assert "A case file must be kept." in text


def test_no_toolset_imports_a_web_or_cloud_library():
    banned = {"urllib", "urllib3", "requests", "httpx", "http", "socket", "aiohttp", "boto3", "botocore"}
    allowed = {"_shared/capture.py", "_shared/aws.py"}
    root = Path(__file__).parent.parent / "toolsets"
    offenders = []
    for path in root.rglob("*.py"):
        relative = path.relative_to(root).as_posix()
        if relative in allowed:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            offenders += [f"{relative}: {name}" for name in names if name.split(".")[0] in banned]
    assert offenders == []


def test_a_site_on_the_test_block_list_is_unreachable_without_a_request(web, monkeypatch):
    monkeypatch.setenv("TB_BLOCK_SITES", "www.ecfr.gov, other.gov")
    web.add("https://www.ecfr.gov/x", "<p>text</p>")
    with pytest.raises(ToolError) as error:
        fetch_official("https://www.ecfr.gov/x")
    assert error.value.code == "source_unreachable" and "www.ecfr.gov" in error.value.message
    assert web.calls == []
    web.add("https://www.ssa.gov/a", "ok")
    assert fetch_official("https://www.ssa.gov/a").text == "ok"


def test_an_unreachable_site_in_a_tool_answer_becomes_one_staff_notice_per_site():
    plain = capture.unreachable("www.ecfr.gov").message
    key, notice = capture.unreachable_notice(plain)
    assert key == "unreachable:www.ecfr.gov"
    assert "www.ecfr.gov did not respond" in notice and "instead" in notice

    fallback = ("Citation: 34 CFR 361.41 (Processing referrals and applications)\nSection ref: 34-cfr-361#361.41\n"
                "Status: in_force\nRetrieved: 2026-11-20\nNotice: eCFR did not respond. TraceBright used the copy "
                "saved on 2026-11-20.\nText:\n...")
    key, notice = capture.unreachable_notice(fallback)
    assert key == "unreachable:eCFR"
    assert "eCFR did not respond" in notice and "34 CFR 361.41" in notice and "2026-11-20" in notice
    assert capture.unreachable_notice("Citation: 34 CFR 361.41\nText:\nThe agency did respond.") is None


def test_a_busy_site_is_waited_out_not_reported_as_down(monkeypatch):
    from toolsets._shared import capture
    answers = [capture.RawResponse(429, {"Retry-After": "1"}, b""), capture.RawResponse(429, {}, b""),
               capture.RawResponse(200, {"content-type": "text/plain"}, b"Section text")]
    waits = []
    monkeypatch.setattr(capture, "_transport", lambda *a, **k: answers.pop(0))
    monkeypatch.setattr(capture, "_sleep", waits.append)
    fetched = capture.fetch_official("https://www.ecfr.gov/api/versioner/v1/titles.json")
    assert fetched.text == "Section text"
    assert waits == [1.0, 2.0]


def test_a_site_that_stays_busy_is_reported_after_a_few_waits(monkeypatch):
    from toolsets._shared import capture
    monkeypatch.setattr(capture, "_transport", lambda *a, **k: capture.RawResponse(429, {}, b""))
    waits = []
    monkeypatch.setattr(capture, "_sleep", waits.append)
    with pytest.raises(capture.ToolError):
        capture.fetch_official("https://www.ecfr.gov/api/versioner/v1/titles.json")
    assert len(waits) == len(capture.BUSY_WAITS)


def test_only_a_few_requests_reach_one_site_at_a_time(monkeypatch):
    import threading
    import time as clock
    from concurrent.futures import ThreadPoolExecutor
    from toolsets._shared import capture
    inside, most, lock = [0], [0], threading.Lock()

    def slow(*a, **k):
        with lock:
            inside[0] += 1
            most[0] = max(most[0], inside[0])
        clock.sleep(0.05)
        with lock:
            inside[0] -= 1
        return capture.RawResponse(200, {"content-type": "text/plain"}, b"ok")

    monkeypatch.setattr(capture, "_transport", slow)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: capture.fetch_official(f"https://www.ecfr.gov/x?{i}"), range(8)))
    assert most[0] == capture.PER_SITE_AT_ONCE


class _Trickle:
    """A response that sends one byte every `pause` seconds, forever."""
    status = 200
    headers = {"content-type": "text/plain"}

    def __init__(self, pause):
        self.pause = pause

    def read(self, size=-1):
        import time as clock
        clock.sleep(self.pause)
        return b"a"

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def test_a_site_that_trickles_bytes_is_given_up_at_the_overall_deadline(monkeypatch):
    import time as clock
    from toolsets._shared import capture

    class Opener:
        def open(self, request, timeout):
            return _Trickle(0.05)

    monkeypatch.setattr(capture.urllib.request, "build_opener", lambda *handlers: Opener())
    monkeypatch.setattr(capture, "FETCH_SECONDS", 0.5)
    began = clock.monotonic()
    with pytest.raises(ToolError) as error:
        capture.fetch_official("https://www.ecfr.gov/api/versioner/v1/titles.json")
    assert error.value.code == "source_unreachable"
    assert clock.monotonic() - began < 2


def test_a_fetch_stops_when_the_tool_time_left_runs_out(monkeypatch):
    import time as clock
    from toolsets._shared import capture
    seen = []

    def slow(url, timeout=15, **kwargs):
        seen.append(timeout)
        return capture.RawResponse(429, {}, b"")

    monkeypatch.setattr(capture, "_transport", slow)
    monkeypatch.setattr(capture, "_sleep", lambda seconds: clock.sleep(min(seconds, 0.2)))
    with capture.time_left(0.3):
        with pytest.raises(ToolError) as error:
            capture.fetch_official("https://www.ecfr.gov/x")
    assert error.value.code == "source_unreachable"
    assert len(seen) <= 3 and all(t <= 0.3 for t in seen)


def test_only_the_part_of_a_section_shown_counts_as_read(tmp_path, section):
    from toolsets._shared import capture
    long = section.model_copy(update={"text": "".join(f"w{i:04d} " for i in range(3000))})
    run = make_run(tmp_path)
    tool_result(long, run, max_chars=100)
    assert capture.unshown(run, long, "w0002 w0003 w0004 w0005") is None
    assert capture.unshown(run, long, "w0100 w0101 w0102 w0103") == 100
    tool_result(long, run, max_chars=100, start=100)
    assert capture.unshown(run, long, "w0015 w0016 w0017 w0018 w0019") is None
    assert capture.unshown(run, long, "w0040 w0041 w0042 w0043") == 200


def test_a_section_shown_in_another_run_is_not_read_in_this_one(tmp_path, section):
    from toolsets._shared import capture
    first, second = make_run(tmp_path / "a"), make_run(tmp_path / "b")
    tool_result(section, first)
    assert capture.unshown(first, section, "a record of services") is None
    assert capture.unshown(second, section, "a record of services") == 0


def test_a_short_page_not_found_message_is_never_saved(web, tmp_path):
    from toolsets._shared import capture
    run = make_run(tmp_path)
    fetched = capture.Fetched(url="https://www.ed.gov/x", content_type="text/html", body=b"", retrieved="2026-11-27")
    with pytest.raises(ToolError) as error:
        capture.save_capture(run, fetched, "web-search", "Page Not Found (www.ed.gov)", "Page Not Found",
                             text="Page Not Found The page you requested could not be found. It may have been moved.")
    assert error.value.code == "not_found"
    long = "The agency keeps records. " * 200 + "A record that could not be found is reported."
    saved = capture.save_capture(run, fetched, "web-search", "Guide (www.ed.gov)", "Guide", text=long)
    assert saved.text == long
