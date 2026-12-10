"""The fast paths of the API give the same answers as reading everything, and never fail a request.

All data here is public (the fixture sections) or synthetic."""
import base64
import gzip
import json
import subprocess
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest

from api import catalogue, changes, library_routes, model_check, run_index, run_routes, wire
from api.model_check import ModelCheck
from api.router import Request, Response
from core.files import LocalFiles, S3Files
from core.layers import open_library
from core.runs import RunFiles, RunRequest, RunStatus, now
from core.settings import AWS_MODELS, MODELS
from core.sources import Section, SourceRecord, SourceStore
from tests.conftest import make_draft
from tests.fakeweb import load_fixture_sections
from tests.test_api import KEY, OPUS, Env, sent_with

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


def add_run(env, run_id, state="ready", title="Routine case review"):
    runs = RunFiles(env.files, run_id)
    stamp = now()
    runs.write("request", RunRequest(run_id=run_id, request="Draft a review procedure", model=OPUS))
    if state in ("ready", "finalized"):
        runs.write("draft", make_draft(run_id=run_id, title=title))
    runs.save_status(RunStatus(run_id=run_id, request="Draft a review procedure", state=state, model=OPUS,
                               started=stamp, updated=stamp))
    return runs


def count_summaries(monkeypatch):
    made = []
    real = run_routes._summary

    def counted(services, run_id):
        made.append(run_id)
        return real(services, run_id)

    monkeypatch.setattr(run_routes, "_summary", counted)
    return made


def old_list(services):
    """The run list as it was made before: every run's status and draft read on every request."""
    rows = [row for row in (run_routes._summary(services, run_id)
                            for run_id in run_routes.run_ids(services)[:run_index.KEPT]) if row]
    return sorted(rows, key=lambda row: row["started"], reverse=True)


# the run list

def test_the_run_list_matches_reading_every_run(env):
    for n in range(36):
        add_run(env, f"run-20261127-1200{n:02d}-aaaaaa", state="ready" if n % 3 else "researching")
    RunFiles(env.files, "run-20261127-130000-nostat").write("request", RunRequest(run_id="x", request="x"))
    expected = old_list(env.services)
    assert len(expected) == 36
    assert env.call("GET", "/runs").body == expected
    assert env.call("GET", "/runs").body == expected


def test_a_finished_run_is_read_again_only_when_its_files_change(env, monkeypatch):
    runs = env.ready_run()
    add_run(env, "run-b2", state="writing")
    made = count_summaries(monkeypatch)
    env.call("GET", "/runs")
    assert sorted(made) == ["run-a1", "run-b2"]
    made.clear()
    env.call("GET", "/runs")
    assert made == ["run-b2"]  # a run in progress can stall with time alone, so it is always read
    made.clear()
    env.call("PUT", "/runs/run-a1/draft", sent_with(runs, "The Program Auditor confirms the record of services."))
    rows = env.call("GET", "/runs").body
    assert sorted(made) == ["run-a1", "run-b2"]
    assert next(row for row in rows if row["run_id"] == "run-a1") == run_routes._summary(env.services, "run-a1")


def test_a_new_instance_starts_from_the_saved_list(env, monkeypatch):
    env.ready_run()
    add_run(env, "run-b2")
    first = env.call("GET", "/runs").body
    saved = env.files.read(run_index.CACHE_KEY)
    assert set(saved["runs"]) == {"run-a1", "run-b2"} and saved["version"] == run_index.code_version()
    env.services.files = LocalFiles(env.files.root)  # what a new Lambda instance sees
    made = count_summaries(monkeypatch)
    assert env.call("GET", "/runs").body == first and made == []
    env.services.files = LocalFiles(env.files.root)
    monkeypatch.setattr(run_index, "_code_version", "other-code")  # saved by other code: not used
    assert env.call("GET", "/runs").body == first and sorted(made) == ["run-a1", "run-b2"]


@pytest.mark.parametrize("saved", ["not json at all", json.dumps({"version": "x"}), json.dumps([1, 2])])
def test_a_broken_saved_list_is_ignored(env, saved):
    env.ready_run()
    path = env.files.root / run_index.CACHE_KEY
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(saved)
    env.services.files = LocalFiles(env.files.root)
    if saved == "not json at all":
        assert env.call("GET", "/runs").status == 200  # unreadable: made from the runs
    else:
        assert [row["run_id"] for row in env.call("GET", "/runs").body] == ["run-a1"]


def test_a_tampered_entry_is_not_used(env):
    env.ready_run()
    env.call("GET", "/runs")
    saved = env.files.read(run_index.CACHE_KEY)
    saved["runs"]["run-a1"]["summary"] = "not a row"
    env.files.write(run_index.CACHE_KEY, saved)
    env.services.files = LocalFiles(env.files.root)
    assert env.call("GET", "/runs").body[0]["run_id"] == "run-a1"


def test_the_list_is_answered_when_the_saved_list_cannot_be_written(env, monkeypatch):
    env.ready_run()
    real = LocalFiles.write

    def refuse(self, key, value):
        if key.startswith("cache/"):
            raise PermissionError("read-only")
        return real(self, key, value)

    monkeypatch.setattr(LocalFiles, "write", refuse)
    assert [row["run_id"] for row in env.call("GET", "/runs").body] == ["run-a1"]


class FakeS3:
    """Enough of list_objects_v2 and head_object for the listings: keys in order, StartAfter, Delimiter."""

    def __init__(self, objects: dict[str, str]):
        self.objects = dict(objects)
        self.calls: list[dict] = []

    def get_paginator(self, name):
        return self

    def paginate(self, Bucket, Prefix, StartAfter=None, Delimiter=None, PaginationConfig=None):
        self.calls.append({"Prefix": Prefix, "StartAfter": StartAfter, "Delimiter": Delimiter})
        keys = sorted(key for key in self.objects if key.startswith(Prefix) and (StartAfter is None or key > StartAfter))
        rolled = [key for key in keys if Delimiter and Delimiter in key[len(Prefix):]]
        folders = sorted({Prefix + key[len(Prefix):].split(Delimiter)[0] + Delimiter for key in rolled})
        return [{"CommonPrefixes": [{"Prefix": folder} for folder in folders],
                 "Contents": [{"Key": key, "ETag": self.objects[key], "Size": 1} for key in keys if key not in rolled]}]

    def head_object(self, Bucket, Key):
        if Key not in self.objects:
            error = Exception("Not Found")
            error.response = {"Error": {"Code": "404"}}
            raise error
        return {"ETag": self.objects[Key]}


def s3_runs(ids, without_status=()):
    objects = {}
    for run_id in ids:
        objects[f"data/runs/{run_id}/request.json"] = f"r-{run_id}"
        if run_id not in without_status:
            objects[f"data/runs/{run_id}/status.json"] = f"s-{run_id}"
    objects["data/runs/loose.json"] = "x"
    return objects


def test_in_s3_only_the_newest_runs_are_listed_and_odd_ids_sort_as_before():
    ids = [f"run-1{n:02d}" for n in range(40)] + ["run-1", "run-1-x", "run-10", "run-1.5"]
    client = FakeS3(s3_runs(ids, without_status=("run-139",)))
    files = S3Files("bucket", "data", client)
    expected = sorted((run_id for run_id in ids if run_id != "run-139"), reverse=True)[:30]
    found = run_index.newest(files, 30)
    assert [run_id for run_id, _ in found] == expected and all(found_print for _, found_print in found)
    client.calls.clear()
    again = run_index.newest(files, 30, known=[run_id for run_id, _ in found])
    assert again == found
    assert len(client.calls) == 1 and client.calls[0]["StartAfter"] == "data/runs/" + expected[-1]


def test_in_s3_many_runs_are_listed_in_parts_at_once_with_the_same_answer():
    ids = [f"run-3{n:03d}" for n in range(140)] + ["run-3", "run-3-x", "run-30", "run-3.5", "run-3050-y", "run-3050.1"]
    client = FakeS3(s3_runs(ids, without_status=("run-3139",)))
    for n in range(0, 140, 7):  # some runs saved pages from the web, rolled into one folder each
        client.objects[f"data/runs/run-3{n:03d}/store/sections/page.json"] = "c"
    files = S3Files("bucket", "data", client)
    whole = run_index.newest(files, 100)
    assert [run_id for run_id, _ in whole] == sorted((run_id for run_id in ids if run_id != "run-3139"), reverse=True)[:100]
    client.calls.clear()
    assert run_index.newest(files, 100, known=[run_id for run_id, _ in whole]) == whole
    assert len(client.calls) == 4  # four parts of 25 runs, listed at the same time
    client.objects["data/runs/run-3150/status.json"] = "s"  # a new run, after every cut
    client.objects["data/runs/run-3060/draft.json"] = "d"
    again = dict(run_index.newest(files, 100, known=[run_id for run_id, _ in whole]))
    assert "run-3150" in again and again["run-3060"] != dict(whole)["run-3060"] and len(again) == 100


def test_in_s3_a_changed_file_changes_the_fingerprint_and_a_deleted_run_falls_back():
    ids = [f"run-2{n:02d}" for n in range(35)]
    client = FakeS3(s3_runs(ids))
    files = S3Files("bucket", "data", client)
    before = dict(run_index.newest(files, 30))
    client.objects["data/runs/run-234/draft.json"] = "new"
    after = dict(run_index.newest(files, 30, known=sorted(before, reverse=True)))
    assert before["run-234"] != after["run-234"] and before["run-220"] == after["run-220"]
    known = sorted(before, reverse=True)
    for key in [key for key in client.objects if "/run-230/" in key]:
        del client.objects[key]
    found = run_index.newest(files, 30, known=known)
    assert [run_id for run_id, _ in found] == sorted((i for i in ids if i != "run-230"), reverse=True)[:30]


def test_in_s3_what_a_run_saved_from_the_web_is_not_listed_file_by_file():
    client = FakeS3(s3_runs(["run-301", "run-302"]))
    files = S3Files("bucket", "data", client)
    before = dict(run_index.newest(files, 30))
    for n in range(50):
        client.objects[f"data/runs/run-302/store/sections/capture-2026-11-27/page-{n}.json"] = "c"
    assert dict(run_index.newest(files, 30)) == before
    client.objects["data/runs/run-302/edited.json"] = "e"
    assert dict(run_index.newest(files, 30))["run-302"] != before["run-302"]


def test_run_ids_follow_the_same_rule_as_the_run_routes():
    assert run_index.RUN_ID.pattern == run_routes.RUN_ID.pattern


# lessons

def test_without_lessons_no_draft_is_read(env, monkeypatch):
    env.ready_run()
    monkeypatch.setattr("api.lesson_routes.drafts_used", lambda *args: pytest.fail("drafts were read"))
    assert env.call("GET", "/lessons").body == []


# the library list

def old_rows(store: SourceStore) -> list[dict]:
    """The library list as it was made before: every source and the first headings read file by file."""
    files = store.files
    counts: dict[str, list[str]] = {}
    for key in files.keys("sections"):
        parts = key.split("/")
        if len(parts) >= 3:
            counts.setdefault(parts[1], []).append(key)
    rows = []
    for key in files.keys("sources"):
        record = SourceRecord.model_validate(files.read(key)).model_dump(mode="json")
        section_keys = sorted(counts.get(record["source_id"], []))
        seen: list[str] = []
        for section_key in section_keys[:4]:
            heading = (files.read(section_key) or {}).get("heading", "").strip()
            if heading and heading not in seen:
                seen.append(heading)
        rows.append({**record, "covers": catalogue._covers(seen, len(section_keys)), "section_count": len(section_keys)})
    rows.sort(key=lambda row: row["title"].lower())
    return rows


def synthetic(source_id, n, heading="Synthetic rule"):
    return Section(source_id=source_id, section_id=f"{n}", citation=f"Synthetic {source_id} {n}",
                   heading=f"{heading} {n % 3}", text="Synthetic text.", kind="manual", jurisdiction="mdrs",
                   status="synthetic", url="https://example.org", retrieved="2026-11-27")


def libraries(tmp_path):
    """A public library from the fixture sections, with a bundle file, and a synthetic private one without."""
    public = SourceStore(LocalFiles(tmp_path / "public"))
    for section in load_fixture_sections():
        public.put(section)
    for source_id in sorted({section.source_id for section in load_fixture_sections()}):
        public.put_source(SourceRecord(source_id=source_id, title=source_id.upper(), url="https://www.ecfr.gov",
                                       retrieved="2026-11-26", status="in_force", kind="law", jurisdiction="federal"))
    public.write_bundle()
    private = SourceStore(LocalFiles(tmp_path / "private"))
    for source_id in ("crm-synthetic", "pol-synthetic", "34-cfr-361"):
        private.put_source(SourceRecord(source_id=source_id, title=f"Private {source_id}", url="https://example.org",
                                        retrieved="2026-11-27", status="synthetic", kind="manual", jurisdiction="mdrs"))
        for n in range(6):
            private.put(synthetic(source_id, n))
    return [str(tmp_path / "public"), str(tmp_path / "private")]


@pytest.mark.parametrize("hidden", [(), ("crm-synthetic",), ("34-cfr-361",)])
def test_the_library_list_matches_reading_every_file(tmp_path, hidden):
    store = open_library(libraries(tmp_path), hidden=hidden)
    data = LocalFiles(tmp_path / "data")
    rows = catalogue.Catalogue().rows(store, data)
    assert rows == old_rows(store)
    assert {row["source_id"] for row in rows}.isdisjoint(hidden)


def test_a_new_instance_takes_the_saved_library_list_and_a_changed_library_is_made_again(tmp_path, monkeypatch):
    places = libraries(tmp_path)
    data = LocalFiles(tmp_path / "data")
    first = catalogue.Catalogue().rows(open_library(places), data)
    monkeypatch.setattr(catalogue, "build_rows", lambda *args: pytest.fail("made again"))
    assert catalogue.Catalogue().rows(open_library(places), data) == first
    monkeypatch.undo()
    store = SourceStore(LocalFiles(places[1]))
    store.put_source(SourceRecord(source_id="pol-synthetic", title="Renamed manual", url="https://example.org",
                                  retrieved="2026-11-28", status="synthetic", kind="manual", jurisdiction="mdrs"))
    clock = [0.0]
    kept = catalogue.Catalogue(clock=lambda: clock[0])
    layered = open_library(places)
    assert "Renamed manual" in {row["title"] for row in kept.rows(layered, data)}
    store.put_source(SourceRecord(source_id="pol-synthetic", title="Renamed again", url="https://example.org",
                                  retrieved="2026-11-29", status="synthetic", kind="manual", jurisdiction="mdrs"))
    assert "Renamed again" not in {row["title"] for row in kept.rows(layered, data)}  # within the recheck time
    clock[0] = catalogue.RECHECK_SECONDS + 1
    assert "Renamed again" in {row["title"] for row in kept.rows(layered, data)}


def test_a_broken_source_record_is_left_out_and_the_page_still_loads(env):
    (env.services.library.files.root / "sources" / "bad.json").write_text(json.dumps({"source_id": "bad"}))
    body = env.call("GET", "/library").body
    assert [row["source_id"] for row in body["sources"]] == ["34-cfr-361"]


def test_the_library_version_in_s3_is_the_source_listing_and_the_bundle():
    client = FakeS3({"lib/sources/a.json": "1", "lib/bundle/sections.json": "b1", "lib/sections/a/1.json": "s"})
    layer = S3Files("bucket", "lib", client)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(4) as pool:
        first = catalogue.version_of([layer], frozenset(), pool)
        client.objects["lib/sections/a/1.json"] = "changed"   # the bundle is what counts
        assert catalogue.version_of([layer], frozenset(), pool) == first
        client.objects["lib/sources/a.json"] = "2"
        second = catalogue.version_of([layer], frozenset(), pool)
        del client.objects["lib/bundle/sections.json"]         # no bundle: the sections listing counts
        third = catalogue.version_of([layer], frozenset(), pool)
        assert len({first, second, third}) == 3
        assert catalogue.version_of([layer], frozenset({"a"}), pool) != third


# a source's sections

NOT_A_SOURCE = {"message": "This source is not in the TraceBright library."}


def test_a_label_is_the_short_citation_or_number():
    def labels(*citations):
        return catalogue.short_labels(list(citations))

    assert labels("34 CFR 361.1", "34 CFR 361.45") == ["361.1", "361.45"]
    assert labels("GAO Government Auditing Standards, ¶ 4.01", "GAO Government Auditing Standards, ¶ 4.02") == [
        "¶ 4.01", "¶ 4.02"]
    assert labels("OMB 2025 Compliance Supplement, p. 3-1", "OMB 2025 Compliance Supplement, p. 3-2") == [
        "p. 3-1", "p. 3-2"]
    assert labels("Miss. Admin. Code, Title 32, Part 3, contents",
                  "Miss. Admin. Code, Title 32, Part 3, Subpart 1, Chapter 1, Rule 1.00") == [
        "contents", "Subpart 1, Chapter 1, Rule 1.00"]
    assert labels("29 U.S.C. 796", "29 U.S.C. 796a") == ["796", "796a"]
    assert labels("Mississippi Code § 25-65-3", "Mississippi Code § 25-65-9") == ["25-65-3", "25-65-9"]
    assert labels("Program Evaluation OVR/OVRB Case Review Manual, CRM-1.1",
                  "Program Evaluation OVR/OVRB Case Review Manual, § Scoring") == ["CRM-1.1", "§ Scoring"]
    assert labels("RSA FAQ-22-03") == ["RSA FAQ-22-03"]                       # one section: the whole citation
    assert labels("RSA FAQ-22-03", "RSA FAQ-22-03") == ["RSA FAQ-22-03"] * 2
    assert labels("Case Review Manual, ", "Case Review Manual, 1") == ["Case Review Manual, ", "1"]  # nothing left
    assert labels("Synthetic 1", "Other 2") == ["Synthetic 1", "Other 2"]    # nothing shared
    assert labels("", "34 CFR 361.1", "34 CFR 361.2") == ["", "361.1", "361.2"]
    assert labels() == []


def test_sections_are_in_their_natural_order():
    def ordered(*ids):
        return sorted(ids, key=catalogue.section_order)

    assert ordered("361.10", "361.2", "361.1") == ["361.1", "361.2", "361.10"]
    assert ordered("p3-10", "p3-2") == ["p3-2", "p3-10"]
    assert ordered("sp1-ch1-1.00", "sp1-2", "contents") == ["contents", "sp1-2", "sp1-ch1-1.00"]
    assert ordered("455.100", "455.10", "455.2", "455.1") == ["455.1", "455.2", "455.10", "455.100"]
    assert ordered("Scoring", "CRM-10.1", "CRM-2.1") == ["CRM-2.1", "CRM-10.1", "Scoring"]
    assert ordered("1.00", "1.0", "a1", "A1") == ["1.0", "1.00", "A1", "a1"]  # equal keys: by the plain id


def old_sections(store: SourceStore) -> dict[str, list[dict]]:
    """Each source's sections read file by file through the store: the first layer's copy, hidden ones left out."""
    files = store.files
    answers = {}
    for key in files.keys("sources"):
        source_id = SourceRecord.model_validate(files.read(key)).source_id
        found = sorted((Section.model_validate(files.read(section_key))
                        for section_key in files.keys(f"sections/{source_id}/")),
                       key=lambda section: catalogue.section_order(section.section_id))
        labels = catalogue.short_labels([section.citation for section in found])
        answers[source_id] = [{"section_id": section.section_id, "label": label, "heading": section.heading.strip()}
                              for section, label in zip(found, labels)]
    return answers


def two_libraries(tmp_path):
    """libraries(), with two sections held by both and a source with no sections in the private one."""
    places = libraries(tmp_path)
    private = SourceStore(LocalFiles(places[1]))
    private.put(synthetic("34-cfr-361", 0).model_copy(update={
        "section_id": "361.47", "citation": "34 CFR 361.47", "heading": "Private copy of 361.47"}))
    private.put(synthetic("crm-synthetic", 0).model_copy(update={
        "section_id": "CRM-1.1", "citation": "Synthetic crm-synthetic CRM-1.1", "heading": "Private copy of CRM-1.1"}))
    private.put_source(SourceRecord(source_id="empty-synthetic", title="Empty synthetic", url="https://example.org",
                                    retrieved="2026-11-28", status="synthetic", kind="manual", jurisdiction="mdrs"))
    return places


@pytest.mark.parametrize("private_first", [False, True])
@pytest.mark.parametrize("hidden", [(), ("crm-synthetic",), ("34-cfr-361",)])
def test_a_sources_sections_match_reading_every_file(tmp_path, hidden, private_first):
    places = two_libraries(tmp_path / "libs")
    env = Env(tmp_path)
    env.services.library = open_library(places[::-1] if private_first else places, hidden=hidden)
    expected = old_sections(env.services.library)
    listed = [row["source_id"] for row in env.call("GET", "/library").body["sources"]]
    assert sorted(listed) == sorted(expected) and set(listed).isdisjoint(hidden)
    for source_id in listed:
        answer = env.call("GET", f"/library/{source_id}")
        assert answer.status == 200 and answer.body == {"source_id": source_id, "sections": expected[source_id]}
        assert all(set(item) == {"section_id", "label", "heading"} for item in answer.body["sections"])
    assert expected["empty-synthetic"] == []
    for source_id in hidden:
        assert env.call("GET", f"/library/{source_id}").body == NOT_A_SOURCE
    if "34-cfr-361" not in hidden:
        sections = env.call("GET", "/library/34-cfr-361").body["sections"]
        (copy,) = [item for item in sections if item["section_id"] == "361.47"]
        assert copy["heading"] == ("Private copy of 361.47" if private_first else "Record of services")
        assert [item["section_id"] for item in sections][:3] == ["0", "1", "2"]  # digits before 361.12
        assert copy["label"] == "34 CFR 361.47"  # no words shared with "Synthetic 34-cfr-361 0": whole citations


def test_an_unknown_hidden_or_odd_source_id_is_not_found(tmp_path):
    env = Env(tmp_path)
    env.services.library = open_library(libraries(tmp_path / "libs"), hidden=("crm-synthetic",))
    for path in ("/library/no-such-source", "/library/crm-synthetic", "/library/..", "/library/%2e%2e",
                 "/library/..%2fdata", "/library/34-CFR-361", "/library/.pol-synthetic"):
        answer = env.call("GET", path)
        assert (answer.status, answer.body) == (404, NOT_A_SOURCE), path
    assert env.call("GET", "/library/pol-synthetic").status == 200


def test_a_new_instance_takes_the_saved_sections_and_a_changed_library_is_made_again(tmp_path, monkeypatch):
    places = libraries(tmp_path)
    data = LocalFiles(tmp_path / "data")
    first = catalogue.Catalogue().sections(open_library(places), data)
    saved, listed = data.read(catalogue.SECTIONS_KEY), data.read(catalogue.CACHE_KEY)
    assert saved["sections"] == first and saved["version"] == listed["version"]
    assert set(listed) == {"version", "sources"}  # the list's own file is as it was
    monkeypatch.setattr(catalogue, "build_sections", lambda *args: pytest.fail("made again"))
    monkeypatch.setattr(catalogue, "read_outline", lambda *args: pytest.fail("a bundle was read"))
    assert catalogue.Catalogue().sections(open_library(places), data) == first
    monkeypatch.undo()
    clock, changed = [0.0], []
    kept = catalogue.Catalogue(clock=lambda: clock[0])
    kept.listeners.append(lambda: changed.append(True))
    layered = open_library(places)
    assert len(kept.sections(layered, data)["pol-synthetic"]) == 6
    SourceStore(LocalFiles(places[1])).put(synthetic("pol-synthetic", 7))
    assert len(kept.sections(layered, data)["pol-synthetic"]) == 6  # within the recheck time
    clock[0] = catalogue.RECHECK_SECONDS + 1
    assert [item["section_id"] for item in kept.sections(layered, data)["pol-synthetic"]][-2:] == ["5", "7"]
    assert changed == [True]
    assert data.read(catalogue.SECTIONS_KEY)["sections"]["pol-synthetic"][-1]["section_id"] == "7"


def test_the_list_does_not_make_the_sections_and_each_bundle_is_read_once(tmp_path, monkeypatch):
    env = Env(tmp_path)
    env.services.library = open_library(libraries(tmp_path / "libs"))
    reads = []
    real_read, real_build = catalogue.read_outline, catalogue.build_sections
    monkeypatch.setattr(catalogue, "read_outline", lambda layer: reads.append(layer) or real_read(layer))
    monkeypatch.setattr(catalogue, "build_sections", lambda *args: pytest.fail("made with the list"))
    monkeypatch.setattr(catalogue, "_saved_sections", lambda *args: pytest.fail("read with the list"))
    assert env.call("GET", "/library").status == 200
    assert len(reads) == 2 and not (env.files.root / catalogue.SECTIONS_KEY).exists()
    monkeypatch.setattr(catalogue, "build_sections", real_build)
    monkeypatch.setattr(catalogue, "_saved_sections", lambda *args: None)
    assert env.call("GET", "/library/34-cfr-361").status == 200
    assert len(reads) == 2  # the bundles read for the list were used again
    assert (env.files.root / catalogue.SECTIONS_KEY).exists()


@pytest.mark.parametrize("broken", ["not json", "a list", "not a listing", "with text", "a source short",
                                    "another format"])
def test_a_broken_saved_sections_file_is_ignored(tmp_path, broken):
    places = libraries(tmp_path / "libs")
    data = LocalFiles(tmp_path / "data")
    expected = catalogue.Catalogue().sections(open_library(places), data)
    path = data.root / catalogue.SECTIONS_KEY
    saved = json.loads(path.read_text(encoding="utf-8"))
    sections = saved["sections"]
    if broken == "not json":
        path.write_text("not json at all")
    elif broken == "a list":
        path.write_text(json.dumps([1, 2]))
    else:
        if broken == "not a listing":
            sections["34-cfr-361"] = "x"
        elif broken == "with text":
            sections["34-cfr-361"][0]["text"] = "Synthetic text."
        elif broken == "a source short":
            del sections["pol-synthetic"]
        else:
            saved["format"] = catalogue.SECTIONS_FORMAT + 1
        path.write_text(json.dumps(saved))
    assert catalogue.Catalogue().sections(open_library(places), data) == expected


def test_the_sections_are_answered_when_they_cannot_be_saved(env, monkeypatch):
    real = LocalFiles.write

    def refuse(self, key, value):
        if key.startswith("cache/"):
            raise PermissionError("read-only")
        return real(self, key, value)

    monkeypatch.setattr(LocalFiles, "write", refuse)
    answer = env.call("GET", "/library/34-cfr-361")
    assert answer.status == 200 and len(answer.body["sections"]) == 7


def test_a_repeat_reads_nothing(env):
    counting = CountingFiles(env.services.library.files)
    env.services.library = SourceStore(counting)
    first = env.call("GET", "/library/34-cfr-361").body
    assert counting.reads
    counting.reads.clear()
    assert env.call("GET", "/library/34-cfr-361").body == first and counting.reads == []


def test_a_changed_library_still_clears_the_kept_section_text(tmp_path, monkeypatch):
    env = Env(tmp_path)
    places = libraries(tmp_path / "libs")
    env.services.library = open_library(places)
    assert env.call("GET", "/library/pol-synthetic").body["sections"][1]["heading"] == "Synthetic rule 1"
    assert env.call("GET", "/sections/pol-synthetic/1").body["heading"] == "Synthetic rule 1"
    SourceStore(LocalFiles(places[1])).put(synthetic("pol-synthetic", 1, heading="Changed rule"))
    assert env.call("GET", "/sections/pol-synthetic/1").body["heading"] == "Synthetic rule 1"  # kept a while
    monkeypatch.setattr(catalogue, "RECHECK_SECONDS", 0)
    assert env.call("GET", "/library/pol-synthetic").body["sections"][1]["heading"] == "Changed rule 1"
    assert env.call("GET", "/sections/pol-synthetic/1").body["heading"] == "Changed rule 1"


# sections

class CountingFiles:
    def __init__(self, inner):
        self.inner, self.reads = inner, []

    def read(self, key):
        self.reads.append(key)
        return self.inner.read(key)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_a_library_section_is_kept_for_a_while(env):
    counting = CountingFiles(env.services.library.files)
    env.services.library = SourceStore(counting)
    first = env.call("GET", "/sections/34-cfr-361/361.47").body
    assert env.call("GET", "/sections/34-cfr-361/361.47").body == first
    assert counting.reads.count("sections/34-cfr-361/361.47.json") == 1


def test_what_a_run_saved_comes_first_and_is_read_every_time(env):
    env.ready_run()
    assert env.api.handle(Request("GET", "/sections/34-cfr-361/361.47", headers={"x-access-key": KEY},
                                  query={"run": "run-a1"})).body["origin"] == "library"
    saved = SourceStore(RunFiles(env.files, "run-a1").files.child("store"))
    copy = SourceStore(LocalFiles(env.services.library.files.root)).get("34-cfr-361#361.47")
    saved.put(copy.model_copy(update={"text": "Saved by the run.", "origin": "web_found"}))
    answer = env.api.handle(Request("GET", "/sections/34-cfr-361/361.47", headers={"x-access-key": KEY},
                                    query={"run": "run-a1"}))
    assert answer.body["text"] == "Saved by the run." and answer.body["origin"] == "web_found"
    assert env.call("GET", "/sections/34-cfr-361/361.47").body["origin"] == "library"


def test_a_hidden_source_is_not_served(tmp_path):
    env = Env(tmp_path)
    env.services.library = open_library(libraries(tmp_path / "libs"), hidden=("crm-synthetic",))
    assert env.call("GET", "/sections/crm-synthetic/1").status == 404
    assert env.call("GET", "/sections/pol-synthetic/1").status == 200


# the model check

def test_the_model_check_is_shared_between_instances(tmp_path):
    shared = LocalFiles(tmp_path)
    calls = []
    first, second = (ModelCheck(lambda m: calls.append(m) or True) for _ in range(2))
    first.share(shared)
    second.share(shared)
    assert first.available() == second.available()
    assert len(calls) == len(AWS_MODELS)


def test_the_menu_may_use_an_older_answer_but_starting_a_run_does_not(tmp_path):
    clock, wall, calls = [0.0], [1000.0], []
    check = ModelCheck(lambda m: calls.append(m) or True, clock=lambda: clock[0], wall=lambda: wall[0])
    check.share(LocalFiles(tmp_path))
    check.available()
    clock[0] += 1200
    wall[0] += 1200
    check.available(model_check.MENU_SECONDS)
    assert len(calls) == len(AWS_MODELS)
    check.available()
    assert len(calls) == 2 * len(AWS_MODELS)


def test_a_failed_run_makes_every_instance_check_again(tmp_path):
    shared = LocalFiles(tmp_path)
    calls = []
    first, second = (ModelCheck(lambda m: calls.append(m) or True) for _ in range(2))
    first.share(shared)
    second.share(shared)
    first.available()
    second.available()
    first.check_again()
    second._checked -= model_check.TTL_SECONDS  # the second instance's own answer has aged
    second.available(model_check.MENU_SECONDS)
    assert len(calls) == 2 * len(AWS_MODELS)


def test_a_model_that_does_not_answer_in_time_is_left_off(monkeypatch):
    monkeypatch.setattr(model_check, "CHECK_SECONDS", 0.2)
    slow = threading.Event()

    def answers(model_id):
        if model_id == MODELS[0].model_id:
            slow.wait(5)
        return True

    started = time.monotonic()
    found = ModelCheck(answers).available()
    slow.set()
    assert time.monotonic() - started < 2
    assert [m.model_id for m in found] == [m.model_id for m in sorted(AWS_MODELS, key=lambda m: m.rank)][1:]


# the wire

def get(path="/library", **headers):
    return Request("GET", path, headers=headers)


def test_a_get_answer_has_an_etag_and_a_repeat_costs_no_body():
    response = Response(200, {"sources": ["a"] * 10})
    status, headers, body = wire.encode(get(), response)
    assert status == 200 and headers["etag"].startswith('W/"') and headers["cache-control"] == "private, no-cache"
    assert json.loads(body) == response.body
    status, headers2, body = wire.encode(get(**{"if-none-match": headers["etag"]}), response)
    assert (status, body, headers2["etag"]) == (304, b"", headers["etag"])
    assert wire.encode(get(**{"if-none-match": '"other"'}), response)[0] == 200
    assert wire.encode(Request("PUT", "/runs/x/draft"), response)[1].get("etag") is None


def test_large_bodies_are_gzipped_when_the_caller_accepts_it():
    big = Response(200, {"text": "record of services " * 500})
    status, headers, body = wire.encode(get(**{"accept-encoding": "gzip, br"}), big)
    assert headers["content-encoding"] == "gzip" and json.loads(gzip.decompress(body)) == big.body
    assert "content-encoding" not in wire.encode(get(), big)[1]
    assert "content-encoding" not in wire.encode(get(**{"accept-encoding": "gzip"}), Response(200, {"a": 1}))[1]
    result = wire.lambda_result(get(**{"accept-encoding": "gzip"}), big)
    assert result["isBase64Encoded"] is True and json.loads(gzip.decompress(base64.b64decode(result["body"]))) == big.body


def test_text_that_utf8_cannot_carry_is_still_sent():
    odd = json.loads('{"text": "half a pair \\ud800 and \\u00a7 361.47"}')
    status, _, body = wire.encode(get(), Response(200, odd))
    assert status == 200 and json.loads(body) == odd


def test_the_lambda_answer_for_options_and_errors_is_as_before():
    assert wire.lambda_result(Request("OPTIONS", "/runs"), Response(204)) == {
        "statusCode": 204, "headers": {"content-type": "application/json"}, "body": ""}
    result = wire.lambda_result(get(), Response(404, {"message": "Not here."}))
    assert result == {"statusCode": 404, "headers": {"content-type": "application/json"}, "body": '{"message":"Not here."}'}


def test_the_local_server_sends_gzip_and_answers_a_repeat_with_304(env):
    import urllib.error
    import urllib.request
    from tests.test_api import serve
    env.services.gaps = [{"topic": "A gap", "text": "Text that is long enough to be worth packing. " * 40}]
    server, base = serve(env)
    try:
        request = urllib.request.Request(base + "/library", headers={"x-access-key": KEY, "Accept-Encoding": "gzip"})
        with urllib.request.urlopen(request, timeout=5) as answer:
            assert answer.headers["Content-Encoding"] == "gzip"
            assert json.loads(gzip.decompress(answer.read()))["sources"][0]["source_id"] == "34-cfr-361"
            etag = answer.headers["ETag"]
        again = urllib.request.Request(base + "/library", headers={"x-access-key": KEY, "If-None-Match": etag})
        with pytest.raises(urllib.error.HTTPError) as unchanged:
            urllib.request.urlopen(again, timeout=5)
        assert unchanged.value.code == 304
        wrong = urllib.request.Request(base + "/library", headers={"x-access-key": "wrong", "If-None-Match": etag})
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(wrong, timeout=5)
        assert refused.value.code == 401  # the key is checked before anything else
    finally:
        server.shutdown()


# starting up

def test_the_other_routes_start_without_the_run_routes():
    code = ("import sys, api.router, api.library_routes, api.lesson_routes, api.model_routes; "
            "assert 'api.run_routes' not in sys.modules and 'export.word' not in sys.modules, 'loaded'")
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


# what is kept while nothing changes through the API (api/changes.py)

def count_listings(monkeypatch):
    listed = []
    real = run_index.newest

    def counted(files, limit, known=()):
        listed.append(limit)
        return real(files, limit, known)

    monkeypatch.setattr(run_index, "newest", counted)
    return listed


def test_every_request_that_is_not_a_read_leaves_a_new_token(env):
    runs = env.ready_run()
    assert changes.token(env.files) is None
    env.call("GET", "/runs")
    assert changes.token(env.files) is None  # a read changes nothing
    env.call("PUT", "/runs/run-a1/draft", sent_with(runs, "The Program Auditor confirms the record of services."))
    first = changes.token(env.files)
    env.call("PUT", "/runs/run-a1/archive", {"archived": "not a flag"})  # refused, and still marked
    assert first and changes.token(env.files) not in (None, first)
    before = changes.token(env.files)
    env.call("PUT", "/runs/run-a1/archive", {"archived": True}, key="wrong")  # not let in: nothing was done
    assert changes.token(env.files) == before


def test_a_new_instance_writes_the_first_note_and_leaves_an_existing_one_alone(env):
    assert changes.token(env.files) is None
    changes.begin(env.files)
    first = changes.token(env.files)
    assert first
    changes.begin(env.files)
    assert changes.token(env.files) == first


def test_the_run_list_is_listed_again_only_after_a_change_or_a_minute(env, monkeypatch):
    runs = env.ready_run()
    add_run(env, "run-b2", state="writing")
    changes.mark(env.files)
    listed, made = count_listings(monkeypatch), count_summaries(monkeypatch)
    first = env.call("GET", "/runs").body
    assert len(listed) == 1
    made.clear()
    assert env.call("GET", "/runs").body == first and len(listed) == 1
    assert made == ["run-b2"]  # a run in progress is read again every time
    # it finishes: its own files say so at once, with no new listing
    add_run(env, "run-b2", state="ready", title="Written since")
    assert {row["run_id"]: row["title"] for row in env.call("GET", "/runs").body}["run-b2"] == "Written since"
    assert len(listed) == 1
    # a new run started through the API, on any instance: the token changes and the list is made again
    env.call("PUT", "/runs/run-a1/draft", sent_with(runs, "The Program Auditor confirms the record of services."))
    add_run(env, "run-c3")
    assert "run-c3" in [row["run_id"] for row in env.call("GET", "/runs").body] and len(listed) == 2
    # a run added by hand, not through the API, shows within a minute
    add_run(env, "run-d4")
    index = run_index.index_for(env.files)
    index.clock = lambda: time.monotonic() + changes.REUSE_SECONDS + 1
    assert "run-d4" in [row["run_id"] for row in env.call("GET", "/runs").body] and len(listed) == 3


def test_without_a_note_of_changes_the_runs_are_listed_every_time(env, monkeypatch):
    env.ready_run()
    listed = count_listings(monkeypatch)
    env.call("GET", "/runs")
    env.call("GET", "/procedures")
    assert len(listed) == 2


class ReadsEverywhere:
    """Files that note every read, also through the folders they hand out (a run's own files), by their whole key."""

    def __init__(self, inner, prefix="", reads=None):
        self.inner, self.prefix = inner, prefix
        self.reads = [] if reads is None else reads

    def read(self, key):
        self.reads.append(self.prefix + key)
        return self.inner.read(key)

    def child(self, prefix):
        return ReadsEverywhere(self.inner.child(prefix), f"{self.prefix}{prefix.strip('/')}/", self.reads)

    def __getattr__(self, name):
        return getattr(self.inner, name)


def test_a_repeat_of_a_finished_draft_reads_only_its_status_and_the_note(env):
    runs = env.ready_run()
    changes.mark(env.files)
    counting = ReadsEverywhere(env.files)
    env.services.files = counting
    first = env.call("GET", "/runs/run-a1").body
    counting.reads.clear()
    assert env.call("GET", "/runs/run-a1").body == first
    assert sorted(counting.reads) == sorted([changes.KEY, "runs/run-a1/status.json"])
    # a staff edit through the API is shown at once
    env.services.files = env.files
    env.call("PUT", "/runs/run-a1/draft", sent_with(runs, "The Program Auditor confirms the record of services."))
    env.services.files = counting
    shown = env.call("GET", "/runs/run-a1").body["draft"]
    assert "The Program Auditor confirms the record of services." in json.dumps(shown)


def test_a_draft_being_written_is_never_kept(env):
    add_run(env, "run-b2", state="writing")
    changes.mark(env.files)
    counting = ReadsEverywhere(env.files)
    env.services.files = counting
    env.call("GET", "/runs/run-b2")
    assert not [key for key in run_routes._views.items if key[1] == "run-b2"]  # made again in full, every time


def test_history_keeps_older_rows_while_nothing_changes(env, monkeypatch, tmp_path):
    from api import procedure_routes
    from tests.test_procedures import MADE_UP
    from tests.test_versions import add as add_version
    listing = tmp_path / "procedures.json"
    listing.write_text(json.dumps(MADE_UP))
    monkeypatch.setattr(procedure_routes, "LIST_FILE", listing)
    for n in range(run_index.KEPT + 2):
        add_version(env, f"run-{n:03d}", "case-review" if n < 2 else None, "finalized" if n == 0 else "ready", day=1)
    changes.mark(env.files)
    made = count_summaries(monkeypatch)
    first = env.call("GET", "/procedures/case-review/history").body
    assert [d["run_id"] for d in first["drafts"]] == ["run-001", "run-000"]
    made.clear()
    assert env.call("GET", "/procedures/case-review/history").body == first and made == []
    env.call("PUT", "/runs/run-001/archive", {"archived": True})
    again = env.call("GET", "/procedures/case-review/history").body
    assert [d["archived"] for d in again["drafts"]] == [True, False]


def test_a_finished_timeline_is_kept_and_the_browser_may_keep_it(env):
    runs = env.ready_run()
    runs.write("timeline", {"run_id": "run-a1", "started": "x", "finished": "y", "activity": [],
                            "snapshots": [{"t": 0, "status": {"state": "queued"}}]})
    counting = ReadsEverywhere(env.files)
    env.services.files = counting
    first = env.call("GET", "/runs/run-a1/timeline")
    assert first.status == 200 and first.cache == wire.FINISHED_TIMELINE
    counting.reads.clear()
    assert env.call("GET", "/runs/run-a1/timeline").body == first.body
    assert counting.reads == ["runs/run-a1/status.json"]


def test_start_answers_what_the_single_routes_answer(env):
    env.ready_run()
    add_run(env, "run-b2", state="writing")
    start = env.call("GET", "/start")
    assert start.status == 200 and set(start.body) == {"modes", "settings", "models", "procedures", "runs"}
    for part in ("modes", "settings", "models", "procedures", "runs"):
        assert start.body[part] == env.call("GET", f"/{part}").body, part


def test_a_part_of_start_that_fails_is_null_and_the_rest_is_answered(env, monkeypatch):
    from api import procedure_routes, start_routes

    def broken(services, request):
        raise RuntimeError("the board could not be read")

    monkeypatch.setattr(procedure_routes, "list_procedures", broken)
    body = env.call("GET", "/start").body
    assert body["procedures"] is None and body["runs"] == [] and body["modes"]["modes"]
    assert start_routes.PARTS == tuple(body)


def test_the_browser_may_keep_only_what_staff_do_not_change(env):
    runs = env.ready_run()
    plain = {path: env.call("GET", path).cache for path in ("/runs", "/procedures", "/modes", "/settings", "/lessons",
                                                            "/runs/run-a1", "/start")}
    assert set(plain.values()) == {None}, plain  # each sent as private, no-cache
    assert env.call("GET", "/library").cache == wire.LIBRARY_LIST
    assert env.call("GET", "/library/34-cfr-361").cache == wire.LIBRARY_TEXT
    assert env.call("GET", "/sections/34-cfr-361/361.47").cache == wire.LIBRARY_TEXT
    assert env.call("GET", "/sections/34-cfr-361/361.47?run=run-a1").cache is None  # a run may still save its own
    env.call("POST", "/runs/run-a1/finalize", sent_with(runs, "The Program Auditor confirms the record of services."))
    assert env.call("GET", "/runs/run-a1").cache == wire.FINALIZED_DRAFT
    assert env.call("GET", "/runs/run-a1?part=status").cache is None
    for cache in (wire.LIBRARY_LIST, wire.LIBRARY_TEXT, wire.FINISHED_TIMELINE, wire.FINALIZED_DRAFT):
        assert cache.startswith("private, max-age=")


def test_every_get_answer_varies_on_the_key_and_a_kept_one_says_how_long():
    status, headers, _ = wire.encode(get(), Response(200, {"a": 1}, cache=wire.LIBRARY_LIST))
    assert headers["cache-control"] == wire.LIBRARY_LIST and "x-access-key" in headers["vary"]
    status, headers, _ = wire.encode(get(**{"if-none-match": headers["etag"]}), Response(200, {"a": 1}, cache=wire.LIBRARY_LIST))
    assert status == 304 and headers["cache-control"] == wire.LIBRARY_LIST and "x-access-key" in headers["vary"]
    assert "x-access-key" in wire.encode(get(), Response(200, {"a": 1}))[1]["vary"]


def test_a_new_instance_answers_a_source_from_its_own_saved_file(tmp_path, monkeypatch):
    places = libraries(tmp_path)
    data = LocalFiles(tmp_path / "data")
    first = catalogue.Catalogue().source_sections(open_library(places), data, "pol-synthetic")
    own = data.read(catalogue.SOURCE_SECTIONS_KEY.format(source_id="pol-synthetic"))
    assert own["sections"] == first and own["version"] == data.read(catalogue.CACHE_KEY)["version"]
    reads = []
    real = data.read
    monkeypatch.setattr(data, "read", lambda key: reads.append(key) or real(key))
    monkeypatch.setattr(catalogue, "build_sections", lambda *args: pytest.fail("made again"))
    assert catalogue.Catalogue().source_sections(open_library(places), data, "pol-synthetic") == first
    assert reads == [catalogue.SOURCE_SECTIONS_KEY.format(source_id="pol-synthetic")]  # not the list, not every source
    monkeypatch.undo()
    SourceStore(LocalFiles(places[1])).put(synthetic("pol-synthetic", 7))  # a rebuilt library: its own file is old
    again = catalogue.Catalogue().source_sections(open_library(places), data, "pol-synthetic")
    assert [item["section_id"] for item in again][-1] == "7"
    assert catalogue.Catalogue().source_sections(open_library(places), data, "no-such-source") is None


def test_the_check_before_a_demo_gives_its_last_answer_at_once_with_its_time(env, monkeypatch):
    from api import preflight_routes
    ran = []
    real = preflight_routes.run_checks
    monkeypatch.setattr(preflight_routes, "run_checks", lambda services: ran.append(1) or real(services))
    first = env.call("GET", "/preflight").body
    assert len(ran) == 1 and first["checked"]
    assert env.call("GET", "/preflight").body == first and len(ran) == 1  # the last answer, with its time
    assert env.call("GET", "/preflight?fresh=1").status == 200 and len(ran) == 2
    env.clock = env.clock + timedelta(seconds=preflight_routes.LAST_SHOWN + 1)
    assert env.call("GET", "/preflight").body["checked"] != first["checked"] and len(ran) == 3


def test_the_run_routes_load_without_the_word_export():
    code = ("import sys, api.handler, api.run_routes; "
            "assert not {'export.word', 'docx', 'lxml', 'checks.staff_check'} & set(sys.modules), 'loaded'")
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


def test_a_new_instance_warms_up_the_run_list_and_the_library_in_the_background(env):
    from api import catalogue, handler
    env.ready_run()
    env.call("GET", "/runs")  # saved for the next instance
    env.services.files = LocalFiles(env.files.root)  # what a new instance sees
    handler.warm_up(env.api)
    for thread in [t for t in threading.enumerate() if t.name == "warm-up"]:
        thread.join(timeout=10)
    assert run_index.index_for(env.services.files)._loaded
    assert catalogue.catalogue_for(env.services.library)._rows is not None
