"""Where a run reads and writes: the libraries, the run files, the searcher and the lessons.

The cloud entry point reads these environment variables (the deploy script sets them):

    TB_DATA             s3://bucket[/prefix]   run files and lessons (falls back to TB_DATA_BUCKET)
    TB_LIBRARY          s3://.../library       the public library (default: <TB_DATA>/library)
    TB_PRIVATE_LIBRARY  s3://.../library       MDRS's own drafts (default: <TB_DATA>/private/library)
    TB_KB_ID            the Knowledge Base id; when set, search is by meaning and by words
    TB_MEMORY_ID        an AgentCore Memory id for lessons; when unset or denied, lessons are files in TB_DATA
    TB_OUTSIDE_MODELS   "allowed" when drafts may be written by models outside AWS (agents/openrouter.py)
    TB_OUTSIDE_KEY_SECRET  the name of the secret that holds the OpenRouter key
    TB_OUTSIDE_MDRS_DOCS   "send" to let MDRS's working papers go outside; anything else leaves them out

On a laptop, api.local passes folders instead.
"""
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Mapping

from core.files import Files, open_files
from core.layers import LayeredFiles
from core.runs import RunFiles
from core.search import FallbackSearcher, KeywordSearcher, Searcher, WithoutSources, read_sections
from core.sources import SourceStore, _file_name

log = logging.getLogger(__name__)


@dataclass
class Settings:
    data: str
    libraries: list[str]
    kb_id: str | None = None
    memory_id: str | None = None
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        data = env.get("TB_DATA") or (f"s3://{env['TB_DATA_BUCKET']}" if env.get("TB_DATA_BUCKET") else "")
        if not data:
            raise RuntimeError("TB_DATA (or TB_DATA_BUCKET) is not set, so there is nowhere to keep run files")
        base = data.rstrip("/")
        libraries = [env.get("TB_LIBRARY") or f"{base}/library",
                     env.get("TB_PRIVATE_LIBRARY") or f"{base}/private/library"]
        return cls(data=data, libraries=[place for place in libraries if place],
                   kb_id=env.get("TB_KB_ID") or None, memory_id=env.get("TB_MEMORY_ID") or None,
                   # what the deployment says about models outside AWS (agents/openrouter.py)
                   extra={name: value for name, value in env.items() if name.startswith("TB_OUTSIDE_")})


class LibraryMirror:
    """A read-only copy of one library's sections in memory, loaded from its bundle file in one read.

    A trace of a cloud run showed researchers waiting up to 50 seconds for their findings to be checked and
    the writer 53 seconds for 14 small checks, because each check read sections one by one from S3 and each
    listing of a source took about 7 seconds. Sections and listings now come from memory; anything else
    (source records, the citation index) is read from the library as before. A library without a bundle file
    is read directly."""

    def __init__(self, base: Files, prefix: str = "", sections: dict | None = None):
        self.base = base
        self.prefix = prefix
        if sections is None:
            sections = {}
            for item in SourceStore(base).read_bundle() or []:
                sections[f"sections/{item.source_id}/{_file_name(item.section_id)}.json"] = item.model_dump()
        self.sections = sections
        self.kept: dict = {}
        self._kept_lock = threading.Lock()

    def _full(self, key: str) -> str:
        return f"{self.prefix}{key}"

    def read(self, key: str):
        full = self._full(key)
        if self.sections and full.startswith("sections/"):
            return self.sections.get(full)
        if full.startswith(("index/", "sources/")):
            return self._kept(full, key)
        return self.base.read(key)

    def _kept(self, full: str, key: str):
        """The library's citation index and source records, each read once: every run asks for them, and the
        library does not change while the runtime is up."""
        with self._kept_lock:
            if full not in self.kept:
                self.kept[full] = self.base.read(key)
            return self.kept[full]

    def keys(self, prefix: str = ""):
        full = self._full(prefix)
        if self.sections and full.startswith("sections"):
            folder = full if full.endswith("/") else f"{full}/"
            start = len(self.prefix)
            return iter(sorted(key[start:] for key in self.sections if key.startswith(folder)))
        return self.base.keys(prefix)

    def child(self, prefix: str) -> "LibraryMirror":
        return LibraryMirror(self.base.child(prefix), f"{self.prefix}{prefix.rstrip('/')}/", self.sections)

    def write(self, key: str, value) -> None:
        raise PermissionError("the library is read-only during a run")

    def delete(self, key: str) -> None:
        raise PermissionError("the library is read-only during a run")


class RunFolder:
    """The run's own folder for what its tools save (web captures, a rebuilt index), new and empty when the
    run starts. Writes go to storage and are remembered; reads and listings come from what was remembered.

    Every lookup of a section asks this folder first. Asking S3 each time cost a request of 20 to 50
    milliseconds for an answer that was almost always "not here", several hundred times a run."""

    def __init__(self, base: Files, written: dict | None = None, prefix: str = ""):
        self.base = base
        self.written = {} if written is None else written
        self.prefix = prefix
        self.root = getattr(base, "root", None)

    def _full(self, key: str) -> str:
        return f"{self.prefix}{key}"

    def read(self, key: str):
        return self.written.get(self._full(key))

    def write(self, key: str, value) -> None:
        self.base.write(key, value)
        self.written[self._full(key)] = value

    def create(self, key: str, value) -> bool:
        made = self.base.create(key, value)
        if made:
            self.written[self._full(key)] = value
        return made

    def keys(self, prefix: str = ""):
        start = self._full(prefix.strip("/"))
        start = f"{start}/" if start else self.prefix
        strip = len(self.prefix)
        return iter(sorted(key[strip:] for key in list(self.written) if key.startswith(start)))

    def child(self, prefix: str) -> "RunFolder":
        return RunFolder(self.base.child(prefix), self.written, f"{self.prefix}{prefix.strip('/')}/")

    def delete(self, key: str) -> None:
        self.base.delete(key)
        self.written.pop(self._full(key), None)

    def newest(self, prefix: str = ""):
        return self.base.newest(prefix)


_mirrors: dict[str, LibraryMirror] = {}
_mirror_lock = threading.Lock()


def library_mirror(place: str) -> LibraryMirror:
    """One in-memory copy per library per process (a runtime container), loaded on first use."""
    with _mirror_lock:
        if place not in _mirrors:
            started = time.monotonic()
            _mirrors[place] = LibraryMirror(open_files(place))
            log.info("%s: %d sections in memory in %.1f s", place, len(_mirrors[place].sections),
                     time.monotonic() - started)
        return _mirrors[place]


def clear_mirrors() -> None:
    with _mirror_lock:
        _mirrors.clear()


def run_store(runs: RunFiles, libraries: list[str], hidden: tuple[str, ...] = (), more: tuple = ()) -> SourceStore:
    """The libraries, read-only and held in memory, with this run's web captures and index written to the
    run's store/ folder. Hidden sources are left out, as if they were not held. `more` are further read-only
    libraries after them: the documents staff added, when there are any (agents/added.py)."""
    return SourceStore(LayeredFiles(RunFolder(runs.files.child("store")),
                                    [*(library_mirror(place) for place in libraries), *more], hidden))


_searchers: dict[tuple, Searcher] = {}
_searcher_lock = threading.Lock()


def library_sections(place: str) -> list:
    """Every section of one library: from its bundle file in one read, else file by file in parallel."""
    store = SourceStore(open_files(place))
    sections = store.read_bundle()
    if sections is None:
        log.warning("%s has no %s; reading its sections one by one", place, SourceStore.BUNDLE)
        sections = read_sections(store)
    return sections


def keyword_searcher(libraries: list[str], hidden: tuple[str, ...] = ()) -> KeywordSearcher:
    """Keyword search over every section of the libraries, built once per process (a runtime container)."""
    key = ("keyword", *libraries, "hidden", *sorted(hidden))
    with _searcher_lock:
        if key not in _searchers:
            started = time.monotonic()
            searcher = KeywordSearcher([section for place in libraries for section in library_sections(place)
                                        if section.source_id not in hidden])
            log.info("keyword search over %d sections built in %.1f s", len(searcher.sections),
                     time.monotonic() - started)
            _searchers[key] = searcher
        return _searchers[key]


def searcher_for(libraries: list[str], kb_id: str | None = None, hidden: tuple[str, ...] = ()) -> Searcher:
    """The Knowledge Base alone when an id is given (it found 11 of 15 test questions, 14 with filters; keyword
    search 4, and a merged list 9: eval/SEARCH-RESULTS.md). Keyword search only if the Knowledge Base fails."""
    if not kb_id:
        return keyword_searcher(libraries, hidden)
    try:
        from library_build.kb import KnowledgeBaseSearcher
        searcher = FallbackSearcher(KnowledgeBaseSearcher(kb_id), lambda: keyword_searcher(libraries, hidden))
    except Exception:
        log.exception("the Knowledge Base searcher could not start; using keyword search")
        return keyword_searcher(libraries, hidden)
    return WithoutSources(searcher, hidden) if hidden else searcher


def find_kb_id() -> str | None:
    """The id of the library's Knowledge Base, looked up by name with the signed-in session, or None."""
    try:
        from library_build.kb import find_kb_id as lookup
        return lookup()
    except Exception as error:
        log.warning("the Knowledge Base could not be looked up (%s); using keyword search", type(error).__name__)
        return None


def lesson_store(data: Files, memory_id: str | None = None):
    """The lesson store, or None if it cannot start (a run then goes on without lessons)."""
    try:
        from memory.store import open_lesson_store
        return open_lesson_store(data, memory_id=memory_id)
    except Exception:
        log.exception("the lesson store could not start; runs go on without lessons")
        return None
