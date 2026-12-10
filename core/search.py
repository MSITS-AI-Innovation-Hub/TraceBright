"""Finding sections by meaning or by words. The Knowledge Base and a local keyword index share this shape."""
import logging
import math
import re
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from typing import Protocol

from pydantic import BaseModel

from core.files import READ_WORKERS
from core.sources import Section, SourceStore


class SearchHit(BaseModel):
    section_ref: str
    citation: str
    heading: str
    snippet: str
    status: str
    score: float


class Searcher(Protocol):
    def search(self, query: str, jurisdiction: str | None = None, kind: str | None = None,
               max_results: int = 8) -> list[SearchHit]: ...


_WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)*")
_STOP = frozenset("a an and are as at be by for from has have in is it its of on or that the this to was "
                  "were will with must shall may each any all not no".split())


def words(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.casefold()) if w not in _STOP]


def snippet(text: str, query: str, length: int = 300) -> str:
    """The part of the text around the first query word, so a hit shows why it matched."""
    lowered = text.casefold()
    positions = [lowered.find(w) for w in words(query) if lowered.find(w) >= 0]
    start = max(0, min(positions) - 80) if positions else 0
    return re.sub(r"\s+", " ", text[start:start + length]).strip()


def read_sections(store: SourceStore, workers: int = READ_WORKERS) -> list[Section]:
    """Every section of the store, file by file. Files are read in parallel, which matters in S3."""
    keys = list(store.files.keys("sections"))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        data = list(pool.map(store.files.read, keys))
    return [Section.model_validate(item) for item in data if item]


class KeywordSearcher:
    """BM25 over every section in a store. Used for local runs and tests, and as a fallback
    when the Knowledge Base is not reachable."""

    def __init__(self, sections: list[Section]):
        self.sections = sections
        self.docs = [Counter(words(f"{s.citation} {s.heading} {s.text}")) for s in sections]
        self.lengths = [sum(d.values()) for d in self.docs]
        self.average = (sum(self.lengths) / len(self.lengths)) if self.lengths else 1.0
        frequency = Counter(w for d in self.docs for w in d)
        total = len(self.docs)
        self.idf = {w: math.log(1 + (total - n + 0.5) / (n + 0.5)) for w, n in frequency.items()}
        self.frequency = frequency

    def with_more(self, sections: list[Section]) -> "KeywordSearcher":
        """A searcher over these sections and a few more, made without counting the first ones again: the
        documents staff added, searched with the library's own word counts (agents/added.py)."""
        more = object.__new__(KeywordSearcher)
        docs = [Counter(words(f"{s.citation} {s.heading} {s.text}")) for s in sections]
        more.sections = [*self.sections, *sections]
        more.docs = [*self.docs, *docs]
        more.lengths = [*self.lengths, *(sum(d.values()) for d in docs)]
        more.average = (sum(more.lengths) / len(more.lengths)) if more.lengths else 1.0
        more.frequency = self.frequency + Counter(w for d in docs for w in d)
        total = len(more.docs)
        more.idf = {w: math.log(1 + (total - n + 0.5) / (n + 0.5)) for w, n in more.frequency.items()}
        return more

    @classmethod
    def from_store(cls, store: SourceStore) -> "KeywordSearcher":
        return cls(read_sections(store))

    def search(self, query, jurisdiction=None, kind=None, max_results=8):
        terms = words(query)
        scored = []
        for i, (section, doc) in enumerate(zip(self.sections, self.docs)):
            if jurisdiction and section.jurisdiction != jurisdiction:
                continue
            if kind and section.kind != kind:
                continue
            score = 0.0
            for term in terms:
                count = doc.get(term, 0)
                if count:
                    norm = count + 1.2 * (0.25 + 0.75 * self.lengths[i] / self.average)
                    score += self.idf.get(term, 0) * count * 2.2 / norm
            if score > 0:
                scored.append((score, section))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [SearchHit(section_ref=s.ref, citation=s.citation, heading=s.heading,
                          snippet=snippet(s.text, query), status=s.status, score=round(score, 3))
                for score, s in scored[:max_results]]


log = logging.getLogger(__name__)


class FallbackSearcher:
    """The first searcher (the Knowledge Base) alone while it answers. If it fails, the fallback (keyword
    search, built only then) answers that query and every later one in this process."""

    def __init__(self, primary: Searcher, make_fallback):
        self.primary = primary
        self.make_fallback = make_fallback
        self.failed = False
        self._fallback: Searcher | None = None

    def _backup(self) -> Searcher:
        if self._fallback is None:
            self._fallback = self.make_fallback()
        return self._fallback

    def search(self, query, jurisdiction=None, kind=None, max_results=8):
        if not self.failed:
            try:
                return self.primary.search(query, jurisdiction=jurisdiction, kind=kind, max_results=max_results)
            except Exception as error:
                log.warning("%s failed (%s); using keyword search from now on", type(self.primary).__name__,
                            type(error).__name__)
                self.failed = True
        return self._backup().search(query, jurisdiction=jurisdiction, kind=kind, max_results=max_results)


class WithoutSources:
    """A searcher that never returns sections of the hidden sources, for running a request as if they were not held."""

    def __init__(self, searcher: Searcher, hidden: tuple[str, ...]):
        self.searcher = searcher
        self.hidden = frozenset(hidden)

    def search(self, query, jurisdiction=None, kind=None, max_results=8):
        hits = self.searcher.search(query, jurisdiction=jurisdiction, kind=kind, max_results=max_results + 8)
        return [h for h in hits if h.section_ref.partition("#")[0] not in self.hidden][:max_results]
