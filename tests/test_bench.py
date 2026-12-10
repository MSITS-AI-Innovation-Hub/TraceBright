"""The parts of the bench that are code: reading a recipe, picking arms, shuffling, checking a reader's answer,
totals. No model is called and every draft is made up."""
import json

import pytest

from eval import bench
from tests.conftest import make_draft


def saved(root, name, label, title="Routine case review"):
    folder = root / name
    folder.mkdir(parents=True)
    draft = make_draft(run_id=name.split("-run-")[-1])
    draft.title = title
    (folder / "draft.json").write_text(draft.model_dump_json())
    (folder / "wall.json").write_text(json.dumps({"label": label, "first_section": 50}))
    return folder


def test_a_recipe_is_a_file_an_inline_list_a_name_or_a_mode_and_anything_else_is_refused(tmp_path):
    file = tmp_path / "recipe.json"
    file.write_text(json.dumps({"writers": 4, "editor": True}))
    assert bench.read_recipe(str(file)) == ({"writers": 4, "editor": True}, None)
    assert bench.read_recipe("writers=4,editor=on,writer_effort=low") == ({"writers": 4, "editor": True, "writer_effort": "low"}, None)
    assert bench.read_recipe("haiku-quick") == ("haiku-quick", None) and bench.read_recipe("mode:professional") == (None, "professional")
    assert bench.read_recipe("mode:balanced") == (None, "balanced")  # an older id: the app maps it
    assert bench.read_recipe(None) == (None, None)
    for bad in ("mode:fastest", "no-such-recipe", str(tmp_path / "missing.json"), "speed=high"):
        with pytest.raises(SystemExit):
            bench.read_recipe(bad)
    (tmp_path / "list.json").write_text("[1, 2]")
    with pytest.raises(SystemExit):
        bench.read_recipe(str(tmp_path / "list.json"))
    assert bench.uses_outside("haiku-quick") and bench.uses_outside({"writer": "anthropic/claude-haiku-5.5"})
    assert not bench.uses_outside({"writers": 4}) and not bench.uses_outside(None)


def test_an_arm_is_the_drafts_saved_with_its_label_for_the_requests_asked_or_the_folders_named(tmp_path):
    a = saved(tmp_path, "run1-run-1", "old")
    saved(tmp_path, "run2-run-2", "old")
    saved(tmp_path, "run1-run-3", "new")
    saved(tmp_path, "dds-run-4", "old")
    assert [f.name for f in bench.folders_of("old", ["run1", "run2"], tmp_path)] == ["run1-run-1", "run2-run-2"]
    assert bench.folders_of("old", ["run1"], tmp_path) == [a] and bench.folders_of("none", ["run1"], tmp_path) == []
    assert [f.name for f in bench.folders_of("picked=run1-run-3, run1-run-1", ["run2"], tmp_path)] == ["run1-run-3", "run1-run-1"]
    assert bench.arm_name("picked=run1-run-3") == "picked" and bench.arm_name("old") == "old"


def test_a_reader_is_given_one_draft_with_nothing_that_names_its_arm(tmp_path):
    folder = saved(tmp_path, "run1-run-alpha1", "alpha", title="Procedure number 1")
    text = bench.reader_text("Please draft a procedure.", folder)
    assert "=== REQUEST ===\nPlease draft a procedure." in text and text.count("=== THE DRAFT ===") == 1
    for word in ("alpha", "run1-run-", "claude", "haiku", "opus"):
        assert word not in text.lower(), word
    assert bench.request_of(folder, {"runs": {"run1": {"request": "From the key."}}}) == "From the key."
    board = saved(tmp_path, "some-procedure-run-9", "alpha")
    (board / "request.json").write_text(json.dumps({"request": "From the run."}))
    assert bench.request_of(board, {"runs": {}}) == "From the run."


def row(**more):
    return {"complete": 7, "grounded": 6, "usable": 6, "open_items": 7, "wrong_officer": 0, "wrong_scope": 2, "law_as_practice": 0,
            "padding": 3, "noisy_open_items": 1, "why": "Sound.", "faults": ["part 9: repeats part 7"], **more}


def test_a_readers_answer_is_checked_before_it_counts():
    good = json.dumps(row())
    assert bench.parse_reading("Here it is:\n```json\n" + good + "\n```")["padding"] == 3
    for bad, why in ((json.dumps(row(usable=11)), "usable must be a number from 1 to 10"),
                     (json.dumps(row(padding=-1)), "padding must be a count"),
                     (json.dumps(row(grounded="high")), "grounded must be a number"),
                     (json.dumps({k: v for k, v in row().items() if k != "complete"}), "complete must be a number"),
                     ("I cannot score this.", "no JSON object"), ('{"complete": 1,, }', "does not parse")):
        with pytest.raises(ValueError, match=why):
            bench.parse_reading(bad)


def test_a_reader_that_answers_badly_is_asked_once_more_and_then_reported_not_dropped(tmp_path):
    folder = saved(tmp_path, "run1-run-a", "alpha")
    asked = []

    def second_time_right(prompt, again=None):
        asked.append(again)
        return ("not json" if again is None else json.dumps(row())), {"inputTokens": 100, "outputTokens": 10}

    reading = bench.read_blind("Draft it.", folder, second_time_right)
    assert reading["failed"] is None and reading["scores"]["usable"] == 6 and reading["usage"] == {"inputTokens": 200, "outputTokens": 20}
    assert asked == [None, "no JSON object in the answer"]
    never = bench.read_blind("Draft it.", folder, lambda prompt, again=None: ("still not json", {"inputTokens": 5, "outputTokens": 1}))
    assert never["scores"] is None and never["failed"] == "no JSON object in the answer" and never["usage"]["inputTokens"] == 10


def test_totals_are_means_by_arm_and_ranks_come_from_the_scores_within_each_request(tmp_path):
    a1, a2, b1, b2 = (tmp_path / name for name in ("run1-run-a", "run2-run-a", "run1-run-b", "run2-run-b"))
    used = {"inputTokens": 1, "outputTokens": 1}
    readings = [("alpha", a1, {"scores": row(usable=9, padding=1), "usage": used}), ("alpha", a1, {"scores": row(usable=7, padding=3), "usage": used}),
                ("beta", b1, {"scores": row(usable=4, padding=6), "usage": used}),
                ("alpha", a2, {"scores": row(usable=5), "usage": used}), ("beta", b2, {"scores": row(usable=8), "usage": used}),
                ("beta", b2, {"scores": None, "failed": "no JSON object", "usage": used})]
    total = bench.totals(readings)
    assert total["alpha"]["readings"] == 3 and total["alpha"]["usable"] == 7 and total["alpha"]["padding"] == 2.3
    assert total["beta"]["readings"] == 2 and total["beta"]["usable"] == 6  # the failed reading adds nothing
    assert total["alpha"]["rank"] == 1.5 and total["beta"]["rank"] == 1.5  # each wins one request
    counted = {arm: {"drafts": 2, "coverage": "96% to 96%", "citations_failed": 0, "open_items": 12, "parts": 60, "seconds": 110.5,
                     "first_section": 55, "cost": 0.08} for arm in ("alpha", "beta", "gamma")}
    text = bench.table(total, counted, {"alpha": {"defects": 2.5, "told_twice": 1, "words": 1900}})
    first = text.splitlines()[0]
    assert first.index("code: defects") < first.index("Readings") < first.index("mean rank")  # what code counted comes first
    assert "| alpha | 2 | 2.5 | 1 |" in text and "| 1900 | 3 | 7 | 6 | 7 | 7 |" in text
    assert "| gamma | 2 | - |" in text  # an arm with nothing counted or read still shows what was measured
    assert bench.reader_cost([("a", a1, {"usage": {"inputTokens": 1_000_000, "outputTokens": 100_000}})], bench.READER_MODEL) == 7.5


def test_defects_are_counted_by_code_from_a_saved_draft(tmp_path):
    from core.draft import Block, Citation, Flag
    from eval import defects
    quote = "must maintain for each applicant and eligible individual a record of services"
    cite = Citation(section_ref="34-cfr-361#361.47", quote=quote, label="34 CFR 361.47", check="verified")
    chain = ("The Program Auditor creates the Review Summary, the Director of Program Evaluation reviews it, and the summary goes "
             "to the district manager and the regional manager with the accuracy percentage of each case.")
    draft = make_draft(run_id="d1")
    for section in draft.sections:
        section.blocks = []
    draft.sections[6].blocks = [Block(block_id="7.1", kind="step", actor="Program Auditor", basis="none_identified",
                                      text="The Program Auditor e-mails the Review Summary to the manager."),
                                Block(block_id="7.2", kind="step", actor="Program Auditor", basis="none_identified",
                                      text="The Program Auditor creates the Review Summary."),
                                Block(block_id="7.p9", kind="paragraph", basis="cited", text=chain, citations=[cite])]
    draft.sections[8].blocks = [Block(block_id="9.p1", kind="paragraph", basis="cited", text="Reporting: " + chain, citations=[cite]),
                                Block(block_id="9.p2", kind="paragraph", basis="none_identified",
                                      text="The law sets no deadline for the unit's written response.")]
    draft.flags = [Flag(flag_id="flag-1", type="open_question", text="Who receives the final report, and by when?", raised_by="writer"),
                   Flag(flag_id="flag-2", type="open_question", text="Who receives the final report, and by when is it due?", raised_by="writer")]
    folder = tmp_path / "run1-run-d1"
    folder.mkdir()
    (folder / "draft.json").write_text(draft.model_dump_json())
    counts = defects.count(folder)
    assert counts["parts"] == 5 and counts["open_items"] == 2 and counts["told_twice"] == 2 and counts["duplicate_items"] == 1
    assert counts["out_of_order"] == 1 and counts["nothing_exists"] == 1 and counts["failed_quotes"] == 0
    assert defects.total(counts) == 5 and "one_source_runs" not in counts  # that count needs the library


def test_the_reader_prompt_holds_the_rubric_and_no_agency_text():
    prompt = bench.PROMPT.read_text()
    for name in (*bench.SCORES, *bench.FAULTS):
        assert f"`{name}`" in prompt and f'"{name}"' in prompt
    assert "on its own" in prompt and "A long draft is not a better draft" in prompt and len(prompt) < 6000


def test_aws_drafts_switch_aws_models_on_and_put_the_setting_back(monkeypatch):
    from eval import run_samples
    calls, started = [], []
    setting = {"allowed": True, "on": True}

    def call(method, path, body=None):
        calls.append((method, body))
        if method == "PUT":
            setting["on"] = body["outside_models"]
        return {"outside_models": dict(setting)}

    def run_once(sample, model, notes, recipe, label, mode):
        started.append((sample, mode, setting["on"]))
        return sample

    monkeypatch.setattr(run_samples, "call", call)
    monkeypatch.setattr(run_samples, "run_once", run_once)
    assert bench.start_drafts(None, "professional", "ap1", ["run1", "run2"], 1, aws=True) == ["run1", "run2"]
    assert sorted(started) == [("run1", "professional", False), ("run2", "professional", False)]
    assert setting["on"] is True and [body for method, body in calls if method == "PUT"] == [
        {"outside_models": False}, {"outside_models": True}]
    with pytest.raises(SystemExit):
        bench.start_drafts("haiku-quick", None, "x", ["run1"], 1, aws=True)
