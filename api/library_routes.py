"""The citation panel and the Library page: one section's text, the list of sources, and one source's sections
(their numbers, short citations and headings, without their text)."""
import threading
import time
import weakref
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from core.added import is_added
from core.files import Files
from core.runs import RunFiles
from core.sources import Section, SourceStore, _file_name, plain_source_id

from api import added_routes
from api.catalogue import catalogue_for, hidden_key, layers_of
from api.http import Response
from api.run_index import RUN_ID
from api.services import Failure, Services
from api.wire import LIBRARY_LIST, LIBRARY_TEXT

NOT_IN_LIBRARY = "This section is not in the TraceBright library."
SOURCE_NOT_IN_LIBRARY = "This source is not in the TraceBright library."
SECTION_SECONDS = 300  # library text changes only when the library is uploaded again
SECTIONS_KEPT = 2000

_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="sections")


class _Kept:
    """Sections found in one library, for a few minutes. Only found sections are kept."""

    def __init__(self):
        self.lock = threading.Lock()
        self.items: OrderedDict[str, tuple[float, dict]] = OrderedDict()

    def get(self, key: str) -> dict | None:
        with self.lock:
            item = self.items.get(key)
            if item is None or time.monotonic() - item[0] >= SECTION_SECONDS:
                return None
            self.items.move_to_end(key)
            return item[1]

    def put(self, key: str, value: dict) -> None:
        with self.lock:
            self.items[key] = (time.monotonic(), value)
            self.items.move_to_end(key)
            while len(self.items) > SECTIONS_KEPT:
                self.items.popitem(last=False)

    def clear(self) -> None:
        with self.lock:
            self.items.clear()


_kept: "weakref.WeakKeyDictionary[SourceStore, _Kept]" = weakref.WeakKeyDictionary()
_kept_lock = threading.Lock()


def _kept_for(store: SourceStore) -> _Kept:
    with _kept_lock:
        if store not in _kept:
            kept = _kept[store] = _Kept()
            catalogue_for(store).listeners.append(kept.clear)
        return _kept[store]


def _first(layers: list[Files], key: str) -> Any | None:
    """The first layer's copy of the file, reading the layers at the same time."""
    if len(layers) == 1:
        return layers[0].read(key)
    for value in _pool.map(lambda layer: layer.read(key), layers):
        if value is not None:
            return value
    return None


def _from_library(store: SourceStore, key: str) -> dict | None:
    kept = _kept_for(store)
    value = kept.get(key)
    if value is None:
        layers, hidden = layers_of(store)
        value = None if hidden_key(key, hidden) else _first(layers, key)
        if value is not None:
            kept.put(key, value)
    return value


def get_section(services: Services, request, source_id: str, section_id: str) -> dict:
    """A section of the library, or, with ?run=<run id>, one that run saved from the web. What the run saved
    comes first, as when the run checked it; it is read every time, because a run in progress can still save."""
    if not plain_source_id(source_id) or ".." in section_id or "/" in section_id:
        raise Failure(404, NOT_IN_LIBRARY)
    key = f"sections/{source_id}/{_file_name(section_id)}.json"
    run_id = (request.query or {}).get("run")
    saved = None
    if run_id and RUN_ID.match(run_id) and ".." not in run_id:
        saved = _pool.submit(RunFiles(services.files, run_id).files.child("store").read, key)
    # A document staff added (and, for a draft's own read, one removed since it quoted it), else the built library.
    data = (added_routes.section_file(services, source_id, section_id, removed=bool(run_id)) if is_added(source_id)
            else _from_library(services.library, key))
    own = saved.result() if saved is not None else None
    if own is not None:
        data = own
    if not isinstance(data, dict) or data.get("section_id") != section_id or data.get("source_id") != source_id:
        raise Failure(404, NOT_IN_LIBRARY)
    shown = Section.model_validate(data).model_dump(mode="json")
    # The library's words change only when it is rebuilt; what a run saved is asked for every time.
    return Response(200, shown, cache=None if run_id else LIBRARY_TEXT)


def get_library(services: Services, request) -> dict:
    """The built library's rows as made and kept (api/catalogue.py), then the documents staff added, each with
    `added`; and whether staff may add one here."""
    built = catalogue_for(services.library).rows(services.library, services.files)
    return Response(200, {"sources": [*built, *added_routes.rows(services)], "gaps": services.gaps,
                          "can_add": added_routes.upload_on()}, cache=LIBRARY_LIST)


def get_library_source(services: Services, request, source_id: str) -> dict:
    """One source of the Library page's list: its sections in order, each as its id, a short label and its
    heading. Never their text, which GET /sections gives one at a time. Made when first asked for and kept with
    the list (api/catalogue.py), so a repeat is one lookup; a new instance reads the source's own saved file."""
    if not plain_source_id(source_id):
        raise Failure(404, SOURCE_NOT_IN_LIBRARY)
    if is_added(source_id):
        sections = added_routes.source_sections(services, source_id)
        if sections is None:
            raise Failure(404, SOURCE_NOT_IN_LIBRARY)
        return Response(200, {"source_id": source_id, "sections": sections}, cache=LIBRARY_TEXT)
    sections = catalogue_for(services.library).source_sections(services.library, services.files, source_id)
    if sections is None:
        raise Failure(404, SOURCE_NOT_IN_LIBRARY)
    return Response(200, {"source_id": source_id, "sections": sections}, cache=LIBRARY_TEXT)
