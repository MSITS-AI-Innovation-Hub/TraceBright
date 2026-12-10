"""Calls Bedrock and AgentCore Memory with the signed-in session. Run: AWS_PROFILE=tracebright pytest -m live tests/test_memory_live.py"""
import time

import pytest

from core.draft import Lesson
from core.files import LocalFiles
from memory.embeddings import DIMENSIONS, nova_embedder
from memory.store import AgentCoreLessonStore, S3LessonStore, agentcore_denied, create_lessons_memory, delete_memory

pytestmark = pytest.mark.live


def lesson(lesson_id, procedure, before, after):
    return Lesson(lesson_id=lesson_id, procedure=procedure, block_id="1.1", before=before, after=after,
                  date="2026-11-26", run_id="run-live")


LESSONS = [
    lesson("live-records", "Records retention", "Keep closed case files for three years.",
           "Keep closed case files for five years after closure."),
    lesson("live-sample", "Routine case review", "Select a sample of 10 percent of files each quarter.",
           "Select 6 files per counselor each quarter."),
    lesson("live-escalation", "Escalation of findings", "Report findings to the director within 5 days.",
           "Report findings to the director within 2 days."),
    lesson("live-training", "Training and updates", "Staff complete annual training in the fall.",
           "Staff complete annual training in the spring."),
]


def test_nova_embedding_has_1024_numbers():
    vector = nova_embedder()("Select 6 files per counselor each quarter.", "document")
    assert len(vector) == DIMENSIONS
    assert all(isinstance(x, float) for x in vector[:5])


def test_real_embeddings_rank_the_related_lesson_first(tmp_path):
    store = S3LessonStore(LocalFiles(tmp_path))
    for item in LESSONS:
        store.remember(item)
    asks = {
        "How many case files should the sample size step use for a new review procedure?": "live-sample",
        "How long must closed files be retained?": "live-records",
        "Draft a procedure for escalating audit findings": "live-escalation",
        "When do staff take their yearly training?": "live-training",
    }
    for request, expected in asks.items():
        assert store.recall(request)[0].lesson_id == expected, request


def wait_until(check, seconds=180, every=3):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            value = check()
        except Exception as error:
            print("retrying after", type(error).__name__)
            value = None
        if value:
            return value
        time.sleep(every)
    return None


def test_agentcore_memory_round_trip_with_the_signed_in_session():
    """Creates tracebright_lessons_probe (about 2.5 minutes), writes, recalls and forgets a lesson, deletes it."""
    memory_id = create_lessons_memory("tracebright_lessons_probe")
    try:
        assert agentcore_denied(memory_id) is None
        store = AgentCoreLessonStore(memory_id)
        for item in LESSONS:
            store.remember(item)
        timings = {}
        started = time.time()
        question = "How many case files should the sample size step use for a new review procedure?"
        found = wait_until(lambda: [l.lesson_id for l in store.recall(question)][:1] == ["live-sample"])
        timings["recall_after_remember_s"] = round(time.time() - started, 1)
        assert found, "the sample lesson did not come back first within three minutes"
        assert {l.lesson_id for l in store.list_all()} == {l.lesson_id for l in LESSONS}
        started = time.time()
        store.forget("live-sample")
        gone = wait_until(lambda: "live-sample" not in [l.lesson_id for l in store.recall(question, limit=5)])
        timings["gone_after_forget_s"] = round(time.time() - started, 1)
        assert gone, "the forgotten lesson still came back"
        print("timings", timings)
    finally:
        delete_memory(memory_id)
