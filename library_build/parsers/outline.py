"""Finding a document's own structure: numbered headings, page breaks, heading lines."""
import re
from bisect import bisect_left
from dataclasses import dataclass
from typing import Callable

TOC_LINE = re.compile(r"\.{4,}|…{2,}|(?:\. ){4,}|\s{3,}\d{1,4}\s*$|Error! Bookmark")

DECIMAL_HEADING = re.compile(r"^ {0,3}(\d{1,2}(?:\.\d{1,3})+)\.?[ \t]+([A-Z(“\"'].{0,140})$")


@dataclass
class Found:
    line: int
    number: str
    title: str


def number_key(number: str) -> tuple:
    return tuple(int(part) if part.isdigit() else part for part in re.split(r"[.\-]", number) if part)


def increasing(found: list[Found], key: Callable[[Found], tuple]) -> list[Found]:
    """The longest run of headings whose numbers go up in file order (drops stray matches)."""
    if not found:
        return []
    tails: list[tuple] = []
    tail_index: list[int] = []
    previous = [-1] * len(found)
    for i, item in enumerate(found):
        k = key(item)
        pos = bisect_left(tails, k)
        if pos == len(tails):
            tails.append(k)
            tail_index.append(i)
        else:
            tails[pos] = k
            tail_index[pos] = i
        previous[i] = tail_index[pos - 1] if pos > 0 else -1
    out, i = [], tail_index[-1]
    while i >= 0:
        out.append(found[i])
        i = previous[i]
    return out[::-1]


def numbered_headings(lines: list[str], pattern: re.Pattern = DECIMAL_HEADING, start: int = 0,
                      end: int | None = None, max_words: int = 16, keep_last: bool = False) -> list[Found]:
    """Lines that look like `1.2.3 Heading`, not in a table of contents, in increasing order.

    A run of five or more headings with no text between them is a contents list and is skipped. When a
    number still appears more than once, the last one is kept.
    """
    end = len(lines) if end is None else end
    matches: list[Found] = []
    for i in range(start, end):
        line = lines[i]
        match = pattern.match(line)
        if not match or TOC_LINE.search(line):
            continue
        title = match.group(2).strip()
        if len(title.split()) > max_words or title.endswith((",", ";")):
            continue
        matches.append(Found(i, match.group(1).rstrip("."), title))
    matches = _drop_contents_runs(lines, matches)
    if keep_last:
        last = {f.number: f for f in matches}
        matches = sorted(last.values(), key=lambda f: f.line)
    return increasing(matches, lambda f: number_key(f.number))


def _drop_contents_runs(lines: list[str], found: list[Found], run: int = 5) -> list[Found]:
    groups: list[list[Found]] = []
    for item in found:
        if groups:
            previous = groups[-1][-1]
            between = " ".join(lines[previous.line + 1:item.line]).split()
            if len(between) <= 3 and number_key(item.number) > number_key(previous.number):
                groups[-1].append(item)
                continue
        groups.append([item])
    return [item for group in groups if len(group) < run for item in group]


# ---------------------------------------------------------------- pages

PAGE_FOOTER = re.compile(r"^\s{6,}(\d{1,3})\s*$")
PAGE_OF = re.compile(r"\bPage (\d{1,4}) of \d{1,4}\b")
PAGE_DASH = re.compile(r"^.{0,80}[–—-] ?Page (\d{1,4})\s*$")
PAGE_BRACKET = re.compile(r"^\[\[?Page (\d{1,6})\]\]?\s*$")


def page_starts(lines: list[str]) -> list[tuple[int, int]]:
    """(line where a page starts, page number) for each page after the first, by whichever marker
    the file uses: form feeds, `[Page N]`, `Page N of M`, `... – Page N` headers or lone footer numbers."""
    feeds = [i for i, line in enumerate(lines) if "\f" in line]
    if len(feeds) >= 2:
        return [(i, n + 2) for n, i in enumerate(feeds)]
    brackets = [(i, int(m.group(1))) for i, line in enumerate(lines) if (m := PAGE_BRACKET.match(line))]
    if brackets:
        return brackets
    page_of = [(i, int(m.group(1))) for i, line in enumerate(lines) if (m := PAGE_OF.search(line))]
    if len(page_of) >= 2:
        return [(i, n) for i, n in page_of if n > 1]
    dashed = [(i, int(m.group(1))) for i, line in enumerate(lines) if (m := PAGE_DASH.match(line))]
    if len(dashed) >= 2:
        return dashed
    running = running_footers(lines)
    footers = [(i, int(m.group(1))) for i, line in enumerate(lines) if (m := PAGE_FOOTER.match(line))]
    footers = increasing([Found(i, str(n), "") for i, n in footers], lambda f: (int(f.number),))
    footers = [(f.line + 1, int(f.number) + 1) for f in footers if f.line + 1 < len(lines)]
    best = max(running, footers, key=len)
    if len(best) >= 2:
        return best
    return []


RUNNING_LEFT = re.compile(r"^\s*(\d{1,3})\s{3,}(\S.{2,70}?)\s*$")
RUNNING_RIGHT = re.compile(r"^\s*(\S.{2,70}?)\s{3,}(\d{1,3})\s*$")


def running_footers(lines: list[str]) -> list[tuple[int, int]]:
    """Pages ended by a repeated line with a page number at either end ("PEER Report #721     5")."""
    found: dict[str, list[tuple[int, int]]] = {}
    for i, line in enumerate(lines):
        if match := RUNNING_LEFT.match(line):
            number, text = int(match.group(1)), match.group(2)
        elif match := RUNNING_RIGHT.match(line):
            text, number = match.group(1), int(match.group(2))
        else:
            continue
        found.setdefault(re.sub(r"\s+", " ", text), []).append((i, number))
    best = max(found.values(), key=len, default=[])
    if len(best) < 3:
        return []
    ordered = increasing([Found(i, str(n), "") for i, n in best], lambda f: (int(f.number),))
    return [(f.line + 1, int(f.number) + 1) for f in ordered if f.line + 1 < len(lines)]


# ---------------------------------------------------------------- heading lines

MARKDOWN = re.compile(r"^(#{1,4})\s+(.+?)\s*#*$")


def markdown_headings(lines: list[str]) -> list[Found]:
    return [Found(i, "", m.group(2)) for i, line in enumerate(lines) if (m := MARKDOWN.match(line))]


def heading_lines(lines: list[str], max_words: int = 10) -> list[Found]:
    """Short title-like lines with a blank line before them and text after."""
    found = []
    for i, line in enumerate(lines):
        text = line.strip()
        if not text or line.startswith((" ", "\t")) or i == 0 or lines[i - 1].strip():
            continue
        if not re.match(r"^[A-Z][A-Za-z]", text) or text.endswith((".", ",", ";", ":")):
            continue
        tokens = text.split()
        if len(tokens) > max_words or TOC_LINE.search(line):
            continue
        capitals = sum(1 for t in tokens if t[0].isupper() or not t[0].isalpha())
        if capitals < max(1, len(tokens) * 0.6):
            continue
        following = next((lines[j] for j in range(i + 1, min(i + 4, len(lines))) if lines[j].strip()), "")
        if not following:
            continue
        found.append(Found(i, "", text))
    return found
