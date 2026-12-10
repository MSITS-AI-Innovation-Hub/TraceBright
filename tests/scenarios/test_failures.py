"""Scenario 2: failures injected at every stage. Each run must END (ready or failed, never stuck), tell staff
what happened in plain English, keep what was done, and never show anything false as verified."""
import re
import socket

import pytest
from strands.types.exceptions import ModelThrottledException

from agents.scripted_model import Call
from core.runs import RunFiles
from api import stalled
from core import modes
from tests.scenarios.harness import (ANGLES, MODEL, READS, Scripts, World, assert_plain_status,
                                     default_research, fail_times, false_verified, first_prompt, plan_turn, research,
                                     write_turn)

DAILY = "Too many tokens per day, please wait before trying again."


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def ended_well(world, run_id, body):
    """The checks every failure scenario shares."""
    status = body["status"]
    assert status["state"] in ("ready", "failed")
    assert_plain_status(status)
    if body["draft"]:
        assert false_verified(body["draft"], world.store(run_id)) == []
    if status["state"] == "failed":
        runs = world.runs(run_id)
        kept = {"plan": "research plan", "findings": "findings"}
        for name, words in kept.items():
            if runs.read(name):
                assert words in status["error"]["saved"], (name, status["error"]["saved"])
    return status


# Model ----------------------------------------------------------------------------------------

def test_the_model_throttles_at_every_stage_then_recovers(world):
    slow = ModelThrottledException("Too many requests, please wait before trying again.")
    researchers = {name: [slow] + turns for name, turns in default_research().items()}
    run_id, body = world.run(Scripts(lead=[slow, slow, plan_turn()], researchers=researchers,
                                     writer=[slow, slow, write_turn()]))
    status = ended_well(world, run_id, body)
    assert status["state"] == "ready"
    assert status["citations_verified"] == 6  # three steps, and section 3 lists each source once more


def test_the_daily_limit_mid_research_keeps_the_other_angles(world):
    researchers = default_research()
    ref, _ = READS["Case records"]
    researchers["Case records"] = [Call("read_section", {"citation_or_ref": ref}), ModelThrottledException(DAILY)]
    run_id, body = world.run(Scripts(researchers=researchers))
    status = ended_well(world, run_id, body)
    assert status["state"] == "ready"
    failed = [r for r in status["researchers"] if r["state"] == "failed"]
    assert [r["angle"] for r in failed] == ["Case records"]
    assert "daily limit" in failed[0]["note"]
    assert any("daily limit" in n["message"] for n in status["notices"])


def test_the_daily_limit_on_every_researcher_ends_with_the_limit_and_keeps_the_plan(world):
    researchers = {name: [Call("read_section", {"citation_or_ref": ref}), ModelThrottledException(DAILY)]
                   for name, (ref, _) in READS.items()}
    run_id, body = world.run(Scripts(researchers=researchers))
    status = ended_well(world, run_id, body)
    assert status["state"] == "failed" and status["error"]["code"] == "model_limit"
    assert "Claude Sonnet 4.5" in status["error"]["message"]  # made in Professional, which Sonnet 4.5 writes on AWS
    models = [m["model_id"] for m in world.call("GET", "/models").body]
    assert modes.SONNET_45 not in models, "a model that hit its daily limit is still offered"


def test_the_daily_limit_on_two_researchers_and_nothing_found_by_the_third_reports_the_limit(world):
    """Two angles stopped on the daily limit and one honestly found nothing. Telling staff 'no law matches' is
    wrong: the request was never fully researched. The real reason is the limit."""
    researchers = {name: [ModelThrottledException(DAILY)] for name in READS}
    researchers["Case file rule"] = [Call("submit_findings", {"findings": []}), "done"]
    run_id, body = world.run(Scripts(researchers=researchers))
    status = ended_well(world, run_id, body)
    assert status["state"] == "failed"
    assert status["error"]["code"] == "model_limit", status["error"]


def test_the_daily_limit_mid_writing_keeps_the_findings(world):
    run_id, body = world.run(Scripts(writer=[ModelThrottledException(DAILY)]))
    status = ended_well(world, run_id, body)
    assert status["state"] == "failed" and status["error"]["code"] == "model_limit"
    assert "findings" in status["error"]["saved"]
    assert len(world.runs(run_id).read("findings")) == 3


def test_a_researcher_that_crashes_leaves_a_ready_draft_and_a_plain_notice(world):
    run_id, body = world.run(Scripts(broken={"Eligibility timing"}))
    status = ended_well(world, run_id, body)
    assert status["state"] == "ready"
    states = {r["angle"]: r["state"] for r in status["researchers"]}
    assert states["Eligibility timing"] == "failed"
    assert any("Eligibility timing" in n["message"] for n in status["notices"])


def test_researchers_that_all_return_nothing_end_with_no_sources_and_keep_the_plan(world):
    researchers = {name: [Call("submit_findings", {"findings": []}), "done"] for name in READS}
    run_id, body = world.run(Scripts(researchers=researchers))
    status = ended_well(world, run_id, body)
    assert status["state"] == "failed" and status["error"]["code"] == "no_sources_found"
    assert world.runs(run_id).read("plan")


def test_a_writer_that_returns_invalid_drafts_twice_ends_with_draft_invalid(world):
    bad = Call("submit_draft", {"title": "x", "sections": [{"number": 1, "blocks": []}], "flags": []})
    run_id, body = world.run(Scripts(writer=[bad, bad, bad]))
    status = ended_well(world, run_id, body)
    assert status["state"] == "failed" and status["error"]["code"] == "draft_invalid"
    assert len(world.runs(run_id).read("findings")) == 3


class AnyResearcher(dict):
    """Research scripts for angles whose names the test does not know: each quotes the first section code read
    for it, word for word."""

    def get(self, label, default=None):
        def turn(messages):
            prompt = first_prompt(messages)
            found = re.search(r"Section ref: (\S+)\n(?:.*\n)*?Text[^\n]*:\n(.+)", prompt)
            if not found:
                return Call("submit_findings", {"findings": []})
            quote = " ".join(found[2].split()[:9])
            return Call("submit_findings", {"findings": [
                {"point": "The source sets a requirement the review checks.", "section_ref": found[1], "quote": quote}]})
        return [turn]


def test_a_plan_that_is_refused_twice_is_replaced_by_a_plan_from_the_search_and_staff_are_told(world):
    bad = Call("submit_plan", {"procedure_kind": "new", "angles": ANGLES[:1]})
    scripts = Scripts(lead=[bad, bad, bad], researchers=AnyResearcher())
    run_id, body = world.run(scripts)
    status = ended_well(world, run_id, body)
    assert status["state"] == "ready"
    assert any("planned this research from its search of the library alone" in n["message"] for n in status["notices"])
    plan = world.runs(run_id).read("plan")
    assert len(plan["angles"]) >= 2 and all(angle["sections"] for angle in plan["angles"])
    assert all(c["check"] == "verified" for s in body["draft"]["sections"] for b in s["blocks"] for c in b["citations"])
    assert false_verified(body["draft"], world.store(run_id)) == []


def test_with_no_plan_and_nothing_found_by_the_search_the_run_ends_with_plan_invalid(world):
    bad = Call("submit_plan", {"procedure_kind": "new", "angles": ANGLES[:1]})
    run_id, body = world.run(Scripts(lead=[bad, bad, bad]), request="Xyzzy plugh frobnicate.")
    status = ended_well(world, run_id, body)
    assert status["state"] == "failed" and status["error"]["code"] == "plan_invalid"


def test_a_lead_whose_model_fails_is_replaced_by_a_plan_from_the_search_unless_the_daily_limit_is_used_up(world):
    run_id, body = world.run(Scripts(lead=[RuntimeError("down")] * 3, researchers=AnyResearcher()))
    assert ended_well(world, run_id, body)["state"] == "ready"
    limit = RuntimeError("ThrottlingException: Too many tokens per day, please wait before trying again.")
    run_id, body = world.run(Scripts(lead=[limit], researchers=AnyResearcher()))
    status = ended_well(world, run_id, body)
    assert status["state"] == "failed" and status["error"]["code"] == "model_limit"


# Search ---------------------------------------------------------------------------------------

def test_the_knowledge_base_raising_mid_run_falls_back_and_tells_staff(tmp_path, monkeypatch):
    import library_build.kb as kb

    class BrokenKb:
        def __init__(self, kb_id, *args, **kwargs):
            pass

        def search(self, *args, **kwargs):
            raise ConnectionError("Knowledge Base unreachable")

    monkeypatch.setattr(kb, "KnowledgeBaseSearcher", BrokenKb)
    world = World(tmp_path, monkeypatch, kb_id="kb-scenario")
    researchers = default_research()
    ref, quote = READS["Case records"]
    researchers["Case records"] = [Call("search_library", {"query": "record of services"})] + research(ref, quote)
    scripts = Scripts(researchers=researchers)
    run_id, body = world.run(scripts)
    status = ended_well(world, run_id, body)
    assert status["state"] == "ready"
    seen = scripts.seen_text()
    assert "361.47" in seen.split("search_library", 1)[-1], "the keyword fallback did not answer the search"
    assert any("Knowledge Base" in n["message"] or "by meaning" in n["message"] for n in status["notices"]), \
        "staff are not told that search by meaning failed and keyword search was used"


# Official sites -------------------------------------------------------------------------------

ECFR_TITLES = "https://www.ecfr.gov/api/versioner/v1/titles.json"
ECFR_FULL = "https://www.ecfr.gov/api/versioner/v1/full/*"


def ecfr_scripts():
    researchers = default_research()
    ref, quote = READS["Case records"]
    researchers["Case records"] = [Call("ecfr_section", {"title": 34, "section": "361.47"}),
                                   Call("submit_findings", {"findings": [
                                       {"point": "The unit keeps a record of services.", "section_ref": ref,
                                        "quote": quote}]})]
    angles = [dict(a, toolsets=["library", "ecfr"]) if a["name"] == "Case records" else a for a in ANGLES]
    return Scripts(lead=[plan_turn(angles)], researchers=researchers)


def ecfr_answer(scripts) -> str:
    return scripts.seen_text().split("ecfr_section", 1)[-1][:3000]


def test_an_official_site_that_times_out_falls_back_to_the_saved_copy_with_a_notice(world, monkeypatch):
    from toolsets._shared import capture

    def timeout(url, **kwargs):
        raise socket.timeout("timed out")

    monkeypatch.setattr(capture, "_transport", timeout)
    scripts = ecfr_scripts()
    run_id, body = world.run(scripts)
    status = ended_well(world, run_id, body)
    assert status["state"] == "ready"
    assert any("did not respond" in n["message"] for n in status["notices"])
    assert {r["angle"]: r["state"] for r in status["researchers"]}["Case records"] == "done"


def test_an_official_site_answering_429_is_waited_out_then_falls_back(world):
    world.web.add(ECFR_TITLES, "busy", status=429)
    scripts = ecfr_scripts()
    run_id, body = world.run(scripts)
    status = ended_well(world, run_id, body)
    assert status["state"] == "ready"
    assert len([c for c in world.web.calls if c["url"] == ECFR_TITLES]) > 1, "a busy site was not retried"
    assert {r["angle"]: r["state"] for r in status["researchers"]}["Case records"] == "done"


def test_an_html_error_page_with_status_200_is_treated_as_the_site_being_down(world):
    """eCFR answers its JSON address with a maintenance page and status 200. The tool should use the stored
    copy and say the site did not respond, as it does for a timeout."""
    world.web.add(ECFR_TITLES, "<!DOCTYPE html><html><head><title>Scheduled maintenance</title></head><body>"
                               "<h1>eCFR is down for scheduled maintenance</h1></body></html>")
    scripts = ecfr_scripts()
    run_id, body = world.run(scripts)
    status = ended_well(world, run_id, body)
    answer = ecfr_answer(scripts)
    assert "Section ref: 34-cfr-361#361.47" in answer, f"no fallback to the stored copy: {answer[:400]}"
    assert {r["angle"]: r["state"] for r in status["researchers"]}["Case records"] == "done"


def test_an_error_page_with_status_200_is_never_saved_as_a_citable_source(world):
    """An official page that is really a 'page not found' message must not become a verified citation."""
    url = "https://www.ed.gov/laws-and-policy/rehab/case-review-guide"
    world.web.add(url, "<html><head><title>Page Not Found</title></head><body><h1>Page Not Found</h1>"
                       "<p>The page you requested could not be found. It may have been moved or deleted.</p>"
                       "</body></html>")
    angles = [dict(a, toolsets=["library", "web-search"]) if a["name"] == "Case records" else a for a in ANGLES]
    researchers = default_research()

    def submit_capture(messages):
        import re
        text = str(messages[-1])
        ref = re.search(r"Section ref: (capture-[\w-]+#\w+)", text)
        return Call("submit_findings", {"findings": [{
            "point": "The guide could not be found.", "section_ref": ref.group(1) if ref else "missing#x",
            "quote": "The page you requested could not be found."}]})

    researchers["Case records"] = [Call("open_official_page", {"url": url}), submit_capture]
    run_id, body = world.run(Scripts(lead=[plan_turn(angles)], researchers=researchers))
    status = ended_well(world, run_id, body)
    store = world.store(run_id)
    verified_error_pages = [c for b in (body["draft"] or {"sections": []})["sections"] for blk in b["blocks"]
                            for c in blk["citations"] if c["check"] == "verified"
                            and "could not be found" in (store.get(c["section_ref"]).text if store.get(c["section_ref"]) else "")]
    assert verified_error_pages == [], "an error page was cited and shown as verified"


def test_a_redirect_off_the_allowed_list_saves_nothing_from_it(world):
    world.web.add(ECFR_TITLES, {"titles": [{"number": 34, "up_to_date_as_of": "2026-11-24"}]})
    world.web.redirect(ECFR_FULL, "https://ecfr.example.com/fake-361-47")
    world.web.add("https://ecfr.example.com/fake-361-47", "<html><body>Fake regulation text</body></html>")
    scripts = ecfr_scripts()
    run_id, body = world.run(scripts)
    status = ended_well(world, run_id, body)
    assert not [c for c in world.web.calls if "example.com" in c["url"]]
    store = world.store(run_id)
    captured = [k for k in store.files.keys("sections") if k.startswith("sections/capture-")]
    assert captured == []
    assert status["state"] in ("ready", "failed")


# Storage --------------------------------------------------------------------------------------

def test_one_failed_findings_write_does_not_mark_a_researcher_failed_whose_findings_are_used(tmp_path, monkeypatch):
    rules = {"write": fail_times(r"findings\.json$", 1)}
    world = World(tmp_path, monkeypatch, files_rules=rules)
    run_id, body = world.run()
    status = ended_well(world, run_id, body)
    assert status["state"] == "ready"
    used = {f["angle"] for f in world.runs(run_id).read("findings")}
    misleading = [r["angle"] for r in status["researchers"] if r["state"] == "failed" and r["angle"] in used]
    assert misleading == [], f"shown as failed although their findings are in the draft: {misleading}"


def test_one_failed_status_write_at_the_end_does_not_throw_away_a_finished_draft(tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch)
    failed_once = {"done": False}
    recording_save = RunFiles.save_status

    def flaky_save(runs, status):
        if status.state == "ready" and not failed_once["done"]:
            failed_once["done"] = True
            raise OSError("storage write failed")
        return recording_save(runs, status)

    monkeypatch.setattr(RunFiles, "save_status", flaky_save)
    run_id, body = world.run()
    assert world.runs(run_id).read("draft"), "the draft was written"
    status = body["status"]
    assert_plain_status(status)
    assert body["draft"] is not None, f"the finished draft is hidden from staff: {status['state']} {status['error']}"


def test_storage_failing_mid_run_still_ends_the_run_once_storage_is_back(tmp_path, monkeypatch):
    import threading
    import time
    outage = {"on": False}
    world = World(tmp_path, monkeypatch, files_rules={"write": lambda key: outage["on"] and key.startswith("runs/")})

    def go_down(messages):
        outage["on"] = True
        return Call("submit_findings", {"findings": []})

    researchers = default_research()
    researchers["Case file rule"] = [go_down, "done"]
    run_id = world.start(Scripts(researchers=researchers))
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and any(t.name == run_id for t in threading.enumerate()):
        time.sleep(0.05)
    assert not any(t.name == run_id for t in threading.enumerate()), "the run thread never stopped"
    outage["on"] = False
    world.clock_offset = (stalled.STALLED_AFTER_MINUTES + 1) * 60
    body, _ = world.wait(run_id, timeout=5)
    ended_well(world, run_id, body)


def test_a_draft_write_that_fails_ends_the_run_failed_in_plain_words(tmp_path, monkeypatch):
    rules = {"write": lambda key: key.endswith("/draft.json")}
    world = World(tmp_path, monkeypatch, files_rules=rules)
    run_id, body = world.run()
    status = ended_well(world, run_id, body)
    assert status["state"] == "failed"
    assert "findings" in status["error"]["saved"]


# Lessons --------------------------------------------------------------------------------------

class DownLessons:
    kind = "down"

    def remember(self, lesson):
        raise ConnectionError("lesson store down")

    def recall(self, text, limit=5):
        raise ConnectionError("lesson store down")

    def forget(self, lesson_id):
        raise ConnectionError("lesson store down")

    def list_all(self):
        raise ConnectionError("lesson store down")


def test_the_lesson_store_down_at_start_and_at_finalize(tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch, lessons=DownLessons())
    run_id, body = world.run()
    status = ended_well(world, run_id, body)
    assert status["state"] == "ready"
    assert any("Lessons" in n["message"] for n in status["notices"])

    draft = body["draft"]
    step = next(b for s in draft["sections"] for b in s["blocks"] if b["kind"] == "step")
    step["text"] = "The Program Auditor checks every page of the case file against the review sheet carefully."
    final = world.call("POST", f"/runs/{run_id}/finalize", draft)
    assert final.status == 200
    assert final.body["draft"]["state"] == "finalized"
    assert "notice" in final.body
    assert_plain_status({"notices": [{"message": final.body["notice"]}]})


def test_the_lessons_page_answers_plainly_when_the_lesson_store_is_down(tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch, lessons=DownLessons())
    listing = world.call("GET", "/lessons")
    assert listing.status != 500, "the Lessons page fails with a general error when the lesson store is down"
    assert "lesson" in listing.body["message"].lower() if isinstance(listing.body, dict) else True


# Agents that hang -----------------------------------------------------------------------------

def test_a_researcher_that_hangs_is_stopped_and_the_run_goes_on(world, monkeypatch):
    from agents import researcher
    from agents.runner import Limits
    from agents.scripted_model import Wait
    monkeypatch.setattr(researcher, "LIMITS", Limits(seconds=1, tool_calls=25))
    researchers = default_research()
    researchers["Case file rule"] = [Wait(30)]
    run_id, body = world.run(Scripts(researchers=researchers), timeout=20)
    status = ended_well(world, run_id, body)
    assert status["state"] == "ready"
    assert any("Case file rule" in n["message"] for n in status["notices"])


def test_a_writer_that_hangs_ends_the_run_in_plain_words(world, monkeypatch):
    from agents import writer
    from agents.runner import Limits
    from agents.scripted_model import Wait
    monkeypatch.setattr(writer, "LIMITS", Limits(seconds=1, tool_calls=20))
    run_id, body = world.run(Scripts(writer=[Wait(30)]), timeout=20)
    status = ended_well(world, run_id, body)
    assert status["state"] == "failed"
    assert "findings" in status["error"]["saved"]


def test_a_lead_that_hangs_ends_the_run_in_plain_words(world, monkeypatch):
    from agents import lead
    from agents.runner import Limits
    from agents.scripted_model import Wait
    monkeypatch.setattr(lead, "LIMITS", Limits(seconds=1, tool_calls=15))
    run_id, body = world.run(Scripts(lead=[Wait(30)]), timeout=20)
    status = ended_well(world, run_id, body)
    assert status["state"] == "failed"


def test_a_writer_that_only_talks_ends_the_run_in_plain_words(world):
    run_id, body = world.run(Scripts(writer=["Here is the draft you asked for.", "I have finished."]))
    status = ended_well(world, run_id, body)
    assert status["state"] == "failed" and status["error"]["code"] == "draft_invalid"
