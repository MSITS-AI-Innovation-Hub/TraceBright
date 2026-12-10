"""How much of a file's text its sections hold: the share of the body's words found in the sections."""
from collections import Counter
from pathlib import Path

from core.sources import Section
from library_build.parsers import family
from library_build.parsers.common import read_doc, words

MINIMUM = 0.98


def body_of(path: Path) -> str:
    """The text a file's sections should cover: everything after the header lines."""
    if family(path) in ("manual", "template"):
        return path.read_text(encoding="utf-8")
    return read_doc(path).body


def coverage(body: str, sections: list[Section]) -> float:
    """Each body word counts once for each time it also appears in the sections, so repeated text cannot
    make up for dropped text."""
    wanted = Counter(words(body))
    held = Counter()
    for section in sections:
        held.update(words(section.text))
    total = sum(wanted.values())
    return 1.0 if total == 0 else sum(min(count, held[word]) for word, count in wanted.items()) / total
