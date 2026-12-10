import hashlib

import pytest
from botocore.exceptions import ClientError

from library_build import kb, upload


def client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "x"}}, "op")


class FakeS3:
    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.exists = False
        self.puts = 0

    def head_bucket(self, Bucket):
        if not self.exists:
            raise client_error("404")

    def create_bucket(self, Bucket):
        self.exists = True

    def put_public_access_block(self, **kw): pass
    def put_bucket_versioning(self, **kw): pass
    def put_bucket_encryption(self, **kw): pass
    def put_bucket_tagging(self, **kw): pass
    def put_bucket_policy(self, **kw): pass

    def put_object(self, Bucket, Key, Body, ContentType):
        self.objects[Key] = Body
        self.puts += 1

    def delete_objects(self, Bucket, Delete):
        for item in Delete["Objects"]:
            self.objects.pop(item["Key"], None)

    def get_paginator(self, name):
        outer = self

        class Pages:
            def paginate(self, Bucket, Prefix):
                yield {"Contents": [{"Key": k, "ETag": '"' + hashlib.md5(v).hexdigest() + '"'}
                                    for k, v in outer.objects.items() if k.startswith(Prefix)]}
        return Pages()


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "one.txt").write_text("one")
    (tmp_path / "a" / "one.txt.metadata.json").write_text("{}")
    (tmp_path / "two.txt").write_text("two")
    (tmp_path / ".DS_Store").write_text("junk")
    return tmp_path


def test_upload_sends_everything_the_first_time_and_nothing_the_second(folder):
    s3 = FakeS3()
    first = upload.sync_folder(s3, "bucket", folder, "kb/public/")
    assert (first.uploaded, first.unchanged) == (3, 0)
    assert set(s3.objects) == {"kb/public/a/one.txt", "kb/public/a/one.txt.metadata.json", "kb/public/two.txt"}
    second = upload.sync_folder(s3, "bucket", folder, "kb/public/")
    assert (second.uploaded, second.unchanged) == (0, 3)
    assert s3.puts == 3


def test_upload_sends_only_the_changed_file(folder):
    s3 = FakeS3()
    upload.sync_folder(s3, "bucket", folder, "p/")
    (folder / "two.txt").write_text("two changed")
    counts = upload.sync_folder(s3, "bucket", folder, "p/")
    assert (counts.uploaded, counts.unchanged) == (1, 2)
    assert s3.objects["p/two.txt"] == b"two changed"


def test_removed_files_are_listed_and_deleted_only_on_request(folder):
    s3 = FakeS3()
    upload.sync_folder(s3, "bucket", folder, "p/")
    (folder / "two.txt").unlink()
    assert upload.sync_folder(s3, "bucket", folder, "p/").extra == 1
    assert "p/two.txt" in s3.objects
    assert upload.sync_folder(s3, "bucket", folder, "p/", delete=True).deleted == 1
    assert "p/two.txt" not in s3.objects


def test_private_files_never_share_a_prefix_with_public_ones():
    assert upload.TARGETS == {"library": "library/", "kb": "kb/public/",
                              "private": "private/library/", "private-kb": "kb/private/"}


def test_bucket_is_created_once():
    s3 = FakeS3()
    assert upload.ensure_bucket(s3, "b") == "created"
    assert upload.ensure_bucket(s3, "b") == "unchanged"


# ---- searcher -----------------------------------------------------------------------------------
class FakeRuntime:
    def __init__(self, results):
        self.results = results
        self.calls = []

    def retrieve(self, **kw):
        self.calls.append(kw)
        return {"retrievalResults": self.results}


def result(ref, citation, heading, body, score, status="in_force", piece=""):
    source_id, section_id = ref.split("#")
    return {"content": {"text": f"{citation} ({heading}){piece}\n\n{body}\n"}, "score": score,
            "metadata": {"section_ref": ref, "citation": citation, "source_id": source_id,
                         "section_id": section_id, "status": status, "jurisdiction": "federal", "kind": "law"}}


def test_search_builds_hits_from_metadata_and_text():
    runtime = FakeRuntime([
        result("34-cfr-361#361.41", "34 CFR 361.41", "Processing referrals and applications",
               "An eligibility determination must be made within 60 days.", 0.71)])
    hits = kb.KnowledgeBaseSearcher("KB1", runtime).search("how many days to determine eligibility")
    assert len(hits) == 1
    assert hits[0].section_ref == "34-cfr-361#361.41"
    assert hits[0].citation == "34 CFR 361.41"
    assert hits[0].heading == "Processing referrals and applications"
    assert hits[0].status == "in_force" and hits[0].score == 0.71
    assert "60 days" in hits[0].snippet
    call = runtime.calls[0]
    assert call["knowledgeBaseId"] == "KB1"
    assert "filter" not in call["retrievalConfiguration"]["vectorSearchConfiguration"]


def test_search_filters_on_jurisdiction_and_kind():
    runtime = FakeRuntime([])
    searcher = kb.KnowledgeBaseSearcher("KB1", runtime)
    searcher.search("x", jurisdiction="federal")
    searcher.search("x", jurisdiction="federal", kind="law")
    one, two = (c["retrievalConfiguration"]["vectorSearchConfiguration"]["filter"] for c in runtime.calls)
    assert one == {"equals": {"key": "jurisdiction", "value": "federal"}}
    assert two == {"andAll": [{"equals": {"key": "jurisdiction", "value": "federal"}},
                              {"equals": {"key": "kind", "value": "law"}}]}


def test_pieces_of_one_section_give_one_hit_and_the_limit_applies():
    rows = [result("s#1", "C 1", "One", "a", 0.9, piece=" [part 1 of 2]"),
            result("s#1", "C 1", "One", "b", 0.8, piece=" [part 2 of 2]"),
            result("s#2", "C 2", "Two", "c", 0.7),
            result("s#3", "C 3", "Three", "d", 0.6)]
    hits = kb.KnowledgeBaseSearcher("KB1", FakeRuntime(rows)).search("q", max_results=2)
    assert [h.section_ref for h in hits] == ["s#1", "s#2"]
    assert hits[0].heading == "One" and hits[0].score == 0.9


def test_results_without_a_section_reference_are_dropped():
    rows = [{"content": {"text": "loose text"}, "score": 0.9, "metadata": {}}]
    assert kb.KnowledgeBaseSearcher("KB1", FakeRuntime(rows)).search("q") == []


def test_kb_id_lookup_by_name():
    class Agent:
        def get_paginator(self, name):
            class P:
                def paginate(self):
                    yield {"knowledgeBaseSummaries": [{"name": "other", "knowledgeBaseId": "A"},
                                                      {"name": kb.KB_NAME, "knowledgeBaseId": "B"}]}
            return P()
    assert kb.find_kb_id(agent=Agent()) == "B"
    assert kb.find_kb_id("missing", agent=Agent()) is None
    with pytest.raises(LookupError):
        kb.require_kb_id("missing", agent=Agent())


# ---- build and teardown on fakes ----------------------------------------------------------------
class Namespace:
    pass


class FakeAws:
    """Enough of IAM, S3 Vectors and Bedrock to run build and teardown and count what changes."""

    def __init__(self):
        self.calls: list[str] = []
        self.s3 = FakeS3()
        self.s3.list_media = {}
        self.vector_bucket = None
        self.index = None
        self.role = None
        self.policy = None
        self.kbs: dict[str, dict] = {}
        self.sources: dict[str, dict] = {}
        self.sts = self._sts()
        self.iam = self._iam()
        self.vectors = self._vectors()
        self.agent = self._agent()

    def note(self, name):
        self.calls.append(name)

    def _sts(self):
        class S:
            def get_caller_identity(self_):
                return {"Account": "acct-for-tests"}
        return S()

    def _iam(self):
        outer = self

        class I:
            def get_role(s, RoleName):
                if outer.role is None:
                    raise client_error("NoSuchEntity")
                return {"Role": {"Arn": "arn:role"}}

            def create_role(s, **kw):
                outer.note("create_role"); outer.role = kw
                return {"Role": {"Arn": "arn:role"}}

            def get_role_policy(s, RoleName, PolicyName):
                if outer.policy is None:
                    raise client_error("NoSuchEntity")
                return {"PolicyDocument": outer.policy}

            def put_role_policy(s, RoleName, PolicyName, PolicyDocument):
                import json
                outer.note("put_role_policy"); outer.policy = json.loads(PolicyDocument)

            def delete_role_policy(s, **kw): outer.note("delete_role_policy")

            def delete_role(s, RoleName): outer.note("delete_role"); outer.role = None
        return I()

    def _vectors(self):
        outer = self

        class V:
            def get_vector_bucket(s, vectorBucketName):
                if outer.vector_bucket is None:
                    raise client_error("NotFoundException")
                return {"vectorBucket": {"vectorBucketArn": "arn:vb"}}

            def create_vector_bucket(s, vectorBucketName): outer.note("create_vector_bucket"); outer.vector_bucket = 1
            def tag_resource(s, **kw): pass

            def get_index(s, vectorBucketName, indexName):
                if outer.index is None:
                    raise client_error("NotFoundException")
                return {"index": {"indexArn": "arn:vb/index/i"}}

            def create_index(s, **kw): outer.note("create_index"); outer.index = kw
            def list_indexes(s, vectorBucketName): return {"indexes": [{"indexName": "i"}] if outer.index else []}
            def delete_index(s, **kw): outer.note("delete_index"); outer.index = None
            def delete_vector_bucket(s, **kw): outer.note("delete_vector_bucket"); outer.vector_bucket = None
        return V()

    def _agent(self):
        outer = self

        class A:
            def get_paginator(s, name):
                class P:
                    def paginate(p, **kw):
                        if name == "list_knowledge_bases":
                            yield {"knowledgeBaseSummaries": [{"name": v["name"], "knowledgeBaseId": k}
                                                              for k, v in outer.kbs.items()]}
                        else:
                            yield {"dataSourceSummaries": [{"name": v["name"], "dataSourceId": k}
                                                           for k, v in outer.sources.items()]}
                return P()

            def create_knowledge_base(s, **kw):
                outer.note("create_knowledge_base"); outer.kbs["KB1"] = kw
                return {"knowledgeBase": {"knowledgeBaseId": "KB1"}}

            def get_knowledge_base(s, knowledgeBaseId):
                if knowledgeBaseId not in outer.kbs:
                    raise client_error("ResourceNotFoundException")
                return {"knowledgeBase": {"status": "ACTIVE"}}

            def create_data_source(s, **kw):
                outer.note("create_data_source"); outer.sources[f"DS{len(outer.sources)}"] = kw

            def get_data_source(s, knowledgeBaseId, dataSourceId):
                if dataSourceId not in outer.sources:
                    raise client_error("ResourceNotFoundException")
                return {"dataSource": outer.sources[dataSourceId]}

            def update_data_source(s, **kw): outer.note("update_data_source:" + kw["dataDeletionPolicy"])
            def delete_data_source(s, knowledgeBaseId, dataSourceId):
                outer.note("delete_data_source"); outer.sources.pop(dataSourceId)
            def delete_knowledge_base(s, knowledgeBaseId): outer.note("delete_knowledge_base"); outer.kbs.pop(knowledgeBaseId)
        return A()


@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setattr(kb.time, "sleep", lambda s: None)
    fake = FakeAws()
    fake.s3.get_paginator = lambda name: type("P", (), {"paginate": lambda self, **kw: iter([{}])})()
    fake.s3.delete_bucket = lambda Bucket: fake.note("delete_media_bucket")
    return fake


def test_build_from_empty_creates_everything_and_a_second_build_changes_nothing(aws):
    lines = []
    kb_id = kb.build(aws, out=lines.append)
    assert kb_id == "KB1"
    assert sorted(aws.calls) == ["create_data_source", "create_data_source", "create_index", "create_knowledge_base",
                                 "create_role", "create_vector_bucket", "put_role_policy"]
    assert aws.index["metadataConfiguration"]["nonFilterableMetadataKeys"][:2] == [
        "AMAZON_BEDROCK_TEXT", "AMAZON_BEDROCK_METADATA"]
    assert aws.index["dimension"] == 1024 and aws.index["distanceMetric"] == "cosine"
    config = aws.kbs["KB1"]
    assert config["knowledgeBaseConfiguration"]["vectorKnowledgeBaseConfiguration"][
        "supplementalDataStorageConfiguration"]["storageLocations"][0]["s3Location"]["uri"].startswith("s3://tracebright-kb-media-")
    prefixes = sorted(s["dataSourceConfiguration"]["s3Configuration"]["inclusionPrefixes"][0] for s in aws.sources.values())
    assert prefixes == ["kb/private/", "kb/public/"]
    assert all(s["vectorIngestionConfiguration"]["chunkingConfiguration"]["chunkingStrategy"] == "NONE"
               for s in aws.sources.values())
    first_calls = len(aws.calls)
    kb.build(aws, out=lines.append)
    assert len(aws.calls) == first_calls


def test_role_may_use_every_index_in_the_vector_bucket(aws):
    kb.build(aws, out=lambda line: None)
    vector = [s for s in aws.policy["Statement"] if s["Action"] == ["s3vectors:*"]][0]
    assert vector["Resource"] == ["arn:vb", "arn:vb/index/*"]


def test_teardown_order_and_rebuild(aws):
    kb.build(aws, out=lambda line: None)
    aws.calls.clear()
    kb.teardown(aws, out=lambda line: None)
    keep, delete_source = aws.calls.index("update_data_source:RETAIN"), aws.calls.index("delete_data_source")
    assert keep < delete_source < aws.calls.index("delete_knowledge_base") < aws.calls.index("delete_index") \
        < aws.calls.index("delete_vector_bucket")
    assert aws.kbs == {} and aws.sources == {} and aws.index is None and aws.role is None
    assert kb.build(aws, out=lambda line: None) == "KB1"
    assert len(aws.sources) == 2


def test_sync_waits_and_reports_failures(aws, monkeypatch):
    kb.build(aws, out=lambda line: None)

    def start(knowledgeBaseId, dataSourceId):
        return {"ingestionJob": {"ingestionJobId": "J" + dataSourceId, "status": "STARTING"}}

    def get(knowledgeBaseId, dataSourceId, ingestionJobId):
        status = "COMPLETE"
        stats = {"numberOfDocumentsScanned": 10, "numberOfNewDocumentsIndexed": 9, "numberOfDocumentsFailed": 1}
        return {"ingestionJob": {"status": status, "statistics": stats, "failureReasons": ["file too large"]}}

    aws.agent.start_ingestion_job = start
    aws.agent.get_ingestion_job = get
    lines = []
    final = kb.sync(aws, "KB1", poll=0, out=lines.append)
    assert set(final) == {"public", "private"}
    assert not kb.sync_ok(final)
    assert any("failed: file too large" in line for line in lines)
    assert any("failed 1" in line for line in lines)


# ---- search quality check -----------------------------------------------------------------------
from pathlib import Path  # noqa: E402

from core.search import SearchHit  # noqa: E402
from eval import check_search  # noqa: E402


def hit(ref):
    return SearchHit(section_ref=ref, citation=ref, heading="", snippet="", status="in_force", score=1.0)


def test_rank_and_merge():
    first = [hit("a#1"), hit("a#2"), hit("a#3")]
    second = [hit("b#1"), hit("a#3"), hit("a#1")]
    assert check_search.rank_of(first, ["a#2"]) == 2
    assert check_search.rank_of(first, ["z#9"]) is None
    merged = [h.section_ref for h in check_search.merge(first, second)]
    assert merged[:2] == ["a#1", "a#3"]  # found by both lists
    assert set(merged) == {"a#1", "a#2", "a#3", "b#1"}


def test_the_fifteen_questions_are_well_formed():
    questions = check_search.load_questions()
    assert len(questions) == 15
    assert len({q["id"] for q in questions}) == 15
    assert all(q["question"].endswith("?") and q["expected"] and q["citation"] for q in questions)
    assert sum(q["division"] == "Program Evaluation case review" for q in questions) == 5


@pytest.mark.skipif(not Path("build/library/sections").is_dir(), reason="the library has not been built")
def test_every_expected_citation_is_in_the_built_store():
    from core.sources import open_store
    store = open_store("build/library")
    for question in check_search.load_questions():
        for ref in question["expected"]:
            assert store.get(ref) is not None, ref


def test_results_are_written_between_markers_and_text_outside_is_kept(tmp_path):
    path = tmp_path / "RESULTS.md"
    path.write_text("# Title\n\nbefore\n\n<!-- results:start -->\nold\n<!-- results:end -->\n\nanalysis kept\n")
    check_search.write_results(path, "new table")
    text = path.read_text()
    assert "new table" in text and "old" not in text and "before" in text and "analysis kept" in text
