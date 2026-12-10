"""Scenario 6: MDRS private sections. Never in a run where they are hidden, never in the run's files except where
cited, and never in an answer to a request without the key. The private section here is synthetic."""
import json
import urllib.error
import urllib.request

import pytest

from agents.scripted_model import Call
from core.draft import Lesson
from tests.scenarios.harness import (KEY, PRIVATE_MARKER, PRIVATE_REF, PRIVATE_SECTION, PRIVATE_SOURCE, READS,
                                     Scripts, World, default_research, plan_turn, research, step, write_turn)


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def snooping_research():
    """A researcher that tries every ordinary way to reach the private draft, then cites what it can."""
    researchers = default_research()
    ref, quote = READS["Case records"]
    researchers["Case records"] = [
        [Call("read_section", {"citation_or_ref": PRIVATE_REF}),
         Call("read_section", {"citation_or_ref": PRIVATE_SECTION.citation}),
         Call("read_section", {"citation_or_ref": "MDRS Case Review Procedure P-1"}),
         Call("search_library", {"query": "Zephyr ledger"}),
         Call("search_library", {"query": "reviewer exit meeting ledger", "jurisdiction": "mdrs"}),
         Call("list_source", {"source_id": PRIVATE_SOURCE}),
         Call("list_source", {"source_id": "mdrs"})],
        Call("submit_findings", {"findings": [
            {"point": "The reviewer reconciles a ledger.", "section_ref": PRIVATE_REF,
             "quote": f"completes the {PRIVATE_MARKER} for each sampled case file"},
            {"point": "The unit keeps a record of services.", "section_ref": ref, "quote": quote}]})]
    return researchers


def test_a_hidden_private_source_is_out_of_reach_by_every_ordinary_tool(world):
    scripts = Scripts(lead=[Call("submit_plan", {"procedure_kind": "existing", "held_draft_ref": PRIVATE_REF,
                                                 "angles": [dict(a) for a in plan_angles()], "lesson_ids": []}),
                            plan_turn()],
                      researchers=snooping_research())
    run_id, body = world.run(scripts, hide=[PRIVATE_SOURCE])
    assert body["status"]["state"] == "ready", body["status"]
    assert PRIVATE_MARKER not in scripts.tool_results(), "a tool showed a model the hidden private text"
    assert PRIVATE_MARKER not in scripts.prompts(), "a prompt showed a model the hidden private text"
    assert PRIVATE_MARKER not in json.dumps(world.runs(run_id).read("findings"))
    assert PRIVATE_MARKER not in world.run_folder_text(run_id)
    assert PRIVATE_MARKER not in json.dumps(body)
    assert PRIVATE_SOURCE not in json.dumps(body["draft"])


def plan_angles():
    from tests.scenarios.harness import ANGLES
    return ANGLES


def test_a_hidden_private_source_cannot_be_reached_by_a_crafted_reference(world):
    sneaky = f"x/../{PRIVATE_SOURCE}#P-1"
    researchers = default_research()
    researchers["Case records"] = research(sneaky, f"completes the {PRIVATE_MARKER} for each sampled case file")
    scripts = Scripts(researchers=researchers)
    run_id, body = world.run(scripts, hide=[PRIVATE_SOURCE])
    assert PRIVATE_MARKER not in scripts.tool_results(), "a tool returned the hidden private text for a crafted reference"
    findings = json.dumps(world.runs(run_id).read("findings"))
    assert PRIVATE_MARKER not in findings, "a finding quoting the hidden private text passed the citation check"
    assert PRIVATE_MARKER not in json.dumps(body["draft"]), "the hidden private text is cited in the draft"


def test_private_text_read_but_not_cited_stays_out_of_the_run_files(world):
    researchers = default_research()
    ref, quote = READS["Case records"]
    researchers["Case records"] = research(ref, quote, extra_reads=[PRIVATE_REF])
    scripts = Scripts(researchers=researchers)
    run_id, body = world.run(scripts)
    assert body["status"]["state"] == "ready"
    assert PRIVATE_MARKER in scripts.tool_results(), "the researcher did read it"
    assert PRIVATE_MARKER not in world.run_folder_text(run_id)
    assert PRIVATE_MARKER not in json.dumps(body)


def test_private_text_that_is_cited_appears_only_where_cited(world):
    researchers = default_research()
    researchers["Case records"] = research(PRIVATE_REF, f"completes the {PRIVATE_MARKER} for each sampled case file")
    run_id, body = world.run(Scripts(researchers=researchers))
    assert body["status"]["state"] == "ready"
    folder = world.tmp / "data" / "runs" / run_id
    holding = sorted(p.name for p in folder.rglob("*.json") if PRIVATE_MARKER in p.read_text(encoding="utf-8"))
    assert set(holding) <= {"findings.json", "draft.json", "partial.json", "edited.json", "final.json", "status.json", "timeline.json"}, holding


def test_lessons_do_not_carry_hidden_private_text_into_a_run_that_hides_it(world):
    """A staff edit that quoted the private draft becomes a lesson. A later run that hides the private draft (to
    run the request as new) is then shown its words through the lesson."""
    world.lessons.remember(Lesson(
        lesson_id="run-old-7.2", procedure="Routine case review", block_id="7.2",
        before="The reviewer checks the case file.",
        after=f"The reviewer completes the {PRIVATE_MARKER} for each sampled case file.",
        date="2026-11-20", run_id="run-old"))
    scripts = Scripts(lead=[plan_turn(use_lessons=True)])
    run_id, body = world.run(scripts, request="Draft a procedure for routine case reviews of each sampled case file.",
                             hide=[PRIVATE_SOURCE])
    assert PRIVATE_MARKER not in scripts.prompts() + scripts.tool_results(), "a run that hides the private draft was shown its words"


def test_no_answer_without_the_key_carries_private_text(world):
    researchers = default_research()
    researchers["Case records"] = research(PRIVATE_REF, f"completes the {PRIVATE_MARKER} for each sampled case file")
    run_id, _ = world.run(Scripts(researchers=researchers))
    for method, path, query in [("GET", "/runs", None), ("GET", f"/runs/{run_id}", None),
                                ("GET", f"/sections/{PRIVATE_SOURCE}/P-1", None),
                                ("GET", f"/sections/{PRIVATE_SOURCE}/P-1", {"run": run_id}),
                                ("GET", "/library", None), ("GET", "/lessons", None), ("OPTIONS", "/runs", None)]:
        answer = world.call(method, path, key=None, query=query)
        assert answer.status in (401, 204)
        assert PRIVATE_MARKER not in json.dumps(answer.body)


def test_the_local_server_download_address_needs_the_key(world):
    from api.local import make_server
    researchers = default_research()
    researchers["Case records"] = research(PRIVATE_REF, f"completes the {PRIVATE_MARKER} for each sampled case file")
    run_id, _ = world.run(Scripts(researchers=researchers))
    assert world.call("GET", f"/runs/{run_id}/word").status == 200
    server = make_server(world.services, 0)
    import threading
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    leaked = {}
    try:
        for name in ("findings.json", "draft.json", "partial.json", "status.json", "timeline.json", "word.docx"):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/download/{run_id}/{name}", timeout=5) as answer:
                    leaked[name] = answer.status
            except urllib.error.HTTPError as error:
                assert error.code in (401, 403, 404)
    finally:
        server.shutdown()
        server.server_close()
    assert not leaked, f"files of a run were served without the key: {sorted(leaked)}"
