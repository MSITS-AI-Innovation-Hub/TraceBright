"""Source text: one Section is one citable unit. The store reads and writes them by reference."""
import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, field_validator

from core.files import Files, open_files

Kind = Literal["law", "rule", "guidance", "standard", "practice", "manual", "template"]
Jurisdiction = Literal["federal", "mississippi", "mdrs", "professional"]
Status = Literal["in_force", "proposed", "repealed", "old_edition", "synthetic", "unknown"]


class SourceRecord(BaseModel):
    """One source document, such as 34 CFR Part 361."""
    source_id: str
    title: str
    url: str
    retrieved: str
    status: Status
    status_note: str = ""
    kind: Kind
    jurisdiction: Jurisdiction
    official: bool = True  # False for a copy taken from a non-government site

    @field_validator("source_id")
    @classmethod
    def _plain_id(cls, value: str) -> str:
        if not re.fullmatch(r"[a-z0-9][a-z0-9.-]*", value):
            raise ValueError("source_id uses lowercase letters, digits, dots and hyphens only")
        return value


class Section(BaseModel):
    """One citable unit of source text."""
    source_id: str
    section_id: str
    citation: str
    heading: str
    text: str
    kind: Kind
    jurisdiction: Jurisdiction
    status: Status
    status_note: str = ""
    url: str
    retrieved: str
    origin: Literal["library", "web_found"] = "library"

    @field_validator("section_id")
    @classmethod
    def _no_hash(cls, value: str) -> str:
        if not value or "#" in value:
            raise ValueError("section_id must not be empty or contain '#'")
        return value

    @property
    def ref(self) -> str:
        return make_ref(self.source_id, self.section_id)


def make_ref(source_id: str, section_id: str) -> str:
    return f"{source_id}#{section_id}"


SOURCE_ID = re.compile(r"[a-z0-9][a-z0-9.-]*")


def plain_source_id(source_id: str) -> bool:
    """A source id as SourceRecord allows it: no slashes, no "..", so it cannot name a folder elsewhere."""
    return bool(SOURCE_ID.fullmatch(source_id)) and ".." not in source_id


def split_ref(section_ref: str) -> tuple[str, str]:
    source_id, sep, section_id = section_ref.partition("#")
    if not sep or not source_id or not section_id:
        raise ValueError(f"not a section reference: {section_ref!r}")
    return source_id, section_id


def _file_name(section_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", section_id)


def citation_key(citation: str) -> str:
    """Reduce a citation to a form where the ways of writing it compare equal.

    "34 CFR § 361.47", "34 C.F.R. 361.47" and "34 CFR 361.47 (Record of services)" give one key.
    """
    text = unicodedata.normalize("NFKC", citation).casefold()
    text = re.sub(r"\s*\([^()]*[a-z]{3,}[^()]*\)\s*$", "", text)  # a trailing descriptor in brackets
    text = text.replace("c.f.r.", "cfr").replace("u.s.c.", "usc").replace("miss. admin. code", "miss admin code")
    text = re.sub(r"§+|\bsections?\b|\bsec\.", " ", text)
    text = re.sub(r"[,;]", " ", text)
    text = re.sub(r"\s+", " ", text).strip().rstrip(".")
    return text


class SourceStore:
    """Sections by reference and by citation. Works on a folder or on S3."""

    INDEX = "index/citations.json"
    BUNDLE = "bundle/sections.json"

    def __init__(self, files: Files):
        self.files = files
        self._index: dict[str, str] | None = None

    def _section_key(self, source_id: str, section_id: str) -> str:
        return f"sections/{source_id}/{_file_name(section_id)}.json"

    def get(self, section_ref: str) -> Section | None:
        try:
            source_id, section_id = split_ref(section_ref)
        except ValueError:
            return None
        if not plain_source_id(source_id):
            return None
        data = self.files.read(self._section_key(source_id, section_id))
        if data is None or data.get("section_id") != section_id or data.get("source_id") != source_id:
            return None
        return Section.model_validate(data)

    def put(self, section: Section) -> str:
        key = self._section_key(section.source_id, section.section_id)
        existing = self.files.read(key)
        if existing is not None and existing.get("section_id") != section.section_id:
            raise ValueError(
                f"{section.ref} and {make_ref(section.source_id, existing['section_id'])} "
                "would be saved under the same file name"
            )
        self.files.write(key, section.model_dump())
        if self._index is not None:
            self._index[citation_key(section.citation)] = section.ref
        return section.ref

    def put_source(self, record: SourceRecord) -> None:
        self.files.write(f"sources/{record.source_id}.json", record.model_dump())

    def get_source(self, source_id: str) -> SourceRecord | None:
        if not plain_source_id(source_id):
            return None
        data = self.files.read(f"sources/{source_id}.json")
        return SourceRecord.model_validate(data) if data else None

    def list_sources(self) -> list[SourceRecord]:
        return [SourceRecord.model_validate(self.files.read(key)) for key in self.files.keys("sources")]

    def list_source(self, source_id: str) -> list[tuple[str, str]]:
        """(section_id, heading) for every section of one source, in file order."""
        if not plain_source_id(source_id):
            return []
        rows = []
        for key in self.files.keys(f"sections/{source_id}/"):
            data = self.files.read(key)
            if data and data.get("source_id") == source_id:
                rows.append((data["section_id"], data["heading"]))
        return rows

    def rebuild_index(self) -> int:
        """Scan every section and write the citation index. Run after loading the library."""
        index = {}
        for key in self.files.keys("sections"):
            data = self.files.read(key)
            index[citation_key(data["citation"])] = make_ref(data["source_id"], data["section_id"])
        self.files.write(self.INDEX, index)
        self._index = index
        return len(index)

    def write_bundle(self) -> int:
        """Write every section into one file, so search can load a whole library with one read.
        Run after loading the library, with rebuild_index."""
        sections = [self.files.read(key) for key in self.files.keys("sections")]
        self.files.write(self.BUNDLE, sections)
        return len(sections)

    def read_bundle(self) -> list[Section] | None:
        """Every section from the bundle file, or None when the library has none."""
        data = self.files.read(self.BUNDLE)
        return None if data is None else [Section.model_validate(item) for item in data]

    def find_by_citation(self, citation: str) -> Section | None:
        if self._index is None:
            stored = self.files.read(self.INDEX)
            if stored is None:
                self.rebuild_index()
            else:
                self._index = stored
        ref = self._index.get(citation_key(citation))
        return self.get(ref) if ref else None


def open_store(location: str, client=None) -> SourceStore:
    """A folder path, or "s3://bucket/library"."""
    return SourceStore(open_files(location, client))
