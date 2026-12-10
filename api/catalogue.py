"""The Library page's list of sources, and each source's list of sections, made once for each version of the
libraries and kept.

Made file by file it took about 15 s in the cloud: 237 source records, a listing of 6,484 sections and the
headings of the first sections of each source, over 900 reads. It is now made with each library's bundle file
(every section in one read, the file the agent already loads), saved with the libraries' version in
cache/library.json in the data files, and kept in memory.

A source's sections (their numbers, short citations and headings, never their text) come from the same bundle
files. They are made only when a source is first opened, not with the list, and saved apart from it in
cache/library-sections.json, so the list stays as small and fast as before. When the list was just made, its
bundle reads are kept until the sections are made, so the bundle is not read twice.

Each source's sections are also saved on their own (cache/library-sections/{source}.json, with the version they
were made for) the first time that source is asked for, so a new instance answers a source with the version check
and one small read instead of reading every source's sections.

A library's version is its list of source records and its bundle file: their ETags in S3, or times and sizes in
a folder. Both change whenever the library is rebuilt and uploaded (library_build writes the bundle with the
sections). Checking the version costs one listing and one HEAD per library, at most every few minutes. The list
and the sections share that check."""
import hashlib
import json
import logging
import os
import re
import threading
import time
import weakref
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any, Callable

from pydantic import ValidationError

from core.files import Files, LocalFiles, S3Files
from core.layers import LayeredFiles, MemoryFiles
from core.sources import SourceRecord, SourceStore, _file_name

log = logging.getLogger(__name__)

CACHE_KEY = "cache/library.json"
SECTIONS_KEY = "cache/library-sections.json"
SOURCE_SECTIONS_KEY = "cache/library-sections/{source_id}.json"
RECHECK_SECONDS = 300
SAMPLE_HEADINGS = 4
FORMAT = 1  # change when the rows change shape, so a saved list in the old shape is not used
SECTIONS_FORMAT = 1  # the same for the saved sections
READ_WORKERS = 16


# -- the layers of a library store ---------------------------------------------------------------------

def layers_of(store: SourceStore) -> tuple[list[Files], frozenset[str]]:
    """The folders a store reads, first wins, and the sources it hides. An empty in-memory top (where a
    store keeps what it writes) holds nothing to list."""
    files = store.files
    if isinstance(files, LayeredFiles):
        layers, hidden = [files.top, *files.bases], files.hidden
    else:
        layers, hidden = [files], frozenset()
    return [layer for layer in layers if not _empty_memory(layer)], frozenset(hidden)


def _empty_memory(layer: Files) -> bool:
    return isinstance(layer, MemoryFiles) and not any(layer.keys("sources")) and not any(layer.keys("sections"))


def hidden_key(key: str, hidden: frozenset[str]) -> bool:
    """The same rule as core.layers.LayeredFiles: sections/<source>/... and sources/<source>.json."""
    parts = key.split("/")
    if len(parts) < 2 or not hidden:
        return False
    if parts[0] == "sections":
        return parts[1] in hidden
    if parts[0] == "sources":
        return parts[1].removesuffix(".json") in hidden
    return False


# -- versions ---------------------------------------------------------------------------------------

def _missing(error: Exception) -> bool:
    code = str(getattr(error, "response", {}).get("Error", {}).get("Code", ""))
    return code in ("404", "NoSuchKey", "NotFound")


def _s3_root(layer: S3Files) -> str:
    return f"{layer.prefix}/" if layer.prefix else ""


def _s3_listing(layer: S3Files, folder: str) -> list:
    pages = layer.client.get_paginator("list_objects_v2").paginate(Bucket=layer.bucket, Prefix=_s3_root(layer) + folder)
    return [(item["Key"], item.get("ETag", "")) for page in pages for item in page.get("Contents", [])]


def _s3_bundle(layer: S3Files) -> str | None:
    try:
        return layer.client.head_object(Bucket=layer.bucket, Key=_s3_root(layer) + SourceStore.BUNDLE).get("ETag", "")
    except Exception as error:
        if not _missing(error):
            raise
        return None


def _local_version(layer: LocalFiles) -> list:
    def stats(folder: str) -> list:
        base = layer.root / folder
        found = []
        for path in sorted(base.rglob("*.json")) if base.is_dir() else []:
            stat = path.stat()
            found.append((path.relative_to(layer.root).as_posix(), stat.st_mtime_ns, stat.st_size))
        return found

    bundle = layer.root / SourceStore.BUNDLE
    if bundle.is_file():
        stat = bundle.stat()
        sections: Any = [stat.st_mtime_ns, stat.st_size]
    else:
        sections = stats("sections")
    return ["folder", str(layer.root.resolve()), stats("sources"), sections]


def _layer_version(layer: Files) -> list | None:
    if isinstance(layer, S3Files):
        bundle = _s3_bundle(layer)
        sections = bundle if bundle is not None else _s3_listing(layer, "sections/")
        return ["s3", layer.bucket, _s3_root(layer), _s3_listing(layer, "sources/"), sections]
    if isinstance(layer, LocalFiles):
        return _local_version(layer)
    return None


def version_of(layers: list[Files], hidden: frozenset[str], pool: ThreadPoolExecutor) -> str | None:
    """One string that changes whenever any layer's sources or sections change; None when a layer cannot say.
    The libraries are asked side by side, each one's two requests in turn on one connection: on a new Lambda
    instance a second connection costs more (its TLS handshake, on a small share of a CPU) than the wait it saves."""
    parts = list(pool.map(_layer_version, layers))
    if any(part is None for part in parts):
        return None
    text = json.dumps([FORMAT, SAMPLE_HEADINGS, sorted(hidden), parts])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


# -- reading the bundles ----------------------------------------------------------------------------

Outline = tuple[str, str, str, str]  # source id, section id, citation, heading


def read_outline(layer: Files) -> dict[str, Outline] | None:
    """Section file name to (source id, section id, citation, heading) for every section in the layer's bundle
    file; None without one. The text is not kept."""
    bundle = layer.read(SourceStore.BUNDLE)
    if not isinstance(bundle, list):
        return None
    found: dict[str, Outline] = {}
    for item in bundle:
        if isinstance(item, dict) and item.get("source_id") and item.get("section_id"):
            source_id, section_id = str(item["source_id"]), str(item["section_id"])
            found[f"sections/{source_id}/{_file_name(section_id)}.json"] = (
                source_id, section_id, str(item.get("citation") or ""), str(item.get("heading") or ""))
    return found


# -- making the rows --------------------------------------------------------------------------------

def _record(layer: Files, key: str) -> dict | None:
    try:
        return SourceRecord.model_validate(layer.read(key)).model_dump(mode="json")
    except ValidationError:
        log.warning("source record %s could not be read; left out of the library list", key)
        return None


def _covers(headings: list[str], total: int) -> str:
    shown = headings[:3]
    more = total - len(shown)
    text = "; ".join(shown)
    return f"{text}; and {more} more" if shown and more > 0 else text


def build_rows(layers: list[Files], hidden: frozenset[str], pool: ThreadPoolExecutor,
               bundles: list[dict[str, Outline] | None] | None = None) -> list[dict]:
    """The rows as the page shows them: each source record with a short "covers" line from the headings of its
    first sections and its number of sections. Where layers hold the same file, the first one counts.
    `bundles` are the layers' bundle files already read with read_outline; without them they are read here."""
    if bundles is None:
        bundles = list(pool.map(read_outline, layers))
    owner: dict[str, int] = {}  # section file -> the first layer holding it
    for position, (layer, bundle) in enumerate(zip(layers, bundles)):
        for key in (bundle if bundle is not None else layer.keys("sections")):
            if key not in owner and not hidden_key(key, hidden):
                owner[key] = position
    by_source: dict[str, list[str]] = {}
    for key in owner:
        parts = key.split("/")
        if len(parts) >= 3:
            by_source.setdefault(parts[1], []).append(key)

    source_keys: dict[str, int] = {}
    for position, layer in enumerate(layers):
        for key in layer.keys("sources"):
            if key not in source_keys and not hidden_key(key, hidden):
                source_keys[key] = position
    records = list(pool.map(lambda key: _record(layers[source_keys[key]], key), source_keys))

    def heading(key: str) -> str:
        position = owner[key]
        bundle = bundles[position]
        if bundle is not None:
            return bundle[key][3].strip()
        return ((layers[position].read(key) or {}).get("heading") or "").strip()

    def first_headings(source_id: str) -> list[str]:
        seen: list[str] = []
        for key in sorted(by_source.get(source_id, []))[:SAMPLE_HEADINGS]:
            text = heading(key)
            if text and text not in seen:
                seen.append(text)
        return seen

    kept = [record for record in records if record]
    headings = list(pool.map(lambda record: first_headings(record["source_id"]), kept))
    rows = [{**record, "covers": _covers(first, len(by_source.get(record["source_id"], []))),
             "section_count": len(by_source.get(record["source_id"], []))}
            for record, first in zip(kept, headings)]
    rows.sort(key=lambda row: row["title"].lower())
    return rows


# -- each source's sections -----------------------------------------------------------------------------

_RUNS = re.compile(r"[0-9]+|[^0-9]+")


def section_order(section_id: str) -> tuple:
    """A sort key that puts section ids in their natural order: runs of digits compare as numbers and the rest as
    lower-case text, so 361.2 comes before 361.10 and p3-2 before p3-10. Equal keys fall back to the plain id."""
    parts = []
    for run in _RUNS.findall(section_id):
        if run[0] in "0123456789":
            digits = run.lstrip("0")
            parts.append((0, len(digits), digits))  # a number with more digits is larger
        else:
            parts.append((1, 0, run.lower()))
    return tuple(parts), section_id


def short_labels(citations: list[str]) -> list[str]:
    """The short citation or number for each of one source's sections, in the same order. Each citation loses the
    words every citation of the source starts with, cut back to just after a ", " or else a space:
    "34 CFR 361.1" gives "361.1" and "GAO Government Auditing Standards, ¶ 4.01" gives "¶ 4.01". A source with
    one citation keeps it whole, and so does a citation that would be left empty. An empty citation stays empty."""
    named = [citation for citation in citations if citation]
    if len(set(named)) < 2:
        return list(citations)
    shared = os.path.commonprefix(named)
    comma = shared.rfind(", ")
    shared = shared[:comma + 2] if comma >= 0 else shared[:shared.rfind(" ") + 1]
    labels = []
    for citation in citations:
        label = citation[len(shared):].strip().removeprefix(",").removesuffix(",").strip()
        labels.append(label or citation)
    return labels


def _file_outline(layer: Files, key: str) -> Outline | None:
    """A section file's outline, as read_outline gives it from a bundle; None for a file GET /sections would not
    serve (its ids do not match its name)."""
    try:
        data = layer.read(key)
    except ValueError:
        log.warning("section file %s could not be read; left out of its source's sections", key)
        return None
    parts = key.split("/")
    if not isinstance(data, dict) or len(parts) != 3 or data.get("source_id") != parts[1] or not data.get("section_id"):
        return None
    section_id = str(data["section_id"])
    if f"{_file_name(section_id)}.json" != parts[2]:
        return None
    return parts[1], section_id, str(data.get("citation") or ""), str(data.get("heading") or "")


def _listing(found: list[tuple[str, str, str]]) -> list[dict]:
    """(section id, citation, heading) of one source as the page shows them: in order, labelled, no text."""
    found.sort(key=lambda item: section_order(item[0]))
    labels = short_labels([citation for _, citation, _ in found])
    return [{"section_id": section_id, "label": label or section_id, "heading": heading.strip()}
            for (section_id, _, heading), label in zip(found, labels)]


def build_sections(layers: list[Files], hidden: frozenset[str], pool: ThreadPoolExecutor, source_ids: list[str],
                   bundles: list[dict[str, Outline] | None] | None = None) -> dict[str, list[dict]]:
    """Each listed source's sections in order, each with its short label and heading and never its text. Where
    layers hold the same section file, the first one counts. A layer without a bundle file is read file by file
    (a local library still being built). A listed source with no sections has an empty list. `bundles` are as
    for build_rows."""
    if bundles is None:
        bundles = list(pool.map(read_outline, layers))
    owner: dict[str, Outline | None] = {}  # section file -> the first layer's outline of it
    for layer, bundle in zip(layers, bundles):
        if bundle is None:
            keys = [key for key in layer.keys("sections") if key not in owner and not hidden_key(key, hidden)]
            bundle = dict(zip(keys, pool.map(partial(_file_outline, layer), keys)))
        for key, outline in bundle.items():
            if key not in owner and not hidden_key(key, hidden):
                owner[key] = outline
    by_source: dict[str, list[tuple[str, str, str]]] = {source_id: [] for source_id in source_ids}
    for outline in owner.values():
        if outline is not None and outline[0] in by_source:
            by_source[outline[0]].append(outline[1:])
    return {source_id: _listing(found) for source_id, found in by_source.items()}


# -- kept between requests ----------------------------------------------------------------------------

class Catalogue:
    """The rows and the sections of one library store. Both are checked against the libraries' version by one
    check, at most every RECHECK_SECONDS. The sections are made only when they are first asked for."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self._lock = threading.Lock()
        self._version: str | None = None
        self._checked: float | None = None  # when the version was last asked; None before the first time
        self._rows: list[dict] | None = None
        self._sections: dict[str, list[dict]] | None = None
        self._bundles: list | None = None  # the bundles read to make the rows, kept until the sections are made
        self._each: dict[str, list[dict]] = {}  # sources answered from their own saved file, for this version
        self.listeners: list[Callable[[], None]] = []  # told when the library changed

    def _fresh(self) -> bool:
        return self._checked is not None and self.clock() - self._checked < RECHECK_SECONDS

    def _check(self, layers: list[Files], hidden: frozenset[str], pool: ThreadPoolExecutor) -> str | None:
        """Ask the libraries' version, and forget what was made for another one."""
        version = version_of(layers, hidden, pool)
        with self._lock:
            changed = self._version is not None and version != self._version
            if version is None or version != self._version:
                self._rows = self._sections = self._bundles = None
                self._each = {}
            self._version, self._checked = version, self.clock()
        if changed:
            for listener in self.listeners:
                listener()
        return version

    def rows(self, store: SourceStore, data: Files | None) -> list[dict]:
        """The Library page's list of sources."""
        with self._lock:
            if self._rows is not None and self._fresh():
                return self._rows
            fresh, version = self._fresh(), self._version
        layers, hidden = layers_of(store)
        bundles = None
        with ThreadPoolExecutor(max_workers=READ_WORKERS) as pool:
            if not fresh:
                version = self._check(layers, hidden, pool)
                with self._lock:
                    if self._rows is not None:
                        return self._rows
            saved = _saved(data, version, CACHE_KEY)
            rows = saved.get("sources") if saved is not None else None
            if not isinstance(rows, list):
                started = time.monotonic()
                bundles = list(pool.map(read_outline, layers))
                rows = build_rows(layers, hidden, pool, bundles)
                log.info("library list made: %d sources in %.1f s", len(rows), time.monotonic() - started)
                if version is not None:
                    _save(data, CACHE_KEY, {"version": version, "sources": rows})
        with self._lock:
            if self._version == version:
                self._rows = rows
                if bundles is not None and self._sections is None:
                    self._bundles = bundles
        return rows

    def version(self, store: SourceStore) -> str | None:
        """The libraries' version, asked again when it is due."""
        with self._lock:
            if self._fresh():
                return self._version
        layers, hidden = layers_of(store)
        with ThreadPoolExecutor(max_workers=READ_WORKERS) as pool:
            return self._check(layers, hidden, pool)

    def source_sections(self, store: SourceStore, data: Files | None, source_id: str) -> list[dict] | None:
        """One listed source's sections; None for a source not in the list. A new instance reads that source's own
        saved file when it was made for this version of the libraries, and otherwise makes every source's sections
        (as `sections` does) and saves this source's for the next instance."""
        with self._lock:
            if self._fresh():
                if self._sections is not None:
                    return self._sections.get(source_id)
                if source_id in self._each:
                    return self._each[source_id]
        version = self.version(store)
        key = SOURCE_SECTIONS_KEY.format(source_id=source_id)
        saved = _saved(data, version, key)
        listed = saved.get("sections") if saved is not None and saved.get("format") == SECTIONS_FORMAT else None
        if isinstance(listed, list) and all(map(_entry, listed)):
            with self._lock:
                if self._version == version:
                    self._each[source_id] = listed
            return listed
        listed = self.sections(store, data).get(source_id)
        if listed is not None and version is not None:
            with self._lock:
                same = self._version == version
            if same:
                _save(data, key, {"version": version, "format": SECTIONS_FORMAT, "sections": listed})
        return listed

    def sections(self, store: SourceStore, data: Files | None) -> dict[str, list[dict]]:
        """Each listed source's sections, by source id. A source not in the list is not in it."""
        with self._lock:
            if self._sections is not None and self._fresh():
                return self._sections
        rows = self.rows(store, data)  # asks the version when it is due, for both
        with self._lock:
            if self._sections is not None:
                return self._sections
            version, bundles = self._version, self._bundles
        source_ids = [row["source_id"] for row in rows]
        sections = _saved_sections(data, version, source_ids)
        if sections is None:
            layers, hidden = layers_of(store)
            started = time.monotonic()
            with ThreadPoolExecutor(max_workers=READ_WORKERS) as pool:
                sections = build_sections(layers, hidden, pool, source_ids, bundles)
            log.info("library sections made: %d sections of %d sources in %.1f s",
                     sum(map(len, sections.values())), len(sections), time.monotonic() - started)
            if version is not None:
                _save(data, SECTIONS_KEY, {"version": version, "format": SECTIONS_FORMAT, "sections": sections})
        with self._lock:
            if self._version == version:
                self._sections, self._bundles = sections, None
        return sections


def _saved(data: Files | None, version: str | None, key: str) -> dict | None:
    """What was saved under the key for this version of the libraries; None when there is nothing to use."""
    if data is None or version is None:
        return None
    try:
        saved = data.read(key)
    except Exception:
        log.warning("%s could not be read; making it again", key, exc_info=True)
        return None
    return saved if isinstance(saved, dict) and saved.get("version") == version else None


def _entry(item: Any) -> bool:
    return isinstance(item, dict) and len(item) == 3 and all(
        isinstance(item.get(name), str) for name in ("section_id", "label", "heading"))


def _saved_sections(data: Files | None, version: str | None, source_ids: list[str]) -> dict | None:
    """The saved sections for this version, when they are whole and in the shape the route answers."""
    saved = _saved(data, version, SECTIONS_KEY)
    if saved is None:
        return None
    sections = saved.get("sections")
    if (saved.get("format") == SECTIONS_FORMAT and isinstance(sections, dict) and set(sections) == set(source_ids)
            and all(isinstance(listed, list) and all(map(_entry, listed)) for listed in sections.values())):
        return sections
    log.warning("%s is not in the expected shape; making the sections again", SECTIONS_KEY)
    return None


def _save(data: Files | None, key: str, value: dict) -> None:
    if data is None:
        return
    try:
        data.write(key, value)
    except Exception:  # only a shortcut: the answer is still given, and made again by the next instance
        log.warning("%s could not be saved", key, exc_info=True)


_catalogues: "weakref.WeakKeyDictionary[SourceStore, Catalogue]" = weakref.WeakKeyDictionary()
_catalogues_lock = threading.Lock()


def catalogue_for(store: SourceStore) -> Catalogue:
    with _catalogues_lock:
        if store not in _catalogues:
            _catalogues[store] = Catalogue()
        return _catalogues[store]
