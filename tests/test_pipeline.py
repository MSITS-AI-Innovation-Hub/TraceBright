import re
import threading
import time
from pathlib import Path

import pytest

from agents import pipeline, runner
from agents.scripted_model import prompt_text, Call, ScriptedModel, Wait, for_groups
from core.files import LocalFiles
from core.runs import RunFiles, RunRequest
from core.sources import SourceStore
from tests.fakeweb import load_fixture_sections

ANGLES = [
    {"name": "Case records", "question": "q1", "toolsets": ["library"]},
    {"name": "Manual", "question": "q2", "toolsets": ["library"]},
    {"name": "Independence", "question": "q3", "toolsets": ["library"]},
]
READS = {
    "Case records": ("34-cfr-361#361.47", "must maintain for each applicant and eligible individual a record of services"),
    "Manual": ("crm-synthetic#CRM-2.1", "Was eligibility decided within 60 days of the application?"),
    "Independence": ("34-cfr-361#361.41", "Processing referrals and applications"),
}


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(runner, "MODEL_RETRY_PAUSE", 0)


@pytest.fixture
def setup(tmp_path):
    store = SourceStore(LocalFiles(tmp_path / "library"))
    for section in load_fixture_sections():
        store.put(section)
    store.rebuild_index()
    runs = RunFiles(LocalFiles(tmp_path / "out"), "run-1")
    return store, runs


def researcher_turns(angle, wait=0.0):
    ref, quote = READS[angle]
    turns = [Wait(wait)] if wait else []
    return turns + [Call("read_section", {"citation_or_ref": ref}),
                    Call("submit_findings", {"findings": [{"point": f"Point for {angle}.", "section_ref": ref,
                                                           "quote": quote}]})]


def writer_turn(text="The Program Auditor checks the case file."):
    def turn(messages):
        prompt = prompt_text(messages)
        first = re.search(r"\bf-\d\d\b", prompt).group()
        secs = [{"number": n, "blocks": []} for n in range(1, 13)]
        secs[6]["blocks"] = [{"block_id": "7.1", "kind": "step", "actor": "Program Auditor", "text": text,
                              "basis": "cited", "finding_ids": [first]}]
        return Call("submit_draft", {"title": "Routine case review", "sections": secs, "flags": []})
    return turn


class Models:
    """A model factory that hands each agent its own script, and keeps every model it made."""

    def __init__(self, lead, researchers, writer):
        self.scripts = {"lead": lead, "writer": writer, **{f"researcher:{k}": v for k, v in researchers.items()}}
        self.made: dict[str, ScriptedModel] = {}
        self.writers: dict[str, ScriptedModel] = {}

    def __call__(self, role, label):
        key = role if role in ("lead", "writer") else f"researcher:{label}"
        turns = list(self.scripts.get(key, [RuntimeError("model down")] * 3))  # an unscripted researcher's model is down
        if role == "writer":  # every group's writer gets its own part of the script written for the whole draft
            turns = [for_groups(turn) for turn in turns]
            self.writers[label] = ScriptedModel(turns)
            self.made[key] = self.writers[label]
            return self.writers[label]
        self.made[key] = ScriptedModel(turns)
        return self.made[key]


def lead_turns(angles=ANGLES):
    return [Call("submit_plan", {"procedure_kind": "new", "angles": angles})]


def run(setup, models):
    store, runs = setup
    request = RunRequest(run_id="run-1", request="Draft a procedure for routine case reviews.")
    draft = pipeline.run_pipeline(request, store, runs, models, "test-model")
    return draft, runs


def test_three_researchers_start_within_one_second_of_each_other(setup):
    models = Models(lead_turns(), {a["name"]: researcher_turns(a["name"], wait=1.0) for a in ANGLES}, [writer_turn()])
    draft, runs = run(setup, models)
    starts = [models.made[f"researcher:{a['name']}"].started_at[0] for a in ANGLES]
    assert max(starts) - min(starts) < 1.0
    assert draft is not None
    status = runs.status()
    assert status.state == "ready"
    assert [r.state for r in status.researchers] == ["done"] * 3
    assert [r.findings for r in status.researchers] == [1, 1, 1]
    assert all(r.sections_read >= 1 for r in status.researchers)  # its own, and any the first searches reached


def test_one_failing_researcher_gives_a_ready_draft_with_a_notice(setup):
    researchers = {a["name"]: researcher_turns(a["name"]) for a in ANGLES}
    researchers["Manual"] = [RuntimeError("model down")] * 3
    draft, runs = run(setup, Models(lead_turns(), researchers, [writer_turn()]))
    status = runs.status()
    assert status.state == "ready" and status.error is None
    assert draft.sections[6].blocks[0].citations[0].check == "verified"
    assert [r.state for r in status.researchers] == ["done", "failed", "done"]
    assert any("Manual" in n.message for n in status.notices)
    assert runs.draft() is not None
    assert len(runs.findings()) == 2


def test_researchers_that_find_nothing_end_failed_with_no_sources_found_and_keep_the_plan(setup):
    researchers = {a["name"]: [Call("submit_findings", {"findings": []}), "done", "done"] for a in ANGLES}
    models = Models(lead_turns(), researchers, [writer_turn()])
    draft, runs = run(setup, models)
    status = runs.status()
    assert draft is None
    assert status.state == "failed" and status.error.code == "no_sources_found"
    assert "found no law" in status.error.message
    assert "research plan" in status.error.saved
    assert runs.read("plan")["procedure_kind"] == "new"
    assert "writer" not in models.made


def test_researchers_whose_model_fails_end_the_run_with_the_model_reason_not_no_sources(setup):
    researchers = {a["name"]: [RuntimeError("down")] * 3 for a in ANGLES}
    draft, runs = run(setup, Models(lead_turns(), researchers, [writer_turn()]))
    assert runs.status().error.code == "model_error"
    limit = RuntimeError("ThrottlingException: Too many tokens per day, please wait before trying again.")
    researchers = {a["name"]: [limit] for a in ANGLES}
    draft, runs = run(setup, Models(lead_turns(), researchers, [writer_turn()]))
    status = runs.status()
    assert draft is None and status.error.code == "model_limit" and "daily limit" in status.error.message
    assert "research plan" in status.error.saved


def test_a_lead_whose_model_keeps_failing_ends_the_run_with_model_error(setup):
    draft, runs = run(setup, Models([RuntimeError("down")] * 3, {}, []))
    status = runs.status()
    assert draft is None and status.error.code == "model_error"
    assert "did not answer" in status.error.message
    assert runs.read("usage")["tokens"]["total"] == 0


def test_a_writer_that_never_gives_a_valid_draft_ends_with_draft_invalid_and_keeps_findings(setup):
    researchers = {a["name"]: researcher_turns(a["name"]) for a in ANGLES}
    bad = Call("submit_draft", {"title": "x", "sections": [], "flags": []})
    draft, runs = run(setup, Models(lead_turns(), researchers, [bad, bad]))
    status = runs.status()
    assert status.error.code == "draft_invalid"
    assert "checked findings" in status.error.saved
    assert len(runs.findings()) == 3
    problems = runs.read("writer_problems")
    assert set(problems) >= {"Procedure", "Roles and standards", "For staff review"}
    assert len(problems["Procedure"]) == 2 and "missing [7]" in problems["Procedure"][0][0]


def test_a_block_failing_the_check_goes_back_to_the_writer_once_then_is_flagged(setup):
    researchers = {a["name"]: researcher_turns(a["name"]) for a in ANGLES}
    keep_number = Call("revise_blocks", {"blocks": []})
    draft, runs = run(setup, Models(lead_turns(), researchers,
                                    [writer_turn("The Program Auditor reviews 45 cases."), keep_number]))
    step = draft.sections[6].blocks[0]
    assert step.citations[0].check == "not_verified" and step.citations[0].reason == "number_not_in_quote"
    assert any(f.type == "number_not_in_quote" and f.block_id == "7.1" for f in draft.flags)
    assert runs.status().state == "ready"
    assert runs.status().citations_verified == 0
    writers = {w.name: w for w in runs.status().writers}
    assert writers["Procedure"].returned == 1  # sent back once, said on the status
    taken = runs.read("writer_problems")  # a writer sent back has its sections checked twice
    assert all(w.returned == max(0, len(taken.get(name, [])) - 1) for name, w in writers.items())


def test_thin_angles_are_flagged_and_status_records_counts(setup):
    researchers = {a["name"]: researcher_turns(a["name"]) for a in ANGLES}
    draft, runs = run(setup, Models(lead_turns(), researchers, [writer_turn()]))
    thin = [f for f in draft.flags if f.type == "thin_coverage"]
    assert len(thin) == 3
    status = runs.status()
    assert status.citations_checked == 2 and status.citations_verified == 2  # the step's, and section 3's listing of it
    assert status.citations_checked == sum(len(b.citations) for b in draft.blocks())
    assert any(a.text == "Checked 2 citations in the whole draft: every quote found word for word" for a in status.activity)
    usage = runs.read("usage")
    assert usage["tokens"]["total"] > 0 and set(usage["by_role"]) == {"lead", "researcher", "writer"}


def test_layered_store_combines_libraries_hides_sources_and_writes_only_to_the_top(tmp_path):
    from agents.overlay import LayeredFiles
    sections = load_fixture_sections()
    first, second = SourceStore(LocalFiles(tmp_path / "a")), SourceStore(LocalFiles(tmp_path / "b"))
    for section in sections:
        (second if section.source_id == "crm-synthetic" else first).put(section)
    first.rebuild_index()
    second.rebuild_index()
    top = LocalFiles(tmp_path / "top")
    store = SourceStore(LayeredFiles(top, [first.files, second.files], hidden=("ms-code-25-65",)))
    assert store.find_by_citation("34 CFR 361.47").ref == "34-cfr-361#361.47"
    assert store.find_by_citation("Program Evaluation OVR/OVRB Case Review Manual, CRM-2.1") is not None
    assert store.get("ms-code-25-65#25-65-9") is None
    assert store.find_by_citation("Mississippi Code § 25-65-9") is None
    refs = {key.split("/")[1] for key in store.files.keys("sections")}
    assert refs == {"34-cfr-361", "crm-synthetic", "ms-admin-code-32-21"}
    store.put(sections[0].model_copy(update={"source_id": "capture-x"}))
    assert list(top.keys("sections")) and not (tmp_path / "a" / "sections" / "capture-x").exists()


def test_the_command_line_runs_end_to_end_and_prints_time_tokens_and_result(tmp_path, monkeypatch, capsys):
    import agents.__main__ as cli
    from core.settings import ModelChoice
    researchers = {a["name"]: researcher_turns(a["name"]) for a in ANGLES}
    models = Models(lead_turns(), researchers, [writer_turn()])
    monkeypatch.setattr(cli, "choose_model", lambda requested: ModelChoice(model_id="scripted", label="Scripted", rank=9))
    monkeypatch.setattr(cli, "bedrock_factory", lambda model_id: models)
    monkeypatch.setattr(cli, "find_kb_id", lambda: None)
    library = Path(__file__).parent / "fixtures"
    code = cli.main(["Draft a procedure for routine case reviews.", "--library", str(library / "sections"),
                     "--out", str(tmp_path), "--run-id", "run-cli"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Result: ready" in out and "Time:" in out and "Tokens:" in out
    assert "2 of 2 citations verified" in out
    assert (tmp_path / "run-cli" / "draft.json").is_file()
    assert not (library / "index").exists()
    assert (tmp_path / "run-cli" / "store" / "index" / "citations.json").is_file()


def test_section_3_takes_the_check_results_of_the_citations_it_lists(setup):
    store, _ = setup
    store.put(store.get("34-cfr-361#361.47").model_copy(update={
        "source_id": "gao-yellow-book", "section_id": "8.132", "citation": "GAO Government Auditing Standards, ¶ 8.132",
        "heading": "Audit documentation", "text": "Auditors must prepare audit documentation in sufficient detail."}))
    store.rebuild_index()
    READS["Independence"] = ("gao-yellow-book#8.132", "Auditors must prepare audit documentation in sufficient detail.")
    try:
        researchers = {a["name"]: researcher_turns(a["name"]) for a in ANGLES}

        def cite_all(messages):
            prompt = prompt_text(messages)
            ids = sorted(set(re.findall(r"\bf-\d\d\b", prompt)))
            secs = [{"number": n, "blocks": []} for n in range(1, 13)]
            secs[6]["blocks"] = [{"block_id": "7.1", "kind": "step", "actor": "Program Auditor",
                                  "text": "The Program Auditor documents the review.", "basis": "cited",
                                  "finding_ids": ids}]
            return Call("submit_draft", {"title": "Routine case review", "sections": secs, "flags": []})

        draft, runs = run(setup, Models(lead_turns(), researchers, [cite_all]))
    finally:
        READS["Independence"] = ("34-cfr-361#361.41", "Processing referrals and applications")
    bullets = draft.sections[2].blocks
    assert any("¶ 8.132" in b.text for b in bullets)
    assert all(c.check == "verified" for b in bullets for c in b.citations)
    assert not [f for f in draft.flags if f.type == "number_not_in_quote"]


def test_the_default_model_is_the_best_one_that_answers(monkeypatch):
    from agents import models

    class Client:
        def converse(self, modelId, **kwargs):
            if "5-5" in modelId:
                raise RuntimeError("access denied")

    monkeypatch.setattr(models, "_answering", {})
    assert models.choose_model(None, Client()).model_id == "us.anthropic.claude-opus-4-6-v1"
    assert models.choose_model("us.anthropic.claude-sonnet-5-5", Client()) is None


def test_throttling_gets_more_tries_than_other_model_errors(setup):
    from strands.types.exceptions import ModelThrottledException
    throttled = [ModelThrottledException("slow down")] * 4
    draft, runs = run(setup, Models(throttled + lead_turns(),
                                    {a["name"]: researcher_turns(a["name"]) for a in ANGLES}, [writer_turn()]))
    assert draft is not None and runs.status().state == "ready"
    draft, runs = run(setup, Models([RuntimeError("down")] * 3 + lead_turns(), {}, []))
    assert draft is None and runs.status().error.code == "model_error"


def test_a_model_that_is_only_throttled_counts_as_answering(monkeypatch):
    from botocore.exceptions import ClientError
    from agents import models

    class Busy:
        def converse(self, modelId, **kwargs):
            raise ClientError({"Error": {"Code": "ThrottlingException", "Message": "Too many requests"}}, "Converse")

    monkeypatch.setattr(models, "_answering", {})
    assert models.answers("us.anthropic.claude-opus-4-6-v1", Busy()) is True


def test_a_used_up_daily_limit_fails_at_once_with_its_own_plain_message(setup):
    from strands.types.exceptions import ModelThrottledException
    limit = ModelThrottledException("Too many tokens per day, please wait before trying again.")
    models = Models([limit] + lead_turns(), {}, [])
    draft, runs = run(setup, models)
    error = runs.status().error
    assert draft is None and error.code == "model_limit"
    assert "daily limit" in error.message and "per day" not in error.message
    assert models.made["lead"].calls == 1


def test_services_found_unavailable_before_the_run_are_switched_off_and_shown(setup):
    from agents import pipeline as module
    store, runs = setup
    seen = {}
    original = module._stages

    def stages(request, kit, progress, lessons=None):
        seen["off"] = set(kit.run.switched_off)
        return None

    module._stages = stages
    try:
        pipeline.run_pipeline(RunRequest(run_id="run-1", request="Draft it"), store, runs, lambda r, l: None, "m",
                              notices=["Web search is not available."], switched_off=("web-search",))
    finally:
        module._stages = original
    assert seen["off"] == {"web-search"}
    assert [n.message for n in runs.status().notices] == ["Web search is not available."]


def test_sections_the_findings_point_to_get_one_follow_up_researcher(setup):
    pointer_quote = "did the individual receive written notice of the decision and its reasons? Authority: 34 CFR 361.43(b)"
    researchers = {a["name"]: researcher_turns(a["name"]) for a in ANGLES}
    researchers["Manual"] = [Call("read_section", {"citation_or_ref": "crm-synthetic#CRM-6.2"}),
                             Call("submit_findings", {"findings": [{"point": "The manual asks about notice of ineligibility.",
                                                                    "section_ref": "crm-synthetic#CRM-6.2",
                                                                    "quote": pointer_quote}]})]
    store, runs = setup
    from agents import trail
    researchers[trail.ANGLE_NAME] = [
        Call("read_section", {"citation_or_ref": "34 CFR 361.43"}),
        Call("submit_findings", {"findings": [{"point": "The unit decides an applicant is ineligible only after steps.",
                                               "section_ref": "34-cfr-361#361.43",
                                               "quote": "determines that an applicant is ineligible for vocational rehabilitation services"}]})]
    models = Models(lead_turns(), researchers, [writer_turn()])
    draft, runs = run(setup, models)
    status = runs.status()
    assert status.state == "ready"
    assert [r.angle for r in status.researchers][-1] == trail.ANGLE_NAME
    assert any(f.angle == trail.ANGLE_NAME and f.section_ref == "34-cfr-361#361.43" for f in runs.findings())


def test_a_failed_write_of_usage_or_trace_does_not_turn_a_ready_run_into_failed(setup):
    store, runs = setup
    original = runs.write

    def write(name, value):
        if name in ("usage", "trace"):
            raise OSError("the bucket refused the write")
        original(name, value)

    runs.write = write
    models = Models(lead_turns(), {a["name"]: researcher_turns(a["name"]) for a in ANGLES}, [writer_turn()])
    draft, runs = run(setup, models)
    assert draft is not None and runs.status().state == "ready"


def test_the_status_is_saved_at_least_every_heartbeat_while_a_stage_works(setup, monkeypatch):
    monkeypatch.setattr(pipeline, "HEARTBEAT_SECONDS", 0.2)
    store, runs = setup
    saves = []
    original = runs.save_status

    def save_status(status):
        saves.append((time.monotonic(), status.state))
        original(status)

    runs.save_status = save_status
    slow = {a["name"]: researcher_turns(a["name"], wait=1.2 if a["name"] == "Manual" else 0) for a in ANGLES}
    draft, runs = run(setup, Models(lead_turns(), slow, [writer_turn()]))
    researching = [t for t, state in saves if state == "researching"]
    assert max(b - a for a, b in zip(researching, researching[1:])) < 0.6
    assert saves[-1][1] == "ready"
    count = len(saves)
    time.sleep(0.5)
    assert len(saves) == count


def test_a_researcher_stuck_past_its_limit_is_left_behind_and_the_run_goes_on(setup, monkeypatch):
    monkeypatch.setattr(pipeline, "STUCK_AFTER_SECONDS", 0.5)
    from agents import researcher as researcher_module
    real = researcher_module.run_researcher
    release = threading.Event()

    def stuck(angle, kit, **kwargs):
        if angle.name == "Manual":
            release.wait(5)
        return real(angle, kit, **kwargs)

    monkeypatch.setattr(pipeline, "run_researcher", stuck)
    models = Models(lead_turns(), {a["name"]: researcher_turns(a["name"]) for a in ANGLES}, [writer_turn()])
    started = time.monotonic()
    draft, runs = run(setup, models)
    release.set()
    assert draft is not None and time.monotonic() - started < 4
    manual = next(r for r in runs.status().researchers if r.angle == "Manual")
    assert manual.state == "failed"


def test_staff_are_told_when_search_by_meaning_failed_and_keywords_were_used(setup):
    from core.search import FallbackSearcher, KeywordSearcher

    class Broken:
        def search(self, *args, **kwargs):
            raise ConnectionError("down")

    store, runs = setup
    searcher = FallbackSearcher(Broken(), lambda: KeywordSearcher.from_store(store))
    researchers = {a["name"]: researcher_turns(a["name"]) for a in ANGLES}
    researchers["Manual"] = [Call("search_library", {"query": "eligibility"})] + researchers["Manual"]
    models = Models(lead_turns(), researchers, [writer_turn()])
    request = RunRequest(run_id="run-1", request="Draft a procedure for routine case reviews.")
    pipeline.run_pipeline(request, store, runs, models, "test-model", searcher)
    assert any("by meaning" in n.message for n in runs.status().notices)


def test_a_researcher_whose_model_gives_no_answer_is_tried_once_more_before_it_is_given_up(setup):
    class Recovering(Models):
        """The Manual researcher's model fails every call the first time it is made and works the second."""
        made_manual = 0

        def __call__(self, role, label):
            if label == "Manual":
                self.made_manual += 1
                if self.made_manual == 1:
                    return ScriptedModel([RuntimeError("no credentials")] * 3)
            return super().__call__(role, label)

    models = Recovering(lead_turns(), {a["name"]: researcher_turns(a["name"]) for a in ANGLES}, [writer_turn()])
    draft, runs = run(setup, models)
    status = runs.status()
    assert models.made_manual == 2 and draft is not None
    assert [r.state for r in status.researchers] == ["done"] * 3 and len(runs.findings()) == 3
    assert not any("stopped" in n.message for n in status.notices)


def test_the_run_goes_through_the_live_stages_and_shows_each_group_of_sections_as_it_passes(setup):
    store, runs = setup
    order = []
    original = runs.write

    def write(name, value):
        if name == "partial":
            order.append([s["number"] for s in value["sections"]])
        original(name, value)

    runs.write = write
    models = Models(lead_turns(), {a["name"]: researcher_turns(a["name"]) for a in ANGLES}, [writer_turn()])
    draft, runs = run(setup, models)
    status = runs.status()
    assert draft is not None and status.state == "ready"
    assert len(order) == 6 and order[-1] == list(range(1, 13))  # five groups of sections, then 3 and 12
    assert all(3 not in shown and 12 not in shown for shown in order[:-1])
    assert all(shown == sorted(shown) for shown in order)
    assert status.sections_ready[-2:] == [3, 12] and sorted(status.sections_ready) == list(range(1, 13))
    assert status.activity[0].text == "Received the request: \u201cDraft a procedure for routine case reviews.\u201d"
    kinds = [a.kind for a in status.activity[1:]]
    assert kinds.index("search") < kinds.index("plan") < kinds.index("read") < kinds.index("finding") < kinds.index("wrote")
    assert kinds.count("wrote") == 5 and kinds[-1] == "checked"
    assert [(s.source_id, s.read, s.found) for s in status.sources][0][1] != []
    assert all(set(s.found) <= set(s.read) and s.section_count >= len(s.read) for s in status.sources)
    assert {s.source_id for s in status.sources} == {a.source_id for a in status.activity if a.kind in ("read", "finding")}
    assert [(st.name, st.state) for st in status.stages] == [(n, "done") for n in ("search", "plan", "read", "write", "check")]
    assert [st.detail for st in status.stages] == ["12 searches", "3 lines of research", "3 researchers", "6 writers",
                                                   "2 citations checked"]
    times = [(st.started, st.ended) for st in status.stages]
    assert all(a and b and a <= b for a, b in times) and [a for a, _ in times] == sorted(a for a, _ in times)
    assert [(w.name, w.sections, w.state) for w in status.writers] == [
        ("Title, purpose and review types", [1, 2, 6], "done"), ("Roles and standards", [4, 5], "done"),
        ("Procedure", [7], "done"), ("Escalation and reporting", [8, 9], "done"),
        ("Training and records", [10, 11], "done"), ("For staff review", [12], "done")]
    assert [w.citations for w in status.writers] == [0, 0, 1, 0, 0, 0] and all(w.started and w.ended for w in status.writers)
    assert all(r.started and r.ended and r.started <= r.ended for r in status.researchers)
    seen = [snap["status"] for snap in runs.read("timeline")["snapshots"]]
    writer_states = {w["state"] for snap in seen for w in snap.get("writers", [])}
    assert {"waiting", "done"} <= writer_states  # the timeline holds the map as it grew, for a replay
    assert any(st["state"] == "working" for snap in seen for st in snap.get("stages", []))
    usage = runs.read("usage")
    assert list(usage["stages"]) == ["searched", "planned", "read", "researched", "written", "checked"]
    assert runs.read("research")[0]["findings"] == 1


PARAPHRASE = "the agency has to keep a services record for every applicant"


def test_the_quote_totals_agree_with_every_row_the_saved_findings_and_what_code_refused(setup):
    researchers = {a["name"]: researcher_turns(a["name"]) for a in ANGLES}
    ref, quote = READS["Case records"]
    researchers["Case records"] = [Call("read_section", {"citation_or_ref": ref}),
                                   Call("submit_findings", {"findings": [
                                       {"point": "A paraphrase.", "section_ref": ref, "quote": PARAPHRASE},
                                       {"point": "Point for Case records.", "section_ref": ref, "quote": quote}]})]
    draft, runs = run(setup, Models(lead_turns(), researchers, [writer_turn()]))
    status = runs.status()
    assert draft is not None and status.state == "ready"
    notes = runs.read("research")
    assert status.quotes_found == sum(r.findings for r in status.researchers) == len(runs.findings()) == 3
    assert status.quotes_refused == sum(r.refused for r in status.researchers) == sum(len(n["rejected"]) for n in notes) == 1
    assert [r.refused for r in status.researchers if r.angle == "Case records"] == [1]
    for row in status.researchers:
        assert row.sections_read == len(row.read_refs) and len(set(row.read_refs)) == len(row.read_refs)
        assert set(row.found_refs) == {f.section_ref for f in runs.findings() if f.angle == row.angle}
    assert "34-cfr-361#361.47" in next(r for r in status.researchers if r.angle == "Case records").read_refs
    timeline = runs.read("timeline")
    totals = [snap["status"]["quotes_found"] for snap in timeline["snapshots"] if "quotes_found" in snap["status"]]
    assert totals[0] == 0 and totals[-1] == 3 and totals == sorted(totals)
    assert sum(a["kind"] == "finding" for a in timeline["activity"]) == status.quotes_found  # one event a quote found
    hits = status.search_hits
    assert hits and len(hits) == len(set(hits)) and all("#" in ref for ref in hits)
    named = {a.section_ref for a in status.activity if a.kind == "search" and a.section_ref}
    assert named and named <= set(hits)  # the best hit each search named, and the rest it reached
    first = timeline["snapshots"][0]["status"]
    assert first["search_hits"] is None and first["review"] is None  # nothing searched or checked yet
    assert status.review is not None and status.review.editor == "off" and status.review.parts is None
    assert all(isinstance(w.returned, int) for w in status.writers)


def test_the_last_check_reports_parts_read_and_the_editor_then_what_it_changed(setup):
    from core.runs import Setup
    store, runs = setup
    researchers = {a["name"]: researcher_turns(a["name"]) for a in ANGLES}
    researchers["editor"] = [Wait(1.6), Call("submit_edits", {})]       # the editor's seat reads the whole draft
    researchers["claims 1"] = [Call("submit_checks", {"problems": []})]  # the claim check's one batch of parts
    request = RunRequest(run_id="run-1", request="Draft a procedure for routine case reviews.",
                         setup=Setup(editor=True, claim_check=True))
    draft = pipeline.run_pipeline(request, store, runs, Models(lead_turns(), researchers, [writer_turn()]), "test-model")
    status = runs.status()
    assert draft is not None and status.state == "ready"
    review = status.review
    assert review.parts == 1 and review.parts_checked == 1 and review.editor == "done"
    assert (review.parts_taken_out, review.citations_taken_off, review.items_dropped) == (0, 0, 0)
    raised = runs.read("read_through")["raised"]
    assert review.items_raised == len(raised) + len(runs.read("claims").get("items", []))
    seen = [snap["status"]["review"] for snap in runs.read("timeline")["snapshots"] if snap["status"].get("review")]
    assert seen[0]["editor"] == "reading" and seen[0]["parts_taken_out"] is None  # while the editor still read
    assert any(r["parts_checked"] == 1 and r["editor"] == "reading" for r in seen)  # the claim check came back first
    assert seen[-1]["editor"] == "done" and seen[-1]["items_raised"] == review.items_raised


def test_a_draft_that_stops_after_sections_were_shown_says_they_are_kept(setup, monkeypatch):
    def broken(draft, kit, tally=None):
        raise RuntimeError("something unexpected")

    monkeypatch.setattr(pipeline, "_said_once", broken)
    draft, runs = run(setup, Models(lead_turns(), {a["name"]: researcher_turns(a["name"]) for a in ANGLES},
                                    [writer_turn()]))
    status = runs.status()
    assert draft is None and status.state == "failed" and status.error.code == "unexpected"
    shown = sorted(status.sections_ready)
    assert shown == [1, 2, 4, 5, 6, 7, 8, 9, 10, 11]
    assert [s["number"] for s in runs.read("partial")["sections"]] == shown
    assert status.error.saved == ("Saved: the research plan and the checked findings. Sections 1, 2, 4, 5, 6, 7, 8, 9, "
                                  "10 and 11 were written and checked before the draft stopped, and can still be opened.")
