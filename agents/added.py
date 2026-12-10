"""The documents staff added to the library (core/added.py), as a draft reads them.

When a draft starts, `added/` in the data files is listed once (each document's file is read only the first time in
this process). The documents the draft may use become one more read-only library in its store, so every check reads
their sections exactly as any other source's, and one more searcher: keyword search over the library and the added
sections together, whose added hits are put among the Knowledge Base's at the place they rank. No Knowledge Base
ingestion is needed, so a document is found by the very next draft.

With no added documents nothing is added: the draft's store, searcher, prompts and search results are the same.
"""
import logging
import threading

from core import added as shelf
from core.added import AddedDocument
from core.files import Files
from core.search import KeywordSearcher, SearchHit, Searcher

log = logging.getLogger(__name__)

KEPT = 2  # keyword searchers over the library and one set of added documents, kept in this process


def documents(data: Files) -> list[AddedDocument]:
    """The documents staff have added and not removed. A listing that fails leaves them out of this draft, said in
    the log; the draft goes on with the library."""
    try:
        return shelf.documents(data)
    except Exception:
        log.exception("the documents staff added could not be listed; this draft goes on without them")
        return []


def visible(documents: list[AddedDocument], hidden=()) -> list[AddedDocument]:
    """Those the draft may use: not hidden from it (by the outside rule, or by the request)."""
    hide = set(hidden)
    return [document for document in documents if document.source_id not in hide]


def store_layers(documents: list[AddedDocument]) -> tuple:
    """What to put after the libraries in a draft's store: the documents as one more library, or nothing."""
    return (shelf.layer(documents),) if documents else ()


_keyword: dict[tuple, KeywordSearcher] = {}
_keyword_lock = threading.Lock()


def keyword_with(libraries: list[str], hidden: tuple, documents: list[AddedDocument]) -> KeywordSearcher:
    """Keyword search over the libraries and these documents together, built from the library's own keyword search
    (made once per process) and kept for the last few sets of documents."""
    from agents.stores import keyword_searcher
    key = (tuple(libraries), tuple(sorted(hidden)), tuple(document.source_id for document in documents))
    with _keyword_lock:
        found = _keyword.get(key)
    if found is not None:
        return found
    base = keyword_searcher(libraries, tuple(hidden))
    found = base.with_more([section for document in documents for section in document.sections])
    with _keyword_lock:
        while len(_keyword) >= KEPT:
            _keyword.pop(next(iter(_keyword)))
        _keyword[key] = found
    return found


class WithAdded:
    """The library's searcher, with the added documents found by words. A search that could reach them (no filter,
    or the filter of MDRS manuals) also asks keyword search over the library and the documents together; an added
    section among its best is put into the answer at the place it ranks there. Every other search is the library's
    alone."""

    def __init__(self, searcher: Searcher, keyword: KeywordSearcher, ids: set[str]):
        self.searcher = searcher  # named so a fall back to keyword search is still seen (agents/assist.py)
        self.keyword = keyword
        self.ids = frozenset(ids)

    def search(self, query, jurisdiction=None, kind=None, max_results=8) -> list[SearchHit]:
        hits = self.searcher.search(query, jurisdiction=jurisdiction, kind=kind, max_results=max_results)
        if (jurisdiction and jurisdiction != shelf.JURISDICTION) or (kind and kind != shelf.KIND):
            return hits
        ranked = self.keyword.search(query, jurisdiction=jurisdiction, kind=kind, max_results=max_results)
        ours = [(place, hit) for place, hit in enumerate(ranked) if hit.section_ref.partition("#")[0] in self.ids]
        if not ours:
            return hits
        refs = {hit.section_ref for _, hit in ours}
        merged = [hit for hit in hits if hit.section_ref not in refs]
        for place, hit in ours:
            merged.insert(min(place, len(merged)), hit)
        return merged[:max_results]


def with_added(searcher: Searcher | None, libraries: list[str], hidden: tuple, documents: list[AddedDocument]):
    """The draft's searcher with the documents it may use, or the searcher itself when there are none. Where search
    is by words alone, the one keyword search covers both."""
    if not documents:
        return searcher
    keyword = keyword_with(libraries, hidden, documents)
    if searcher is None or isinstance(searcher, KeywordSearcher):
        return keyword
    return WithAdded(searcher, keyword, {document.source_id for document in documents})
