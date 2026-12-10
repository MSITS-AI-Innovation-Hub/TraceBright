"""Section reads in a run come from an in-memory copy of each library, not from one S3 read per section."""
from core.files import LocalFiles
from core.sources import SourceStore
from agents.stores import LibraryMirror, run_store, clear_mirrors
from core.runs import RunFiles


class CountingFiles(LocalFiles):
    def __init__(self, root):
        super().__init__(root)
        self.reads = 0
        self.listings = 0

    def read(self, key):
        self.reads += 1
        return super().read(key)

    def keys(self, prefix=""):
        self.listings += 1
        return super().keys(prefix)


def _library(tmp_path, section):
    place = tmp_path / "library"
    store = SourceStore(LocalFiles(place))
    store.put(section)
    for section_id in ("361.4", "361.41"):
        store.put(section.model_copy(update={"section_id": section_id, "citation": f"34 CFR {section_id}"}))
    other = section.model_copy(update={"source_id": "34-cfr-3610", "section_id": "1.1", "citation": "34 CFR 3610.1"})
    store.put(other)
    store.rebuild_index()
    store.write_bundle()
    return place


def test_mirror_answers_section_reads_and_listings_from_memory(tmp_path, section):
    place = _library(tmp_path, section)
    base = CountingFiles(place)
    mirror = LibraryMirror(base)
    reads_after_load = base.reads
    store = SourceStore(mirror)
    assert store.get("34-cfr-361#361.47").text == section.text
    assert [s for s, _ in store.list_source("34-cfr-361")] == ["361.4", "361.41", "361.47"]
    assert store.list_source("34-cfr-3610") == [("1.1", section.heading)]
    assert store.get("34-cfr-361#361.999") is None
    assert base.reads == reads_after_load and base.listings == 0


def test_mirror_falls_back_for_files_outside_the_bundle(tmp_path, section):
    place = _library(tmp_path, section)
    store = SourceStore(LibraryMirror(LocalFiles(place)))
    assert store.find_by_citation("34 CFR 361.41").section_id == "361.41"


def test_library_without_a_bundle_is_read_directly(tmp_path, section):
    place = tmp_path / "plain"
    SourceStore(LocalFiles(place)).put(section)
    store = SourceStore(LibraryMirror(LocalFiles(place)))
    assert store.get("34-cfr-361#361.47") == section


def test_run_store_uses_mirrors_and_keeps_hidden_sources_out(tmp_path, section):
    clear_mirrors()
    place = _library(tmp_path, section)
    runs = RunFiles(LocalFiles(tmp_path / "data"), "run-1")
    store = run_store(runs, [str(place)], hidden=("34-cfr-3610",))
    assert store.get("34-cfr-361#361.41").citation == "34 CFR 361.41"
    assert store.get("34-cfr-3610#1.1") is None
    assert store.list_source("34-cfr-3610") == []
