"""Turn pages, XML and PDFs into the plain text that is stored and quoted."""
import io
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

_BLOCK = {"p", "div", "br", "li", "ul", "ol", "tr", "table", "h1", "h2", "h3", "h4", "h5", "h6",
          "section", "article", "pre", "blockquote", "dt", "dd", "hr", "caption"}
_VOID = {"br", "hr", "img", "meta", "link", "input", "area", "base", "col", "embed", "source", "track", "wbr"}
_SKIP = {"script", "style", "noscript", "head", "svg", "nav", "footer", "button", "iframe"}


def squash(text: str) -> str:
    """Collapse all runs of white space to one space."""
    return re.sub(r"\s+", " ", text).strip()


def tidy(text: str) -> str:
    """Trim each line and keep at most one blank line in a row."""
    lines = [re.sub(r"[ \t ]+", " ", line).strip() for line in text.splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


class _Reader(HTMLParser):
    """Collects the readable text. Tolerates unclosed and stray tags by tracking a stack of open tags."""

    def __init__(self, container: tuple[str, str] | None):
        super().__init__(convert_charrefs=True)
        self.container = container
        self.parts: list[str] = []
        self.title = ""
        self._in_title = False
        self._stack: list[tuple[str, bool, bool]] = []  # tag, skips its text, is the container
        self._skip = 0
        self._inside = container is None
        self._finished = False
        self._pre = 0

    def _is_container(self, attrs) -> bool:
        if self.container is None or self._inside or self._finished:
            return False
        attribute, wanted = self.container
        return wanted in ((dict(attrs).get(attribute) or "").split())

    def handle_starttag(self, tag, attrs):
        if tag not in _VOID:
            container = self._is_container(attrs)
            self._stack.append((tag, tag in _SKIP, container))
            if container:
                self._inside = True
            if tag == "title":
                self._in_title = True
            if tag in _SKIP:
                self._skip += 1
            if tag == "pre":
                self._pre += 1
        if tag in _BLOCK:
            self.parts.append("\n")
        if tag in ("td", "th"):
            self.parts.append(" | ")

    def handle_startendtag(self, tag, attrs):
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        names = [entry[0] for entry in self._stack]
        if tag not in names:
            return
        while self._stack:
            name, skips, container = self._stack.pop()
            if skips:
                self._skip -= 1
            if name == "pre" and self._pre:
                self._pre -= 1
            if name == "title":
                self._in_title = False
            if container:
                self._inside = False
                self._finished = True
            if name == tag:
                break
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if self._skip or not self._inside:
            return
        self.parts.append(data if self._pre else re.sub(r"\s+", " ", data))


def html_to_text(html: str, container: tuple[str, str] | None = None) -> tuple[str, str]:
    """(title, text). With a container such as ("class", "poms"), only that element is read."""
    reader = _Reader(container)
    reader.feed(html)
    reader.close()
    text = tidy("".join(reader.parts).replace(" | \n", "\n"))
    return squash(reader.title), text


_SKIP_TAGS = {"SECAUTH", "CITA", "EDNOTE", "SOURCE", "EFFDNOT", "AUTH", "APPRO"}


def _flat(element: ET.Element) -> str:
    return squash("".join(element.itertext()))


def _walk(element: ET.Element, lines: list[str]) -> None:
    for child in element:
        tag = child.tag.upper()
        if tag in _SKIP_TAGS or tag == "HEAD":
            continue
        if tag == "GPOTABLE":
            for row in child.iter("ROW"):
                cells = [_flat(cell) for cell in row]
                lines.append(" | ".join(cell for cell in cells if cell))
        elif tag in ("EXTRACT", "DIV", "FP-DASH") or len(child) and any(c.tag.upper() in ("P", "FP") for c in child):
            _walk(child, lines)
        else:
            line = _flat(child)
            if line:
                lines.append(line)


def ecfr_xml_to_text(xml: str) -> tuple[str, str]:
    """(heading, text) for one eCFR section: the heading, a blank line, then one line per paragraph.
    Authority and source notes are left out."""
    root = ET.fromstring(xml.lstrip("﻿").strip())
    head = root.find("HEAD")
    heading = _flat(head) if head is not None else ""
    lines: list[str] = []
    _walk(root, lines)
    return heading, (heading + "\n\n" + "\n".join(lines)).strip()


def pdf_to_text(data: bytes) -> str:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    pages = [page.extract_text() or "" for page in reader.pages]
    return tidy("\n".join(pages))
