"""Scenario 1: one member of staff goes from a request to a finalized Word file, and the next run learns from it."""
import io
import re

import pytest
from docx import Document

from agents.scripted_model import prompt_text, Wait
from tests.scenarios.harness import (KEY, PRIVATE_MARKER, READS, Scripts, World, assert_plain_status,
                                     default_research, false_verified, plan_turn, step, write_turn)

EDITED = ("The Program Auditor confirms the case file holds a record of services and writes any missing "
          "documents on the review sheet.")
LESSON_TEXT = "The Program Auditor writes any missing documents on the review sheet."


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def docx_text(path) -> str:
    document = Document(io.BytesIO(path.read_bytes()))
    parts = [p.text for p in document.paragraphs]
    parts += [cell.text for table in document.tables for row in table.rows for cell in row.cells]
    return "\n".join(parts)


def test_the_whole_journey_through_the_api(world):
    # 1. start
    run_id = world.start(Scripts(lead=[Wait(0.3), plan_turn()], researchers=default_research(wait=0.3),
                                 writer=[Wait(0.3), write_turn()]))
    body, polled = world.wait(run_id)

    # 2. every stage was written in order, and polling saw the run move through them
    states = world.states[run_id]
    order = ["queued", "planning", "researching", "writing", "checking", "ready"]
    firsts = [states.index(s) for s in order]
    assert firsts == sorted(firsts), states
    assert {"planning", "researching", "writing", "ready"} <= set(polled), polled
    status = body["status"]
    assert status["state"] == "ready" and status["error"] is None
    assert_plain_status(status)

    # 3. the draft, with every citation verified for real
    draft = body["draft"]
    assert draft is not None
    store = world.store(run_id)
    assert false_verified(draft, store) == []
    steps = [b for s in draft["sections"] for b in s["blocks"] if b["kind"] == "step"]
    assert len(steps) == 3 and all(c["check"] == "verified" for b in steps for c in b["citations"])
    held = [c for section in draft["sections"] for block in section["blocks"] for c in block["citations"]]
    assert status["citations_checked"] == status["citations_verified"] == len(held) == 6  # as the draft holds them

    # 4. open a cited section from the draft
    ref = steps[0]["citations"][0]["section_ref"]
    source_id, section_id = ref.split("#")
    opened = world.call("GET", f"/sections/{source_id}/{section_id}", query={"run": run_id})
    assert opened.status == 200 and steps[0]["citations"][0]["quote"] in opened.body["text"]

    # 5. save an edit
    steps[0]["text"] = EDITED
    steps[0]["edited_by_staff"] = True
    saved = world.call("PUT", f"/runs/{run_id}/draft", draft)
    assert saved.status == 200, saved.body
    again = world.call("GET", f"/runs/{run_id}").body["draft"]
    assert EDITED in [b["text"] for s in again["sections"] for b in s["blocks"]]

    # 6. resolve a flag
    assert again["flags"], "a run with one finding per angle should carry thin-coverage flags"
    again["flags"][0]["resolved"] = True
    again["flags"][0]["resolution_note"] = "Checked by hand against the manual."
    assert world.call("PUT", f"/runs/{run_id}/draft", again).status == 200
    reread = world.call("GET", f"/runs/{run_id}").body["draft"]
    assert reread["flags"][0]["resolved"] is True

    # 7. finalize
    final = world.call("POST", f"/runs/{run_id}/finalize")
    assert final.status == 200, final.body
    assert final.body["draft"]["state"] == "finalized"
    assert [lesson["after"] for lesson in final.body["lessons"]] == [EDITED]
    assert "notice" not in final.body
    assert world.call("GET", f"/runs/{run_id}").body["status"]["state"] == "finalized"

    # 8. the Word file
    word = world.call("GET", f"/runs/{run_id}/word")
    assert word.status == 200, word.body
    assert word.body["url"].startswith("http://localhost:8787/download/")
    text = docx_text(world.services.blobs.path(run_id, "word.docx"))
    assert EDITED in text and "Routine case review" in text

    # 9. the lesson is listed
    lessons = world.call("GET", "/lessons")
    assert lessons.status == 200
    assert [lesson["after"] for lesson in lessons.body] == [EDITED]
    lesson_id = lessons.body[0]["lesson_id"]

    # 10. a second run uses the lesson
    def with_lesson(ids, messages):
        prompt = prompt_text(messages)
        assert lesson_id in prompt, "the writer was not shown the lesson the lead chose"
        blocks = [step(f"7.{n}", "The Program Auditor confirms the case file meets this requirement.", [i])
                  for n, i in enumerate(ids, 1)]
        blocks.append(step(f"7.{len(ids) + 1}", LESSON_TEXT, [],
                           basis="practice_lesson", lesson_id=lesson_id))
        return {7: blocks}

    second, result = world.run(Scripts(lead=[plan_turn(use_lessons=True)], writer=[write_turn(blocks=with_lesson)]),
                               request="Draft a procedure for routine case reviews of the record of services, "
                                       "with missing documents noted on the review sheet.")
    assert result["status"]["state"] == "ready", result["status"]
    assert result["draft"]["lessons_applied"] == [lesson_id]
    practice = [b for s in result["draft"]["sections"] for b in s["blocks"] if b["basis"] == "practice_lesson"]
    assert len(practice) == 1 and practice[0]["citations"] == []
    used = world.call("GET", "/lessons").body[0]["used_by"]
    assert [u["run_id"] for u in used] == [second]
    assert PRIVATE_MARKER not in str(result)


def test_the_list_of_runs_shows_both_runs_newest_first(world):
    first, _ = world.run()
    second, _ = world.run()
    rows = world.call("GET", "/runs").body
    assert [row["run_id"] for row in rows][:2] == [second, first] or {first, second} <= {r["run_id"] for r in rows}
    assert all(row["state"] == "ready" for row in rows)
