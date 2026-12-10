"""The Knowledge Base: find sections by meaning, with their citations.

    python -m library_build.kb build [--sync]     create everything that is missing; safe to run again
    python -m library_build.kb sync [--only public private]   ingest the uploaded files and wait
    python -m library_build.kb status
    python -m library_build.kb search "how many days to decide eligibility" [--jurisdiction federal]
    python -m library_build.kb teardown --yes     delete the Knowledge Base and its vector store

One Knowledge Base, `tracebright-library`, holds two data sources: the public library (`kb/public/`) and
MDRS's own drafts (`kb/private/`), both in the data bucket from `library_build.upload`. Settings proven in
spike 2: Nova 2 embeddings (1,024 dimensions, cosine), S3 Vectors, chunking NONE (each file is one section
or one piece of a long one), and a supplemental-storage bucket that is not the data bucket.
"""
import argparse
import json
import sys
import time

from botocore.config import Config
from botocore.exceptions import ClientError

from core.search import SearchHit, snippet
from core.settings import REGION
from library_build import upload

KB_NAME = "tracebright-library"
VECTOR_BUCKET = "tracebright-vectors"
INDEX_NAME = "tracebright-library"
ROLE_NAME = "tracebright-kb-role"
MEDIA_BASE = "tracebright-kb-media"
MODEL_ID = "amazon.nova-2-multimodal-embeddings-v1:0"
DIMENSIONS = 1024
DATA_SOURCES = {"public": "kb/public/", "private": "kb/private/"}
# Filterable by default: jurisdiction, kind, status. These are kept out of the filter index.
NOT_FILTERABLE = ["AMAZON_BEDROCK_TEXT", "AMAZON_BEDROCK_METADATA",
                  "citation", "source_id", "section_id", "section_ref", "piece", "pieces"]
DONE = ("COMPLETE", "FAILED", "STOPPED")


def code_of(error: Exception) -> str:
    return getattr(error, "response", {}).get("Error", {}).get("Code", "")


class Clients:
    """The AWS clients the Knowledge Base needs; tests pass fakes."""

    def __init__(self, session=None):
        import boto3
        session = session or boto3.Session(region_name=REGION)
        self.session = session
        self.sts = session.client("sts")
        self.iam = session.client("iam")
        self.s3 = upload.make_client(session)
        self.vectors = session.client("s3vectors")
        patient = Config(retries={"max_attempts": 10, "mode": "adaptive"}, read_timeout=120)
        self.agent = session.client("bedrock-agent", config=patient)
        self.runtime = session.client("bedrock-agent-runtime", config=patient)


def media_bucket(account: str) -> str:
    return f"{MEDIA_BASE}-{account}"


# ---- Finding the Knowledge Base ---------------------------------------------------------------
def find_kb_id(name: str = KB_NAME, agent=None) -> str | None:
    """The id of the Knowledge Base with this name, or None."""
    if agent is None:
        import boto3
        agent = boto3.client("bedrock-agent", region_name=REGION)
    for page in agent.get_paginator("list_knowledge_bases").paginate():
        for item in page["knowledgeBaseSummaries"]:
            if item["name"] == name:
                return item["knowledgeBaseId"]
    return None


def require_kb_id(name: str = KB_NAME, agent=None) -> str:
    kb_id = find_kb_id(name, agent)
    if kb_id is None:
        raise LookupError(f"There is no Knowledge Base named {name}. Run: python -m library_build.kb build")
    return kb_id


def data_sources(agent, kb_id: str) -> dict[str, str]:
    """Short name ("public", "private") -> data source id."""
    found = {}
    for page in agent.get_paginator("list_data_sources").paginate(knowledgeBaseId=kb_id):
        for item in page["dataSourceSummaries"]:
            found[item["name"].removeprefix("tracebright-")] = item["dataSourceId"]
    return found


# ---- Build ------------------------------------------------------------------------------------
def ensure_media_bucket(c: Clients, bucket: str) -> str:
    try:
        c.s3.head_bucket(Bucket=bucket)
        state = "unchanged"
    except ClientError as error:
        if code_of(error) not in ("404", "NoSuchBucket", "NotFound"):
            raise
        c.s3.create_bucket(Bucket=bucket)
        state = "created"
    c.s3.put_public_access_block(Bucket=bucket, PublicAccessBlockConfiguration={
        "BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": True, "RestrictPublicBuckets": True})
    c.s3.put_bucket_encryption(Bucket=bucket, ServerSideEncryptionConfiguration={
        "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]})
    c.s3.put_bucket_tagging(Bucket=bucket, Tagging={"TagSet": upload.TAGS})
    return state


def ensure_vector_store(c: Clients) -> tuple[str, str, str]:
    """(vector bucket arn, index arn, state)."""
    state = "unchanged"
    try:
        bucket = c.vectors.get_vector_bucket(vectorBucketName=VECTOR_BUCKET)["vectorBucket"]
    except ClientError as error:
        if code_of(error) != "NotFoundException":
            raise
        c.vectors.create_vector_bucket(vectorBucketName=VECTOR_BUCKET)
        bucket = c.vectors.get_vector_bucket(vectorBucketName=VECTOR_BUCKET)["vectorBucket"]
        c.vectors.tag_resource(resourceArn=bucket["vectorBucketArn"], tags={"Project": "TraceBright"})
        state = "created"
    try:
        index = c.vectors.get_index(vectorBucketName=VECTOR_BUCKET, indexName=INDEX_NAME)["index"]
    except ClientError as error:
        if code_of(error) != "NotFoundException":
            raise
        c.vectors.create_index(
            vectorBucketName=VECTOR_BUCKET, indexName=INDEX_NAME, dataType="float32", dimension=DIMENSIONS,
            distanceMetric="cosine", metadataConfiguration={"nonFilterableMetadataKeys": NOT_FILTERABLE})
        index = c.vectors.get_index(vectorBucketName=VECTOR_BUCKET, indexName=INDEX_NAME)["index"]
        state = "created"
    return bucket["vectorBucketArn"], index["indexArn"], state


def role_policy(account: str, vector_arn: str, data_bucket: str, media: str) -> dict:
    model = f"arn:aws:bedrock:{REGION}::foundation-model/{MODEL_ID}"
    buckets = [f"arn:aws:s3:::{name}" for name in (data_bucket, media)]
    return {"Version": "2012-10-17", "Statement": [
        {"Effect": "Allow", "Action": ["bedrock:InvokeModel"], "Resource": [model]},
        {"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject", "s3:ListBucket"],
         "Resource": buckets + [bucket + "/*" for bucket in buckets]},
        {"Effect": "Allow", "Action": ["s3vectors:*"], "Resource": [vector_arn, vector_arn + "/index/*"]}]}


def ensure_role(c: Clients, account: str, policy: dict) -> tuple[str, str]:
    """(role arn, state). The policy is rewritten only when it differs."""
    state = "unchanged"
    trust = {"Version": "2012-10-17", "Statement": [{
        "Effect": "Allow", "Principal": {"Service": "bedrock.amazonaws.com"}, "Action": "sts:AssumeRole",
        "Condition": {"StringEquals": {"aws:SourceAccount": account}}}]}
    try:
        role = c.iam.get_role(RoleName=ROLE_NAME)["Role"]
    except ClientError as error:
        if code_of(error) != "NoSuchEntity":
            raise
        role = c.iam.create_role(RoleName=ROLE_NAME, AssumeRolePolicyDocument=json.dumps(trust),
                                 Tags=upload.TAGS)["Role"]
        state = "created"
    try:
        current = c.iam.get_role_policy(RoleName=ROLE_NAME, PolicyName="kb")["PolicyDocument"]
    except ClientError:
        current = None
    if current != policy:
        c.iam.put_role_policy(RoleName=ROLE_NAME, PolicyName="kb", PolicyDocument=json.dumps(policy))
        state = "created" if state == "created" else "updated"
    return role["Arn"], state


def wait_for(check, what: str, seconds: int = 300, pause: float = 3.0):
    """Call check() until it returns something other than None."""
    end = time.time() + seconds
    while time.time() < end:
        result = check()
        if result is not None:
            return result
        time.sleep(pause)
    raise TimeoutError(f"{what} did not finish in {seconds} seconds")


def ensure_knowledge_base(c: Clients, role_arn: str, index_arn: str, media: str, fresh_role: bool) -> tuple[str, str]:
    """(knowledge base id, state)."""
    kb_id = find_kb_id(agent=c.agent)
    state = "unchanged"
    if kb_id is None:
        config = {"type": "VECTOR", "vectorKnowledgeBaseConfiguration": {
            "embeddingModelArn": f"arn:aws:bedrock:{REGION}::foundation-model/{MODEL_ID}",
            "embeddingModelConfiguration": {"bedrockEmbeddingModelConfiguration": {
                "dimensions": DIMENSIONS, "embeddingDataType": "FLOAT32"}},
            "supplementalDataStorageConfiguration": {"storageLocations": [
                {"type": "S3", "s3Location": {"uri": f"s3://{media}"}}]}}}
        if fresh_role:
            time.sleep(12)  # a new role takes a few seconds to be usable by Bedrock
        for attempt in range(8):
            try:
                kb = c.agent.create_knowledge_base(
                    name=KB_NAME, description="TraceBright source library", roleArn=role_arn,
                    knowledgeBaseConfiguration=config,
                    storageConfiguration={"type": "S3_VECTORS", "s3VectorsConfiguration": {"indexArn": index_arn}},
                    tags={"Project": "TraceBright"})["knowledgeBase"]
                break
            except ClientError as error:
                if code_of(error) != "ValidationException" or attempt == 7:
                    raise
                time.sleep(8)
        kb_id = kb["knowledgeBaseId"]
        state = "created"

    def active():
        kb = c.agent.get_knowledge_base(knowledgeBaseId=kb_id)["knowledgeBase"]
        if kb["status"] == "FAILED":
            raise RuntimeError(f"The Knowledge Base failed to start: {kb.get('failureReasons')}")
        return kb_id if kb["status"] == "ACTIVE" else None

    return wait_for(active, "the Knowledge Base"), state


def ensure_data_sources(c: Clients, kb_id: str, data_bucket: str) -> dict[str, str]:
    """Short name -> state."""
    existing = data_sources(c.agent, kb_id)
    states = {}
    for name, prefix in DATA_SOURCES.items():
        if name in existing:
            states[name] = "unchanged"
            continue
        c.agent.create_data_source(
            knowledgeBaseId=kb_id, name=f"tracebright-{name}",
            dataSourceConfiguration={"type": "S3", "s3Configuration": {
                "bucketArn": f"arn:aws:s3:::{data_bucket}", "inclusionPrefixes": [prefix]}},
            vectorIngestionConfiguration={"chunkingConfiguration": {"chunkingStrategy": "NONE"}})
        states[name] = "created"
    return states


def build(c: Clients, out=print) -> str:
    """Create whatever is missing. Returns the Knowledge Base id."""
    account = c.sts.get_caller_identity()["Account"]
    data_bucket, media = upload.bucket_name(account), media_bucket(account)
    out(f"{'data bucket':<28}{upload.ensure_bucket(c.s3, data_bucket)}")
    out(f"{'supplemental bucket':<28}{ensure_media_bucket(c, media)}")
    vector_arn, index_arn, state = ensure_vector_store(c)
    out(f"{'vector bucket and index':<28}{state}")
    role_arn, role_state = ensure_role(c, account, role_policy(account, vector_arn, data_bucket, media))
    out(f"{'knowledge base role':<28}{role_state}")
    kb_id, state = ensure_knowledge_base(c, role_arn, index_arn, media, role_state == "created")
    out(f"{'knowledge base':<28}{state} ({KB_NAME}, {kb_id})")
    for name, state in ensure_data_sources(c, kb_id, data_bucket).items():
        out(f"{'data source ' + name:<28}{state}")
    return kb_id


# ---- Sync -------------------------------------------------------------------------------------
STATISTICS = {
    "numberOfDocumentsScanned": "scanned", "numberOfNewDocumentsIndexed": "new",
    "numberOfModifiedDocumentsIndexed": "modified", "numberOfDocumentsDeleted": "deleted",
    "numberOfDocumentsFailed": "failed", "numberOfDocumentsSkipped": "skipped",
}


def describe(job: dict) -> str:
    stats = job.get("statistics", {})
    return " ".join(f"{label} {stats.get(key, 0)}" for key, label in STATISTICS.items())


RUNNING = ("STARTING", "IN_PROGRESS")


def start_job(c: Clients, kb_id: str, source_id: str) -> dict:
    """Start an ingestion job. If one is already running for this source (started earlier, perhaps by a
    run that was interrupted), follow that one instead of starting another."""
    try:
        return c.agent.start_ingestion_job(knowledgeBaseId=kb_id, dataSourceId=source_id)["ingestionJob"]
    except ClientError as error:
        if code_of(error) != "ConflictException":
            raise
    jobs = c.agent.list_ingestion_jobs(
        knowledgeBaseId=kb_id, dataSourceId=source_id, maxResults=10,
        sortBy={"attribute": "STARTED_AT", "order": "DESCENDING"})["ingestionJobSummaries"]
    running = [job for job in jobs if job["status"] in RUNNING]
    if not running:
        raise RuntimeError("The service says a job is running for this data source, but none is listed.")
    return running[0]


def sync(c: Clients, kb_id: str, only: list[str] | None = None, poll: float = 15.0, out=print) -> dict[str, dict]:
    """Ingest the uploaded files, one data source after the other (a Knowledge Base runs one job at a time),
    and wait for each to end. Returns the final job for each data source."""
    sources = {name: source_id for name, source_id in data_sources(c.agent, kb_id).items() if not only or name in only}
    started = time.time()
    final: dict[str, dict] = {}
    for name, source_id in sources.items():
        job = start_job(c, kb_id, source_id)
        out(f"Started ingestion of {name}")
        while job["status"] not in DONE:
            time.sleep(poll)
            job = c.agent.get_ingestion_job(knowledgeBaseId=kb_id, dataSourceId=source_id,
                                            ingestionJobId=job["ingestionJobId"])["ingestionJob"]
            out(f"  {name:<8}{job['status']:<12}{describe(job)}  ({time.time() - started:.0f}s)")
        final[name] = job
    out(f"Finished in {time.time() - started:.0f}s")
    for name, job in final.items():
        took = ""
        if job.get("startedAt") and job.get("updatedAt"):
            took = f"  (job took {(job['updatedAt'] - job['startedAt']).total_seconds() / 60:.1f} min)"
        out(f"{name}: {job['status']}  {describe(job)}{took}")
        for reason in job.get("failureReasons", []):
            out(f"  failed: {reason}")
    return final


def sync_ok(final: dict[str, dict]) -> bool:
    return all(job["status"] == "COMPLETE" and not job.get("statistics", {}).get("numberOfDocumentsFailed")
               for job in final.values())


# ---- Status -----------------------------------------------------------------------------------
def status(c: Clients, out=print) -> bool:
    """Print what exists. Returns True if the Knowledge Base is there."""
    kb_id = find_kb_id(agent=c.agent)
    if kb_id is None:
        out(f"{KB_NAME}: not built")
        return False
    kb = c.agent.get_knowledge_base(knowledgeBaseId=kb_id)["knowledgeBase"]
    out(f"{KB_NAME}: {kb['status']} ({kb_id})")
    for name, source_id in data_sources(c.agent, kb_id).items():
        jobs = c.agent.list_ingestion_jobs(
            knowledgeBaseId=kb_id, dataSourceId=source_id, maxResults=1,
            sortBy={"attribute": "STARTED_AT", "order": "DESCENDING"})["ingestionJobSummaries"]
        last = f"last job {jobs[0]['status']}  {describe(jobs[0])}" if jobs else "never ingested"
        out(f"  {name:<8}{last}")
    return True


# ---- Teardown ---------------------------------------------------------------------------------
def gone(check) -> bool:
    try:
        check()
    except ClientError as error:
        if code_of(error) in ("ResourceNotFoundException", "NotFoundException", "NoSuchEntity", "NoSuchBucket", "404"):
            return True
        raise
    return False


def teardown(c: Clients, out=print) -> None:
    """Delete in the order the service needs: keep the data, delete data sources, the Knowledge Base, then the store."""
    account = c.sts.get_caller_identity()["Account"]
    kb_id = find_kb_id(agent=c.agent)
    if kb_id:
        for name, source_id in data_sources(c.agent, kb_id).items():
            source = c.agent.get_data_source(knowledgeBaseId=kb_id, dataSourceId=source_id)["dataSource"]
            update = {key: source[key] for key in ("name", "dataSourceConfiguration", "vectorIngestionConfiguration")
                      if key in source}
            c.agent.update_data_source(knowledgeBaseId=kb_id, dataSourceId=source_id,
                                       dataDeletionPolicy="RETAIN", **update)
            c.agent.delete_data_source(knowledgeBaseId=kb_id, dataSourceId=source_id)
            wait_for(lambda: True if gone(lambda: c.agent.get_data_source(
                knowledgeBaseId=kb_id, dataSourceId=source_id)) else None, f"data source {name} to be deleted")
            out(f"deleted data source {name}")
        c.agent.delete_knowledge_base(knowledgeBaseId=kb_id)
        wait_for(lambda: True if gone(lambda: c.agent.get_knowledge_base(knowledgeBaseId=kb_id)) else None,
                 "the Knowledge Base to be deleted")
        out(f"deleted knowledge base {KB_NAME}")
    if not gone(lambda: c.vectors.get_vector_bucket(vectorBucketName=VECTOR_BUCKET)):
        for index in c.vectors.list_indexes(vectorBucketName=VECTOR_BUCKET)["indexes"]:
            c.vectors.delete_index(vectorBucketName=VECTOR_BUCKET, indexName=index["indexName"])
        c.vectors.delete_vector_bucket(vectorBucketName=VECTOR_BUCKET)
        out("deleted vector index and vector bucket")
    if not gone(lambda: c.iam.get_role(RoleName=ROLE_NAME)):
        try:
            c.iam.delete_role_policy(RoleName=ROLE_NAME, PolicyName="kb")
        except ClientError:
            pass
        c.iam.delete_role(RoleName=ROLE_NAME)
        out("deleted knowledge base role")
    media = media_bucket(account)
    if not gone(lambda: c.s3.head_bucket(Bucket=media)):
        for page in c.s3.get_paginator("list_object_versions").paginate(Bucket=media):
            items = [{"Key": item["Key"], "VersionId": item["VersionId"]}
                     for item in page.get("Versions", []) + page.get("DeleteMarkers", [])]
            if items:
                c.s3.delete_objects(Bucket=media, Delete={"Objects": items, "Quiet": True})
        c.s3.delete_bucket(Bucket=media)
        out("deleted supplemental bucket")
    out("The data bucket and its files were kept.")


# ---- Search -----------------------------------------------------------------------------------
def _heading(first_line: str, citation: str) -> str:
    rest = first_line[len(citation):].strip() if first_line.startswith(citation) else ""
    rest = rest.split(" [part ")[0].strip()
    return rest[1:-1] if rest.startswith("(") and rest.endswith(")") else ""


class KnowledgeBaseSearcher:
    """Finds sections by meaning. Implements core.search.Searcher, so agents can use it in place of KeywordSearcher."""

    def __init__(self, kb_id: str, client=None):
        if client is None:
            import boto3
            client = boto3.client("bedrock-agent-runtime", region_name=REGION)
        self.kb_id = kb_id
        self.client = client

    @classmethod
    def from_name(cls, name: str = KB_NAME) -> "KnowledgeBaseSearcher":
        return cls(require_kb_id(name))

    @staticmethod
    def _filter(jurisdiction: str | None, kind: str | None) -> dict | None:
        tests = [{"equals": {"key": key, "value": value}}
                 for key, value in (("jurisdiction", jurisdiction), ("kind", kind)) if value]
        return None if not tests else tests[0] if len(tests) == 1 else {"andAll": tests}

    def search(self, query: str, jurisdiction: str | None = None, kind: str | None = None,
               max_results: int = 8) -> list[SearchHit]:
        wanted = {"numberOfResults": min(100, max(max_results * 3, 10))}  # long sections come back as several pieces
        selected = self._filter(jurisdiction, kind)
        if selected:
            wanted["filter"] = selected
        response = self.client.retrieve(
            knowledgeBaseId=self.kb_id, retrievalQuery={"text": query[:1000]},
            retrievalConfiguration={"vectorSearchConfiguration": wanted})
        hits: dict[str, SearchHit] = {}
        for result in response.get("retrievalResults", []):
            hit = self._hit(result, query)
            if hit and hit.section_ref not in hits:  # results arrive best first
                hits[hit.section_ref] = hit
        return list(hits.values())[:max_results]

    @staticmethod
    def _hit(result: dict, query: str) -> SearchHit | None:
        meta = result.get("metadata", {})
        ref = meta.get("section_ref") or (f"{meta['source_id']}#{meta['section_id']}"
                                          if meta.get("source_id") and meta.get("section_id") else None)
        if not ref:
            return None
        citation = str(meta.get("citation", ""))
        first, _, body = result.get("content", {}).get("text", "").partition("\n")
        return SearchHit(section_ref=ref, citation=citation, heading=_heading(first, citation),
                         snippet=snippet(body.strip(), query), status=str(meta.get("status", "unknown")),
                         score=round(float(result.get("score", 0.0)), 4))


# ---- Command line -----------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build").add_argument("--sync", action="store_true", help="also ingest the uploaded files")
    sync_parser = commands.add_parser("sync")
    sync_parser.add_argument("--only", nargs="+", choices=list(DATA_SOURCES))
    commands.add_parser("status")
    tear = commands.add_parser("teardown")
    tear.add_argument("--yes", action="store_true", help="really delete")
    find = commands.add_parser("search")
    find.add_argument("query")
    find.add_argument("--jurisdiction")
    find.add_argument("--kind")
    find.add_argument("--max-results", type=int, default=8)
    args = parser.parse_args(argv)

    if args.command == "search":
        for hit in KnowledgeBaseSearcher.from_name().search(args.query, args.jurisdiction, args.kind, args.max_results):
            print(f"{hit.score:.3f}  {hit.citation}  ({hit.heading})  [{hit.status}]  {hit.section_ref}")
        return 0
    clients = Clients()
    if args.command == "build":
        kb_id = build(clients)
        return 0 if not args.sync else (0 if sync_ok(sync(clients, kb_id)) else 1)
    if args.command == "sync":
        return 0 if sync_ok(sync(clients, require_kb_id(agent=clients.agent), args.only)) else 1
    if args.command == "status":
        return 0 if status(clients) else 1
    if not args.yes:
        print("This deletes the Knowledge Base, its vector store and its role. Run again with --yes to do it.")
        return 1
    teardown(clients)
    return 0


if __name__ == "__main__":
    sys.exit(main())
