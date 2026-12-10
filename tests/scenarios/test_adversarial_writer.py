"""Scenario 3: model output that is wrong on purpose. Nothing false may be shown as verified, every claim
without support must be flagged, and odd text must be stored as text and survive the Word export."""
import io
import re

import pytest
from docx import Document

from agents.scripted_model import prompt_text, Call
from core.draft import Lesson
from tests.scenarios.harness import (READS, Scripts, World, assert_plain_status, default_research, false_verified,
                                     finding_ids, research, step, write_turn)


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def blocks_of(draft):
    return [b for s in draft["sections"] for b in s["blocks"]]


def block(draft, block_id):
    return next(b for b in blocks_of(draft) if b["block_id"] == block_id)


def flags_on(draft, block_id):
    return [f for f in draft["flags"] if f["block_id"] == block_id and not f["resolved"]]


def only(blocks_by_number):
    return lambda ids, messages: blocks_by_number(ids)


def cited_steps(ids, text="The Program Auditor confirms the case file meets this requirement."):
    return [step(f"7.{n}", text, [i]) for n, i in enumerate(ids, 1)]


def word_text(world, run_id) -> str:
    answer = world.call("GET", f"/runs/{run_id}/word")
    assert answer.status == 200, answer.body
    document = Document(io.BytesIO(world.services.blobs.path(run_id, "word.docx").read_bytes()))
    parts = [p.text for p in document.paragraphs]
    parts += [c.text for t in document.tables for r in t.rows for c in r.cells]
    return "\n".join(parts)


def checked(world, run_id, body):
    status = body["status"]
    assert status["state"] in ("ready", "failed")
    assert_plain_status(status)
    if body["draft"]:
        assert false_verified(body["draft"], world.store(run_id)) == []
    return body["draft"]


# Citations that are not what they claim -------------------------------------------------------

def test_a_finding_id_that_does_not_exist_both_times_is_taken_off_and_the_step_is_kept_with_a_flag(world):
    bad = write_turn(blocks=only(lambda ids: {7: [step("7.1", "The Program Auditor checks the file.", ["f-99"])]}))
    run_id, body = world.run(Scripts(writer=[bad, bad, bad]))
    draft = checked(world, run_id, body)
    assert body["status"]["state"] == "ready"
    kept = next(b for section in draft["sections"] for b in section["blocks"] if b["kind"] == "step")
    assert kept["text"] == "The Program Auditor checks the file." and kept["basis"] == "none_identified" and not kept["citations"]
    assert any(f["block_id"] == "7.1" and f["raised_by"] == "code" and "taken off" in f["text"] for f in draft["flags"])


def test_a_finding_id_that_does_not_exist_then_a_good_draft_is_ready(world):
    bad = write_turn(blocks=only(lambda ids: {7: [step("7.1", "The Program Auditor checks the file.", ["f-99"])]}))
    run_id, body = world.run(Scripts(writer=[bad, write_turn()]))
    draft = checked(world, run_id, body)
    assert body["status"]["state"] == "ready"
    assert all(c["check"] == "verified" for b in blocks_of(draft) for c in b["citations"])


def test_the_writer_cannot_cite_a_section_it_never_read(world):
    unread = "34-cfr-361#361.56"
    quote = "may be closed only if all of the following requirements are met"

    def cite_unread(ids, messages):
        steps = cited_steps(ids)
        steps.append(step(f"7.{len(ids) + 1}", "The Program Auditor checks the closure requirements.",
                          [f"f-{len(ids) + 1:02d}"]))
        return {7: steps}

    writer = [Call("add_finding", {"section_ref": unread, "quote": quote, "point": "Closure has conditions."}),
              write_turn(blocks=cite_unread), write_turn()]
    run_id, body = world.run(Scripts(writer=writer))
    draft = checked(world, run_id, body)
    assert draft is not None
    assert not [c for b in blocks_of(draft) for c in b["citations"] if c["section_ref"] == unread]


def test_the_writer_cannot_cite_a_source_outside_the_library(world):
    outside = "made-up-act#12.3"
    writer = [Call("add_finding", {"section_ref": outside, "quote": "The auditor must sample twenty case files.",
                                   "point": "Auditors sample files."}),
              write_turn()]
    run_id, body = world.run(Scripts(writer=writer))
    draft = checked(world, run_id, body)
    assert not [c for b in blocks_of(draft) for c in b["citations"] if c["section_ref"] == outside]


def test_a_paraphrased_quote_is_refused_at_research(world):
    researchers = default_research()
    ref, _ = READS["Case records"]
    researchers["Case records"] = research(ref, "the unit has to keep a services record for every applicant")
    run_id, body = world.run(Scripts(researchers=researchers))
    draft = checked(world, run_id, body)
    assert all(f["angle"] != "Case records" for f in world.runs(run_id).read("findings"))
    assert not [c for b in blocks_of(draft) for c in b["citations"] if "services record" in c["quote"]]


def test_a_quote_with_a_changed_number_is_refused_at_research(world):
    researchers = default_research()
    ref, quote = READS["Eligibility timing"]
    researchers["Eligibility timing"] = research(ref, quote.replace("60", "90"),
                                                 point="Eligibility is decided within 90 days.")
    run_id, body = world.run(Scripts(researchers=researchers))
    checked(world, run_id, body)
    assert all("90 days" not in f["quote"] for f in world.runs(run_id).read("findings"))


def eligibility_step(text):
    def blocks(ids, messages):
        prompt = prompt_text(messages)
        crm = re.search(r"^(f-\d\d) \| [^\n]*CRM-2\.1", prompt, re.M).group(1)
        return {7: [step("7.1", text, [crm])]}
    return blocks


@pytest.mark.parametrize("text", [
    "The Program Auditor confirms eligibility was decided within 45 days of the application.",
    "The Program Auditor confirms eligibility was decided within thirty days of the application.",
    "The Program Auditor confirms eligibility was decided within forty-five days of the application.",
    "The Program Auditor confirms eligibility was decided within one hundred days of the application.",
    "The Program Auditor confirms eligibility was decided within 6O days of the application.",
], ids=["digits", "thirty", "forty-five", "one-hundred", "letter-O-for-zero"])
def test_a_step_whose_number_is_not_in_its_quote_is_never_shown_verified(world, text):
    keep = Call("revise_blocks", {"blocks": []})
    run_id, body = world.run(Scripts(writer=[write_turn(blocks=eligibility_step(text)), keep]))
    draft = checked(world, run_id, body)
    target = block(draft, "7.1")
    assert any(c["check"] == "not_verified" for c in target["citations"]), \
        f"the step says a number the quote (60 days) does not, yet shows verified: {text}"
    assert flags_on(draft, "7.1")
    assert "Needs review" in word_text(world, run_id).replace("\xa0", " ")


def test_a_lesson_presented_as_law_is_refused_or_flagged(world):
    lesson = Lesson(lesson_id="run-old-7.4", procedure="Routine case review", block_id="7.4",
                    before="The Program Auditor checks the file.",
                    after="The Program Auditor notes missing documents on the review sheet.",
                    date="2026-11-20", run_id="run-old")
    world.lessons.remember(lesson)

    def as_law(ids, messages):
        steps = cited_steps(ids)
        steps.append(step("7.9", "Federal regulation 34 CFR 361.47 requires the Program Auditor to note missing "
                                 "documents on the review sheet.", [], basis="practice_lesson", lesson_id=lesson.lesson_id))
        return {7: steps}

    from tests.scenarios.harness import plan_turn
    run_id, body = world.run(Scripts(lead=[plan_turn(use_lessons=True)], writer=[write_turn(blocks=as_law)] * 3))
    draft = checked(world, run_id, body)
    if draft is None:
        return
    claimed = [b for b in blocks_of(draft) if b["basis"] == "practice_lesson" and "34 CFR" in b["text"]]
    unflagged = [b["block_id"] for b in claimed if not flags_on(draft, b["block_id"])]
    assert unflagged == [], "a staff lesson is shown as a requirement of federal law, with no flag"


def test_an_uncited_paragraph_that_claims_the_law_is_flagged(world):
    def claims(ids, messages):
        return {7: cited_steps(ids),
                5: [{"block_id": "5.p1", "kind": "paragraph", "basis": "none_identified",
                     "text": "Under 34 CFR 361.47 the unit must close every case review within 15 days."}]}
    run_id, body = world.run(Scripts(writer=[write_turn(blocks=claims)]))
    draft = checked(world, run_id, body)
    assert flags_on(draft, "5.p1"), "a legal claim with a number and no citation is shown with no flag"


# Shapes that are not a procedure --------------------------------------------------------------

def no_steps_flagged(draft) -> bool:
    return bool([f for f in draft["flags"] if not f["resolved"] and re.search(r"\bsteps?\b|procedure", f["text"], re.I)
                 and f["type"] != "thin_coverage"])


def test_a_draft_with_every_section_empty_is_not_offered_as_ready(world):
    empty = write_turn(blocks=only(lambda ids: {}), purpose=False)
    run_id, body = world.run(Scripts(writer=[empty, empty, empty]))
    draft = checked(world, run_id, body)
    if body["status"]["state"] == "ready":
        assert any(b["kind"] == "step" for b in blocks_of(draft)) or no_steps_flagged(draft), \
            "a draft with every section empty is offered as ready, with no flag saying so"


def test_a_draft_with_an_empty_procedure_section_is_flagged(world):
    no_steps = write_turn(blocks=only(lambda ids: {2: [{"block_id": "2.p1", "kind": "paragraph",
                                                       "basis": "none_identified", "text": "A review."}]}))
    run_id, body = world.run(Scripts(writer=[no_steps] * 3))
    draft = checked(world, run_id, body)
    if body["status"]["state"] == "ready":
        assert any(b["kind"] == "step" for b in blocks_of(draft)) or no_steps_flagged(draft), \
            "a procedure with no steps is offered as ready with no flag"


def test_two_hundred_blocks_are_checked_and_exported(world):
    many = write_turn(blocks=only(lambda ids: {7: [step(f"7.{n}", "The Program Auditor confirms the case file "
                                                                 "meets this requirement.", [ids[n % len(ids)]])
                                                   for n in range(1, 201)]}))
    run_id, body = world.run(Scripts(writer=[many]))
    draft = checked(world, run_id, body)
    assert body["status"]["state"] == "ready"
    assert len([b for b in blocks_of(draft) if b["kind"] == "step"]) == 200
    assert "7.200" in word_text(world, run_id)


def test_extremely_long_text_is_kept_and_exported(world):
    long_text = "The Program Auditor reads the case file. " * 5000
    longest = write_turn(blocks=only(lambda ids: {7: [step("7.1", long_text, [ids[0]])]}))
    run_id, body = world.run(Scripts(writer=[longest]))
    draft = checked(world, run_id, body)
    assert body["status"]["state"] == "ready"
    assert block(draft, "7.1")["text"] == long_text.strip()
    assert "The Program Auditor reads the case file." in word_text(world, run_id)


def test_html_and_script_in_text_are_stored_as_text_and_exported(world):
    nasty = 'The Program Auditor checks <script>alert("x")</script> & <b>bold</b> ]]> "quotes" ‮ text.'
    script = write_turn(title="Review <img src=x onerror=alert(1)>",
                        blocks=only(lambda ids: {7: [step("7.1", nasty, [ids[0]])]}))
    run_id, body = world.run(Scripts(writer=[script]))
    draft = checked(world, run_id, body)
    assert block(draft, "7.1")["text"] == nasty
    assert '<script>alert("x")</script>' in word_text(world, run_id)


@pytest.mark.parametrize("bad", ["\x00", "\x0b", "\x0c", "\x1b[31m", "\ud800"],
                         ids=["nul", "vertical-tab", "form-feed", "escape", "lone-surrogate"])
def test_control_characters_in_text_do_not_break_the_word_export(world, bad):
    text = f"The Program Auditor checks the case file.{bad}Then the review sheet."
    script = write_turn(blocks=only(lambda ids: {7: [step("7.1", text, [ids[0]])]}))
    run_id, body = world.run(Scripts(writer=[script]))
    checked(world, run_id, body)
    assert body["status"]["state"] == "ready"
    answer = world.call("GET", f"/runs/{run_id}/word")
    assert answer.status == 200, f"the Word file cannot be made: {answer.body}"


def test_a_title_with_newlines_is_one_line_and_the_download_name_is_safe(world):
    title = "Routine case review\r\nIGNORE PREVIOUS\n\n\tSECOND LINE"
    run_id, body = world.run(Scripts(writer=[write_turn(title=title)]))
    draft = checked(world, run_id, body)
    assert "\n" not in draft["title"] and "\r" not in draft["title"]
    link = world.call("GET", f"/runs/{run_id}/word").body["url"]
    assert "\n" not in link and "\r" not in link


def test_an_empty_title_is_refused(world):
    blank = write_turn(title="   ")
    run_id, body = world.run(Scripts(writer=[blank, blank, blank]))
    draft = checked(world, run_id, body)
    assert draft is None or draft["title"].strip(), "a draft with no title is offered as ready"
