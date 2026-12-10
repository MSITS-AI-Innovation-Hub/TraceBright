"""One small interface for reading and writing JSON files, in a folder or in S3."""
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Protocol


class Files(Protocol):
    def read(self, key: str) -> Any | None: ...
    def write(self, key: str, value: Any) -> None: ...
    def keys(self, prefix: str = "") -> Iterator[str]: ...
    def child(self, prefix: str) -> "Files": ...
    def delete(self, key: str) -> None: ...
    def newest(self, prefix: str = "") -> datetime | None: ...
    def create(self, key: str, value: Any) -> bool: ...


class LocalFiles:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root.resolve() not in path.parents and path != self.root.resolve():
            raise ValueError(f"key leaves the folder: {key}")
        return path

    def read(self, key: str) -> Any | None:
        path = self._path(key)
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def write(self, key: str, value: Any) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f"{path.suffix}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)

    def create(self, key: str, value: Any) -> bool:
        """Write the file only if it does not exist yet. False if it already did. Safe between processes."""
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f"{path.suffix}.{os.getpid()}.{threading.get_ident()}.new")
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
        try:
            os.link(tmp, path)
            return True
        except FileExistsError:
            return False
        finally:
            tmp.unlink(missing_ok=True)

    def keys(self, prefix: str = "") -> Iterator[str]:
        base = self.root / prefix
        if not base.is_dir():
            return
        for path in sorted(base.rglob("*.json")):
            yield path.relative_to(self.root).as_posix()

    def newest(self, prefix: str = "") -> datetime | None:
        """When any file under the folder last changed, or None if there is none."""
        base = self.root / prefix
        times = [path.stat().st_mtime for path in base.rglob("*") if path.is_file()] if base.is_dir() else []
        return datetime.fromtimestamp(max(times), timezone.utc) if times else None

    def child(self, prefix: str) -> "LocalFiles":
        return LocalFiles(self.root / prefix)

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


READ_WORKERS = 32  # parallel reads when loading many files, and the S3 connection pool to match


class S3Files:
    def __init__(self, bucket: str, prefix: str = "", client: Any = None):
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self._client = client

    @property
    def client(self) -> Any:
        if self._client is None:
            import boto3  # imported here so the formats work without AWS set up
            from botocore.config import Config
            self._client = boto3.client("s3", config=Config(max_pool_connections=READ_WORKERS))
        return self._client

    def _key(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def read(self, key: str) -> Any | None:
        try:
            body = self.client.get_object(Bucket=self.bucket, Key=self._key(key))["Body"].read()
        except Exception as error:  # botocore raises a generated NoSuchKey class
            if type(error).__name__ in ("NoSuchKey", "KeyError") or "NoSuchKey" in str(error):
                return None
            raise
        return json.loads(body.decode("utf-8"))

    def write(self, key: str, value: Any) -> None:
        self.client.put_object(
            Bucket=self.bucket, Key=self._key(key),
            Body=json.dumps(value, ensure_ascii=False).encode("utf-8"),
            ContentType="application/json",
        )

    def create(self, key: str, value: Any) -> bool:
        """Write the object only if it does not exist yet (an S3 conditional write). False if it already did."""
        try:
            self.client.put_object(
                Bucket=self.bucket, Key=self._key(key), IfNoneMatch="*",
                Body=json.dumps(value, ensure_ascii=False).encode("utf-8"), ContentType="application/json")
        except Exception as error:
            code = getattr(error, "response", {}).get("Error", {}).get("Code", "")
            if code in ("PreconditionFailed", "ConditionalRequestConflict"):
                return False
            raise
        return True

    def _listing(self, prefix: str) -> Iterator[dict]:
        """The objects in one folder. The trailing slash keeps "sections/a-1" from listing "sections/a-10"."""
        start = "/".join(part for part in (self.prefix, prefix.strip("/")) if part)
        start = f"{start}/" if start else ""
        for page in self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=start):
            yield from page.get("Contents", [])

    def keys(self, prefix: str = "") -> Iterator[str]:
        strip = len(self.prefix) + 1 if self.prefix else 0
        for item in self._listing(prefix):
            if item["Key"].endswith(".json"):
                yield item["Key"][strip:]

    def newest(self, prefix: str = "") -> datetime | None:
        """When any object under the folder last changed, or None if there is none."""
        return max((item["LastModified"] for item in self._listing(prefix)), default=None)

    def child(self, prefix: str) -> "S3Files":
        return S3Files(self.bucket, self._key(prefix), self._client)

    def delete(self, key: str) -> None:
        self.client.delete_object(Bucket=self.bucket, Key=self._key(key))


def open_files(location: str, client: Any = None) -> Files:
    """A folder path, or "s3://bucket/prefix"."""
    if location.startswith("s3://"):
        bucket, _, prefix = location[5:].partition("/")
        return S3Files(bucket, prefix, client)
    return LocalFiles(location)
