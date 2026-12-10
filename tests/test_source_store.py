import json

import pytest

from core.files import LocalFiles, S3Files, open_files
from core.runs import RunFiles, RunStatus, now
from core.sources import SourceRecord, SourceStore, citation_key, open_store, split_ref


class FakeS3:
    """Just enough of the S3 client for the store: put, get, and listing by prefix."""

    def __init__(self):
        self.objects = {}

    def put_object(self, Bucket, Key, Body, **_):
        self.objects[(Bucket, Key)] = Body

    def get_object(self, Bucket, Key):
        class Body:
            def __init__(self, data): self.data = data
            def read(self): return self.data
        return {"Body": Body(self.objects[(Bucket, Key)])}  # a missing key raises KeyError

    def get_paginator(self, _name):
        objects = self.objects

        class Pages:
            def paginate(self, Bucket, Prefix):
                keys = sorted(k for b, k in objects if b == Bucket and k.startswith(Prefix))
                yield {"Contents": [{"Key": k} for k in keys]}
        return Pages()


@pytest.fixture(params=["folder", "s3"])
def store(request, tmp_path):
    if request.param == "folder":
        return open_store(str(tmp_path / "library"))
    return SourceStore(S3Files("test-bucket", "library", FakeS3()))


def test_put_then_get(store, section):
    ref = store.put(section)
    assert ref == "34-cfr-361#361.47"
    assert store.get(ref) == section


def test_unknown_reference_is_none(store, section):
    store.put(section)
    assert store.get("34-cfr-361#361.999") is None
    assert store.get("no-such-source#1") is None
    assert store.get("not a reference") is None


def test_sections_sharing_a_prefix_stay_apart(store, section):
    for section_id in ("361.4", "361.41", "361.410"):
        store.put(section.model_copy(update={"section_id": section_id, "citation": f"34 CFR {section_id}",
                                             "heading": f"Heading {section_id}"}))
    assert store.get("34-cfr-361#361.4").heading == "Heading 361.4"
    assert store.get("34-cfr-361#361.41").heading == "Heading 361.41"
    assert store.get("34-cfr-361#361.410").heading == "Heading 361.410"
    assert len(store.list_source("34-cfr-361")) == 3


@pytest.mark.parametrize("written", [
    "34 CFR 361.47", "34 CFR § 361.47", "34 C.F.R. 361.47", "34 cfr 361.47",
    "34 CFR 361.47 (Record of services)", " 34  CFR  §361.47. ",
])
def test_find_by_citation_accepts_common_forms(store, section, written):
    store.put(section)
    store.rebuild_index()
    assert store.find_by_citation(written) == section


def test_find_by_citation_tells_similar_numbers_apart(store, section):
    store.put(section)
    store.put(section.model_copy(update={"section_id": "361.4", "citation": "34 CFR 361.4", "heading": "Other"}))
    store.rebuild_index()
    assert store.find_by_citation("34 CFR 361.4").heading == "Other"
    assert store.find_by_citation("34 CFR 361.470") is None


def test_citation_key_keeps_paragraphs_and_rule_numbers():
    assert citation_key("34 CFR 361.41(b)") != citation_key("34 CFR 361.41")
    assert citation_key("Miss. Admin. Code, Title 32, Part 21, Rule 1.1.4 (Case File Documentation)") == \
        citation_key("Miss. Admin. Code Title 32 Part 21 Rule 1.1.4")
    assert citation_key("Mississippi Code § 25-65-9") == citation_key("Mississippi Code 25-65-9")


def test_two_ids_that_would_share_a_file_are_refused(store, section):
    store.put(section.model_copy(update={"section_id": "Rule 1.1"}))
    with pytest.raises(ValueError, match="same file name"):
        store.put(section.model_copy(update={"section_id": "Rule/1.1"}))


def test_source_records(store):
    record = SourceRecord(source_id="34-cfr-361", title="34 CFR Part 361", url="https://www.ecfr.gov/",
                          retrieved="2026-11-26", status="in_force", kind="law", jurisdiction="federal")
    store.put_source(record)
    assert store.get_source("34-cfr-361") == record
    assert store.list_sources() == [record]
    with pytest.raises(ValueError):
        SourceRecord(**{**record.model_dump(), "source_id": "34 CFR 361"})


def test_split_ref_rejects_bad_input():
    assert split_ref("a#b") == ("a", "b")
    for bad in ("a", "#b", "a#"):
        with pytest.raises(ValueError):
            split_ref(bad)


def test_local_files_refuse_to_leave_their_folder(tmp_path):
    files = LocalFiles(tmp_path / "data")
    with pytest.raises(ValueError):
        files.write("../outside.json", {})


def test_open_files_picks_by_location(tmp_path):
    assert isinstance(open_files(str(tmp_path)), LocalFiles)
    s3 = open_files("s3://my-bucket/library", client=FakeS3())
    assert (s3.bucket, s3.prefix) == ("my-bucket", "library")


def test_run_files_keep_runs_apart(tmp_path, draft):
    files = LocalFiles(tmp_path)
    one, two = RunFiles(files, "run-1"), RunFiles(files, "run-2")
    one.write("draft", draft)
    assert one.draft() == draft
    assert two.draft() is None
    assert json.loads((tmp_path / "runs/run-1/draft.json").read_text())["run_id"] == "run-test"


def test_fail_closes_a_run_with_a_plain_reason(tmp_path):
    runs = RunFiles(LocalFiles(tmp_path), "run-1")
    status = RunStatus(run_id="run-1", request="Draft a procedure", state="researching", started=now(), updated=now())
    runs.fail(status, "researcher_timeout", saved="The plan and two findings.", angle="Mississippi rules")
    saved = runs.status()
    assert saved.state == "failed"
    assert saved.error.message == "The research on Mississippi rules ran out of time. What it had found is included."
    assert saved.error.saved == "The plan and two findings."


def test_local_files_delete(tmp_path):
    files = LocalFiles(tmp_path)
    files.write("a/b.json", {"x": 1})
    files.delete("a/b.json")
    assert files.read("a/b.json") is None
    files.delete("a/b.json")  # deleting twice is fine


def test_parallel_writes_to_one_file_do_not_collide(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    files = LocalFiles(tmp_path)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: files.write("index.json", {"i": i}), range(64)))
    assert files.read("index.json")["i"] in range(64)
    assert not list(tmp_path.glob("*.tmp"))
