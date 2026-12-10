"""Citation check: code, not the writer, decides whether a quote is really in the cited section."""
import re
import unicodedata
from dataclasses import dataclass

from core.draft import Block, Citation, Draft, Finding, quote_chars
from core.errors import message_for
from core.runs import ReadLog
from core.settings import QUOTE_MIN_CHARS
from core.sources import Section, SourceStore, split_ref


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    reason: str | None = None
    detail: str = ""

    @property
    def message(self) -> str:
        """The plain sentence for staff. Empty when the check passed."""
        if self.ok:
            return ""
        return message_for(self.reason, section=self.detail, number=self.detail)


_BULLETS = re.compile(r"[\u2022\u2023\u25aa\u25ab\u25cf\u25cb\u25e6\u2043\u2219\u00b7\u27a2\u2794\u25a0\u25a1\ue000-\uf8ff]")
# A page number left in the stored text by the document it came from: a line holding only a number, set
# apart by blank lines ("...employment;\n\n\n        14\n\n2. for presumptive...").
_PAGE_NUMBER = re.compile(r"\n[ \t]*\n[ \t]*\d{1,4}[ \t]*\n[ \t]*(?=\n)")


def squeeze(text: str) -> str:
    """Same words in any spacing, quote style, dash type or case compare equal. Words stay apart: each run
    of spaces becomes one space, and spaces next to punctuation are dropped. A list bullet (including the
    private-use glyphs some documents use for bullets) counts as a space: it is not a word of the source."""
    text = unicodedata.normalize("NFKC", text).casefold()
    text = _BULLETS.sub(" ", text)
    text = text.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"[‐-―−]", "-", text)
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"\s*([^\w\s])\s*", r"\1", text)


def without_page_numbers(text: str) -> str:
    """The text without the page numbers its document left between paragraphs."""
    return _PAGE_NUMBER.sub("\n", text)


def quote_pattern(quote: str) -> re.Pattern | None:
    """The squeezed quote as a pattern that starts and ends on word edges, so "must not" is not found in
    "must notify"."""
    wanted = squeeze(quote)
    if not wanted:
        return None
    start = r"(?<!\w)" if re.match(r"\w", wanted) else ""
    end = r"(?!\w)" if re.search(r"\w$", wanted) else ""
    return re.compile(start + re.escape(wanted) + end)


def quote_in(quote: str, text: str) -> bool:
    """Whether the quoted words stand in the text, word for word and in order. A quote that runs across a
    page break is found whether or not it copies the page number that sits there in the stored text."""
    for wanted in dict.fromkeys((quote, without_page_numbers(quote))):
        pattern = quote_pattern(wanted)
        if pattern is None:
            continue
        if pattern.search(squeeze(text)) or pattern.search(squeeze(without_page_numbers(text))):
            return True
    return False


# Numbers -------------------------------------------------------------------------------------

_SMALL = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
_TENS = {"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90}
_NUMBER_WORD = r"(?:" + "|".join([*_SMALL, *_TENS, "hundred", "thousand"]) + r")"
_WORD_RUN = re.compile(rf"\b{_NUMBER_WORD}(?:(?:\s+and\s+|\s+|-){_NUMBER_WORD})*\b", re.I)
_UNITS = r"(?:calendar |business |working |consecutive )?(?:days?|weeks?|months?|years?|hours?|minutes?)"
_AFTER_ONE = re.compile(r"\s+" + _UNITS + r"\b", re.I)

_DIGITS = re.compile(r"(?<!\w)\d+(?:,\d{3})*(?:\.\d+)?")
# Only these bracketed texts are placeholders; "[45] days" is a claim like any other.
_PLACEHOLDER = re.compile(r"\[\s*(?:to be [a-z ]+|date|tbd|tbc|insert [^\]\d]*|name|title)\s*\]", re.I)
# List markers such as "(1) File documentation" or "2. Eligibility" at the start of an item. "Eligible (2)," is a count.
_LIST_MARKERS = re.compile(r"(?:\(\d{1,2}\)|(?m:^)\s*\d{1,2}[.)])(?=\s+[A-Z])")
_REF = r"\d+(?:[.\-–]\d+)*[a-z]?(?:\([A-Za-z0-9]+\))*"
_MORE_REFS = r"(?:\s*(?:,|and|or|through)\s*(?:\d{2,}\.\d+|\d+(?:[\-–]\d+)+)(?:\([A-Za-z0-9]+\))*)*"
_CITATION_NUMBERS = [
    re.compile(r"\b\d+\s*(?:C\.?F\.?R\.?|U\.?S\.?C\.?)\s*(?:Parts?\s*)?§*\s*" + _REF + _MORE_REFS, re.I),
    re.compile(r"[§¶]+\s*" + _REF + _MORE_REFS),
    re.compile(r"\b(?:Parts?|Rules?|Sections?|Title|Chapter|Steps?|Standards?|Paragraphs?|para\.|pp?\.|CRM-)\s*"
               + _REF + _MORE_REFS, re.I),
    re.compile(r"\b\d+(?:\.\d+){2,}\b"),           # 1.1.4: a rule number, never an amount
    re.compile(r"\b\d+(?:[\-–]\d+){2,}\b"),        # 25-65-19: a code section
    re.compile(r"\b\d+\.\d+(?:\([A-Za-z0-9]+\))+"),  # 361.41(b)
]
_WORD_BEFORE = re.compile(r"([A-Za-z]+)[^\w]{0,3}$")
_WORD_AFTER = re.compile(r"^[^\w]{0,3}([A-Za-z]+)")
_CAPITALS_BEFORE = re.compile(r"((?:[A-Z][A-Za-z]{2,}\s+){2,})$")
_CAPITALS_AFTER = re.compile(r"^\s+((?:[A-Z][A-Za-z]{2,}\s*){2,})")


def legal_references(text: str) -> list[str]:
    """Citations of law in the text, such as "34 CFR 361.47" or "§ 25-65-9"."""
    found = [m.group().strip() for pattern in _CITATION_NUMBERS[:2] for m in pattern.finditer(text)]
    return list(dict.fromkeys(found))


def _spelled(run: str) -> list[int]:
    """"forty-five" gives [45], "two hundred and fifty" [250], "fifty and seventy" [50, 70]."""
    tokens = re.findall(r"[a-z]+", run.lower())

    def small(i):
        if i < len(tokens) and tokens[i] in _SMALL:
            return _SMALL[tokens[i]], i + 1
        if i < len(tokens) and tokens[i] in _TENS:
            value = _TENS[tokens[i]]
            if i + 1 < len(tokens) and _SMALL.get(tokens[i + 1], 10) < 10:
                return value + _SMALL[tokens[i + 1]], i + 2
            return value, i + 1
        return None, i

    def joined(value, i, part):
        """`part` added after "hundred" or "thousand", with or without "and"."""
        k = i + 1 if i < len(tokens) and tokens[i] == "and" else i
        more, k = part(k)
        return (value + more, k) if more is not None else (value, i)

    def below_thousand(i):
        value, j = small(i)
        if value is None and i < len(tokens) and tokens[i] == "hundred":
            value, j = 1, i
        if value is None:
            return None, i
        if j < len(tokens) and tokens[j] == "hundred" and value < 10:
            value, j = joined(value * 100, j + 1, small)
        return value, j

    def number(i):
        value, j = below_thousand(i)
        if value is not None and j < len(tokens) and tokens[j] == "thousand":
            value, j = joined(value * 1000, j + 1, below_thousand)
        return value, j

    values, i = [], 0
    while i < len(tokens):
        value, j = number(i)
        if value is None:
            i += 1
            continue
        if not (tokens[i:j] == ["one"]):
            values.append(value)
        else:
            values.append(-1)  # a lone "one": the caller decides
        i = j
    return values


def _words_of(text: str) -> set[str]:
    return {word.lower() for word in re.findall(r"[A-Za-z]{3,}", text)}


def _label_reference(text: str, match: re.Match, labels: tuple[str, ...]) -> bool:
    """The number names a cited source, as in "Draft 2", "2013 edition" or "the 2018 Government Auditing
    Standards": the label holds the same number next to the same word, or the number stands next to words
    of the label's title. A number that is only somewhere in the label ("Part 21" and "review 21 cases") is a
    claim."""
    number = match.group()
    before, after = text[:match.start()], text[match.end():]
    near = {m.group(1).lower() for m in (_WORD_BEFORE.search(before), _WORD_AFTER.search(after)) if m}
    for label in labels:
        for found in re.finditer(r"(?<![\w.])" + re.escape(number) + r"(?![\w]|\.\d)", label):
            beside = (_WORD_BEFORE.search(label[:found.start()]), _WORD_AFTER.search(label[found.end():]))
            if near & {m.group(1).lower() for m in beside if m}:
                return True
        title = _words_of(label)
        for side in (_CAPITALS_BEFORE.search(before), _CAPITALS_AFTER.search(after)):
            if side and _words_of(side.group(1)) <= title:
                return True
    return False


def numbers_in(text: str, block_ids: tuple[str, ...] = (), labels: tuple[str, ...] | list[str] = ()) -> list[str]:
    """The numbers a reader would take as claims: digits, decimals, percentages and spelled numbers, as plain
    digit strings, in the order they appear.

    Left out: placeholders such as [to be set], citation numbers such as § 361.41 or Part 21, list markers,
    ids of blocks of the draft, and numbers that name one of the `labels` (the block's citation labels and
    source notes) where they stand next to the label's own words.
    """
    text = _PLACEHOLDER.sub(" ", text)
    text = _LIST_MARKERS.sub(" ", text)
    for pattern in _CITATION_NUMBERS:
        text = pattern.sub(" ", text)
    for block_id in sorted(block_ids, key=len, reverse=True):
        text = re.sub(r"(?<![\w.])" + re.escape(block_id) + r"(?![\w])", " ", text)
    labels = tuple(labels)
    found = [(m.start(), m.group().replace(",", "")) for m in _DIGITS.finditer(text)
             if not (labels and _label_reference(text, m, labels))]
    for run in _WORD_RUN.finditer(text):
        for value in _spelled(run.group()):
            if value == -1:
                if not _AFTER_ONE.match(text, run.end()):
                    continue
                value = 1
            found.append((run.start(), str(value)))
    return [number for _, number in sorted(found, key=lambda item: item[0])]


def missing_numbers(text: str, quotes: list[str], block_ids: tuple[str, ...] = (),
                    labels: list[str] | tuple[str, ...] = ()) -> list[str]:
    """Numbers in the text that none of the quotes contains. A number must be in a quote: being in a
    citation label is not enough, unless the step uses it to name that source."""
    in_quotes = set()
    for quote in quotes:
        in_quotes.update(numbers_in(quote))
    missing = []
    for number in numbers_in(text, block_ids, labels):
        if number not in in_quotes and number not in missing:
            missing.append(number)
    return missing


# Quotes --------------------------------------------------------------------------------------

def find_other_section(source_id: str, section_id: str, quote: str, store: SourceStore) -> Section | None:
    """Another section of the same source that holds the quote, if there is one."""
    if quote_pattern(quote) is None:
        return None
    for other_id, _heading in store.list_source(source_id):
        if other_id == section_id:
            continue
        other = store.get(f"{source_id}#{other_id}")
        if other is not None and quote_in(quote, other.text):
            return other
    return None


def check_quote(section_ref: str, quote: str, store: SourceStore, read_log: ReadLog) -> CheckResult:
    section = store.get(section_ref)
    if section is None:
        return CheckResult(False, "section_not_found")
    if section_ref not in read_log:
        return CheckResult(False, "not_read_this_run")
    if quote_chars(quote) < QUOTE_MIN_CHARS:
        return CheckResult(False, "quote_too_short")
    if quote_in(quote, section.text):
        return CheckResult(True)
    source_id, section_id = split_ref(section_ref)
    other = find_other_section(source_id, section_id, quote, store)
    if other is not None:
        return CheckResult(False, "quote_in_other_section", other.citation)
    return CheckResult(False, "quote_not_found")


def _number_result(text: str, quotes: list[str], block_ids: tuple[str, ...],
                   labels: list[str] | tuple[str, ...] = ()) -> CheckResult:
    missing = missing_numbers(text, quotes, block_ids, labels)
    if missing:
        return CheckResult(False, "number_not_in_quote", ", ".join(missing))
    return CheckResult(True)


def check_citation(citation: Citation, store: SourceStore, read_log: ReadLog,
                   text: str | None = None) -> CheckResult:
    """Rules 1 to 4, then rule 5 against this one quote when the step's text is given."""
    result = check_quote(citation.section_ref, citation.quote, store, read_log)
    if result.ok and text is not None:
        return _number_result(text, [citation.quote], (), [citation.label])
    return result


def check_finding(finding: Finding, store: SourceStore, read_log: ReadLog) -> CheckResult:
    """A researcher's submission: the quote must be in the section, and its point must not add numbers."""
    result = check_quote(finding.section_ref, finding.quote, store, read_log)
    if result.ok:
        section = store.get(finding.section_ref)
        return _number_result(finding.point, [finding.quote], (), [section.citation, section.heading])
    return result


def _checked(citation: Citation, result: CheckResult) -> Citation:
    data = citation.model_dump()
    data["check"] = "verified" if result.ok else "not_verified"
    data["reason"] = None if result.ok else result.reason
    return Citation.model_validate(data)


def about_sources(block: Block, store: SourceStore) -> list[str]:
    """What the block's citations say about their sources: the labels, and the status notes ("2013 edition").
    Numbers in these describe a source; they are not claims of the step."""
    texts = [c.label for c in block.citations]
    for citation in block.citations:
        section = store.get(citation.section_ref)
        if section is not None and section.status_note:
            texts.append(section.status_note)
    return texts


def check_block(block: Block, store: SourceStore, read_log: ReadLog, block_ids: tuple[str, ...]) -> Block:
    """One block with every citation's check set by code: each quote against its section, then the number
    rule on the block's text."""
    results = [check_quote(c.section_ref, c.quote, store, read_log) for c in block.citations]
    return with_results(block, results, store, block_ids)


def with_results(block: Block, results: list[CheckResult], store: SourceStore, block_ids: tuple[str, ...]) -> Block:
    """The block with each citation's check set from its quote result, then the number rule applied to the
    block's text against every quote that passed."""
    verified_quotes = [c.quote for c, r in zip(block.citations, results) if r.ok]
    if verified_quotes:
        numbers = _number_result(block.text, verified_quotes, block_ids, about_sources(block, store))
        if not numbers.ok:
            results = [numbers if r.ok else r for r in results]
    return block.model_copy(update={
        "citations": [_checked(c, r) for c, r in zip(block.citations, results)],
    })


def check_draft(draft: Draft, store: SourceStore, read_log: ReadLog) -> tuple[Draft, list[str]]:
    """Set every citation's check and reason by code. Returns the draft and the ids of blocks that failed."""
    block_ids = tuple(b.block_id for b in draft.blocks())
    failed = []
    sections = []
    for section in draft.sections:
        blocks = []
        for block in section.blocks:
            block = check_block(block, store, read_log, block_ids) if block.citations else block
            if any(c.check != "verified" for c in block.citations):
                failed.append(block.block_id)
            blocks.append(block)
        sections.append(section.model_copy(update={"blocks": blocks}))
    return draft.model_copy(update={"sections": sections}), failed
