"""Where lessons are kept, and how the ones that fit a request are found.

S3LessonStore works anywhere the data bucket does. AgentCoreLessonStore uses AgentCore Memory,
which the Hub account's organisation policy blocks for the deployed agent's role, so
open_lesson_store checks first and falls back to S3.
"""
import json
import logging
import re
import time
from typing import Any, Protocol

from core.draft import Lesson
from core.files import Files
from core.settings import REGION
from memory.embeddings import Embedder, cosine, nova_embedder

log = logging.getLogger("tracebright.memory")

LESSON_PREFIX = "lessons/"
STOP_WORDS = frozenset(
    "a an and are as at be by do for from how in is it its of on or should the this to what when "
    "which with draft procedure new step steps".split())


class LessonStore(Protocol):
    kind: str

    def remember(self, lesson: Lesson) -> None: ...
    def recall(self, request_text: str, limit: int = 5) -> list[Lesson]: ...
    def forget(self, lesson_id: str) -> None: ...
    def list_all(self) -> list[Lesson]: ...


def lesson_text(lesson: Lesson) -> str:
    """What gets embedded and searched: the procedure and both versions of the text."""
    return f"{lesson.procedure}\n{lesson.before}\n{lesson.after}"


def keywords(text: str) -> set[str]:
    return {w for w in re.findall(r"\w+", text.lower()) if w not in STOP_WORDS and len(w) > 1}


def keyword_score(request_text: str, lesson: Lesson) -> float:
    wanted = keywords(request_text)
    if not wanted:
        return 0.0
    return len(wanted & keywords(lesson_text(lesson))) / len(wanted)


def delete_file(files: Files, key: str) -> None:
    """core.files.Files has no delete yet; use it when it appears, else remove the file directly."""
    if hasattr(files, "delete"):
        files.delete(key)
    elif hasattr(files, "root"):
        files._path(key).unlink(missing_ok=True)
    elif hasattr(files, "bucket"):
        files.client.delete_object(Bucket=files.bucket, Key=files._key(key))
    else:
        files.write(key, {"deleted": True})


class S3LessonStore:
    """One file per lesson under lessons/, with its embedding. Works with any Files."""
    kind = "s3"

    def __init__(self, files: Files, embed: Embedder | None = None):
        self.files = files
        self.embed = embed or nova_embedder()

    @staticmethod
    def _key(lesson_id: str) -> str:
        return f"{LESSON_PREFIX}{lesson_id}.json"

    def _try_embed(self, text: str, kind: str) -> list[float] | None:
        try:
            return self.embed(text, kind)
        except Exception as error:
            log.warning("embedding failed (%s); using keyword matching", type(error).__name__)
            return None

    def remember(self, lesson: Lesson) -> None:
        vector = self._try_embed(lesson_text(lesson), "document")
        self.files.write(self._key(lesson.lesson_id), {"lesson": lesson.model_dump(), "embedding": vector})

    def _records(self) -> list[dict]:
        records = []
        for key in self.files.keys(LESSON_PREFIX):
            record = self.files.read(key)
            if record and not record.get("deleted") and "lesson" in record:
                records.append(record)
        return records

    def list_all(self) -> list[Lesson]:
        lessons = [Lesson.model_validate(r["lesson"]) for r in self._records()]
        return sorted(lessons, key=lambda lesson: (lesson.date, lesson.lesson_id), reverse=True)

    def recall(self, request_text: str, limit: int = 5) -> list[Lesson]:
        records = self._records()
        if not records:
            return []
        lessons = [Lesson.model_validate(r["lesson"]) for r in records]
        vectors = [r.get("embedding") for r in records]
        query = self._try_embed(request_text, "query")
        if query is not None and all(vectors):
            scores = [cosine(query, v) for v in vectors]
        elif query is not None and self._fill_missing(lessons, vectors):
            scores = [cosine(query, v) for v in vectors]
        else:
            scores = [keyword_score(request_text, lesson) for lesson in lessons]
            keep = [i for i, score in enumerate(scores) if score > 0]
            lessons, scores = [lessons[i] for i in keep], [scores[i] for i in keep]
        order = sorted(range(len(lessons)), key=lambda i: scores[i], reverse=True)
        return [lessons[i] for i in order[:limit]]

    def _fill_missing(self, lessons: list[Lesson], vectors: list[list[float] | None]) -> bool:
        """Embed lessons saved while embedding was down. False if that still fails."""
        for i, lesson in enumerate(lessons):
            if vectors[i]:
                continue
            vector = self._try_embed(lesson_text(lesson), "document")
            if vector is None:
                return False
            vectors[i] = vector
            self.files.write(self._key(lesson.lesson_id), {"lesson": lesson.model_dump(), "embedding": vector})
        return True

    def forget(self, lesson_id: str) -> None:
        delete_file(self.files, self._key(lesson_id))


ACTOR_ID = "tracebright-staff"  # one shared actor: there is no sign-in
NAMESPACE = f"/lessons/{ACTOR_ID}/"
MEMORY_STRATEGY = {"semanticMemoryStrategy": {"name": "lessons", "namespaceTemplates": ["/lessons/{actorId}/"]}}


class AgentCoreLessonStore:
    """Lessons as records in an AgentCore Memory with a semantic strategy.

    Records are written directly (batch_create_memory_records), not through conversation events, so
    they are searchable a few seconds later instead of after the one-to-two-minute extraction.
    The record text is the lesson as JSON, so nothing is lost to paraphrasing.
    """
    kind = "agentcore"

    def __init__(self, memory_id: str, client: Any = None):
        self.memory_id = memory_id
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is None:
            self._client = agentcore_client()
        return self._client

    def _record_lesson(self, record: dict) -> Lesson | None:
        try:
            return Lesson.model_validate(json.loads(record["content"]["text"]))
        except (ValueError, KeyError):
            return None

    def _records(self) -> list[dict]:
        records, token = [], None
        while True:
            args = {"memoryId": self.memory_id, "namespace": NAMESPACE, "maxResults": 100}
            if token:
                args["nextToken"] = token
            page = self.client.list_memory_records(**args)
            records += page.get("memoryRecordSummaries", [])
            token = page.get("nextToken")
            if not token:
                return records

    def remember(self, lesson: Lesson) -> None:
        self.forget(lesson.lesson_id)
        record = {"requestIdentifier": lesson.lesson_id, "namespaces": [NAMESPACE],
                  "content": {"text": lesson.model_dump_json()}, "timestamp": time.time()}
        result = self.client.batch_create_memory_records(memoryId=self.memory_id, records=[record])
        if result.get("failedRecords"):
            raise RuntimeError(f"AgentCore Memory refused the lesson: {result['failedRecords'][0]}")

    def recall(self, request_text: str, limit: int = 5) -> list[Lesson]:
        result = self.client.retrieve_memory_records(
            memoryId=self.memory_id, namespace=NAMESPACE,
            searchCriteria={"searchQuery": request_text, "topK": limit})
        lessons = (self._record_lesson(r) for r in result.get("memoryRecordSummaries", []))
        return [lesson for lesson in lessons if lesson][:limit]

    def forget(self, lesson_id: str) -> None:
        for record in self._records():
            lesson = self._record_lesson(record)
            if lesson and lesson.lesson_id == lesson_id:
                self.client.delete_memory_record(memoryId=self.memory_id, memoryRecordId=record["memoryRecordId"])

    def list_all(self) -> list[Lesson]:
        lessons = [lesson for lesson in map(self._record_lesson, self._records()) if lesson]
        return sorted(lessons, key=lambda lesson: (lesson.date, lesson.lesson_id), reverse=True)


def _client(service: str) -> Any:
    import boto3
    from botocore.config import Config
    return boto3.client(service, region_name=REGION,
                        config=Config(connect_timeout=3, read_timeout=15, retries={"max_attempts": 1}))


def agentcore_client() -> Any:
    return _client("bedrock-agentcore")


def create_lessons_memory(name: str = "tracebright_lessons", control_client: Any = None,
                          wait_seconds: int = 600) -> str:
    """Create the memory (about 2.5 minutes to become active) and return its id."""
    control = control_client or _client("bedrock-agentcore-control")
    memory = control.create_memory(
        name=name, description="Lessons learned from staff edits to TraceBright drafts",
        eventExpiryDuration=7, tags={"Project": "TraceBright"}, memoryStrategies=[MEMORY_STRATEGY])["memory"]
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        try:
            status = control.get_memory(memoryId=memory["id"])["memory"]["status"]
        except Exception as error:  # a dropped connection while polling is not a reason to give up
            if "ResourceNotFound" in type(error).__name__ + str(error):
                raise
            status = "CREATING"
        if status == "ACTIVE":
            return memory["id"]
        if status == "FAILED":
            break
        time.sleep(5)
    try:
        control.delete_memory(memoryId=memory["id"])
    except Exception:
        log.warning("memory %s did not become active and could not be deleted; delete it by hand", memory["id"])
    raise RuntimeError(f"memory {memory['id']} did not become active")


def delete_memory(memory_id: str, control_client: Any = None, wait_seconds: int = 600) -> None:
    """Delete the memory and wait until it is gone (about 2.5 minutes)."""
    control = control_client or _client("bedrock-agentcore-control")
    control.delete_memory(memoryId=memory_id)
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        try:
            control.get_memory(memoryId=memory_id)
        except Exception as error:
            if "ResourceNotFound" in type(error).__name__ + str(error):
                return
        time.sleep(5)


def agentcore_denied(memory_id: str, control_client: Any = None, data_client: Any = None) -> str | None:
    """None if both the control and data calls the store needs are allowed, else the reason in plain words."""
    try:
        (control_client or _client("bedrock-agentcore-control")).get_memory(memoryId=memory_id)
        (data_client or agentcore_client()).retrieve_memory_records(
            memoryId=memory_id, namespace=NAMESPACE, searchCriteria={"searchQuery": "probe", "topK": 1})
    except Exception as error:
        name = type(error).__name__
        text = str(error)
        if "AccessDenied" in name + text or "not authorized" in text:
            return "AgentCore Memory is denied for this identity"
        return f"AgentCore Memory is not reachable ({name})"
    return None


def open_lesson_store(files: Files, memory_id: str | None = None, embed: Embedder | None = None,
                      control_client: Any = None, data_client: Any = None) -> LessonStore:
    """AgentCore Memory if an id is given and the permission probe passes, else lessons in S3."""
    if not memory_id:
        log.info("lesson store: S3 (no AgentCore memory configured)")
        return S3LessonStore(files, embed)
    started = time.time()
    problem = agentcore_denied(memory_id, control_client, data_client)
    if problem:
        log.info("lesson store: S3 (%s)", problem)
        return S3LessonStore(files, embed)
    log.info("lesson store: AgentCore Memory %s (probe took %.1f s)", memory_id, time.time() - started)
    return AgentCoreLessonStore(memory_id, data_client)
