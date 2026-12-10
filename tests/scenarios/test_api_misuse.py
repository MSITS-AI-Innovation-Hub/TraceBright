"""Scenario 4: the API used wrongly, by mistake or on purpose."""
import base64
import io
import json
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

import pytest
from docx import Document

from api.router import ROUTES
from tests.scenarios.harness import (KEY, PRIVATE_SOURCE, Scripts, World, false_verified, plain_problems)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


@pytest.fixture
def ready(world):
    run_id, body = world.run()
    assert body["status"]["state"] == "ready"
    return run_id, body["draft"]


def first_step(draft):
    return next(b for s in draft["sections"] for b in s["blocks"] if b["kind"] == "step")


def plain(answer):
    assert isinstance(answer.body, dict) and set(answer.body) == {"message"}, answer.body
    assert not plain_problems(answer.body["message"]), answer.body


# Keys -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("key", [None, "", "wrong", KEY + " ", KEY.upper(), " " + KEY])
def test_a_missing_or_wrong_key_gets_nothing_on_any_route(world, ready, key):
    run_id, _ = ready
    paths = {"GET": ["/models", "/runs", f"/runs/{run_id}", f"/runs/{run_id}/word", f"/runs/{run_id}/timeline",
                     "/sections/34-cfr-361/361.47", "/library", "/library/34-cfr-361", "/lessons", "/procedures",
                     "/preflight", "/modes", "/settings", "/procedures/anything/history", "/start"],
             "POST": ["/runs", f"/runs/{run_id}/finalize", f"/runs/{run_id}/assist", "/library"],
             "PUT": [f"/runs/{run_id}/draft", "/settings", f"/runs/{run_id}/archive"],
             "DELETE": ["/lessons/anything", "/library/added-anything-abc123"]}
    for method, items in paths.items():
        for path in items:
            answer = world.call(method, path, {"request": "x"}, key=key)
            assert answer.status == 401, (method, path, answer.status)
            assert answer.body == {"message": "That key was not accepted."}
    assert world.runs(run_id).status().state == "ready"
    assert len(ROUTES) == 24, "a route was added: add it to this test"


# Paths ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("run_id", ["..", "..%2F..%2Fsecret", "%2E%2E", "run-1%2F..%2F..%2Flessons",
                                    "run-1%00", "run-1%0Aset", "." * 80, "-run", "run%5C..%5C..", "a" * 200])
def test_odd_run_ids_are_not_found_on_every_run_route(world, ready, run_id):
    for method, path in [("GET", f"/runs/{run_id}"), ("PUT", f"/runs/{run_id}/draft"),
                         ("POST", f"/runs/{run_id}/finalize"), ("GET", f"/runs/{run_id}/word"),
                         ("PUT", f"/runs/{run_id}/archive")]:
        answer = world.call(method, path, {"run_id": run_id})
        assert answer.status in (400, 404), (method, path, answer.status, answer.body)
        plain(answer)


@pytest.mark.parametrize("source_id,section_id", [
    ("..%2F..%2Fdata%2Fruns", "status"),
    ("..%2F..%2F..%2F..%2F..%2Fetc", "passwd"),
    ("34-cfr-361", "..%2F..%2F..%2Fdata%2Fmodel-limits"),
    ("%2E%2E", "%2E%2E"),
])
def test_traversal_in_section_addresses_is_not_found(world, source_id, section_id):
    answer = world.call("GET", f"/sections/{source_id}/{section_id}")
    assert answer.status == 404, (answer.status, answer.body)
    plain(answer)


def test_traversal_in_a_section_address_cannot_reach_a_hidden_source(tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch, library_hidden=(PRIVATE_SOURCE,))
    assert world.call("GET", f"/sections/{PRIVATE_SOURCE}/P-1").status == 404
    sneaky = world.call("GET", f"/sections/x%2F..%2F{PRIVATE_SOURCE}/P-1")
    assert sneaky.status == 404, f"a hidden source was served: {sneaky.body}"


def test_traversal_in_the_hidden_list_is_refused(world):
    for hide in (["../library"], ["a/b"], "34-cfr-361", [1], ["x"] * 6):
        answer = world.call("POST", "/runs", {"request": "Draft a procedure", "hide": hide})
        assert answer.status == 400, hide
        plain(answer)


def test_removing_a_lesson_by_a_traversal_id_is_not_found(world):
    answer = world.call("DELETE", "/lessons/..%2F..%2Fruns")
    assert answer.status == 404
    plain(answer)


# Finalize and save ----------------------------------------------------------------------------

def test_finalizing_twice_is_refused_plainly(world, ready):
    run_id, _ = ready
    assert world.call("POST", f"/runs/{run_id}/finalize").status == 200
    again = world.call("POST", f"/runs/{run_id}/finalize")
    assert again.status == 409
    plain(again)


def test_saving_after_finalize_is_refused_and_changes_nothing(world, ready):
    run_id, draft = ready
    assert world.call("POST", f"/runs/{run_id}/finalize").status == 200
    first_step(draft)["text"] = "Changed after it was finalized, which must not be kept."
    answer = world.call("PUT", f"/runs/{run_id}/draft", draft)
    assert answer.status == 409
    plain(answer)
    shown = world.call("GET", f"/runs/{run_id}").body["draft"]
    assert "Changed after" not in json.dumps(shown)


def test_concurrent_saves_all_land_and_leave_one_whole_draft(world, ready):
    run_id, draft = ready
    texts = [f"The Program Auditor checks the case file, edit number {n}." for n in range(12)]
    answers = []

    def save(text):
        copy = json.loads(json.dumps(draft))
        first_step(copy)["text"] = text
        answers.append(world.call("PUT", f"/runs/{run_id}/draft", copy).status)

    threads = [threading.Thread(target=save, args=(t,)) for t in texts]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert answers == [200] * len(texts)
    shown = world.call("GET", f"/runs/{run_id}").body["draft"]
    assert first_step(shown)["text"] in texts


def test_two_finalize_clicks_at_once_finalize_once(tmp_path, monkeypatch):
    rules = {"delay": lambda key: 0.3 if key.endswith("/final.json") else 0}
    world = World(tmp_path, monkeypatch, files_rules=rules)
    run_id, _ = world.run()
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(world.call("POST", f"/runs/{run_id}/finalize").status))
               for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(answers) == [200, 409], f"two finalize requests at once both succeeded: {answers}"


def test_a_save_cannot_mark_a_forged_quote_as_verified(world, ready):
    run_id, draft = ready
    citation = first_step(draft)["citations"][0]
    citation["quote"] = "The auditor must sample one hundred case files every week."
    assert citation["check"] == "verified"
    answer = world.call("PUT", f"/runs/{run_id}/draft", draft)
    if answer.status == 200:
        shown = world.call("GET", f"/runs/{run_id}").body["draft"]
        assert false_verified(shown, world.store(run_id)) == [], "a quote the source does not hold is shown verified"


def test_a_save_cannot_add_a_verified_citation_to_a_source_outside_the_library(world, ready):
    run_id, draft = ready
    first_step(draft)["citations"].append({"section_ref": "made-up-act#1.1", "quote": "Auditors must sample all files.",
                                           "label": "Made Up Act 1.1", "check": "verified", "reason": None})
    answer = world.call("PUT", f"/runs/{run_id}/draft", draft)
    if answer.status == 200:
        shown = world.call("GET", f"/runs/{run_id}").body["draft"]
        assert false_verified(shown, world.store(run_id)) == []


def test_finalizing_with_a_forged_draft_does_not_put_false_verified_citations_in_word(world, ready):
    run_id, draft = ready
    first_step(draft)["citations"][0]["quote"] = "The auditor must sample one hundred case files every week."
    answer = world.call("POST", f"/runs/{run_id}/finalize", draft)
    if answer.status == 200:
        assert false_verified(answer.body["draft"], world.store(run_id)) == []


def test_a_step_edited_after_the_check_is_marked_by_the_server(world, ready):
    """Staff change a cited step to say a number its quote does not. The page shows 'Edited after check' only if
    edited_by_staff is set; the server takes the client's word for it."""
    run_id, draft = ready
    step = first_step(draft)
    step["text"] = "The Program Auditor samples 45 case files each quarter."
    step["edited_by_staff"] = False
    assert world.call("PUT", f"/runs/{run_id}/draft", draft).status == 200
    shown = first_step(world.call("GET", f"/runs/{run_id}").body["draft"])
    assert shown["edited_by_staff"] or any(c["check"] != "verified" for c in shown["citations"]), \
        "a changed step still shows its old check as verified, with no edited mark"


def test_the_word_file_marks_steps_edited_after_the_check(world, ready):
    run_id, draft = ready
    step = first_step(draft)
    step["text"] = "The Program Auditor samples 45 case files each quarter."
    step["edited_by_staff"] = True
    assert world.call("PUT", f"/runs/{run_id}/draft", draft).status == 200
    assert world.call("GET", f"/runs/{run_id}/word").status == 200
    document = Document(io.BytesIO(world.services.blobs.path(run_id, "word.docx").read_bytes()))
    line = next(p.text for p in document.paragraphs if "samples 45 case files" in p.text)
    assert "✎" in line, f"the Word file shows a staff-changed step as checked: {line!r}"
    listed = [[c.text for c in r.cells] for t in document.tables for r in t.rows]
    assert any("samples 45 case files" in row[1] and "Edited by staff" in row[2] for row in listed if len(row) == 3)


# Bodies ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw", [b"[]", b'"text"', b"42", b"null", b"{bad json", "{\"request\": \"\udcff\"}".encode("utf-8", "surrogatepass"),
                                 b"\xff\xfe\x00"])
def test_bodies_that_are_not_an_object_are_refused_plainly(world, raw):
    answer = world.call("POST", "/runs", raw=raw)
    assert answer.status == 400, (raw, answer.status, answer.body)
    plain(answer)


def test_a_huge_draft_save_is_refused_plainly(world, ready):
    run_id, draft = ready
    first_step(draft)["text"] = "x" * (12 * 1024 * 1024)
    answer = world.call("PUT", f"/runs/{run_id}/draft", draft)
    assert answer.status in (400, 413), f"a 12 MB save was accepted ({answer.status})"
    plain(answer)


def test_a_huge_request_text_and_notes_are_refused_plainly(world):
    for body in ({"request": "x" * 4001}, {"request": "ok", "notes": "x" * 8001},
                 {"request": "ok", "attachment_text": "x" * 100_001}):
        answer = world.call("POST", "/runs", body)
        assert answer.status in (400, 413)
        plain(answer)


def docx_bomb(megabytes: int) -> bytes:
    document = Document()
    document.add_paragraph("x")
    buffer = io.BytesIO()
    document.save(buffer)
    source = zipfile.ZipFile(io.BytesIO(buffer.getvalue()))
    out = io.BytesIO()
    paragraph = "<w:p><w:r><w:t>" + "A" * 1000 + "</w:t></w:r></w:p>"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as bomb:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "word/document.xml":
                head = data.decode().split("<w:body>")[0]
                data = (head + "<w:body>" + paragraph * (megabytes * 1000) + "</w:body></w:document>").encode()
            bomb.writestr(item, data)
    return out.getvalue()


def test_a_docx_bomb_is_refused_without_unpacking_it(tmp_path):
    """A 300 KB .docx that unpacks to 100 MB of text. The 5 MB limit is on the packed size, so the whole thing is
    parsed in memory before the 100,000-character limit is applied. Measured in a separate process."""
    blob = docx_bomb(100)
    assert len(blob) < 1_000_000
    path = tmp_path / "bomb.b64"
    path.write_text(base64.b64encode(blob).decode())
    script = (
        "import resource, sys, time\n"
        "from api.attachments import attachment_text\n"
        "from api.services import Failure\n"
        "before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
        "start = time.monotonic()\n"
        "try:\n"
        f"    attachment_text('bomb.docx', open({str(path)!r}).read())\n"
        "    print('ACCEPTED')\n"
        "except Failure as failure:\n"
        "    print('REFUSED', failure.status)\n"
        "after = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\n"
        "scale = 1 if sys.platform == 'darwin' else 1024\n"
        "print('MB', round((after - before) * scale / 1e6), 'SECONDS', round(time.monotonic() - start, 2))\n")
    result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True, timeout=120)
    out = result.stdout
    assert "REFUSED" in out, out + result.stderr
    grew = int(out.split("MB ")[1].split()[0])
    assert grew < 150, f"opening a 300 KB attachment used {grew} MB of memory: {out.strip()}"


# Models and load ------------------------------------------------------------------------------

def test_an_unknown_model_is_refused_without_echoing_the_raw_id(world):
    answer = world.call("POST", "/runs", {"request": "Draft a procedure", "model": "anthropic.secret-model<script>"})
    assert answer.status == 400
    assert "<script>" not in answer.body["message"] and "anthropic." not in answer.body["message"], answer.body


def test_a_model_given_as_an_object_is_refused_plainly(world):
    answer = world.call("POST", "/runs", {"request": "Draft a procedure", "model": {"id": 1}})
    assert answer.status == 400
    plain(answer)


def test_too_many_runs_at_once_are_turned_away_plainly(tmp_path, monkeypatch):
    started = []
    world = World(tmp_path, monkeypatch, start_run=started.append)
    answers = [world.call("POST", "/runs", {"request": f"Draft procedure {n}"}) for n in range(40)]
    accepted = [a for a in answers if a.status == 200]
    refused = [a for a in answers if a.status in (429, 503)]
    assert refused, f"{len(accepted)} runs were started at once with no limit"
    plain(refused[0])
    assert len({a.body["run_id"] for a in accepted}) == len(accepted)
