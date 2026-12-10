"""Refresh by hand: fetch each library source that has an official address and replace the file if its text changed.

    python -m library_build.refresh [--library ../library] [--build build] [--dry-run] [--no-publish]
                                    [--only ecfr poms pdf] [--report build/refresh-report.md]

Three families have an address in refresh_addresses.json:
    ecfr   an eCFR part, fetched as XML for the latest date and written in the library's text layout
    poms   an SSA POMS subchapter: each section page listed in the file is fetched and compared
    pdf    a Secretary of State rule PDF

A source that has not changed is left alone, file and date. A changed source is rewritten with today's
retrieved date, but only if the new text still splits into sections (98% of its words kept); otherwise
the old file stays and the report says why. A source that cannot be reached keeps its old file and is
listed. After the sources are checked, a change runs the split, uploads what differs and starts a sync.
"""
import argparse
import json
import re
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Callable

from library_build.coverage import MINIMUM, body_of, coverage
from library_build.parsers import parse
from library_build.parsers.common import words

ADDRESSES = Path(__file__).with_name("refresh_addresses.json")
REPOSITORY_LIBRARY = Path(__file__).resolve().parents[2] / "library"
ECFR = "https://www.ecfr.gov/api/versioner/v1"
POMS_HOST = "https://secure.ssa.gov/poms.nsf/lnx/"
SAME_AT_LEAST = 0.985  # shared share of words above which two copies of a page or PDF count as the same text
MAX_BYTES = 80_000_000


class Unreachable(Exception):
    """A site did not answer, refused, or sent something that is not the expected document."""


Get = Callable[[str], bytes]


def official_get(url: str) -> bytes:
    from toolsets._shared.capture import ToolError, fetch_official
    try:
        return fetch_official(url, max_bytes=MAX_BYTES).body
    except ToolError as error:
        raise Unreachable(error.message) from None


@dataclass
class Outcome:
    file: str
    family: str
    state: str                    # unchanged | changed | unreachable | kept
    detail: str = ""
    sections: list[str] = field(default_factory=list)


PHONE = re.compile(r"(?<![\d.])(?:\+?1[-. ]?)?(?:\(\d{3}\)\s?|\d{3}[-. ])\d{3}[-. ]\d{4}(?![\d])")


def redact(text: str) -> str:
    """The library holds no telephone numbers: each is replaced, as in the files already stored."""
    return PHONE.sub("[phone removed]", text)


def squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def similarity(a: str, b: str) -> float:
    """Share of words the two texts have in common, ignoring order, spacing and layout."""
    first, second = Counter(words(a)), Counter(words(b))
    size = max(sum(first.values()), sum(second.values()))
    return 1.0 if size == 0 else sum((first & second).values()) / size


# ---- eCFR -------------------------------------------------------------------------------------
# Left out to match the library files already stored: authority lines, approvals and appendix sub-headings.
_DROPPED = {"SECAUTH", "PARAUTH", "APPRO", "EDNOTE", "EFFDNOT", "HD1", "HD2", "HD3"}


def _flat(element: ET.Element, skip: str = "") -> str:
    """The text of an element on one line; text inside a `skip` element (footnote marks) is left out."""
    def text(node: ET.Element) -> str:
        inner = "" if node.tag == skip else (node.text or "") + "".join(text(child) for child in node)
        return inner + (node.tail or "" if node is not element else "")
    return squash(text(element))


def ecfr_lines(xml: str) -> list[str]:
    """The library's layout for an eCFR part: a blank line before every heading, one line per paragraph.
    Authority notes in square brackets after a section are kept; the parenthesised authority lines are not."""
    root = ET.fromstring(xml.lstrip("﻿").strip())
    out: list[str] = []

    def walk(parent: ET.Element) -> None:
        for child in parent:
            tag = child.tag.upper()
            if tag.startswith("DIV"):
                out.append("")
                walk(child)
            elif tag == "HEAD":
                out.extend([_flat(child, skip="SU"), ""])
            elif tag in _DROPPED:
                continue
            elif tag in ("AUTH", "SOURCE"):
                out.append(" ".join(_flat(part) for part in child if part.tag.upper() != "HED"))
            elif tag in ("GPOTABLE", "TABLE"):
                for caption in child.iter("CAPTION"):
                    out.append(_flat(caption))
                for row in list(child.iter("ROW")) + list(child.iter("TR")):
                    cells = [_flat(cell) for cell in row]
                    out.append(" | ".join(cells))
            elif text := _flat(child):
                out.append(text)

    walk(root)
    return out


def ecfr_query(entry: dict) -> str:
    return f"part={entry['part']}" + (f"&subpart={entry['subpart']}" if entry.get("subpart") else "")


def ecfr_date(entry: dict, get: Get) -> str:
    titles = json.loads(get(f"{ECFR}/titles.json").decode("utf-8"))["titles"]
    for title in titles:
        if title["number"] == entry["title"] and title.get("up_to_date_as_of"):
            return title["up_to_date_as_of"]
    raise Unreachable(f"eCFR did not give a date for title {entry['title']}")


def ecfr_amended(entry: dict, get: Get, since: str) -> list[str]:
    """The sections of the part that eCFR says changed after the stored copy's date. Empty if none did.
    The text itself is fetched only when something changed, so a different way of writing the same text
    cannot look like an amendment."""
    versions = json.loads(get(f"{ECFR}/versions/title-{entry['title']}.json?{ecfr_query(entry)}").decode("utf-8"))
    names = set()
    for item in versions.get("content_versions", []):
        if max(item.get("issue_date") or "", item.get("amendment_date") or "") > since:
            number = item.get("identifier", "")
            name = f"{entry['title']} CFR {number}" if re.match(r"\d+\.\d", number) else f"{entry['title']} CFR Part {entry['part']}, {number}"
            names.add(name if item.get("substantive", True) else name + " (editorial)")
    return sorted(names)


def fetch_ecfr(entry: dict, get: Get) -> tuple[str, dict]:
    on = ecfr_date(entry, get)
    address = f"{ECFR}/full/{on}/title-{entry['title']}.xml?{ecfr_query(entry)}"
    xml = get(address).decode("utf-8-sig", errors="replace")
    try:
        lines = ecfr_lines(xml)
    except ET.ParseError:
        raise Unreachable("eCFR sent something that is not the part's text") from None
    if not any(line.startswith("§ ") for line in lines):
        raise Unreachable("eCFR sent no sections for this part")
    return redact("\n".join(lines).strip()) + "\n", {"ecfr_date": on}


# ---- POMS -------------------------------------------------------------------------------------
_BLOCK_EDGE = re.compile(r"^={20,}\s*$")
_POMS_URL = re.compile(r"^URL: (?:https?://(?:policy|secure)\.ssa\.gov/poms\.nsf/lnx/)(\w+)\s*$")


def poms_blocks(head: str, lines: list[str]) -> list[dict]:
    """The section pages a stored POMS file holds. Each block: its title line, its page number, the line
    with its effective date, and the lines where its text starts and ends. A file with one section has no
    divider lines; its page is the one in the file's header."""
    edges = [i for i, line in enumerate(lines) if _BLOCK_EDGE.match(line)]
    blocks = []
    for first, second in zip(edges[::2], edges[1::2]):
        page = next((_POMS_URL.match(line) for line in lines[first:second] if _POMS_URL.match(line)), None)
        effective = next((i for i in range(first, second) if lines[i].startswith("Effective Dates:")), None)
        if page and effective is not None:
            blocks.append({"title": lines[first + 1], "page": page.group(1), "effective": effective, "start": second + 1,
                           "end": next((e for e in edges if e > second), len(lines))})
    if not blocks:
        page = next((m for m in map(_POMS_URL.match, head.split("\n")) if m), None)
        effective = next((i for i, line in enumerate(lines) if line.startswith("Effective Dates:")), None)
        if page and effective is not None and effective > 0:
            blocks.append({"title": lines[effective - 1], "page": page.group(1), "effective": effective,
                           "start": effective + 1, "end": len(lines)})
    return blocks


def page_text(html: bytes) -> tuple[str, str, str]:
    """(title line, transmittal, text) of a POMS page."""
    from toolsets._shared.text import html_to_text
    title, text = html_to_text(html.decode("utf-8", errors="replace"), ("class", "poms"))
    if not text:
        raise Unreachable("the POMS page had no text")
    lines = text.splitlines()
    heading = next((i for i, line in enumerate(lines) if re.match(r"(DI|GN|QR|SI|RS) \d{5}\.\d{3}\b", line)), None)
    if heading is None:
        raise Unreachable("the POMS page did not have the expected layout")
    transmittal = next((line.strip() for line in lines[:heading] if line.strip()), "")
    body = "\n".join(lines[heading + 1:])
    return title, transmittal, redact(re.sub(r"^•\n+", "• ", body, flags=re.MULTILINE).strip())


def differs(stored: str, current: str, noise: str) -> bool:
    """Do the two texts differ in any word other than those of the section's title (which one copy may
    wrap or repeat)? Order, spacing and bullet marks are ignored; a changed number is a difference."""
    a, b = Counter(words(stored)), Counter(words(current))
    rest = (a - b) + (b - a)
    rest -= Counter(words(noise))
    return sum(rest.values()) > 0


def fetch_poms(entry: dict, get: Get, head: str, text: str) -> tuple[str, list[str]]:
    """(file body with every changed section page replaced by the current page, the changed sections)."""
    lines = text.split("\n")
    blocks = poms_blocks(head, lines)
    if not blocks:
        raise Unreachable("no section pages are listed in this file")
    changed = []
    edits = []
    for block in blocks:
        title, transmittal, body = page_text(get(POMS_HOST + block["page"]))
        if not differs("\n".join(lines[block["start"]:block["end"]]), body, f"{title} {block['title']}"):
            continue
        changed.append(" ".join(block["title"].split()[:2]))
        stamp = (re.search(r"(\d{2}/\d{2}/\d{4})\s*$", title) or [None, "date not shown"])[1]
        effective = f"Effective Dates: {stamp} - Present; Latest transmittal: {transmittal}; Last revised: {stamp}"
        edits.append((block, effective, body.split("\n")))
    for block, effective, body in reversed(edits):
        lines[block["start"]:block["end"]] = [""] + body + [""]
        lines[block["effective"]] = effective
    return "\n".join(lines), changed


# ---- PDF --------------------------------------------------------------------------------------
def fetch_pdf(entry: dict, get: Get) -> tuple[str, dict]:
    from toolsets._shared.text import pdf_to_text
    data = get(entry["url"])
    if not data.startswith(b"%PDF"):
        raise Unreachable("the address did not return a PDF")
    return redact(pdf_to_text(data)) + "\n", {}


# ---- Comparing and writing ----------------------------------------------------------------------
def split_file(text: str) -> tuple[str, str]:
    """(header block, body): the header is the run of lines before the first blank line."""
    head, _, body = text.partition("\n\n")
    return head, body


def stamp_header(header: str, today: str, extra: dict) -> str:
    lines = header.split("\n")
    for i, line in enumerate(lines):
        if line.startswith("Retrieved:"):
            line = re.sub(r"\d{4}-\d{2}-\d{2}", today, line, count=1)
            if extra.get("ecfr_date"):
                line = re.sub(r"/full/\d{4}-\d{2}-\d{2}/", f"/full/{extra['ecfr_date']}/", line)
                line = re.sub(r"eCFR version date \d{4}-\d{2}-\d{2}", f"eCFR version date {extra['ecfr_date']}", line)
            lines[i] = line
    return "\n".join(lines)


def split_check(path: Path, expected: int = 1) -> tuple[bool, str]:
    """(usable, reason): does the file still split into about as many sections as the old copy did
    (at least 80%), holding at least 98% of its words?"""
    try:
        record, sections = parse(path)
    except Exception as error:
        return False, f"it no longer splits into sections ({type(error).__name__})"
    if len(sections) < 0.8 * expected or not sections:
        return False, f"it splits into {len(sections)} sections where the old copy had {expected}"
    share = coverage(body_of(path), sections)
    return (share >= MINIMUM), f"its {len(sections)} sections hold {share:.1%} of its words"


def changed_sections(old: Path, new: Path) -> list[str]:
    """Citations of the sections whose text differs between two copies of one file."""
    try:
        before = {s.section_id: s for s in parse(old)[1]}
        after = {s.section_id: s for s in parse(new)[1]}
    except Exception:
        return []
    names = []
    for section_id in sorted(set(before) | set(after)):
        a, b = before.get(section_id), after.get(section_id)
        if a is None or b is None or squash(a.text) != squash(b.text):
            names.append((a or b).citation)
    return names


def check_ecfr(entry: dict, get: Get, head: str, body: str, today: str) -> tuple[str | None, str, list[str]]:
    """(new text or None, detail, changed sections) for an eCFR part."""
    stored = re.search(r"eCFR version date (\d{4}-\d{2}-\d{2})", head)
    since = stored.group(1) if stored else ""
    amended = ecfr_amended(entry, get, since) if since else []
    if since and not amended:
        return None, f"no amendment since {since}", []
    new_body, extra = fetch_ecfr(entry, get)
    return stamp_header(head, today, extra) + "\n\n" + new_body, f"amended since {since or 'the stored copy'}", amended


def check_poms(entry: dict, get: Get, head: str, body: str, today: str) -> tuple[str | None, str, list[str]]:
    new_body, sections = fetch_poms(entry, get, head, body)
    if not sections:
        return None, "every section page matches", []
    return stamp_header(head, today, {}) + "\n\n" + new_body, "section pages differ", sections


def check_pdf(entry: dict, get: Get, head: str, body: str, today: str) -> tuple[str | None, str, list[str]]:
    new_body, _ = fetch_pdf(entry, get)
    share = similarity(body, new_body)
    if share >= SAME_AT_LEAST:
        return None, f"{share:.1%} of words in common", []
    return stamp_header(head, today, {}) + "\n\n" + new_body, f"only {share:.1%} of words in common", []


CHECKS = {"ecfr": check_ecfr, "poms": check_poms, "pdf": check_pdf}


def refresh_one(library: Path, entry: dict, get: Get, today: str, write: bool = True) -> Outcome:
    """Check one file against its official address and, if the text changed and still splits, replace it."""
    path, family = library / entry["file"], entry["family"]
    head, body = split_file(path.read_text(encoding="utf-8"))
    try:
        new_text, detail, sections = CHECKS[family](entry, get, head, body, today)
    except Unreachable as error:
        return Outcome(entry["file"], family, "unreachable", str(error))
    if new_text is None:
        return Outcome(entry["file"], family, "unchanged", detail)

    with tempfile.TemporaryDirectory() as folder:
        candidate = Path(folder) / entry["file"]
        candidate.parent.mkdir(parents=True, exist_ok=True)
        candidate.write_text(new_text, encoding="utf-8")
        usable, why = split_check(candidate, len(parse(path)[1]))
        sections = sections or changed_sections(path, candidate)
    if not usable:
        return Outcome(entry["file"], family, "kept", f"{detail}; the new text was not used because {why}", sections)
    if write:
        path.write_text(new_text, encoding="utf-8")
    return Outcome(entry["file"], family, "changed", f"{detail}; {why}", sections)


def load_entries(only: list[str] | None = None, path: Path = ADDRESSES) -> list[dict]:
    entries = json.loads(path.read_text(encoding="utf-8"))["sources"]
    return [entry for entry in entries if not only or entry["family"] in only]


def report(outcomes: list[Outcome], today: str, dry: bool, extra: list[str]) -> str:
    counts = Counter(o.state for o in outcomes)
    lines = [f"# Refresh {today}{' (dry run: no files written)' if dry else ''}", "",
             f"Checked {len(outcomes)} sources: {counts['unchanged']} unchanged, {counts['changed']} changed, "
             f"{counts['unreachable']} could not be reached, {counts['kept']} kept (new text not usable).", ""]
    for state, title in (("changed", "Changed"), ("kept", "Kept: new text not used"),
                         ("unreachable", "Could not be reached (old file kept)")):
        rows = [o for o in outcomes if o.state == state]
        if rows:
            lines.append(f"## {title}")
            for o in rows:
                sections = f" Sections: {', '.join(o.sections[:12])}{' and more' if len(o.sections) > 12 else ''}." if o.sections else ""
                lines.append(f"- {o.file} ({o.family}): {o.detail}.{sections}")
            lines.append("")
    lines += extra
    return "\n".join(lines).rstrip() + "\n"


def run(library: Path, build: Path | None, entries: list[dict], get: Get = official_get, dry: bool = False,
        publish: bool = True, today: str | None = None, out=print) -> list[Outcome]:
    today = today or date.today().isoformat()
    outcomes = []
    for entry in entries:
        outcome = refresh_one(library, entry, get, today, write=not dry)
        outcomes.append(outcome)
        out(f"{outcome.state:<12}{entry['file']}" + (f"  {outcome.detail}" if outcome.state != "unchanged" else ""))
    if publish and not dry and any(o.state == "changed" for o in outcomes) and build is not None:
        publish_changes(library, build, out)
    return outcomes


def publish_changes(library: Path, build: Path, out=print) -> None:
    """Split the library again, upload what differs and start a sync."""
    from library_build import kb, split, upload
    out("Splitting the library")
    for line in split.run(library, build / "library", build / "kb", library.resolve().parent / split.SAMPLE_FOLDER)[-2:]:
        out("  " + line)
    upload.run(build, only=["library", "kb"], delete=True, out=out)
    clients = kb.Clients()
    kb.sync(clients, kb.require_kb_id(agent=clients.agent), only=["public"], out=out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--library", default=str(REPOSITORY_LIBRARY))
    parser.add_argument("--build", default="build")
    parser.add_argument("--only", nargs="+", choices=["ecfr", "poms", "pdf"])
    parser.add_argument("--dry-run", action="store_true", help="check and report, write nothing")
    parser.add_argument("--no-publish", action="store_true", help="update library files but do not split, upload or sync")
    parser.add_argument("--report", default="build/refresh-report.md")
    args = parser.parse_args(argv)
    library, build = Path(args.library), Path(args.build)
    outcomes = run(library, build, load_entries(args.only), dry=args.dry_run, publish=not args.no_publish)
    text = report(outcomes, date.today().isoformat(), args.dry_run, [])
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(text, encoding="utf-8")
    print("\n" + text)
    return 1 if any(o.state == "kept" for o in outcomes) else 0


if __name__ == "__main__":
    sys.exit(main())
