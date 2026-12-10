"""Scenario 5: several things at once. Two runs sharing a library, researchers reading the same sections, and
lessons written in parallel."""
import threading
from datetime import datetime, timezone

import pytest

from agents.scripted_model import Call, Wait
from core.draft import Lesson
from core.runs import RunFiles, RunStatus, now
from core.settings import MODELS
from memory.store import S3LessonStore
from core.files import LocalFiles
from tests.scenarios.harness import (ANGLES, READS, Scripts, World, assert_plain_status, default_research,
                                     fake_embedder, false_verified, plan_turn, research)

ECFR_TITLES = "https://www.ecfr.gov/api/versioner/v1/titles.json"
ECFR_XML = """<?xml version="1.0" encoding="UTF-8"?>
<DIV8 N="361.99" TYPE="SECTION"><HEAD>§ 361.99 Synthetic test section.</HEAD>
<P>(a) The designated State unit must keep a synthetic review log for every sampled case.</P></DIV8>"""


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def test_two_runs_at_once_share_the_library_but_not_what_each_read(world, monkeypatch):
    from agents import reading
    monkeypatch.setattr(reading, "SEARCH_TOP", 0)  # here each run reads only what its own researchers ask for
    unread_by_b = ("34-cfr-361#361.56", "may be closed only if all of the following requirements are met")
    a_research = default_research(wait=0.2)
    a_research["Case records"] = research(*READS["Case records"], extra_reads=[unread_by_b[0]], wait=0.2)
    b_research = default_research()
    b_research["Case records"] = [Wait(0.6)] + research(*unread_by_b, read=False)

    first = world.start(Scripts(researchers=a_research))
    second = world.start(Scripts(researchers=b_research))
    body_a, _ = world.wait(first)
    body_b, _ = world.wait(second)
    for run_id, body in ((first, body_a), (second, body_b)):
        assert body["status"]["state"] == "ready", body["status"]
        assert_plain_status(body["status"])
        assert false_verified(body["draft"], world.store(run_id)) == []
    b_refs = {f["section_ref"] for f in world.runs(second).read("findings")}
    assert unread_by_b[0] not in b_refs, "run B cited a section only run A had read"


def test_a_web_capture_from_one_run_is_not_citable_in_another(world):
    world.web.add(ECFR_TITLES, {"titles": [{"number": 34, "up_to_date_as_of": "2026-11-24"}]})
    world.web.add("https://www.ecfr.gov/api/versioner/v1/full/*", ECFR_XML, content_type="application/xml")
    angles = [dict(a, toolsets=["library", "ecfr"]) for a in ANGLES]
    captured = {}

    def submit_capture(messages):
        import re
        ref = re.search(r"Section ref: (capture-[\w-]+#\w+)", str(messages[-1])).group(1)
        captured["ref"] = ref
        return Call("submit_findings", {"findings": [{"point": "The unit keeps a review log.", "section_ref": ref,
                                                      "quote": "must keep a synthetic review log for every sampled case"}]})

    a_research = default_research()
    a_research["Case records"] = [Call("ecfr_section", {"title": 34, "section": "361.99"}), submit_capture]
    first, body_a = world.run(Scripts(lead=[plan_turn(angles)], researchers=a_research))
    assert body_a["status"]["state"] == "ready"
    assert captured["ref"] in {f["section_ref"] for f in world.runs(first).read("findings")}

    b_research = default_research()
    b_research["Case records"] = research(captured["ref"], "must keep a synthetic review log for every sampled case",
                                          read=False)
    second, body_b = world.run(Scripts(researchers=b_research))
    assert captured["ref"] not in {f["section_ref"] for f in world.runs(second).read("findings")}
    assert false_verified(body_b["draft"], world.store(second)) == []


def test_parallel_researchers_reading_the_same_sections(world):
    world.web.add(ECFR_TITLES, {"titles": [{"number": 34, "up_to_date_as_of": "2026-11-24"}]})
    world.web.add("https://www.ecfr.gov/api/versioner/v1/full/*", ECFR_XML.replace("361.99", "361.47"),
                  content_type="application/xml")
    names = ["One", "Two", "Three", "Four"]
    angles = [{"name": n, "question": "q", "toolsets": ["library", "ecfr"]} for n in names]
    ref, quote = READS["Case records"]
    same = [[Call("read_section", {"citation_or_ref": ref}), Call("ecfr_section", {"title": 34, "section": "361.47"}),
             Call("read_section", {"citation_or_ref": READS["Eligibility timing"][0]})],
            Call("submit_findings", {"findings": [
                {"point": "The unit keeps a record of services.", "section_ref": ref, "quote": quote},
                {"point": "Eligibility timing is checked.", "section_ref": READS["Eligibility timing"][0],
                 "quote": READS["Eligibility timing"][1]}]})]
    run_id, body = world.run(Scripts(lead=[plan_turn(angles)], researchers={n: same for n in names}))
    status = body["status"]
    assert status["state"] == "ready", status
    assert [r["state"] for r in status["researchers"]] == ["done"] * 4
    findings = world.runs(run_id).read("findings")
    assert len({f["finding_id"] for f in findings}) == len(findings) == 8
    full = [c for c in world.web.calls if "/full/" in c["url"]]
    assert len(full) == 1, f"four researchers fetched the same eCFR section {len(full)} times"
    assert false_verified(body["draft"], world.store(run_id)) == []


def test_parallel_lesson_writes_and_reads_lose_nothing(tmp_path):
    store = S3LessonStore(LocalFiles(tmp_path / "data"), fake_embedder)
    errors = []

    def write(n):
        try:
            store.remember(Lesson(lesson_id=f"run-{n}-7.1", procedure="Routine case review", block_id="7.1",
                                  before="The auditor checks the file.", after=f"The auditor checks file set {n}.",
                                  date="2026-11-27", run_id=f"run-{n}"))
        except Exception as error:
            errors.append(error)

    def read():
        try:
            store.recall("routine case review", limit=5)
            store.list_all()
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=write, args=(n,)) for n in range(40)]
    threads += [threading.Thread(target=read) for _ in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
    assert len(store.list_all()) == 40


def test_two_runs_finalized_at_the_same_moment_both_teach_lessons(world):
    ids = [world.run()[0] for _ in range(2)]
    drafts = [world.call("GET", f"/runs/{run_id}").body["draft"] for run_id in ids]
    for n, draft in enumerate(drafts):
        step = next(b for s in draft["sections"] for b in s["blocks"] if b["kind"] == "step")
        step["text"] = f"The Program Auditor checks every page of case file batch {'AB'[n]} against the sheet."
    answers = {}
    threads = [threading.Thread(target=lambda i=i, d=d: answers.__setitem__(i, world.call("POST", f"/runs/{i}/finalize", d)))
               for i, d in zip(ids, drafts)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert all(a.status == 200 for a in answers.values())
    assert {lesson.run_id for lesson in world.lessons.list_all()} == set(ids)


def test_two_models_hitting_the_daily_limit_at_once_are_both_remembered(tmp_path, monkeypatch):
    """Two runs fail on the daily limit of two different models, and two pages poll them at the same moment.
    model-limits.json is read, changed and written back with no lock, so one model can be offered again."""
    rules = {"delay": lambda key: 0.3 if key.endswith("model-limits.json") else 0}
    world = World(tmp_path, monkeypatch, files_rules=rules)
    models = [MODELS[2].model_id, MODELS[3].model_id]
    ids = []
    for n, model in enumerate(models):
        runs = RunFiles(world.files, f"run-limit-{n}")
        stamp = now()
        status = RunStatus(run_id=runs.run_id, request="Draft it", state="researching", model=model,
                           started=stamp, updated=stamp)
        runs.save_status(status)
        runs.fail(status, "model_limit", "Nothing was saved.", model="m")
        ids.append(runs.run_id)
    threads = [threading.Thread(target=world.call, args=("GET", f"/runs/{i}")) for i in ids]
    [t.start() for t in threads]
    [t.join() for t in threads]
    offered = {m["model_id"] for m in world.call("GET", "/models").body}
    assert not offered & set(models), f"a model at its daily limit is offered again: {offered & set(models)}"
