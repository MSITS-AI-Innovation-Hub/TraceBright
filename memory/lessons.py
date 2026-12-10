"""Turn the edits staff made to a draft into lessons, and choose the lessons a later draft may follow.

A lesson is one part of the agent's draft whose words staff changed before finalizing (three words or more).
It is MDRS practice, never law. Parts staff added or removed, and the list of sources (section 3, which code
builds), are kept in the run's record of edits but are not lessons: the page tells staff which edits it will
remember, and those are the parts they changed."""
import re
from datetime import date
from difflib import SequenceMatcher

from core.draft import Block, Draft, Lesson

MIN_WORDS_CHANGED = 3
AUTHORITY = 3            # the list of sources: built by code from the other sections, never written from a lesson
PER_PROCEDURE = 10       # the newest lessons of one procedure a draft is given
SAME_TEXT_WORDS = 2      # a part whose words differ from a lesson's by this many or fewer says what the lesson says


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def words_changed(before: str, after: str) -> int:
    """How many words differ between two texts; commas, spacing and case do not count."""
    old, new = _words(before), _words(after)
    matcher = SequenceMatcher(a=old, b=new, autojunk=False)
    return sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in matcher.get_opcodes() if tag != "equal")


def says_the_same(text: str, lesson_after: str) -> bool:
    """The text is the lesson's words, give or take a word or two (and at most one word in eight)."""
    words = len(_words(lesson_after))
    return bool(words) and words_changed(lesson_after, text) <= max(SAME_TEXT_WORDS, words // 8)


BEFORE_WORDS_MOST = 8   # a lesson's earlier words must be this long to be recognised in a later part
BEFORE_KEPT = 0.8       # the share of those words a part still holds, in order, to still say them


def still_says_before(text: str, lesson: Lesson) -> bool:
    """The part still gives the words staff changed: most of the lesson's earlier words, in order, and it is
    nearer those words than the words staff left. Such a part did not follow the lesson."""
    before, said = _words(lesson.before), _words(text)
    if len(before) < BEFORE_WORDS_MOST or not lesson.after.strip():
        return False
    matcher = SequenceMatcher(a=before, b=said, autojunk=False)
    kept = sum(size for _a, _b, size in matcher.get_matching_blocks()) / len(before)
    return kept >= BEFORE_KEPT and words_changed(lesson.before, text) < words_changed(lesson.after, text)


def _lesson_id(run_id: str, block_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", f"{run_id}-{block_id}")


def _staff_notes(draft: Draft, block_id: str) -> str | None:
    notes = [flag.resolution_note.strip() for flag in draft.flags
             if flag.block_id == block_id and flag.resolution_note and flag.resolution_note.strip()]
    return " ".join(notes) or None


def _places(draft: Draft) -> dict[str, str]:
    """Where each part sits as staff find it on the page and in the Word file ("Step 7.3")."""
    try:
        from export.marks import places
        return places(draft)
    except Exception:
        return {}


def _replaced(block: Block, procedure_id: str | None, earlier: list[Lesson]) -> list[str]:
    """The lessons this part followed: the one its basis names, and any earlier lesson of the same procedure
    whose words it repeats. Staff changing such a part again replace those lessons."""
    ids = [block.lesson_id] if block.lesson_id else []
    ids += [lesson.lesson_id for lesson in earlier
            if lesson.procedure_id == procedure_id and lesson.after and says_the_same(block.text, lesson.after)]
    return list(dict.fromkeys(ids))


def lessons_from_edits(original: Draft, final: Draft, procedure: str, run_id: str,
                       today: str | None = None, procedure_id: str | None = None,
                       earlier: list[Lesson] = ()) -> list[Lesson]:
    """One lesson per part of the agent's draft whose words staff changed, in draft order. `earlier` are the
    lessons already kept, so a part that followed one of them records that it replaces it."""
    day = today or date.today().isoformat()
    after_blocks = {block.block_id: block for block in final.blocks()}
    where = _places(final)
    lessons = []
    for section in original.sections:
        if section.number == AUTHORITY:
            continue
        for old in section.blocks:
            new = after_blocks.get(old.block_id)
            if new is None or words_changed(old.text, new.text) < MIN_WORDS_CHANGED:
                continue
            lessons.append(Lesson(
                lesson_id=_lesson_id(run_id, old.block_id), procedure=procedure, block_id=old.block_id,
                before=old.text, after=new.text, staff_note=_staff_notes(final, old.block_id),
                date=day, run_id=run_id, procedure_id=procedure_id, where=where.get(old.block_id),
                replaces=_replaced(old, procedure_id, list(earlier)),
            ))
    return lessons


def in_force(lessons: list[Lesson]) -> list[Lesson]:
    """The lessons a draft may follow, newest first: not replaced by a later staff edit of the same part, and
    with words to follow."""
    replaced = {lesson_id for lesson in lessons for lesson_id in lesson.replaces}
    kept = [lesson for lesson in lessons if lesson.lesson_id not in replaced and lesson.after.strip()]
    return sorted(kept, key=lambda lesson: (lesson.date, lesson.lesson_id), reverse=True)


def replaced_by(lessons: list[Lesson]) -> dict[str, Lesson]:
    """For each lesson a later one replaces, the newest lesson that replaces it."""
    found: dict[str, Lesson] = {}
    for lesson in sorted(lessons, key=lambda lesson: (lesson.date, lesson.lesson_id)):
        for lesson_id in lesson.replaces:
            found[lesson_id] = lesson
    return found


def for_procedure(lessons: list[Lesson], procedure_id: str, limit: int = PER_PROCEDURE) -> list[Lesson]:
    """The lessons of one board procedure a draft of it follows. Code decides, by the procedure's id: a lesson
    from another procedure, or from a typed request, never shapes this one."""
    return in_force([lesson for lesson in lessons if lesson.procedure_id == procedure_id])[:limit]
