"""Files that are not JSON (the Word file), and a short-lived link to download them."""
import hashlib
import hmac
import secrets
import time
from pathlib import Path
from urllib.parse import urlencode


class S3Blobs:
    def __init__(self, bucket: str, prefix: str = "", client=None):
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self._client = client

    @property
    def client(self):
        if self._client is None:
            import boto3
            self._client = boto3.client("s3")
        return self._client

    def _key(self, run_id: str, name: str) -> str:
        base = f"runs/{run_id}/{name}"
        return f"{self.prefix}/{base}" if self.prefix else base

    def put(self, run_id: str, name: str, data: bytes, content_type: str) -> None:
        self.client.put_object(Bucket=self.bucket, Key=self._key(run_id, name), Body=data, ContentType=content_type)

    def link(self, run_id: str, name: str, filename: str, seconds: int) -> str:
        return self.client.generate_presigned_url(
            "get_object", ExpiresIn=seconds,
            Params={"Bucket": self.bucket, "Key": self._key(run_id, name),
                    "ResponseContentDisposition": f'attachment; filename="{filename}"'})


class LocalBlobs:
    """For the local server: files in the data folder, linked through the server's own /download address.
    A link is signed and expires, like an S3 presigned link, so a page that knows the address cannot fetch it."""

    def __init__(self, root: str | Path, base_url: str, secret: bytes | None = None):
        self.root = Path(root)
        self.base_url = base_url.rstrip("/")
        self._secret = secret or secrets.token_bytes(32)

    def _signature(self, run_id: str, name: str, expires: int) -> str:
        return hmac.new(self._secret, f"{run_id}/{name}/{expires}".encode("utf-8"), hashlib.sha256).hexdigest()

    def signed(self, run_id: str, name: str, expires: str, signature: str) -> bool:
        """The link was made by this server for this file and has not expired."""
        try:
            when = int(expires)
        except (TypeError, ValueError):
            return False
        if when < time.time():
            return False
        return hmac.compare_digest(self._signature(run_id, name, when), signature or "")

    def path(self, run_id: str, name: str) -> Path:
        return self.root / "runs" / run_id / name

    def put(self, run_id: str, name: str, data: bytes, content_type: str) -> None:
        path = self.path(run_id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def link(self, run_id: str, name: str, filename: str, seconds: int) -> str:
        expires = int(time.time()) + seconds
        query = urlencode({"filename": filename, "expires": expires,
                           "signature": self._signature(run_id, name, expires)})
        return f"{self.base_url}/download/{run_id}/{name}?{query}"
