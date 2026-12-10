"""Staff add an MDRS document to the library, and remove one they added (core/added.py keeps them).

POST /library        {title, file_name, content_base64}: a .docx or .txt file, 5 MB at most, read and cut into
                     sections (api/added_text.py). Answers 201 with the new row of GET /library.
DELETE /library/{id} a document staff added (never one of the built library): {source_id, removed: true}. Drafts that
                     quoted it keep its words; new drafts do not see it.

The deployment setting TB_LIBRARY_UPLOAD=off refuses both (403); documents already added stay in use. GET /library
says whether adding is on (`can_add`), and lists the added documents after the built ones, each with `added`.
"""
import base64
import binascii
import logging
import os
import secrets
from datetime import datetime

from core import added
from core.sources import Section, SourceRecord

from api.attachments import MAX_BYTES
from api.catalogue import _covers, _listing, catalogue_for
from api.http import Response
from api.services import Failure, Services

log = logging.getLogger(__name__)

TITLE_MOST = 200
SAMPLE_HEADINGS = 4
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
SWITCHED_OFF = "Adding documents is switched off for this copy of TraceBright."
NOT_IN_LIBRARY = "This source is not in the TraceBright library."


def upload_on(env=os.environ) -> bool:
    """TB_LIBRARY_UPLOAD: on unless the deployment says off."""
    return env.get("TB_LIBRARY_UPLOAD", "on").strip().lower() not in ("off", "false", "0", "no")


def row_of(document: added.AddedDocument) -> dict:
    """The document as GET /library lists a source, with who added it, when and from which file."""
    headings: list[str] = []
    for section in document.sections[:SAMPLE_HEADINGS]:
        if section.heading.strip() and section.heading.strip() not in headings:
            headings.append(section.heading.strip())
    return {**document.source.model_dump(mode="json"), "covers": _covers(headings, len(document.sections)),
            "section_count": len(document.sections),
            "added": {"on": document.added.on, "file_name": document.added.file_name}}


def rows(services: Services) -> list[dict]:
    """The added documents' rows, oldest first. A listing that fails leaves them out of this answer only."""
    try:
        return [row_of(document) for document in added.documents(services.files)]
    except Exception:
        log.exception("the added documents could not be listed")
        return []


def source_sections(services: Services, source_id: str) -> list[dict] | None:
    document = added.one(services.files, source_id)
    if document is None:
        return None
    return _listing([(s.section_id, s.citation, s.heading) for s in document.sections])


def section_file(services: Services, source_id: str, section_id: str, removed: bool = False) -> dict | None:
    """One section's stored file; with `removed` (a draft's own read), also of a document removed since."""
    document = added.one(services.files, source_id, removed)
    for section in document.sections if document else []:
        if section.section_id == section_id:
            return section.model_dump()
    return None


def _plain_title(value) -> str:
    title = " ".join(str(value or "").split())
    if not title:
        raise Failure(400, "Give the document a title.")
    if len(title) > TITLE_MOST:
        raise Failure(400, f"That title is too long ({TITLE_MOST} characters at most).")
    return title


def _file(body: dict) -> tuple[str, bytes]:
    name = " ".join(str(body.get("file_name") or "").split())
    extension = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if extension not in ("docx", "txt"):
        raise Failure(400, "TraceBright can add .docx and .txt files only.")
    try:
        data = base64.b64decode(str(body.get("content_base64") or ""), validate=True)
    except (binascii.Error, ValueError):
        raise Failure(400, "That file could not be read. Try adding it again.")
    if not data:
        raise Failure(400, "That file has no text in it.")
    if len(data) > MAX_BYTES:
        raise Failure(413, "That file is larger than 5 MB.")
    return name, data


def _day(moment: datetime) -> str:
    return f"{MONTHS[moment.month - 1]} {moment.day}, {moment.year}"


def _same(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


def make_document(title: str, name: str, data: bytes, moment: datetime) -> added.AddedDocument:
    """The document as it is kept: its record (an MDRS manual in force, which staff vouch for by adding it) and its
    sections with their exact text. A new id each time."""
    from api.added_text import citations, section_pieces
    from library_build.parsers.common import slug
    found = section_pieces(name, data)
    source_id = f"{added.ID_START}{slug(title, 40)}-{secrets.token_hex(3)}"
    record = SourceRecord(
        source_id=source_id, title=title, url=f"added:{name}", retrieved=moment.date().isoformat(),
        status="in_force", status_note=f"Added by staff on {_day(moment)} from {name}",
        kind=added.KIND, jurisdiction=added.JURISDICTION, official=True)
    sections = [Section(source_id=source_id, section_id=f"{n:03d}", citation=citation, heading=piece.heading,
                        text=piece.text, kind=record.kind, jurisdiction=record.jurisdiction, status=record.status,
                        status_note=record.status_note, url=record.url, retrieved=record.retrieved)
                for n, (piece, citation) in enumerate(zip(found, citations(title, found)), 1)]
    return added.AddedDocument(source=record, sections=sections,
                               added=added.Added(on=moment.isoformat(timespec="seconds"), file_name=name))


def add_document(services: Services, request) -> Response:
    if not upload_on():
        raise Failure(403, SWITCHED_OFF)
    body = request.json()
    if not isinstance(body, dict):
        raise Failure(400, "Send the document as a file name, its contents and a title.")
    title = _plain_title(body.get("title"))
    name, data = _file(body)
    held = added.documents(services.files)
    if len(held) >= added.MOST:
        raise Failure(409, f"The library already holds {added.MOST} documents added by staff, the most it can. "
                           "Remove one first.")
    built = catalogue_for(services.library).rows(services.library, services.files)
    if any(_same(title, row.get("title") or "") for row in built) or any(_same(title, d.source.title) for d in held):
        raise Failure(409, "A source with that title is already in the library. Choose another title.")
    moment = services.now()
    for _ in range(3):
        document = make_document(title, name, data, moment)
        if services.files.create(added.key_of(document.source_id), document.model_dump(mode="json")):
            log.info("document %s added: %d sections", document.source_id, len(document.sections))
            return Response(201, row_of(document))
    raise Failure(409, "That document could not be added just now. Try again.")


def remove_document(services: Services, request, source_id: str) -> dict:
    if not upload_on():
        raise Failure(403, SWITCHED_OFF)
    if not added.is_added(source_id):
        built = catalogue_for(services.library).rows(services.library, services.files)
        if any(row.get("source_id") == source_id for row in built):
            raise Failure(403, "Only documents added by staff can be removed.")
        raise Failure(404, NOT_IN_LIBRARY)
    document = added.one(services.files, source_id)
    if document is None:
        raise Failure(404, NOT_IN_LIBRARY)
    # Kept for the drafts that quoted it, out of every new draft's way. Written before the original goes, so a
    # failure between the two leaves the document listed, never lost.
    kept = document.model_copy(update={"removed": services.now().isoformat(timespec="seconds")})
    services.files.write(added.key_of(source_id, removed=True), kept.model_dump(mode="json"))
    services.files.delete(added.key_of(source_id))
    log.info("document %s removed", source_id)
    return {"source_id": source_id, "removed": True}
