"""A document staff add to the library, read and cut into sections the way the library is shaped.

The words are kept exactly as read: the quote check compares them word for word. A Word file is read in its own
order, paragraphs and tables, with the safe reader the "+" on the home page uses (api/attachments.py). Headings are
found as the MDRS drafts' parser finds them (library_build/parsers/mdrs_draft.py): a Heading or Title style, or a
short paragraph that is wholly bold and not a list item; and in either kind of file, a short numbered heading
("3.2 Sampling", "Section 4") or, in a text file, a line in capitals or one starting with "#". With two or more
sections by heading, each heading starts a section (a very long one is cut at paragraphs); without, the paragraphs
are grouped to about 1,500 characters.

Each section's id is its place in the document ("001", "002", ...), so the library lists them in the document's
order, and its citation is the title and the heading ("District monitoring guide, 3.2 Sampling") or the part
("District monitoring guide, part 4")."""
import io
import re
from dataclasses import dataclass

from api.attachments import NOT_WORD, _check_unpacked, _txt_text
from api.services import Failure

MAX_CHARS = 300_000
MAX_SECTIONS = 999
GROUP_CHARS = 1_500   # paragraphs grouped to about this many characters when the file has no headings
LONG_CHARS = 6_000    # a section under one heading longer than this is cut into parts of about half
HEADING_WORDS = 12
NUMBERED = re.compile(r"^(?:\d+(?:\.\d+)*[.)]?|[A-Z][.)]|(?:section|part|chapter|article|appendix|step)\s+[\w.-]+:?)\s+\S",
                      re.IGNORECASE)
SECTION_WORD = re.compile(r"^(?:section|part|chapter|article|appendix)\s+[\w.-]+:?$", re.IGNORECASE)


@dataclass
class Block:
    text: str
    heading: bool = False


def _short_heading(text: str) -> bool:
    words = text.split()
    return 0 < len(words) <= HEADING_WORDS and not text.rstrip().endswith((".", ";", ",", "?", "!"))


def _numbered(text: str) -> bool:
    return _short_heading(text) and bool(NUMBERED.match(text.strip()) or SECTION_WORD.match(text.strip()))


def docx_blocks(data: bytes) -> list[Block]:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.table import Table
    _check_unpacked(data)
    try:
        document = Document(io.BytesIO(data))
    except Exception:
        raise Failure(400, NOT_WORD)
    blocks: list[Block] = []
    for item in document.iter_inner_content():
        if isinstance(item, Table):
            for row in item.rows:
                line = " | ".join(cell.text.strip() for cell in row.cells)
                if line.strip(" |"):
                    blocks.append(Block(line))
            continue
        text = item.text.strip()
        if not text:
            continue
        style = item.style.name if item.style is not None else ""
        if style.startswith("Heading") or style == "Title":
            blocks.append(Block(text, heading=len(text.split()) <= 20))
            continue
        runs = [run for run in item.runs if run.text.strip()]
        listed = item._p.find(".//" + qn("w:numPr")) is not None or (
            item.style is not None and item.style.element.find(".//" + qn("w:numPr")) is not None)
        bold = bool(runs) and all(run.bold for run in runs) and not listed and _short_heading(text)
        blocks.append(Block(text, heading=bold or _numbered(text)))
    return blocks


def _capitals(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 3 and all(c.isupper() for c in letters) and len(text.split()) <= 8 and _short_heading(text)


def txt_blocks(data: bytes) -> list[Block]:
    """Paragraphs between blank lines; a line that reads as a heading is a block of its own."""
    blocks: list[Block] = []
    lines: list[str] = []

    def close():
        if lines:
            blocks.append(Block("\n".join(lines)))
            lines.clear()

    for raw in _txt_text(data).replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = raw.rstrip()
        text = line.strip()
        if not text:
            close()
        elif text.startswith("#") and text.lstrip("#").strip() or _numbered(text) or _capitals(text):
            close()
            blocks.append(Block(text, heading=True))
        else:
            lines.append(line)
    close()
    return blocks


def read_blocks(file_name: str, data: bytes) -> list[Block]:
    """The document's paragraphs and tables in order, headings marked. Refused in plain words when it holds no text
    or too much."""
    blocks = docx_blocks(data) if file_name.lower().endswith(".docx") else txt_blocks(data)
    chars = sum(len(block.text) for block in blocks)
    if not chars:
        raise Failure(400, "That file has no text in it.")
    if chars > MAX_CHARS:
        raise Failure(400, f"That document is too long ({MAX_CHARS:,} characters at most). Split it into parts and add "
                           "each one.")
    return blocks


@dataclass
class Piece:
    name: str     # what the citation says after the title
    heading: str
    text: str


def _heading_words(text: str) -> str:
    from library_build.parsers.common import short_heading
    return short_heading(text.lstrip("#").strip(), 100)


def _groups(blocks: list[Block], size: int) -> list[list[Block]]:
    groups: list[list[Block]] = []
    length = 0
    for block in blocks:
        if groups and length + len(block.text) <= size:
            groups[-1].append(block)
            length += len(block.text)
        else:
            groups.append([block])
            length = len(block.text)
    return groups


def _join(blocks: list[Block]) -> str:
    return "\n".join(block.text for block in blocks).strip()


def pieces(blocks: list[Block]) -> list[Piece]:
    """The document cut into sections: by heading when that gives two or more, else by paragraphs grouped."""
    starts = [i for i, block in enumerate(blocks) if block.heading]
    headed: list[tuple[str, list[Block]]] = []
    if starts and starts[0] > 0:
        headed.append(("Opening", blocks[:starts[0]]))
    for n, start in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(blocks)
        headed.append((_heading_words(blocks[start].text), blocks[start:end]))
    # A label with nothing under it ("Part 2", "Section I:") names the next heading with it: "Part 2 — Purpose".
    joined: list[tuple[str, list[Block]]] = []
    for name, part in headed:
        before = joined[-1] if joined else None
        label = before[1][0].text.strip().lstrip("#").strip() if before and len(before[1]) == 1 and before[1][0].heading else ""
        if label and (label.endswith(":") or SECTION_WORD.match(label)):
            joined[-1] = (f"{before[0]} — {name}", [*before[1], *part])
            continue
        joined.append((name, part))
    if len(joined) < 2:
        return [Piece(f"part {n}", _heading_words(group[0].text.split("\n")[0][:80]), _join(group))
                for n, group in enumerate(_groups(blocks, GROUP_CHARS), 1)]
    out: list[Piece] = []
    for name, part in joined:
        if len(_join(part)) <= LONG_CHARS:
            out.append(Piece(name, name, _join(part)))
            continue
        for n, group in enumerate(_groups(part, LONG_CHARS // 2), 1):
            out.append(Piece(f"{name}, part {n}", name if n == 1 else f"{name} (part {n})", _join(group)))
    return [piece for piece in out if piece.text]


def citations(title: str, found: list[Piece]) -> list[str]:
    """Each section's citation, the title and its name, made unique with [2], [3] where a name repeats."""
    seen: dict[str, int] = {}
    out = []
    for piece in found:
        citation = f"{title}, {piece.name}"
        seen[citation] = seen.get(citation, 0) + 1
        out.append(citation if seen[citation] == 1 else f"{citation} [{seen[citation]}]")
    return out


def section_pieces(file_name: str, data: bytes) -> list[Piece]:
    found = pieces(read_blocks(file_name, data))
    if len(found) > MAX_SECTIONS:
        raise Failure(400, "That document has too many parts to add at once. Split it into smaller files.")
    return found
