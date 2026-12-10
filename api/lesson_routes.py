"""What has been learned from staff edits, and removing a lesson."""
import logging

from memory.lessons import replaced_by

from api.procedure_routes import procedure_list
from api.run_index import drafts_used
from api.services import Failure, Services

log = logging.getLogger(__name__)
STORE_DOWN = "TraceBright could not reach the saved lessons just now. Nothing is lost: try again in a few minutes."
RUNS_SEARCHED = 60  # twice the runs the page lists


def _applied(services: Services, run_id: str) -> tuple[str, str, list[str]] | None:
    draft = services.files.child(f"runs/{run_id}").read("draft.json")
    if not draft:
        return None
    return run_id, draft.get("title", ""), draft.get("lessons_applied", [])


def _used_by(services: Services) -> dict[str, list[dict]]:
    """Which of the newest runs used each lesson. A run's draft is read again only when its files change."""
    used: dict[str, list[dict]] = {}
    for found in drafts_used(services.files, RUNS_SEARCHED, lambda run_id: _applied(services, run_id)):
        for lesson_id in (found[2] if found else []):
            used.setdefault(lesson_id, []).append({"run_id": found[0], "title": found[1]})
    return used


def _all(services: Services) -> list:
    try:
        return services.lessons.list_all()
    except Exception:
        log.exception("the lesson store could not be read")
        raise Failure(503, STORE_DOWN)


def _board_names() -> dict[str, str]:
    try:
        return {item["procedure_id"]: item["name"]
                for division in procedure_list()["divisions"] for item in division["procedures"]}
    except Exception:
        log.warning("the list of procedures could not be read", exc_info=True)
        return {}


def list_lessons(services: Services, request) -> list[dict]:
    """Every lesson, newest first, with the board's name for its procedure, the later edit that replaced it (if
    one did; a replaced lesson is not used while that one stands), and the newest drafts that followed it."""
    if services.lessons is None:
        return []
    lessons = _all(services)
    if not lessons:
        return []
    used = _used_by(services)
    names = _board_names()
    later = replaced_by(lessons)
    return [{**lesson.model_dump(mode="json"),
             "procedure_name": names.get(lesson.procedure_id) if lesson.procedure_id else None,
             "replaced_by": ({"lesson_id": later[lesson.lesson_id].lesson_id, "date": later[lesson.lesson_id].date}
                             if lesson.lesson_id in later else None),
             "used_by": used.get(lesson.lesson_id, [])} for lesson in lessons]


def remove_lesson(services: Services, request, lesson_id: str) -> dict:
    if services.lessons is None or lesson_id not in {lesson.lesson_id for lesson in _all(services)}:
        raise Failure(404, "That lesson was not found. It may already have been removed.")
    try:
        services.lessons.forget(lesson_id)
    except Exception:
        log.exception("the lesson store could not remove %s", lesson_id)
        raise Failure(503, STORE_DOWN)
    return {"removed": lesson_id}
