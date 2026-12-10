import hashlib
import logging

import pytest

from core.draft import Lesson
from core.files import LocalFiles
from memory.embeddings import DIMENSIONS, request_body
from memory.store import S3LessonStore, keyword_score, open_lesson_store


def fake_embed(text: str, kind: str = "document") -> list[float]:
    """A bag of words hashed into 64 slots: texts that share words are close."""
    vector = [0.0] * 64
    for word in text.lower().split():
        word = word.strip(".,?")
        vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % 64] += 1.0
    return vector


def broken_embed(text: str, kind: str = "document"):
    raise RuntimeError("embedding service unavailable")


def lesson(lesson_id, procedure, before, after, date="2026-11-26"):
    return Lesson(lesson_id=lesson_id, procedure=procedure, block_id="7.1", before=before, after=after,
                  date=date, run_id="run-1")


SAMPLE = lesson("run-1-7.1", "Routine case review", "Select a sample of 10 percent of files each quarter.",
                "Select 6 files per counselor each quarter.")
RECORDS = lesson("run-2-11.1", "Records retention", "Keep closed case files for three years.",
                 "Keep closed case files for five years after closure.", date="2026-11-25")
ESCALATION = lesson("run-3-8.1", "Escalation of findings", "Report findings to the director within 5 days.",
                    "Report findings to the director within 2 days.", date="2026-11-24")


@pytest.fixture
def files(tmp_path):
    return LocalFiles(tmp_path)


@pytest.fixture
def store(files):
    return S3LessonStore(files, embed=fake_embed)


def test_remember_saves_one_file_with_the_embedding(store, files):
    store.remember(SAMPLE)
    saved = files.read("lessons/run-1-7.1.json")
    assert Lesson.model_validate(saved["lesson"]) == SAMPLE
    assert len(saved["embedding"]) == 64


def test_recall_returns_the_relevant_lesson_first(store):
    for item in (RECORDS, ESCALATION, SAMPLE):
        store.remember(item)
    found = store.recall("How many files should the review procedure sample each quarter?")
    assert found[0].lesson_id == SAMPLE.lesson_id
    assert store.recall("How long are closed case files kept for retention?")[0].lesson_id == RECORDS.lesson_id
    assert store.recall("Report findings to the director")[0].lesson_id == ESCALATION.lesson_id


def test_recall_respects_limit_and_empty_store(store):
    assert store.recall("anything") == []
    for item in (RECORDS, ESCALATION, SAMPLE):
        store.remember(item)
    assert len(store.recall("files", limit=2)) == 2


def test_forget_removes_the_lesson(store, files):
    store.remember(SAMPLE)
    store.remember(RECORDS)
    store.forget(SAMPLE.lesson_id)
    assert files.read("lessons/run-1-7.1.json") is None
    assert [l.lesson_id for l in store.list_all()] == [RECORDS.lesson_id]
    assert SAMPLE.lesson_id not in [l.lesson_id for l in store.recall("sample 6 files per counselor")]


def test_forget_unknown_lesson_is_harmless(store):
    store.forget("nothing-here")


def test_list_all_newest_first(store):
    for item in (ESCALATION, SAMPLE, RECORDS):
        store.remember(item)
    assert [l.lesson_id for l in store.list_all()] == [SAMPLE.lesson_id, RECORDS.lesson_id, ESCALATION.lesson_id]


def test_remembering_the_same_lesson_twice_keeps_one(store):
    store.remember(SAMPLE)
    store.remember(SAMPLE)
    assert len(store.list_all()) == 1


def test_keyword_fallback_when_embedding_fails(files):
    S3LessonStore(files, embed=fake_embed).remember(SAMPLE)
    S3LessonStore(files, embed=fake_embed).remember(RECORDS)
    broken = S3LessonStore(files, embed=broken_embed)
    assert [l.lesson_id for l in broken.recall("sample per counselor")] == [SAMPLE.lesson_id]
    assert broken.recall("sample of files per counselor")[0].lesson_id == SAMPLE.lesson_id
    assert broken.recall("helicopter") == []


def test_lesson_saved_while_embedding_was_down_is_found_later(files):
    S3LessonStore(files, embed=broken_embed).remember(SAMPLE)
    assert files.read("lessons/run-1-7.1.json")["embedding"] is None
    store = S3LessonStore(files, embed=fake_embed)
    assert store.recall("files per counselor")[0].lesson_id == SAMPLE.lesson_id
    assert files.read("lessons/run-1-7.1.json")["embedding"] is not None


def test_keyword_score_ignores_filler_words():
    assert keyword_score("Draft a procedure for the review of audits", SAMPLE) == pytest.approx(0.5)
    assert keyword_score("the of and", SAMPLE) == 0.0


def test_nova_request_body_for_text_with_1024_dimensions():
    body = request_body("hello", "document")
    assert body["schemaVersion"] == "nova-multimodal-embed-v1"
    assert body["taskType"] == "SINGLE_EMBEDDING"
    params = body["singleEmbeddingParams"]
    assert params["embeddingDimension"] == DIMENSIONS == 1024
    assert params["embeddingPurpose"] == "GENERIC_INDEX"
    assert params["text"] == {"truncationMode": "END", "value": "hello"}
    assert request_body("q", "query")["singleEmbeddingParams"]["embeddingPurpose"] == "TEXT_RETRIEVAL"


def test_open_lesson_store_without_memory_id_uses_s3(files, caplog):
    with caplog.at_level(logging.INFO, logger="tracebright.memory"):
        opened = open_lesson_store(files, embed=fake_embed)
    assert isinstance(opened, S3LessonStore)
    assert "S3" in caplog.text


class DeniedClient:
    def get_memory(self, **kwargs):
        raise RuntimeError("AccessDeniedException: explicit deny in a service control policy")

    def retrieve_memory_records(self, **kwargs):
        raise RuntimeError("AccessDeniedException")


def test_open_lesson_store_falls_back_to_s3_when_memory_is_denied(files, caplog):
    with caplog.at_level(logging.INFO, logger="tracebright.memory"):
        opened = open_lesson_store(files, memory_id="mem-1", embed=fake_embed,
                                   control_client=DeniedClient(), data_client=DeniedClient())
    assert isinstance(opened, S3LessonStore)
    assert "S3" in caplog.text and "denied" in caplog.text.lower()


class FakeAgentCore:
    """Just enough of the AgentCore data calls: records in a list, search by shared words."""
    def __init__(self):
        self.records = {}

    def batch_create_memory_records(self, memoryId, records):
        for record in records:
            rid = f"mem-{len(self.records)}-{record['requestIdentifier']}"
            self.records[rid] = {"memoryRecordId": rid, "content": record["content"]}
        return {"successfulRecords": [], "failedRecords": []}

    def list_memory_records(self, memoryId, namespace, maxResults=100, nextToken=None):
        return {"memoryRecordSummaries": list(self.records.values())}

    def retrieve_memory_records(self, memoryId, namespace, searchCriteria):
        words = set(searchCriteria["searchQuery"].lower().split())
        hits = [(len(words & set(r["content"]["text"].lower().split())), r) for r in self.records.values()]
        return {"memoryRecordSummaries": [r for n, r in sorted(hits, key=lambda h: -h[0]) if n][:searchCriteria["topK"]]}

    def delete_memory_record(self, memoryId, memoryRecordId):
        del self.records[memoryRecordId]


def test_agentcore_store_round_trip_with_a_fake_client():
    from memory.store import AgentCoreLessonStore
    store = AgentCoreLessonStore("mem-1", client=FakeAgentCore())
    store.remember(SAMPLE)
    store.remember(RECORDS)
    store.remember(SAMPLE)
    assert len(store.list_all()) == 2
    assert store.recall("sample of files per counselor")[0] == SAMPLE
    store.forget(SAMPLE.lesson_id)
    assert [l.lesson_id for l in store.list_all()] == [RECORDS.lesson_id]
    assert all(l.lesson_id != SAMPLE.lesson_id for l in store.recall("sample of files per counselor"))


def test_open_lesson_store_uses_agentcore_when_the_probe_passes(files, caplog):
    from memory.store import AgentCoreLessonStore

    class Allowed(DeniedClient):
        def get_memory(self, **kwargs):
            return {}

        def retrieve_memory_records(self, **kwargs):
            return {"memoryRecordSummaries": []}

    with caplog.at_level(logging.INFO, logger="tracebright.memory"):
        opened = open_lesson_store(files, memory_id="mem-1", control_client=Allowed(), data_client=Allowed())
    assert isinstance(opened, AgentCoreLessonStore)
    assert "AgentCore" in caplog.text


def test_forget_deletes_the_object_when_files_are_in_s3():
    from core.files import S3Files

    class FakeS3:
        def __init__(self):
            self.deleted = []

        def delete_object(self, Bucket, Key):
            self.deleted.append((Bucket, Key))

    client = FakeS3()
    S3LessonStore(S3Files("bucket", "data", client=client), embed=fake_embed).forget("run-1-7.1")
    assert client.deleted == [("bucket", "data/lessons/run-1-7.1.json")]
