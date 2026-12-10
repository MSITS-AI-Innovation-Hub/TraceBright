"""End-to-end scenario harness: the real API router, the real pipeline, toolsets, checks, Word export and lesson
store, with a scripted model, a fake web, local files and a fake embedder. No AWS and no network.

All test data is public (the fixture sections) or synthetic (the private stand-in below).
"""
import hashlib
import json
import math
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from agents import runner
from agents.scripted_model import prompt_text, Call, ScriptedModel, Wait, for_groups
from api.blobs import LocalBlobs
from api.model_check import ModelCheck
from api.router import Api, Request
from api.services import Services
from checks.citation_check import squeeze
from core.draft import Draft, DraftSection
from core.files import LocalFiles
from core.layers import open_library
from core.runs import FINISHED, RunFiles, RunRequest
from core.sources import Section, SourceRecord, SourceStore
from memory.store import S3LessonStore
from tests.fakeweb import FakeWeb, load_fixture_sections
from toolsets._shared import capture

KEY = "scenario-key"
MODEL = "us.anthropic.claude-sonnet-4-6"
MODEL_LABEL = "Claude Sonnet 4.6"

# A synthetic stand-in for an MDRS private draft. The marker words appear nowhere else.
PRIVATE_SOURCE = "mdrs-private-review"
PRIVATE_REF = f"{PRIVATE_SOURCE}#P-1"
PRIVATE_MARKER = "Zephyr ledger reconciliation"
PRIVATE_SECTION = Section(
    source_id=PRIVATE_SOURCE, section_id="P-1", citation="MDRS Case Review Procedure (synthetic draft), P-1",
    heading="Ledger step",
    text=f"P-1 The reviewer completes the {PRIVATE_MARKER} for each sampled case file before the exit meeting.",
    kind="practice", jurisdiction="mdrs", status="synthetic", url="https://example.invalid/private",
    retrieved="2026-11-20")

# Reads that pass the citation check against the fixture sections.
READS = {
    "Case records": ("34-cfr-361#361.47", "must maintain for each applicant and eligible individual a record of services"),
    "Eligibility timing": ("crm-synthetic#CRM-2.1", "Was eligibility decided within 60 days of the application?"),
    "Case file rule": ("ms-admin-code-32-21#1.1.4",
                       "A case file must be maintained for each applicant/client containing all required forms"),
}
ANGLES = [{"name": name, "question": f"What do the sources require on {name.lower()}?", "toolsets": ["library"]}
          for name in READS]
REQUEST = "Draft a procedure for routine case reviews of the record of services."


# Libraries -----------------------------------------------------------------------------------

def build_libraries(root: Path) -> tuple[Path, Path]:
    """A public library from the fixture sections and a private one holding the synthetic MDRS draft."""
    public, private = root / "library", root / "private"
    store = SourceStore(LocalFiles(public))
    sources = {}
    for section in load_fixture_sections():
        store.put(section)
        sources.setdefault(section.source_id, section)
    for source_id, section in sources.items():
        store.put_source(SourceRecord(source_id=source_id, title=section.citation.split(",")[0], url=section.url,
                                      retrieved=section.retrieved, status=section.status, kind=section.kind,
                                      jurisdiction=section.jurisdiction))
    store.rebuild_index()
    store.write_bundle()
    hidden = SourceStore(LocalFiles(private))
    hidden.put(PRIVATE_SECTION)
    hidden.put_source(SourceRecord(source_id=PRIVATE_SOURCE, title="MDRS Case Review Procedure (synthetic draft)",
                                   url=PRIVATE_SECTION.url, retrieved="2026-11-20", status="synthetic",
                                   kind="practice", jurisdiction="mdrs"))
    hidden.rebuild_index()
    hidden.write_bundle()
    return public, private


def fake_embedder(text: str, kind: str = "document") -> list[float]:
    """Deterministic bag-of-words vectors, so lessons match requests that share words."""
    vector = [0.0] * 64
    for word in re.findall(r"\w+", text.lower()):
        vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % 64] += 1.0
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]


class FlakyFiles:
    """LocalFiles whose reads or writes fail (or stall) when a rule says so. Children share the rules."""

    def __init__(self, inner, rules: dict | None = None, prefix: str = ""):
        self.inner = inner
        self.rules = rules if rules is not None else {"write": None, "read": None, "delay": None}
        self.prefix = prefix
        self.root = getattr(inner, "root", None)

    def _full(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def read(self, key):
        rule = self.rules.get("read")
        if rule and rule(self._full(key)):
            raise OSError("storage read failed")
        return self.inner.read(key)

    def write(self, key, value):
        delay = self.rules.get("delay")
        if delay:
            pause = delay(self._full(key))
            if pause:
                time.sleep(pause)
        rule = self.rules.get("write")
        if rule and rule(self._full(key)):
            raise OSError("storage write failed")
        return self.inner.write(key, value)

    def keys(self, prefix=""):
        return self.inner.keys(prefix)

    def child(self, prefix):
        return FlakyFiles(self.inner.child(prefix), self.rules, self._full(prefix))

    def delete(self, key):
        return self.inner.delete(key)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def fail_times(pattern: str, times: int = 1):
    """A rule that fails the first `times` operations on keys matching the pattern, then lets them through."""
    count = {"n": 0}
    lock = threading.Lock()

    def rule(key: str) -> bool:
        if not re.search(pattern, key):
            return False
        with lock:
            count["n"] += 1
            return count["n"] <= times
    return rule


# Scripts -------------------------------------------------------------------------------------

def first_prompt(messages) -> str:
    return prompt_text(messages)


def plan_turn(angles=None, kind="new", held=None, use_lessons=False):
    """The lead's plan. Says which recalled lessons apply (all of them, or none)."""
    angles = ANGLES if angles is None else angles

    def turn(messages):
        offered = re.findall(r"^- (\S+) \(staff edit on", first_prompt(messages), re.M)
        data = {"procedure_kind": kind, "angles": angles, "lesson_ids": offered if use_lessons else []}
        if held:
            data["held_draft_ref"] = held
        return Call("submit_plan", data)
    return turn


def research(ref: str, quote: str, point: str | None = None, wait: float = 0.0, read=True, extra_reads=()):
    turns = [Wait(wait)] if wait else []
    reads = [Call("read_section", {"citation_or_ref": r}) for r in ([ref] if read else []) + list(extra_reads)]
    if reads:
        turns.append(reads)
    turns.append(Call("submit_findings", {"findings": [
        {"point": point or "The source sets a requirement the review checks.", "section_ref": ref, "quote": quote}]}))
    return turns


def default_research(wait: float = 0.0) -> dict:
    return {name: research(ref, quote, wait=wait) for name, (ref, quote) in READS.items()}


def finding_ids(messages) -> list[str]:
    return re.findall(r"^(f-\d\d) \|", first_prompt(messages), re.M)


def sections_with(blocks_by_number: dict[int, list[dict]]) -> list[dict]:
    return [{"number": n, "blocks": blocks_by_number.get(n, [])} for n in range(1, 13)]


def step(block_id, text, ids, actor="Program Auditor", basis=None, **extra):
    return {"block_id": block_id, "kind": "step", "actor": actor, "text": text,
            "basis": basis or ("cited" if ids else "none_identified"), "finding_ids": list(ids), **extra}


def write_turn(title="Routine case review", blocks=None, flags=None, purpose=True):
    """The writer's submission. `blocks(ids, messages)` returns {section number: [blocks]}; by default one cited
    step per finding, with no numbers in the text."""

    def turn(messages):
        ids = finding_ids(messages)
        if blocks is not None:
            by_number = blocks(ids, messages)
        else:
            by_number = {7: [step(f"7.{n}", "The Program Auditor confirms the case file meets this requirement.", [i])
                             for n, i in enumerate(ids, 1)]}
            if purpose:
                by_number[2] = [{"block_id": "2.p1", "kind": "paragraph", "basis": "none_identified",
                                 "text": "This procedure describes a routine case review."}]
        return Call("submit_draft", {"title": title, "sections": sections_with(by_number), "flags": flags or []})
    return turn


class Scripts:
    """A model factory: each agent gets its own scripted model. Kept so tests can see what each model was shown."""

    def __init__(self, lead=None, researchers=None, writer=None, broken=()):
        self.lead = [plan_turn()] if lead is None else lead
        self.researchers = default_research() if researchers is None else researchers
        self.writer = [write_turn()] if writer is None else writer
        self.broken = set(broken)  # researcher labels whose model cannot even be made
        self.made: dict[str, ScriptedModel] = {}
        self.writers: dict[str, ScriptedModel] = {}  # by "writer: <group name>"
        self._lock = threading.Lock()

    def __call__(self, role, label):
        if role == "lead":
            turns = self.lead
        elif role == "writer":
            turns = self.writer
        else:
            if label in self.broken:
                raise KeyError(f"no model for {label}")
            turns = self.researchers.get(label, [])
        if role == "writer":  # every group's writer gets its own part of the script written for the whole draft
            turns = [for_groups(turn) for turn in turns]
        model = ScriptedModel(list(turns))
        with self._lock:
            self.made[role if role == "lead" else label] = model
            if role == "writer":
                self.writers[label] = model
        return model

    def tool_results(self) -> str:
        """Every tool answer every model was given, as one string (not what the models themselves wrote)."""
        texts = []
        for model in self.made.values():
            for messages in model.seen:
                for message in messages:
                    for block in message.get("content", []):
                        result = block.get("toolResult")
                        if result:
                            texts += [part.get("text", "") for part in result.get("content", [])]
        return "\n".join(texts)

    def prompts(self) -> str:
        """Every prompt text the models were given by code (user text, not tool answers)."""
        return "\n".join(block.get("text", "") for model in self.made.values() for messages in model.seen
                         for message in messages if message.get("role") == "user"
                         for block in message.get("content", []) if "text" in block)

    def seen_text(self) -> str:
        """Everything every model was shown, as one string."""
        return json.dumps([m.seen for m in self.made.values()], default=str)


# Checks --------------------------------------------------------------------------------------

CODE_LIKE = [
    (re.compile(r"Traceback|File \"|\.py\b|line \d+, in"), "a stack trace"),
    (re.compile(r"\b[A-Z][A-Za-z]+(?:Error|Exception)\b"), "an exception name"),
    (re.compile(r"\b[a-z]+_[a-z_]+\b"), "a code name with underscores"),
    (re.compile(r"\bNone\b|\{|\}|\[\]|\bnull\b"), "programming values"),
    (re.compile(r"us\.anthropic\.|arn:aws|s3://|botocore|strands|pydantic", re.I), "an internal identifier"),
    (re.compile(r"\b[a-z0-9.-]+#[A-Za-z0-9._-]+"), "an internal section reference"),
]


def plain_problems(text: str | None) -> list[str]:
    if not text:
        return []
    return [f"{what}: {text!r}" for pattern, what in CODE_LIKE if pattern.search(text)]


def status_texts(status: dict) -> list[str]:
    """Every sentence the page shows staff from a status."""
    texts = [n["message"] for n in status.get("notices", [])]
    texts += [r["note"] for r in status.get("researchers", []) if r.get("note")]
    if status.get("error"):
        texts += [status["error"]["message"], status["error"]["saved"], status["error"]["next_step"]]
    return texts


def assert_plain_status(status: dict) -> None:
    problems = [p for text in status_texts(status) for p in plain_problems(text)]
    assert not problems, "status shows staff code-like text:\n" + "\n".join(problems)


def false_verified(draft: Draft | dict, store: SourceStore) -> list[str]:
    """Citations marked verified whose quote is not really in an existing section of that run's store. A draft
    that stopped is shown with only the sections it had finished, so its sections are read one by one."""
    if isinstance(draft, dict):
        blocks = [block for section in draft.get("sections") or []
                  for block in DraftSection.model_validate(section).blocks]
    else:
        blocks = draft.blocks()
    bad = []
    for block in blocks:
        for citation in block.citations:
            if citation.check != "verified":
                continue
            section = store.get(citation.section_ref)
            if section is None:
                bad.append(f"{block.block_id}: {citation.section_ref} does not exist")
            elif squeeze(citation.quote) not in squeeze(section.text):
                bad.append(f"{block.block_id}: quote not in {citation.section_ref}: {citation.quote!r}")
    return bad


def run_store_for(world_or_data, libraries, run_id, hidden=()):
    from agents.stores import run_store
    files = world_or_data
    return run_store(RunFiles(files, run_id), [str(p) for p in libraries], tuple(hidden))


# The API world -------------------------------------------------------------------------------

class World:
    """The API router over local files, starting real pipeline runs (api.local.pipeline_starter) in threads.
    The model factory hands out the next queued Scripts."""

    def __init__(self, tmp_path: Path, monkeypatch, *, files_rules=None, lessons=None, kb_id=None,
                 library_hidden=(), answering=None, start_run=None):
        import agents.models
        from api.local import pipeline_starter

        monkeypatch.setattr(runner, "MODEL_RETRY_PAUSE", 0)
        self.web = FakeWeb()
        monkeypatch.setattr(capture, "_transport", self.web)
        monkeypatch.setattr(capture, "_sleep", lambda seconds: None)
        monkeypatch.setattr(capture, "today", lambda: "2026-11-27")

        self.tmp = tmp_path
        self.public, self.private = build_libraries(tmp_path)
        self.libraries = [self.public, self.private]
        self.local = LocalFiles(tmp_path / "data")
        self.files = FlakyFiles(self.local, files_rules) if files_rules is not None else self.local
        self.lessons = lessons if lessons is not None else S3LessonStore(LocalFiles(tmp_path / "data"), fake_embedder)
        self.clock_offset = 0.0
        self.queue: list[Scripts] = []
        self.by_run: dict[str, Scripts] = {}
        self.states: dict[str, list[str]] = {}
        self._lock = threading.Lock()

        world = self

        def factory(model_id):
            with world._lock:
                scripts = world.queue.pop(0) if world.queue else Scripts()
            return scripts

        monkeypatch.setattr(agents.models, "bedrock_factory", factory)

        original_save = RunFiles.save_status

        def recording(runs, status):
            with world._lock:
                world.states.setdefault(runs.run_id, []).append(status.state)
            return original_save(runs, status)

        monkeypatch.setattr(RunFiles, "save_status", recording)

        starter = start_run or pipeline_starter(self.files, self.libraries, self.lessons, (), kb_id)
        answering = set(answering) if answering is not None else None
        self.services = Services(
            files=self.files, library=open_library([str(p) for p in self.libraries], hidden=tuple(library_hidden)),
            access_key=lambda: KEY,
            models=ModelCheck(lambda model_id: answering is None or model_id in answering),
            start_run=starter, blobs=LocalBlobs(tmp_path / "data", "http://localhost:8787"),
            lessons=self.lessons, gaps=[], now=self.now)
        self.api = Api(self.services)

    def now(self) -> datetime:
        return datetime.fromtimestamp(time.time() + self.clock_offset, timezone.utc)

    def call(self, method, path, body=None, key=KEY, raw=None, query=None):
        headers = {"x-access-key": key} if key is not None else {}
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else b"")
        return self.api.handle(Request(method=method, path=path, headers=headers, body=data, query=query or {}))

    def start(self, scripts: Scripts | None = None, request=REQUEST, **body) -> str:
        with self._lock:
            self.queue.append(scripts or Scripts())
        answer = self.call("POST", "/runs", {"request": request, **body})
        assert answer.status == 200, answer.body
        return answer.body["run_id"]

    def wait(self, run_id: str, timeout: float = 60.0, every: float = 0.02) -> tuple[dict, list[str]]:
        """Poll GET /runs/<id> until the run finishes. Returns the last answer and the states seen by polling."""
        seen: list[str] = []
        deadline = time.monotonic() + timeout
        while True:
            answer = self.call("GET", f"/runs/{run_id}")
            assert answer.status == 200, answer.body
            state = answer.body["status"]["state"]
            if not seen or seen[-1] != state:
                seen.append(state)
            if state in FINISHED:
                return answer.body, seen
            if time.monotonic() > deadline:
                raise AssertionError(f"run {run_id} is stuck in {state} after {timeout} s (seen {seen})")
            time.sleep(every)

    def run(self, scripts: Scripts | None = None, request=REQUEST, timeout=60.0, **body) -> tuple[str, dict]:
        run_id = self.start(scripts, request, **body)
        result, _ = self.wait(run_id, timeout)
        return run_id, result

    def runs(self, run_id) -> RunFiles:
        return RunFiles(self.local, run_id)

    def store(self, run_id, hidden=()) -> SourceStore:
        return run_store_for(self.local, self.libraries, run_id, hidden)

    def run_folder_text(self, run_id) -> str:
        folder = self.tmp / "data" / "runs" / run_id
        return "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in sorted(folder.rglob("*"))
                         if p.is_file() and p.suffix in (".json", ".log", ".txt"))
