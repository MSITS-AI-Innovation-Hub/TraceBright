"""Documents MDRS staff add to the library (POST /library), kept in the data files apart from the built library.

One file a document, written once and never changed: `added/{source_id}.json` holds its source record, who added it
and when, and its sections with their exact text. A rebuild of the library never touches `added/`. Removing a
document moves its file to `added-removed/`, so a draft that quoted it can still show and check those words; no new
draft sees it.

An added document is an MDRS manual (`jurisdiction` mdrs, `kind` manual), in force because staff vouch for it by
adding it. So it is one of MDRS's own working papers for the outside rule (agents/openrouter.py), exactly as the
manuals and drafts MDRS gave the team.

Every draft lists `added/` once when it starts (agents/added.py). With nothing there, nothing about the draft changes.
"""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Iterator

from pydantic import BaseModel, ValidationError

from core.files import Files
from core.layers import MemoryFiles
from core.sources import Section, SourceRecord, _file_name, citation_key, plain_source_id

log = logging.getLogger(__name__)

FOLDER = "added"
REMOVED = "added-removed"
ID_START = "added-"
MOST = 50
KIND = "manual"
JURISDICTION = "mdrs"
INDEX = "index/citations.json"


class Added(BaseModel):
    """Who added a document, when, and from which file."""
    on: str          # ISO time
    file_name: str
    by: str = "staff"


class AddedDocument(BaseModel):
    source: SourceRecord
    added: Added
    sections: list[Section]
    removed: str | None = None  # ISO time, once removed

    @property
    def source_id(self) -> str:
        return self.source.source_id


def is_added(source_id: str) -> bool:
    return source_id.startswith(ID_START) and plain_source_id(source_id)


def key_of(source_id: str, removed: bool = False) -> str:
    return f"{REMOVED if removed else FOLDER}/{source_id}.json"


def _where(files: Files) -> str:
    """Which data files these are, so documents read from one place are never taken for another's."""
    root = getattr(files, "root", None)
    if root is not None:
        return str(root)
    bucket = getattr(files, "bucket", None)
    if bucket is not None:
        return f"s3://{bucket}/{getattr(files, 'prefix', '')}"
    return f"id:{id(files)}"


class Shelf:
    """The added documents, each read once per process: a document's file never changes once written."""

    def __init__(self, workers: int = 8):
        self._kept: dict[tuple[str, str], AddedDocument] = {}
        self._lock = threading.Lock()
        self._workers = workers

    def _read(self, files: Files, key: str, fresh: bool = False) -> AddedDocument | None:
        """The document in the file; one read before is used unless `fresh` (the file may have been removed)."""
        place = (_where(files), key)
        with self._lock:
            if place in self._kept and not fresh:
                return self._kept[place]
        data = files.read(key)
        if data is None:
            return None
        try:
            document = AddedDocument.model_validate(data)
        except ValidationError:
            log.warning("%s could not be read as an added document; left out", key)
            return None
        with self._lock:
            self._kept[place] = document
        return document

    def documents(self, files: Files, removed: bool = False) -> list[AddedDocument]:
        """Every document staff have added and not removed (with `removed`, the removed ones too), oldest first.
        One listing; each file is read only the first time."""
        keys = [key for key in files.keys(FOLDER) if key.count("/") == 1]
        if removed:
            keys += [key for key in files.keys(REMOVED) if key.count("/") == 1]
        if not keys:
            return []
        with ThreadPoolExecutor(max_workers=min(self._workers, len(keys))) as pool:
            found = [document for document in pool.map(lambda key: self._read(files, key), keys) if document]
        return sorted(found, key=lambda document: (document.added.on, document.source_id))

    def one(self, files: Files, source_id: str, removed: bool = False) -> AddedDocument | None:
        """One document by its id, read again (another instance may have removed it); with `removed`, also one removed
        since."""
        if not is_added(source_id):
            return None
        document = self._read(files, key_of(source_id), fresh=True)
        if document is None and removed:
            document = self._read(files, key_of(source_id, removed=True))
        return document


SHELF = Shelf()


def documents(files: Files, removed: bool = False) -> list[AddedDocument]:
    return SHELF.documents(files, removed)


def one(files: Files, source_id: str, removed: bool = False) -> AddedDocument | None:
    return SHELF.one(files, source_id, removed)


def _section_key(section: Section) -> str:
    return f"sections/{section.source_id}/{_file_name(section.section_id)}.json"


def index_of(documents: list[AddedDocument]) -> dict[str, str]:
    return {citation_key(section.citation): section.ref for document in documents for section in document.sections}


def layer(documents: list[AddedDocument]) -> MemoryFiles:
    """The documents as one more library, read-only, for a draft's store: sources/, sections/ and the citation index,
    in the shape every check reads."""
    data: dict[str, Any] = {}
    for document in documents:
        data[f"sources/{document.source_id}.json"] = document.source.model_dump()
        for section in document.sections:
            data[_section_key(section)] = section.model_dump()
    data[INDEX] = index_of(documents)
    return MemoryFiles(data)


class AddedFiles:
    """The added documents as a library's files, read only when asked for, for the API's own checks (a staff edit on
    save, the Word file, help on an open item). With `removed`, documents removed since are read too, so a draft that
    quoted one keeps those words. A section of any other source is not here, and asking costs nothing."""

    def __init__(self, files: Files, removed: bool = False):
        self.files = files
        self.removed = removed
        self._seen: dict[str, AddedDocument | None] = {}  # read once for the request this serves

    def _document(self, source_id: str) -> AddedDocument | None:
        if not is_added(source_id):
            return None
        if source_id not in self._seen:
            self._seen[source_id] = one(self.files, source_id, self.removed)
        return self._seen[source_id]

    def _all(self) -> list[AddedDocument]:
        return documents(self.files, self.removed)

    def read(self, key: str) -> Any | None:
        parts = key.split("/")
        if key == INDEX:
            return index_of(self._all())
        if len(parts) == 2 and parts[0] == "sources" and parts[1].endswith(".json"):
            document = self._document(parts[1].removesuffix(".json"))
            return document.source.model_dump() if document else None
        if len(parts) == 3 and parts[0] == "sections":
            document = self._document(parts[1])
            for section in document.sections if document else []:
                if _section_key(section) == key:
                    return section.model_dump()
        return None

    def keys(self, prefix: str = "") -> Iterator[str]:
        parts = [part for part in prefix.strip("/").split("/") if part]
        if parts[:1] == ["sections"] and len(parts) == 2:
            chosen = [document] if (document := self._document(parts[1])) else []
        elif parts in ([], ["sections"], ["sources"]):
            chosen = self._all()
        else:
            return iter(())
        found = []
        for document in chosen:
            if parts[:1] != ["sections"]:
                found.append(f"sources/{document.source_id}.json")
            if parts[:1] != ["sources"]:
                found += [_section_key(section) for section in document.sections]
        start = "/".join(parts)
        return iter(sorted(key for key in found if not start or key.startswith(f"{start}/")))

    def child(self, prefix: str) -> MemoryFiles:
        return layer(self._all()).child(prefix)

    def write(self, key: str, value) -> None:
        raise PermissionError("the added documents are read-only here")

    def delete(self, key: str) -> None:
        raise PermissionError("the added documents are read-only here")

    def newest(self, prefix: str = ""):
        return None
