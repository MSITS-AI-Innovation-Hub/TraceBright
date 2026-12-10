"""The sample runner's setups, labels and the table that compares them. Made-up numbers only."""
import pytest

from eval import run_samples

SONNET45 = "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
OPUS45 = "us.anthropic.claude-opus-4-5-20251101-v1:0"
HAIKU = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
KEYS = {"main_flags": ["sample_size", "part10_vs_part21", "iia_outdated"]}


def test_a_setup_is_read_from_short_names_and_a_wrong_part_is_refused_plainly():
    assert run_samples.parse_setup("lead=opus-4-5,researcher=haiku-4-5,writer=sonnet-4-5,sections=8,parts=5,writers=4") == {
        "lead": OPUS45, "researcher": HAIKU, "writer": SONNET45, "researcher_sections": 8, "researcher_parts": 5, "writers": 4}
    assert run_samples.parse_setup("researcher=" + HAIKU + ", sections=0") == {"researcher": HAIKU, "researcher_sections": 0}
    assert run_samples.parse_setup(None) is None
    for bad in ("writer=gpt-9", "speed=fast", "sections=many", "writer=claude"):
        with pytest.raises(SystemExit):
            run_samples.parse_setup(bad)


def role(model, cost, **more):
    return {"cost_usd": cost, "models": {model: {"cost_usd": cost, "counted": 1000, **more}}}


def result(folder, label, by_role, asked, cost, included=22, state="ready"):
    return {"folder": folder, "label": label, "state": state, "cost": cost, "by_role": by_role, "asked": asked,
            "seconds": 90.0, "wall_seconds": 92.5, "counted": {HAIKU: 150000, OPUS45: 90000}, "output": 24000,
            "coverage": {"included": included, "cited": included - 1, "total": 23, "share": included / 23, "missed": ["IIA Standard 1110"]},
            "flags": {"sample_size": True, "part10_vs_part21": True, "iia_outdated": included > 20},
            "citations": 150, "citations_failed": 2, "open_items": 21, "no_source": 6, "parts": 70, "error": None}


def test_the_comparison_shows_a_row_a_draft_a_line_a_label_and_marks_a_role_that_ran_on_another_model():
    asked = {"lead": HAIKU, "researcher": HAIKU, "writer": OPUS45}
    as_asked = {"lead": role(HAIKU, 0.03), "researcher": role(HAIKU, 0.16), "writer": role(OPUS45, 0.42)}
    moved = {"lead": role(HAIKU, 0.03), "researcher": role(HAIKU, 0.16),
             "writer": {"cost_usd": 0.5, "models": {OPUS45: {"cost_usd": 0.2}, SONNET45: {"cost_usd": 0.3}}}}
    rows = [result("run1-a", "quality-a", as_asked, asked, 0.61), result("run2-b", "quality-a", moved, asked, 0.69, included=20),
            result("run1-c", "low-cost", as_asked, asked, 0.40)]
    text = run_samples.setup_table(rows, KEYS)
    first, second = [line for line in text.splitlines() if line.startswith("| quality-a | run")]
    assert "lead haiku-4-5; researcher haiku-4-5; writer opus-4-5 |" in first and "| ready |" in first
    assert "| 0.61 | 0.03 / 0.16 / 0.42 | 92.5 | 22/23 = 96% (21) | 3/3 | 150 (2) | 21 | 6 / 70 | 24,000 |" in first
    assert "haiku-4-5 150,000; opus-4-5 90,000" in first
    assert "| ready ! |" in second and "writer opus-4-5 + sonnet-4-5 ! asked opus-4-5" in second and "| 2/3 |" in second
    summary = next(line for line in text.splitlines() if line.startswith("| quality-a | 2 |"))
    assert "| quality-a | 2 | 2 | 1 | 0.65 (0.61 to 0.69) | 0.03 / 0.16 / 0.46 | 92.5 | 87%, 91% | 20 | 2/3 | 4 | 21 | 6 |" in summary
    assert "| 24,000 | haiku-4-5 150,000; opus-4-5 90,000 |" in summary
    assert "| low-cost | 1 | 1 | 1 | 0.40 (0.40 to 0.40) |" in text
    assert "A role did not run only on the model asked for it (marked !): run2-b." in text
    assert "- run2-b: missed IIA Standard 1110; graded flags not raised: iia_outdated" in text


def test_a_failed_draft_still_gets_a_row():
    failed = {"folder": "run1-x", "label": "quality-a", "state": "failed", "cost": 0.1, "by_role": {}, "asked": {},
              "seconds": 12.0, "wall_seconds": None, "counted": {}, "output": 0, "error": "No model answered."}
    text = run_samples.setup_table([failed], KEYS)
    assert "| quality-a | run1-x | failed |" in text and "- run1-x: No model answered." in text
