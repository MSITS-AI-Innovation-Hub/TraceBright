from core.draft import Block, Flag, Lesson
from memory.lessons import for_procedure, in_force, lessons_from_edits, replaced_by, says_the_same, words_changed
from tests.conftest import make_draft


def with_step(draft, block_id, text, section=7, kind="step"):
    new = draft.model_copy(deep=True)
    block = Block(block_id=block_id, kind=kind, actor="Program Auditor", text=text, basis="none_identified")
    new.sections[section - 1].blocks.append(block)
    return new


def with_text(draft, block_id, text):
    new = draft.model_copy(deep=True)
    for block in new.blocks():
        if block.block_id == block_id:
            block.text = text
    return new


def base():
    return with_text(make_draft(), "7.1", "Select a sample of 10 percent of files each quarter.")


def test_changed_number_phrase_gives_one_lesson():
    original = base()
    final = with_text(original, "7.1", "Select a sample of 6 files per counselor each quarter.")
    lessons = lessons_from_edits(original, final, "Routine case review", "run-1", today="2026-11-26")
    assert len(lessons) == 1
    lesson = lessons[0]
    assert lesson.block_id == "7.1"
    assert "10 percent of files" in lesson.before and "6 files per counselor" in lesson.after
    assert (lesson.procedure, lesson.run_id, lesson.date) == ("Routine case review", "run-1", "2026-11-26")
    assert lesson.lesson_id == "run-1-7.1"
    assert lesson.staff_note is None


def test_comma_change_gives_none():
    original = base()
    final = with_text(original, "7.1", "Select a sample of 10 percent of files, each quarter.")
    assert lessons_from_edits(original, final, "p", "run-1") == []


def test_typo_and_case_and_spacing_give_none():
    original = base()
    assert lessons_from_edits(original, with_text(original, "7.1", "select a sample of  10 percent of file each quarter"), "p", "r") == []


def test_unchanged_draft_gives_none():
    original = base()
    assert lessons_from_edits(original, original.model_copy(deep=True), "p", "r") == []


def test_two_changed_words_is_not_enough_three_is():
    assert words_changed("a b c d", "a x y d") == 2
    assert words_changed("a b c d", "a x y z") == 3


def test_a_removed_or_added_part_is_not_a_lesson():
    """The page tells staff which edits it will remember: the parts of the draft they changed. A part they
    removed has no words to follow, and one they added (a staff note, a new step) is kept in the record of
    edits, not followed as practice."""
    original = with_step(base(), "7.2", "Record the sample size in the review log every quarter.")
    removed = original.model_copy(deep=True)
    removed.sections[6].blocks = [b for b in removed.sections[6].blocks if b.block_id != "7.2"]
    assert lessons_from_edits(original, removed, "p", "r") == []
    added = with_step(original, "7.3", "Notify the counselor supervisor within five days.")
    assert lessons_from_edits(original, added, "p", "r") == []


def test_an_edit_of_the_list_of_sources_is_not_a_lesson():
    original = with_step(make_draft(), "3.b1", "34 CFR 361.47 (Record of services).", section=3, kind="bullet")
    final = with_text(original, "3.b1", "34 CFR 361.47 (Record of services), and the agency's own manual of practice.")
    assert lessons_from_edits(original, final, "p", "r") == []


def test_staff_note_is_carried_from_the_flag_on_that_block():
    original = base()
    final = with_text(original, "7.1", "Select a sample of 6 files per counselor each quarter.")
    final.flags = [
        Flag(flag_id="f1", type="open_question", block_id="7.1", text="Sample size?", raised_by="writer",
             resolved=True, resolution_note="MDRS uses file counts per counselor."),
        Flag(flag_id="f2", type="open_question", block_id=None, text="Other", raised_by="writer",
             resolved=True, resolution_note="not about this block"),
    ]
    lessons = lessons_from_edits(original, final, "p", "r")
    assert lessons[0].staff_note == "MDRS uses file counts per counselor."


def test_one_lesson_per_block_in_draft_order():
    original = with_step(base(), "7.2", "Record the sample size in the review log every quarter.")
    final = with_text(with_text(original, "7.1", "Select 6 files per counselor each quarter."),
                      "7.2", "Send the sample list to the supervisor before the review starts.")
    assert [l.block_id for l in lessons_from_edits(original, final, "p", "r")] == ["7.1", "7.2"]


def test_a_lesson_knows_its_procedure_and_where_the_part_sits():
    original = base()
    final = with_text(original, "7.1", "Select a sample of 6 files per counselor each quarter.")
    [lesson] = lessons_from_edits(original, final, "Routine case review", "run-1", procedure_id="pe-routine-ovr-ovrb")
    assert lesson.procedure_id == "pe-routine-ovr-ovrb"
    assert lesson.where == "Step 7.1"
    assert lesson.replaces == []


def test_a_later_edit_of_a_part_that_followed_a_lesson_replaces_it():
    first = base()
    [earlier] = lessons_from_edits(first, with_text(first, "7.1", "Select a sample of 6 files per counselor each quarter."),
                                   "p", "run-1", today="2026-11-20", procedure_id="proc")
    # the next draft followed it, marked as practice
    second = make_draft(run_id="run-2")
    step = second.sections[6].blocks[0]
    second.sections[6].blocks[0] = step.model_copy(update={"text": earlier.after, "citations": [],
                                                           "basis": "practice_lesson", "lesson_id": earlier.lesson_id,
                                                           "lesson_date": earlier.date})
    final = with_text(second, "7.1", "Select 8 open files per counselor every month, at random.")
    [later] = lessons_from_edits(second, final, "p", "run-2", today="2026-11-25", procedure_id="proc", earlier=[earlier])
    assert later.replaces == [earlier.lesson_id]
    assert in_force([earlier, later]) == [later]
    assert replaced_by([earlier, later]) == {earlier.lesson_id: later}


def test_a_later_edit_of_the_same_words_replaces_the_lesson_even_when_the_part_was_not_marked():
    first = base()
    [earlier] = lessons_from_edits(first, with_text(first, "7.1", "Select a sample of 6 files per counselor each quarter."),
                                   "p", "run-1", today="2026-11-20", procedure_id="proc")
    second = with_text(make_draft(run_id="run-2"), "7.1", "Select a sample of 6 files per counselor every quarter.")
    final = with_text(second, "7.1", "Select 8 open files per counselor every month, at random.")
    other = earlier.model_copy(update={"lesson_id": "x", "procedure_id": "another"})
    [later] = lessons_from_edits(second, final, "p", "run-2", procedure_id="proc", earlier=[earlier, other])
    assert later.replaces == [earlier.lesson_id]


def test_a_draft_of_a_board_procedure_gets_only_that_procedures_lessons_newest_first():
    def lesson(lesson_id, procedure_id, day, after="Select 6 files per counselor."):
        return Lesson(lesson_id=lesson_id, procedure="p", block_id="7.1", before="b", after=after, date=day,
                      run_id="r", procedure_id=procedure_id)
    ovr_old, ovr_new = lesson("a", "pe-routine-ovr-ovrb", "2026-11-20"), lesson("b", "pe-routine-ovr-ovrb", "2026-11-26")
    fraud, typed = lesson("c", "opi-fraud-inquiries", "2026-11-27"), lesson("d", None, "2026-11-27")
    emptied = lesson("e", "pe-routine-ovr-ovrb", "2026-11-27", after=" ")
    everything = [ovr_old, fraud, typed, ovr_new, emptied]
    assert for_procedure(everything, "pe-routine-ovr-ovrb") == [ovr_new, ovr_old]
    assert for_procedure(everything, "opi-fraud-inquiries") == [fraud]
    assert for_procedure(everything, "dds-fraud-reporting") == []
    assert len(for_procedure([lesson(str(n), "x", f"2026-11-{n:02d}") for n in range(1, 25)], "x")) == 10


def test_says_the_same_allows_a_word_or_two():
    after = "Select a sample of 6 files per counselor each quarter, picked at random from closed cases."
    assert says_the_same("Select a sample of 6 files per counselor each quarter, chosen at random from closed cases.", after)
    assert not says_the_same("Select a sample of 25 cases a year from open and closed files alike.", after)
    assert not says_the_same("anything", "")
