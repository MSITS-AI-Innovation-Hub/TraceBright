"""Review finding M4: listing one folder in S3 must not list a folder whose name starts the same way."""
import io
import json
from datetime import datetime, timezone

from core.files import S3Files
from core.layers import MemoryFiles
from core.sources import Section, SourceStore


class FakeS3:
    """ListObjectsV2 prefix rules: a plain string prefix, no folders."""

    def __init__(self):
        self.objects: dict[str, tuple[bytes, datetime]] = {}

    def put_object(self, Bucket, Key, Body, ContentType=None):
        self.objects[Key] = (Body, datetime.now(timezone.utc))

    def get_object(self, Bucket, Key):
        if Key not in self.objects:
            raise KeyError(Key)
        return {"Body": io.BytesIO(self.objects[Key][0])}

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        return self

    def paginate(self, Bucket, Prefix=""):
        yield {"Contents": [{"Key": key, "LastModified": when}
                            for key, (_, when) in sorted(self.objects.items()) if key.startswith(Prefix)]}


def section(source_id, section_id, heading):
    return Section(source_id=source_id, section_id=section_id, citation=f"{source_id} {section_id}", heading=heading,
                   text="Synthetic text for the test.", kind="rule", jurisdiction="mississippi", status="in_force",
                   url="https://example.gov/rules", retrieved="2026-11-27")


def two_parts(files):
    store = SourceStore(files)
    store.put(section("ms-admin-code-32-1", "1.1", "Part 1 Rule 1.1"))
    store.put(section("ms-admin-code-32-10", "1.1", "Part 10 Rule 1.1 (records)"))
    store.put(section("ms-admin-code-32-10", "3.3", "Part 10 Rule 3.3 (confidentiality)"))
    return store


def test_s3_lists_only_the_folder_asked_for():
    store = two_parts(S3Files("bucket", "library", FakeS3()))
    assert store.list_source("ms-admin-code-32-1") == [("1.1", "Part 1 Rule 1.1")]
    assert [row[0] for row in store.list_source("ms-admin-code-32-10")] == ["1.1", "3.3"]
    assert list(store.files.keys("sections/ms-admin-code-32-1")) == ["sections/ms-admin-code-32-1/1.1.json"]
    assert len(list(store.files.keys())) == 3


def test_memory_files_list_only_the_folder_asked_for():
    store = two_parts(MemoryFiles())
    assert store.list_source("ms-admin-code-32-1") == [("1.1", "Part 1 Rule 1.1")]


def test_s3_newest_is_the_latest_change_in_the_folder():
    client = FakeS3()
    files = S3Files("bucket", "", client)
    assert files.newest("runs/run-a") is None
    files.write("runs/run-a/status.json", {"state": "writing"})
    files.write("runs/run-ab/status.json", {"state": "writing"})
    client.objects["runs/run-ab/status.json"] = (b"{}", datetime(2030, 1, 1, tzinfo=timezone.utc))
    assert files.newest("runs/run-a") < datetime(2030, 1, 1, tzinfo=timezone.utc)
    assert files.child("runs/run-a").newest() == files.newest("runs/run-a")


def test_create_writes_a_file_only_once(tmp_path):
    from core.files import LocalFiles
    for files in (LocalFiles(tmp_path), MemoryFiles()):
        assert files.create("runs/a/final.json", {"n": 1}) is True
        assert files.create("runs/a/final.json", {"n": 2}) is False
        assert files.read("runs/a/final.json") == {"n": 1}
    assert [p.name for p in (tmp_path / "runs/a").iterdir()] == ["final.json"]


def test_s3_create_is_a_conditional_write():
    from botocore.exceptions import ClientError

    class Conditional(FakeS3):
        def put_object(self, Bucket, Key, Body, ContentType=None, IfNoneMatch=None):
            if IfNoneMatch == "*" and Key in self.objects:
                raise ClientError({"Error": {"Code": "PreconditionFailed", "Message": "x"}}, "PutObject")
            super().put_object(Bucket, Key, Body, ContentType)

    files = S3Files("bucket", "", Conditional())
    assert files.create("runs/a/final.json", {"n": 1}) is True
    assert files.create("runs/a/final.json", {"n": 2}) is False
    assert files.read("runs/a/final.json") == {"n": 1}
