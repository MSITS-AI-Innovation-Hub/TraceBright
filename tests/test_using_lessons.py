"""Task 6.3: the lead recalls lessons and picks those that apply; the writer may follow one as MDRS practice."""
import re

import pytest

from agents import lead, runner, writer
from agents.runner import Kit
from agents.scripted_model import prompt_text, Call, ScriptedModel, for_groups, group_numbers, last_tool_results
from core.draft import Block, Finding, Lesson
from core.files import LocalFiles
from core.runs import Angle, Plan, RunRequest
from export.word import to_word
from memory.store import S3LessonStore
from tests import test_pipeline as tp
from tests.fakeweb import load_fixture_sections, make_run

SAMPLING = Lesson(lesson_id="run-a-7.2", procedure="Routine OVR case review", block_id="7.2",
                  before="The Program Auditor selects 10 percent of closed cases.",
                  after="The Program Auditor selects 6 files per counselor per quarter.",
                  date="2026-11-20", run_id="run-a")
OTHER = Lesson(lesson_id="run-b-7.1", procedure="DDS quality assurance", block_id="7.1",
               before="Send the report monthly.", after="Send the report to the DDS director every week.",
               date="2026-11-21", run_id="run-b")
QUOTE = "must maintain for each applicant and eligible individual a record of services"


class FakeLessons:
    kind = "fake"

    def __init__(self, lessons, fail=False):
        self.lessons = list(lessons)
        self.fail = fail
        self.asked: list[str] = []

    def recall(self, request_text, limit=5):
        self.asked.append(request_text)
        if self.fail:
            raise RuntimeError("store down")
        return self.lessons[:limit]

    def list_all(self):
        if self.fail:
            raise RuntimeError("store down")
        return list(self.lessons)


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(runner, "MODEL_RETRY_PAUSE", 0)


def capture(prompts, turn):
    def step(messages):
        prompts.append(prompt_text(messages))
        return turn
    return step


def remember(replies, turn):
    """Keep what code answered the lead, or the writer of section 7 (every group's writer runs the script)."""
    def step(messages):
        if not prompt_text(messages).count("You write ") or 7 in group_numbers(messages):
            replies.extend(last_tool_results(messages))
        return turn
    return step


ANGLES = [{"name": "Case records", "question": "q1"}, {"name": "Manual", "question": "q2"}]


# the lead

def test_the_lead_sees_the_recalled_lessons_and_keeps_only_those_it_names(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    prompts = []
    model = ScriptedModel([capture(prompts, Call("submit_plan", {"procedure_kind": "new", "angles": ANGLES,
                                                                 "lesson_ids": [SAMPLING.lesson_id]}))])
    plan = lead.make_plan(run.request, Kit(run, lambda role, label: model), [SAMPLING, OTHER])
    assert plan.lessons == [SAMPLING]
    prompt = prompts[0]
    assert SAMPLING.after in prompt and OTHER.lesson_id in prompt and "2026-11-20" in prompt


def test_the_lead_must_say_which_lessons_apply(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    replies = []
    model = ScriptedModel([
        Call("submit_plan", {"procedure_kind": "new", "angles": ANGLES}),
        remember(replies, Call("submit_plan", {"procedure_kind": "new", "angles": ANGLES, "lesson_ids": ["nope"]})),
        remember(replies, Call("submit_plan", {"procedure_kind": "new", "angles": ANGLES, "lesson_ids": []})),
    ])
    lead.SUBMISSIONS, before = 3, lead.SUBMISSIONS
    try:
        plan = lead.make_plan(run.request, Kit(run, lambda role, label: model), [SAMPLING])
    finally:
        lead.SUBMISSIONS = before
    assert "say which of the lessons listed apply" in replies[0]
    assert "nope were not offered" in replies[1]
    assert plan.lessons == []


def test_with_no_lessons_the_lead_need_not_name_any(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    model = ScriptedModel([Call("submit_plan", {"procedure_kind": "new", "angles": ANGLES})])
    assert lead.make_plan(run.request, Kit(run, lambda role, label: model)).lessons == []


def test_recall_failure_is_a_notice_not_a_stop():
    request = RunRequest(run_id="r", request="Routine case review", notes="OVR only")
    store = FakeLessons([SAMPLING], fail=True)
    lessons, notice = lead.recall_lessons(store, request)
    assert lessons == [] and "could not be read" in notice
    assert lead.recall_lessons(None, request) == ([], None)
    working = FakeLessons([SAMPLING])
    assert lead.recall_lessons(working, request) == ([SAMPLING], None)
    assert working.asked == ["Routine case review OVR only"]  # a typed request is matched by its words


# the writer

@pytest.fixture
def kit(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    run.read_log.add("34-cfr-361#361.47")
    kit = Kit(run, lambda role, label: None)
    kit.keep(Finding(finding_id="new", angle="Case records", point="Keep a record of services.",
                     section_ref="34-cfr-361#361.47", quote=QUOTE))
    return kit


def sections(*steps):
    rows = [{"number": n, "blocks": []} for n in range(1, 13)]
    rows[6]["blocks"] = [{"block_id": "7.1", "kind": "step", "actor": "Program Auditor",
                          "text": "The Program Auditor confirms the file holds a record of services.",
                          "basis": "cited", "finding_ids": ["f-01"]}, *steps]
    return rows


def sampling_step(**changes):
    step = {"block_id": "7.2", "kind": "step", "actor": "Program Auditor",
            "text": "The Program Auditor selects 6 files per counselor per quarter.",
            "basis": "practice_lesson", "lesson_id": SAMPLING.lesson_id}
    step.update(changes)
    return step


def write(kit, plan, turns):
    """Every group's writer runs the script written for the whole draft, each taking its own sections."""
    prompts = []
    turns = [capture(prompts, turns[0]), *turns[1:]]
    kit.make_model = lambda role, label: ScriptedModel([for_groups(turn) for turn in turns])
    return writer.write_draft(plan, list(kit.findings.values()), kit), prompts


PLAN = Plan(procedure_kind="new", angles=[Angle(name="Case records", question="q"), Angle(name="Manual", question="q")],
            lessons=[SAMPLING, OTHER])


def submit(secs):
    return Call("submit_draft", {"title": "Routine case review", "sections": secs, "flags": []})


def test_a_block_following_a_lesson_is_labelled_mdrs_practice_with_the_date(kit):
    draft, prompts = write(kit, PLAN, [submit(sections(sampling_step()))])
    block = draft.sections[6].blocks[1]
    assert (block.basis, block.lesson_id, block.lesson_date, block.citations) == (
        "practice_lesson", SAMPLING.lesson_id, "2026-11-20", [])
    assert block.practice_label == "MDRS practice, from a staff edit on 2026-11-20"
    assert draft.lessons_applied == [SAMPLING.lesson_id]
    assert SAMPLING.after in prompts[0]


def test_lessons_applied_lists_only_lessons_the_draft_uses(kit):
    draft, _ = write(kit, PLAN, [submit(sections())])
    assert draft.lessons_applied == []


@pytest.mark.parametrize("step, problem", [
    (sampling_step(lesson_id=None), "needs the lesson_id it follows"),
    (sampling_step(lesson_id="made-up"), "needs the lesson_id it follows"),
    (sampling_step(text="The Program Auditor selects 8 files per counselor per quarter."),
     "says 8, which lesson run-a-7.2 does not"),
    (sampling_step(basis="none_identified"), "lesson_id is only for basis"),
])
def test_a_bad_lesson_block_is_returned_with_the_reason(kit, step, problem):
    replies = []
    draft, _ = write(kit, PLAN, [submit(sections(step)), remember(replies, submit(sections(sampling_step())))])
    assert problem in replies[0]
    assert draft.lessons_applied == [SAMPLING.lesson_id]


def test_without_lessons_practice_lesson_is_refused(kit):
    replies = []
    plan = PLAN.model_copy(update={"lessons": []})
    write(kit, plan, [submit(sections(sampling_step())), remember(replies, submit(sections()))])
    assert "this run has none" in replies[0]


def test_a_lesson_id_on_a_cited_block_is_refused_by_the_format():
    with pytest.raises(ValueError):
        Block(block_id="7.1", kind="paragraph", text="t", basis="none_identified", lesson_id="x")


def test_word_file_labels_the_lesson_block(kit):
    draft, _ = write(kit, PLAN, [submit(sections(sampling_step()))])
    data = to_word(draft, kit.run.store)
    import io
    import docx
    document = docx.Document(io.BytesIO(data))
    step = next(p.text for p in document.paragraphs if "selects 6 files per counselor" in p.text)
    assert step.endswith("◆")  # the mark after the part; Appendix B says what it rests on
    cells = "\n".join(c.text for t in document.tables for r in t.rows for c in r.cells)
    assert "MDRS practice, from a staff edit on Nov 20, 2026" in cells and "not a legal citation" in cells


# the pipeline

def lesson_writer_turn(messages):
    prompt = prompt_text(messages)
    first = re.search(r"\bf-\d\d\b", prompt).group()
    lesson_id = re.search(r"- (run-a-7\.2) \(staff edit", prompt).group(1)
    secs = [{"number": n, "blocks": []} for n in range(1, 13)]
    secs[6]["blocks"] = [
        {"block_id": "7.1", "kind": "step", "actor": "Program Auditor", "text": "The Program Auditor checks the file.",
         "basis": "cited", "finding_ids": [first]},
        sampling_step(lesson_id=lesson_id)]
    return Call("submit_draft", {"title": "Routine case review", "sections": secs, "flags": []})


def test_the_pipeline_recalls_lessons_for_the_request_and_the_draft_uses_them(tmp_path):
    store, runs = _setup(tmp_path)
    lessons = FakeLessons([SAMPLING, OTHER])
    lead_turn = [Call("submit_plan", {"procedure_kind": "new", "angles": tp.ANGLES, "lesson_ids": [SAMPLING.lesson_id]})]
    models = tp.Models(lead_turn, {a["name"]: tp.researcher_turns(a["name"]) for a in tp.ANGLES}, [lesson_writer_turn])
    request = RunRequest(run_id="run-1", request="Draft a procedure for routine case reviews.")
    draft = tp.pipeline.run_pipeline(request, store, runs, models, "test-model", lessons=lessons)
    assert lessons.asked == ["Draft a procedure for routine case reviews."]
    assert runs.status().state == "ready"
    assert draft.lessons_applied == [SAMPLING.lesson_id]
    assert [lesson["lesson_id"] for lesson in runs.read("plan")["lessons"]] == [SAMPLING.lesson_id]
    assert draft.sections[6].blocks[1].practice_label == "MDRS practice, from a staff edit on 2026-11-20"


def test_a_lesson_store_that_fails_gives_a_notice_and_the_run_goes_on(tmp_path):
    store, runs = _setup(tmp_path)
    models = tp.Models(tp.lead_turns(), {a["name"]: tp.researcher_turns(a["name"]) for a in tp.ANGLES},
                       [tp.writer_turn()])
    request = RunRequest(run_id="run-1", request="Draft a procedure for routine case reviews.")
    draft = tp.pipeline.run_pipeline(request, store, runs, models, "test-model", lessons=FakeLessons([], fail=True),
                                     notices=["Web search is not available on this account."])
    status = runs.status()
    assert draft is not None and status.state == "ready"
    messages = [n.message for n in status.notices]
    assert messages[0] == "Web search is not available on this account."
    assert any("could not be read" in m for m in messages)


def test_a_lesson_saved_by_the_s3_store_comes_back_for_the_same_procedure(tmp_path):
    store = S3LessonStore(LocalFiles(tmp_path), embed=lambda text, kind: (_ for _ in ()).throw(RuntimeError("off")))
    store.remember(SAMPLING)
    store.remember(OTHER)
    found = store.recall("Draft a procedure for routine OVR case review sampling")
    assert found[0] == SAMPLING


def _setup(tmp_path):
    from core.sources import SourceStore
    from core.runs import RunFiles
    store = SourceStore(LocalFiles(tmp_path / "library"))
    for section in load_fixture_sections():
        store.put(section)
    store.rebuild_index()
    return store, RunFiles(LocalFiles(tmp_path / "out"), "run-1")


def _draft_citing(source_id):
    return {"sections": [{"number": 7, "blocks": [{"citations": [{"section_ref": f"{source_id}#p-1"}]}]}]}


def test_a_run_that_hides_a_source_skips_lessons_from_runs_that_cited_it_or_cannot_be_checked(tmp_path):
    from core.files import LocalFiles
    files = LocalFiles(tmp_path)
    files.write("runs/run-a/draft.json", _draft_citing("mdrs-draft-synthetic"))
    files.write("runs/run-b/final.json", _draft_citing("34-cfr-361"))
    unknown = OTHER.model_copy(update={"lesson_id": "run-c-7.1", "run_id": "run-c"})
    store = FakeLessons([SAMPLING, OTHER, unknown])
    store.files = files
    hiding = RunRequest(run_id="r", request="Routine case review", hidden=["mdrs-draft-synthetic"])
    lessons, notice = lead.recall_lessons(store, hiding)
    assert [lesson.lesson_id for lesson in lessons] == ["run-b-7.1"] and notice is None
    plain = RunRequest(run_id="r", request="Routine case review")
    assert len(lead.recall_lessons(store, plain)[0]) == 3


# lessons belong to their procedure

OVR, FRAUD = "pe-routine-ovr-ovrb", "opi-fraud-inquiries"
BOARD_SAMPLING = SAMPLING.model_copy(update={"procedure_id": OVR, "where": "Section 7, Sampling process"})
BOARD_FRAUD = OTHER.model_copy(update={"procedure_id": FRAUD})


def test_a_board_draft_recalls_only_its_own_procedures_lessons_by_code():
    """A lesson from routine case reviews must never shape a fraud procedure: code decides by the board's id,
    not by how alike the words are and not by a model."""
    typed = OTHER.model_copy(update={"lesson_id": "run-c-7.1", "run_id": "run-c"})
    store = FakeLessons([BOARD_FRAUD, BOARD_SAMPLING, typed])
    lessons, notice = lead.recall_lessons(store, RunRequest(run_id="r", request="Routine case review", procedure_id=OVR))
    assert lessons == [BOARD_SAMPLING] and notice is None
    assert store.asked == []  # no search by meaning: the procedure's own lessons, all of them
    assert lead.recall_lessons(store, RunRequest(run_id="r", request="Fraud", procedure_id=FRAUD))[0] == [BOARD_FRAUD]
    assert lead.recall_lessons(store, RunRequest(run_id="r", request="Fraud", procedure_id="dds-fraud-reporting"))[0] == []


def test_a_typed_request_gets_only_lessons_from_typed_requests_and_never_a_replaced_one():
    later = SAMPLING.model_copy(update={"lesson_id": "run-d-7.2", "run_id": "run-d", "date": "2026-11-25",
                                        "after": "The Program Auditor selects 8 files per counselor per month.",
                                        "replaces": [SAMPLING.lesson_id]})
    store = FakeLessons([SAMPLING, BOARD_FRAUD, later])
    lessons, _ = lead.recall_lessons(store, RunRequest(run_id="r", request="Routine case review"))
    assert lessons == [later]


def test_lesson_lines_name_the_part_and_what_it_cited_newest_first():
    newer = BOARD_FRAUD.model_copy(update={"date": "2026-11-28", "cited": ["34 CFR 361.47 (Record of services)"]})
    text = lead.lesson_lines([BOARD_SAMPLING, newer])
    assert text.index(newer.lesson_id) < text.index(BOARD_SAMPLING.lesson_id)
    assert "Section 7, Sampling process" in text and "the edited part cited: 34 CFR 361.47" in text


def test_a_lesson_the_lead_names_wrongly_never_costs_the_plan(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    model = ScriptedModel([Call("submit_plan", {"procedure_kind": "new", "angles": ANGLES, "lesson_ids": ["nope"]}),
                           Call("submit_plan", {"procedure_kind": "new", "angles": ANGLES})])
    plan = lead.make_plan(run.request, Kit(run, lambda role, label: model), [SAMPLING])
    assert plan.lessons == [] and [a.name for a in plan.angles] == ["Case records", "Manual"]


def test_a_part_that_gives_a_lessons_words_with_no_source_is_marked_as_that_lesson(kit):
    unmarked = sampling_step(basis="none_identified", lesson_id=None,
                             text="The Program Auditor selects 6 files for each counselor per quarter.")
    draft, _ = write(kit, PLAN, [submit(sections(unmarked))])
    block = draft.sections[6].blocks[1]
    assert (block.basis, block.lesson_id, block.lesson_date) == ("practice_lesson", SAMPLING.lesson_id, "2026-11-20")
    assert draft.lessons_applied == [SAMPLING.lesson_id]
    assert not any(f.block_id == "7.2" and f.type == "missing_reference" for f in draft.flags)


def test_a_part_that_follows_a_doubted_lesson_raises_an_open_item_for_staff(kit):
    doubted = SAMPLING.model_copy(update={"doubt": "The part staff edited cited 34 CFR 361.47 (Record of services), "
                                                   "whose quoted words do not hold \"6\". Staff decide whether the "
                                                   "practice or the source applies."})
    plan = PLAN.model_copy(update={"lessons": [doubted, OTHER]})
    draft, _ = write(kit, plan, [submit(sections(sampling_step()))])
    [item] = [f for f in draft.flags if f.block_id == "7.2"]
    assert item.raised_by == "code" and item.type == "open_question" and not item.resolved
    assert item.text.startswith("This part follows a staff edit of Nov 20, 2026 (MDRS practice). The part staff edited")
    plain, _ = write(kit, PLAN, [submit(sections(sampling_step()))])
    assert not [f for f in plain.flags if f.block_id == "7.2"]


# the editor and the claim check leave staff practice alone

def _practice_draft():
    from tests.conftest import make_draft
    draft = make_draft()
    practice = Block(block_id="7.p1", kind="paragraph", heading="Sampling process", basis="practice_lesson",
                     text=SAMPLING.after, lesson_id=SAMPLING.lesson_id, lesson_date=SAMPLING.date)
    other = Block(block_id="7.p2", kind="paragraph", text="Cases are drawn from the closed list.", basis="none_identified")
    draft.sections[6].blocks = [*draft.sections[6].blocks, practice, other]
    return draft


def test_the_editor_cannot_take_out_staff_practice_or_put_a_citation_on_it():
    from agents import editor
    draft = _practice_draft()
    finding = Finding(finding_id="f-09", angle="Manual", point="p", section_ref="crm-synthetic#CRM-2.1",
                      quote="Was eligibility decided within 60 days of the application?")
    edited, done = editor.apply(draft, {"f-09": finding}, remove=[{"block_id": "7.p1", "why": "not_needed"},
                                                                  {"block_id": "7.p2", "why": "not_needed"}],
                                attach=[{"finding_id": "f-09", "block_id": "7.p1"}])
    block = next(b for b in edited.blocks() if b.block_id == "7.p1")
    assert (block.basis, block.citations, block.lesson_id) == ("practice_lesson", [], SAMPLING.lesson_id)
    assert "7.p2" not in {b.block_id for b in edited.blocks()}  # an ordinary paragraph still can go
    assert any("7.p1" in row and "staff edit" in row for row in done["refused"])
    assert sum("staff edit" in row for row in done["refused"]) == 2
    type(edited).model_validate(edited.model_dump())  # still a valid draft
    assert "MDRS practice from a staff edit on 2026-11-20" in editor.shown(draft, {}, [])


def test_the_claim_check_never_reads_or_flags_staff_practice():
    from agents import claims
    draft = _practice_draft()
    assert [block_id for block_id, _text in claims.parts(draft, {})] == ["7.1"]
    after, done = claims.apply(draft, {}, [{"block_id": "7.p1", "kind": "officer", "note": "Names another officer."}])
    assert after.flags == draft.flags and not done


def test_in_the_default_recipe_a_board_draft_follows_its_lesson_and_the_last_check_leaves_it(tmp_path):
    """The default recipe (Haiku 5.5 in every role) runs the editor and the claim check after writing. Here the
    lead names no lesson (for a board procedure it is not asked), the editor asks to take the practice out and to
    put a citation on it, and the claim check reports a problem on it: the part stays as staff's practice."""
    from core.runs import Setup
    store, runs = _setup(tmp_path)
    lessons = FakeLessons([BOARD_FRAUD, BOARD_SAMPLING])
    prompts = []
    lead_turn = [capture(prompts, Call("submit_plan", {"procedure_kind": "new", "angles": tp.ANGLES}))]

    def practice_turn(messages):
        prompt = prompt_text(messages)
        assert BOARD_FRAUD.after not in prompt  # another procedure's lesson is never shown to the writers
        first = re.search(r"\bf-\d\d\b", prompt).group()
        lesson_id = re.search(r"- (run-a-7\.2) \(staff edit", prompt).group(1)
        secs = [{"number": n, "blocks": []} for n in range(1, 13)]
        secs[6]["blocks"] = [
            {"block_id": "7.1", "kind": "step", "actor": "Program Auditor", "text": "The Program Auditor checks the file.",
             "basis": "cited", "finding_ids": [first]},
            {"block_id": "7.p1", "kind": "paragraph", "heading": "Sampling process", "text": SAMPLING.after,
             "basis": "practice_lesson", "lesson_id": lesson_id}]
        return Call("submit_draft", {"title": "Routine case review", "sections": secs, "flags": []})

    researchers = {a["name"]: tp.researcher_turns(a["name"]) for a in tp.ANGLES}
    researchers["editor"] = [Call("submit_edits", {"remove": [{"block_id": "7.p1", "why": "told_elsewhere", "same_as": "7.1"}],
                                                   "attach": [{"finding_id": "f-02", "block_id": "7.p1"}]})]
    researchers["claims 1"] = [Call("submit_checks", {"problems": [
        {"block_id": "7.p1", "kind": "not_governing", "finding_id": "f-01", "note": "Not governed."}]})]
    request = RunRequest(run_id="run-1", request="Draft a procedure for routine case reviews.", procedure_id=OVR,
                         setup=Setup(editor=True, claim_check=True))
    draft = tp.pipeline.run_pipeline(request, store, runs, tp.Models(lead_turn, researchers, [practice_turn]),
                                     "test-model", lessons=lessons)
    status = runs.status()
    assert draft is not None and status.state == "ready" and status.review.editor == "done"
    assert "Lessons from earlier staff edits: none." in prompts[0]  # the lead is not asked to choose
    assert [lesson["lesson_id"] for lesson in runs.read("plan")["lessons"]] == [BOARD_SAMPLING.lesson_id]
    block = next(b for b in draft.blocks() if b.block_id == "7.p1")
    assert (block.basis, block.citations, block.lesson_date) == ("practice_lesson", [], "2026-11-20")
    assert block.practice_label == "MDRS practice, from a staff edit on 2026-11-20"
    assert draft.lessons_applied == [BOARD_SAMPLING.lesson_id]
    assert not [f for f in draft.flags if f.block_id == "7.p1"]  # staff settled it: no open item from any check
    assert any("staff edit" in row for row in runs.read("editor")["refused"])
    assert status.review.parts == 1  # the claim check read the cited step only
    assert any(a.kind == "plan" and "1 earlier staff edit of this procedure" in a.text for a in status.activity)


# a lesson is never dropped in silence

def test_a_part_that_keeps_the_words_staff_changed_is_sent_back_once(kit):
    """Found on a live pair of drafts (2026-11-28): the second draft told the edited part again in another
    section, in the words staff had changed, and followed neither the edit nor said why."""
    old_words = sampling_step(basis="none_identified", lesson_id=None, text=SAMPLING.before)
    first = Call("submit_draft", {"title": "Routine case review", "sections": sections(old_words), "flags": [
        {"type": "missing_reference", "block_id": "7.2", "text": "No authority found for the sample."}]})
    replies = []
    draft, _ = write(kit, PLAN, [first, remember(replies, submit(sections(sampling_step())))])
    assert "gives the words staff changed in lesson run-a-7.2" in replies[0]
    block = draft.sections[6].blocks[1]
    assert (block.basis, block.lesson_id) == ("practice_lesson", SAMPLING.lesson_id)
    assert not [f for f in draft.flags if f.block_id == "7.2" and "earlier draft" in f.text]


def test_a_part_that_still_keeps_the_words_staff_changed_carries_an_open_item(kit):
    old_words = sampling_step(basis="none_identified", lesson_id=None, text=SAMPLING.before)
    draft, _ = write(kit, PLAN, [submit(sections(old_words)), submit(sections(old_words))])
    [item] = [f for f in draft.flags if f.block_id == "7.2" and f.raised_by == "code" and "earlier draft" in f.text]
    assert item.text == ("In an earlier draft of this procedure staff changed these words, on Nov 20, 2026, to: "
                         "\"The Program Auditor selects 6 files per counselor per quarter.\" This part keeps the "
                         "earlier wording. Staff decide which stands.")


def test_a_writer_that_says_why_it_kept_the_old_words_raises_no_second_item(kit):
    old_words = sampling_step(basis="none_identified", lesson_id=None, text=SAMPLING.before)
    argued = Call("submit_draft", {"title": "Routine case review", "sections": sections(old_words), "flags": [
        {"type": "conflicting_reference", "block_id": "7.2",
         "text": "The staff edit of Nov 20 sets 6 files a counselor; the manual sets 10 percent. Staff decide."},
        {"type": "missing_reference", "block_id": "7.2", "text": "No authority found for the sample."}]})
    draft, _ = write(kit, PLAN, [argued, argued])
    assert not [f for f in draft.flags if "earlier draft" in f.text]


def test_still_says_before_needs_most_of_the_changed_words_and_nearer_them_than_the_edit():
    from memory.lessons import still_says_before
    review = SAMPLING.model_copy(update={
        "before": "Once the case reviews are done, the Program Auditor writes up a Review Summary of the cases.",
        "after": "Within 10 working days of the last case review, the Program Auditor writes up a Review Summary of the cases."})
    assert still_says_before("MDRS practice is that once the case reviews are done, the Program Auditor writes up a "
                             "Review Summary of the cases.", review)
    assert not still_says_before(review.after, review)
    assert not still_says_before("The Program Auditor creates a Review Summary.", review)
    assert not still_says_before("Select files.", SAMPLING.model_copy(update={"before": "Select files."}))
