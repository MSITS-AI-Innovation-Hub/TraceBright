"""One store made of several library folders opened read-only, with anything new (web captures, the
citation index) written to a separate folder. Some sources can be hidden, for example to run a request
as if an MDRS draft were not held."""
import posixpath
from typing import Any, Iterator

from core.files import Files

INDEX_PREFIX = "index/"


class LayeredFiles:
    def __init__(self, top: Files, bases: list[Files], hidden: tuple[str, ...] = ()):
        self.top = top
        self.bases = list(bases)
        self.hidden = frozenset(hidden)

    def _hidden(self, key: str) -> bool:
        parts = posixpath.normpath(key).split("/")
        if len(parts) < 2:
            return False
        if parts[0] == "sections":
            return parts[1] in self.hidden
        if parts[0] == "sources":
            return parts[1].removesuffix(".json") in self.hidden
        return False

    def _visible_index(self, index: dict) -> dict:
        return {key: ref for key, ref in index.items() if ref.partition("#")[0] not in self.hidden}

    def _read_index(self, key: str) -> dict | None:
        """The top folder's index if it has one; else all the libraries' indexes merged;
        else None, so the store rebuilds one into the top folder."""
        own = self.top.read(key)
        if own is not None:
            return self._visible_index(own)
        merged = {}
        for base in reversed(self.bases):
            index = base.read(key)
            if index is None:
                return None
            merged.update(index)
        return self._visible_index(merged)

    def read(self, key: str) -> Any | None:
        if self._hidden(key):
            return None
        if key.startswith(INDEX_PREFIX):
            return self._read_index(key)
        for layer in (self.top, *self.bases):
            value = layer.read(key)
            if value is not None:
                return value
        return None

    def write(self, key: str, value: Any) -> None:
        self.top.write(key, value)

    def keys(self, prefix: str = "") -> Iterator[str]:
        seen = set()
        for layer in (self.top, *self.bases):
            for key in layer.keys(prefix):
                if key not in seen and not self._hidden(key):
                    seen.add(key)
                    yield key

    def child(self, prefix: str) -> "LayeredFiles":
        return LayeredFiles(self.top.child(prefix), [base.child(prefix) for base in self.bases])


def open_library(locations: list[str], top: Files | None = None, hidden: tuple[str, ...] = (), client=None):
    """One SourceStore over several library locations (folders or "s3://bucket/prefix"), read-only.
    New files (captures, a rebuilt index) go to `top`; without one they are kept in memory.
    `client` is an S3 client to share between the locations, so they use one set of connections."""
    from core.files import open_files
    from core.sources import SourceStore
    bases = [open_files(location, client) for location in locations if location]
    return SourceStore(LayeredFiles(top if top is not None else MemoryFiles(), bases, hidden))


class MemoryFiles:
    """Files kept in memory, for a store that must never write to its libraries."""

    def __init__(self, data: dict | None = None, prefix: str = ""):
        self.data = {} if data is None else data
        self.prefix = prefix

    def _key(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def read(self, key: str) -> Any | None:
        return self.data.get(self._key(key))

    def write(self, key: str, value: Any) -> None:
        self.data[self._key(key)] = value

    def keys(self, prefix: str = "") -> Iterator[str]:
        start = "/".join(part for part in (self.prefix, prefix.strip("/")) if part)
        start = f"{start}/" if start else ""
        strip = len(self.prefix) + 1 if self.prefix else 0
        return iter(sorted(k[strip:] for k in list(self.data) if k.startswith(start)))

    def newest(self, prefix: str = "") -> None:
        return None

    def create(self, key: str, value: Any) -> bool:
        return self.data.setdefault(self._key(key), value) is value

    def child(self, prefix: str) -> "MemoryFiles":
        return MemoryFiles(self.data, self._key(prefix))

    def delete(self, key: str) -> None:
        self.data.pop(self._key(key), None)
