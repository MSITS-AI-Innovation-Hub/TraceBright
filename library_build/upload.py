"""Upload the built library to the private data bucket. Only files that changed are sent.

    python -m library_build.upload [--build build] [--only library kb private private-kb] [--delete]

The bucket is `tracebright-data-<account id>`; the account id is read at run time. Layout:

    build/library      -> library/            exact text, read by the cloud agent's source store
    build/kb           -> kb/public/          Knowledge Base files for the public library
    build/private      -> private/library/    MDRS's own drafts, exact text
    build/private-kb   -> kb/private/         Knowledge Base files for the MDRS drafts

A file is unchanged when its MD5 equals the bucket's ETag. Files in the bucket that are no longer built
are listed, and removed only with --delete (the bucket is versioned, so a removal can be undone).
"""
import argparse
import hashlib
import json
import mimetypes
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from core.settings import REGION

BUCKET_BASE = "tracebright-data"
TAGS = [{"Key": "Project", "Value": "TraceBright"}]
TARGETS = {
    "library": "library/",
    "kb": "kb/public/",
    "private": "private/library/",
    "private-kb": "kb/private/",
}
WORKERS = 32
CONTENT_TYPES = {".json": "application/json", ".txt": "text/plain; charset=utf-8"}


def bucket_name(account: str) -> str:
    return f"{BUCKET_BASE}-{account}"


def account_id(session) -> str:
    return session.client("sts").get_caller_identity()["Account"]


def make_client(session=None):
    import boto3
    from botocore.config import Config
    session = session or boto3.Session(region_name=REGION)
    return session.client("s3", config=Config(max_pool_connections=WORKERS * 2, retries={"max_attempts": 8, "mode": "adaptive"}))


def ensure_bucket(s3, bucket: str) -> str:
    """Create the private, versioned, encrypted, tagged bucket if it is missing. Returns "created" or "unchanged"."""
    state = "unchanged"
    try:
        s3.head_bucket(Bucket=bucket)
    except Exception as error:
        if getattr(error, "response", {}).get("Error", {}).get("Code") not in ("404", "NoSuchBucket", "NotFound"):
            raise
        s3.create_bucket(Bucket=bucket)
        state = "created"
    s3.put_public_access_block(Bucket=bucket, PublicAccessBlockConfiguration={
        "BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": True, "RestrictPublicBuckets": True})
    s3.put_bucket_versioning(Bucket=bucket, VersioningConfiguration={"Status": "Enabled"})
    s3.put_bucket_encryption(Bucket=bucket, ServerSideEncryptionConfiguration={
        "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]})
    s3.put_bucket_tagging(Bucket=bucket, Tagging={"TagSet": TAGS})
    s3.put_bucket_policy(Bucket=bucket, Policy=json.dumps({"Version": "2012-10-17", "Statement": [{
        "Sid": "SecureTransportOnly", "Effect": "Deny", "Principal": "*", "Action": "s3:*",
        "Resource": [f"arn:aws:s3:::{bucket}", f"arn:aws:s3:::{bucket}/*"],
        "Condition": {"Bool": {"aws:SecureTransport": "false"}}}]}))
    return state


def local_files(folder: Path) -> dict[str, Path]:
    """Relative key -> path, for every file under the folder except hidden ones."""
    return {path.relative_to(folder).as_posix(): path
            for path in sorted(folder.rglob("*")) if path.is_file() and not path.name.startswith(".")}


def md5_of(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def remote_etags(s3, bucket: str, prefix: str) -> dict[str, str]:
    """Key (without the prefix) -> ETag, for every object under the prefix."""
    found = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            found[item["Key"][len(prefix):]] = item["ETag"].strip('"')
    return found


@dataclass
class Counts:
    uploaded: int = 0
    unchanged: int = 0
    deleted: int = 0
    extra: int = 0
    seconds: float = 0.0
    errors: list[str] = field(default_factory=list)


def _put(s3, bucket: str, key: str, path: Path) -> None:
    content_type = CONTENT_TYPES.get(path.suffix) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    s3.put_object(Bucket=bucket, Key=key, Body=path.read_bytes(), ContentType=content_type)


def sync_folder(s3, bucket: str, folder: Path, prefix: str, delete: bool = False) -> Counts:
    """Make the prefix match the folder, sending only files whose MD5 differs from the stored ETag."""
    started = time.time()
    counts = Counts()
    local = local_files(folder)
    remote = remote_etags(s3, bucket, prefix)
    with ThreadPoolExecutor(WORKERS) as pool:
        sums = dict(zip(local, pool.map(md5_of, local.values())))
        changed = [name for name in local if remote.get(name) != sums[name]]
        counts.unchanged = len(local) - len(changed)

        def send(name: str) -> str | None:
            try:
                _put(s3, bucket, prefix + name, local[name])
            except Exception as error:
                return f"{prefix}{name}: {type(error).__name__}"
            return None

        for problem in pool.map(send, changed):
            if problem:
                counts.errors.append(problem)
        counts.uploaded = len(changed) - len(counts.errors)
    stale = sorted(set(remote) - set(local))
    if delete:
        for start in range(0, len(stale), 1000):
            batch = stale[start:start + 1000]
            s3.delete_objects(Bucket=bucket, Delete={"Objects": [{"Key": prefix + name} for name in batch], "Quiet": True})
        counts.deleted = len(stale)
    else:
        counts.extra = len(stale)
    counts.seconds = time.time() - started
    return counts


def run(build: Path, only: list[str] | None = None, delete: bool = False, session=None, out=print) -> dict[str, Counts]:
    import boto3
    session = session or boto3.Session(region_name=REGION)
    s3 = make_client(session)
    bucket = bucket_name(account_id(session))
    out(f"Data bucket: {ensure_bucket(s3, bucket)}")
    results = {}
    for name, prefix in TARGETS.items():
        if only and name not in only:
            continue
        folder = build / name
        if not folder.is_dir():
            out(f"{name:<11} not found at {folder}, skipped")
            continue
        counts = sync_folder(s3, bucket, folder, prefix, delete)
        results[name] = counts
        note = f", {counts.extra} in the bucket but no longer built (use --delete)" if counts.extra else ""
        note += f", {counts.deleted} removed" if counts.deleted else ""
        note += f", {len(counts.errors)} FAILED" if counts.errors else ""
        out(f"{name:<11} -> {prefix:<17} {counts.uploaded:>6} uploaded {counts.unchanged:>6} unchanged "
            f"in {counts.seconds:.0f}s{note}")
        for problem in counts.errors[:10]:
            out(f"  failed: {problem}")
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build", default="build", help="folder holding library, kb, private and private-kb")
    parser.add_argument("--only", nargs="+", choices=list(TARGETS), help="upload only these")
    parser.add_argument("--delete", action="store_true", help="remove files from the bucket that are no longer built")
    args = parser.parse_args(argv)
    results = run(Path(args.build), args.only, args.delete)
    return 1 if any(counts.errors for counts in results.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
