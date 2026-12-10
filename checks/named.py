"""A block that names a law, rule, manual item or numbered standard must cite it.

A draft once named 21 authorities and cited 8 of them: the names were in the text, but the citations under
the text were to other sections, so the named sections' words were never checked. Code now reads the names
out of each block's text (in the template's citation formats) and looks for a citation to each one among the
block's own citations. A name with no citation goes back to the writer once; if it still stands, code raises
a flag on that block.
"""
import re
from dataclasses import dataclass

from core.draft import Block
from core.sources import SourceStore


@dataclass(frozen=True)
class Named:
    """One authority named in a block's text."""
    name: str     # as staff would write it, for example "34 CFR 361.41"
    wanted: str   # a pattern that a citation to it matches, tried on the citation's label in lower case
    start: int = 0

    def cited_by(self, labels: list[str]) -> bool:
        return any(re.search(self.wanted, label) for label in labels)


def _whole(number: str) -> str:
    """The number as a pattern that does not match inside a longer one: 361.4 is not in 361.41 or 361.4.1."""
    return r"(?<![\w.\-])" + re.escape(number.lower()) + r"(?![\w]|[.\-–]\d)"


_SUB = r"(?:\([A-Za-z0-9]+\))*"                       # (b)(1)
_MORE = r"(?:\s*(?:,|;|and|or|through|to)\s*(?:§+\s*)?{number}" + _SUB + r")*"
_CFR_NUMBER = r"\d+\.\d+[a-z]?"
_CODE_NUMBER = r"\d+-\d+-\d+"
_RULE_NUMBER = r"\d+(?:\.\d+)+"
_PARA_NUMBER = r"(?:OV)?\d+\.\d+"


def _listed(text: str, number: str) -> list[str]:
    """Every number in a run such as "361.41(b), 361.42 and 361.43"."""
    return re.findall(number, text)


def _cfr(match: re.Match) -> list[tuple[str, str]]:
    title = match["title"]
    if match["part"]:
        return [(f"{title} CFR Part {match['part']}", rf"(?<!\d){title} cfr {match['part']}\.")]
    return [(f"{title} CFR {number}", rf"(?<!\d){title} cfr " + _whole(number).replace(r"(?<![\w.\-])", ""))
            for number in _listed(match["numbers"], _CFR_NUMBER)]


def _usc(match: re.Match) -> list[tuple[str, str]]:
    return [(f"{match['title']} U.S.C. {match['number']}",
             rf"(?<!\d){match['title']} u\.s\.c\. " + re.escape(match["number"].lower()) + r"(?![\w]|\.\d)")]


def _admin_code(match: re.Match) -> list[tuple[str, str]]:
    part = match["part"]
    where = rf"part {part}(?!\d)[^|]*"
    if not match["rules"]:
        return [(f"Miss. Admin. Code, Title {match['title']}, Part {part}", rf"title {match['title']}, part {part}(?!\d)")]
    return [(f"Miss. Admin. Code, Title {match['title']}, Part {part}, Rule {rule}", where + r"rule " + _whole(rule))
            for rule in _listed(match["rules"], _RULE_NUMBER)]


def _part_rule(match: re.Match) -> list[tuple[str, str]]:
    return [(f"Part {match['part']}, Rule {rule}", rf"part {match['part']}(?!\d)[^|]*rule " + _whole(rule))
            for rule in _listed(match["rules"], _RULE_NUMBER)]


def _rule(match: re.Match) -> list[tuple[str, str]]:
    return [(f"Rule {rule}", r"rule " + _whole(rule)) for rule in _listed(match["rules"], _RULE_NUMBER)]


def _ms_code(match: re.Match) -> list[tuple[str, str]]:
    return [(f"Mississippi Code § {number}", _whole(number)) for number in _listed(match["numbers"], _CODE_NUMBER)]


def _section_sign(match: re.Match) -> list[tuple[str, str]]:
    return [(f"§ {number}", _whole(number)) for number in _listed(match["numbers"], rf"{_CODE_NUMBER}|{_CFR_NUMBER}")]


def _paragraph(match: re.Match) -> list[tuple[str, str]]:
    return [(f"¶ {number}", r"¶\s*" + _whole(number).replace(r"(?<![\w.\-])", ""))
            for number in _listed(match["numbers"], _PARA_NUMBER)]


def _standard(match: re.Match) -> list[tuple[str, str]]:
    body = (match["body"] or "").strip()
    if body != "IIA" and re.fullmatch(r"(?:19|20)\d\d", match["number"]):
        return []  # "Government Auditing Standards 2024" names an edition, not a numbered standard
    name = f"{body} Standard {match['number']}" if body else f"Standard {match['number']}"
    return [(name, r"standard " + _whole(match["number"]))]


def _item(match: re.Match) -> list[tuple[str, str]]:
    return [(match["item"], _whole(match["item"]))]


def _poms(match: re.Match) -> list[tuple[str, str]]:
    name = f"POMS {match['letters']} {match['number']}"
    return [(name, rf"poms {match['letters'].lower()} " + re.escape(match["number"]) + r"(?!\d)")]


# The first pattern to match a place in the text wins, so the fuller forms come first.
_PATTERNS = [
    (re.compile(r"(?P<title>\d+)\s*C\.?\s*F\.?\s*R\.?,?\s*(?:(?:Parts?\s+)?(?P<part>\d+)(?!\d|\.\d)|(?:§+\s*)?"
                rf"(?P<numbers>{_CFR_NUMBER}{_SUB}" + _MORE.format(number=_CFR_NUMBER) + "))"), _cfr),
    (re.compile(r"(?P<title>\d+)\s*U\.?\s*S\.?\s*C\.?\s*(?:§+\s*)?(?P<number>\d+[a-z]?)(?![\w.])"), _usc),
    (re.compile(r"Miss\.?\s*Admin\.?\s*Code,?\s*Title\s*(?P<title>\d+),?\s*Part\s*(?P<part>\d+)(?:\s*\(proposed\))?"
                rf"(?:,?\s*Rules?\s*(?P<rules>{_RULE_NUMBER}" + _MORE.format(number=_RULE_NUMBER) + "))?", re.I), _admin_code),
    (re.compile(r"\bPart\s+(?P<part>\d+)(?:\s*\(proposed\))?,?\s*Rules?\s*"
                rf"(?P<rules>{_RULE_NUMBER}" + _MORE.format(number=_RULE_NUMBER) + ")", re.I), _part_rule),
    (re.compile(r"(?:Mississippi\s+Code|Miss\.?\s*Code)(?:\s*Ann(?:otated|\.)?)?,?\s*(?:§+\s*|Sections?\s*)?"
                rf"(?P<numbers>{_CODE_NUMBER}{_SUB}" + _MORE.format(number=_CODE_NUMBER) + ")", re.I), _ms_code),
    (re.compile(rf"§+\s*(?P<numbers>(?:{_CODE_NUMBER}|{_CFR_NUMBER}){_SUB}"
                + _MORE.format(number=rf"(?:{_CODE_NUMBER}|{_CFR_NUMBER})") + ")"), _section_sign),
    (re.compile(rf"\bSections?\s+(?P<numbers>{_CODE_NUMBER}{_SUB}" + _MORE.format(number=_CODE_NUMBER) + ")"),
     _section_sign),
    (re.compile(rf"(?:¶+|\bparagraphs?|\bpara\.)\s*(?P<numbers>{_PARA_NUMBER}" + _MORE.format(number=_PARA_NUMBER) + ")",
                re.I), _paragraph),
    (re.compile(r"\bRules?\s+" + rf"(?P<rules>{_RULE_NUMBER}" + _MORE.format(number=_RULE_NUMBER) + ")", re.I), _rule),
    (re.compile(r"\b(?P<body>[A-Z]{2,6}\s+)?Standards?\s+(?:No\.?\s*)?(?P<number>\d{3,4}(?:\.[A-Z]?\d+)?)\b"), _standard),
    (re.compile(r"\bPOMS\s+(?P<letters>[A-Z]{2})\s+(?P<number>\d{5}(?:\.\d{3})?)"), _poms),
    (re.compile(r"\b(?P<item>[A-Z]{2,6}-\d+(?:\.\d+)+)\b"), _item),
]


def named_in(text: str) -> list[Named]:
    """The authorities a text names, in the order they appear, each once."""
    found: list[Named] = []
    taken: list[tuple[int, int]] = []
    for pattern, read in _PATTERNS:
        for match in pattern.finditer(text):
            if any(match.start() < end and start < match.end() for start, end in taken):
                continue
            taken.append(match.span())
            found += [Named(name, wanted, match.start()) for name, wanted in read(match)]
    unique: dict[str, Named] = {}
    for item in sorted(found, key=lambda n: n.start):
        unique.setdefault(item.wanted, item)
    return list(unique.values())


def citation_labels(block: Block, store: SourceStore | None = None) -> list[str]:
    """What each of the block's citations is to, in lower case: its label, the section's own citation, its ref."""
    labels = []
    for citation in block.citations:
        section = store.get(citation.section_ref) if store is not None else None
        parts = [citation.label, section.citation if section else "", citation.section_ref.replace("#", " ")]
        labels.append(" | ".join(parts).lower())
    return labels


def uncited(block: Block, store: SourceStore | None = None) -> list[Named]:
    """The authorities the block's text names for which it carries no citation."""
    names = named_in(block.text)
    if not names:
        return []
    labels = citation_labels(block, store)
    return [named for named in names if not named.cited_by(labels)]


def series(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"


def flag_text(block: Block, names: list[Named]) -> str:
    """What staff are told about a block that still names an authority it does not cite."""
    listed = series([named.name for named in names])
    if not block.citations:
        what = "This is MDRS practice from a staff edit" if block.basis == "practice_lesson" else "No source is cited here"
        return f"{what}, but it names {listed} as if it were the law. Cite that source, or take the reference out."
    return (f"This names {listed} but does not cite {'it' if len(names) == 1 else 'them'}, so the wording of "
            f"{'that source' if len(names) == 1 else 'those sources'} was not checked here. Read "
            f"{'it' if len(names) == 1 else 'them'} before relying on this, or take the reference out.")
