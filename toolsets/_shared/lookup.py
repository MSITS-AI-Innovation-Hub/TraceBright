"""Helpers every toolset uses: turn failures into plain sentences, find stored sections, suggest near matches."""
import difflib
import functools
import logging
import threading

from core.runs import RunContext
from core.search import KeywordSearcher, Searcher
from core.sources import Section, citation_key
from toolsets._shared.capture import ToolError

log = logging.getLogger(__name__)

UNEXPECTED = ("That lookup failed for a reason TraceBright did not expect. "
              "Try different words or another source.")


def guarded(function):
    """Run a tool and return its text. A known problem becomes one plain sentence, never an exception."""
    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except ToolError as error:
            return error.message
        except Exception:
            log.exception("tool %s failed", function.__name__)
            return UNEXPECTED
    return wrapper


def find_stored(run: RunContext, *citations: str) -> Section | None:
    for citation in citations:
        found = run.store.find_by_citation(citation)
        if found:
            return found
    return None


def _index(run: RunContext) -> dict[str, str]:
    store = run.store
    index = store.files.read(store.INDEX)
    if index is None:
        store.rebuild_index()
        index = store.files.read(store.INDEX) or {}
    return index


def stored_citations(run: RunContext, containing: tuple[str, ...] = ()) -> dict[str, str]:
    """Normalized citation to section ref, optionally only those containing one of the words."""
    index = _index(run)
    if not containing:
        return index
    return {key: ref for key, ref in index.items() if any(word in key for word in containing)}


def nearest_citations(run: RunContext, wanted: str, searcher: Searcher | None = None, count: int = 3,
                      containing: tuple[str, ...] = ()) -> list[Section]:
    """The stored sections whose citations look most like the one asked for."""
    keys = stored_citations(run, containing)
    target = citation_key(wanted)

    def closeness(key: str) -> tuple[int, float]:
        shared = 0
        for a, b in zip(key, target):
            if a != b:
                break
            shared += 1
        return shared, difflib.SequenceMatcher(None, key, target).ratio()

    ranked = sorted(keys, key=closeness, reverse=True)[:count]
    found = [run.store.get(keys[key]) for key in ranked]
    found = [section for section in found if section]
    best = difflib.SequenceMatcher(None, ranked[0], target).ratio() if ranked else 0
    if searcher is not None and best < 0.5:
        hits = searcher.search(wanted, max_results=count)
        by_search = [run.store.get(hit.section_ref) for hit in hits]
        found = [section for section in by_search if section] or found
    return found[:count]


def suggestions_text(wanted: str, sections: list[Section]) -> str:
    if not sections:
        return f"Nothing in the library matches '{wanted}'. Try different words."
    lines = [f"No section found for '{wanted}'. The nearest citations are:"]
    lines += [f"{number}. {section.citation} ({section.heading}) [ref {section.ref}]"
              for number, section in enumerate(sections, 1)]
    lines.append("Read one of these by its citation or ref.")
    return "\n".join(lines)


class LazySearcher:
    """The injected searcher, or a keyword search over the run's store built when first needed."""

    def __init__(self, run: RunContext, searcher: Searcher | None):
        self._run = run
        self._searcher = searcher
        self._lock = threading.Lock()

    def get(self) -> Searcher:
        with self._lock:
            if self._searcher is None:
                self._searcher = KeywordSearcher.from_store(self._run.store)
            return self._searcher
