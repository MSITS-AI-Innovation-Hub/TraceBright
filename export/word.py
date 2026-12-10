"""The Word file, laid out as the Clean copy: the procedure reads as a published document, with small bracketed
numbers where it quotes a source, and the evidence at the back.

- Page 1 starts the procedure after a short head: the status, the title, one line of facts (type, mode, models,
  lessons, date made) and four numbers.
- A citation in the text is a number in brackets, [8, 27, 28]. Each quoted passage has one number, given in the
  order the procedure first uses it; the same passage cited again keeps its number (export/numbering.py, the rule
  the viewer shares). A plain small number was found word for word (no fill behind it on paper; the page keeps
  yellow for found); a red one with a red triangle, [▲29], needs review; a small dagger, [12†], marks a passage from an older edition, a proposed text or a repealed one,
  where the current law may say something different. Any other source not confirmed in force (status not
  confirmed, a synthetic example, found on the web) is a plain number: the head note counts those passages and
  Appendix A gives each source's status. After a part, ⊘ says no authority was identified, ◆ that it follows MDRS
  practice, ✎ that staff edited it. Each number links to its passage in Appendix A.
- Every page's footer is the key to those marks, in one line.
- Section 12 is one table of the items for staff: "Check first", then "Then", then those resolved.
- Appendix A, Sources and quoted words: each source once, with its status and where its text came from, then its
  passages by number, each once, with its quoted words, why it needs review if it does, and the parts citing it.
- Appendix B, Parts without a quoted source: one table of the parts with no authority, those that follow MDRS
  practice and those staff edited.
- A finalized file adds the sign-off lines after section 12; a draft has none.

Type and the marks follow brand/DESIGN-LANGUAGE.md: Georgia carries the document, Segoe UI the tool, and every mark
has a shape as well as a colour, so the file reads the same printed in black and white: a found number is plain
and needs review is red, and no green is used (COLOURS, below, in one place). The words are the web page's
(export/marks.py). The file never names where a model ran.
"""
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_TAB_ALIGNMENT, WD_UNDERLINE
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from lxml import etree

from checks.citation_check import find_other_section, missing_numbers
from core.draft import Block, Citation, Draft, Flag, printable
from core.errors import message_for
from core.modes import mode_name
from core.sources import Section, SourceRecord, SourceStore, split_ref
from export.marks import (AUTHORITY_SECTION, ADVISORY, EDITED, FLAG_GROUPS, FOUND, NEEDS_REVIEW, NO_AUTHORITY, PRACTICE, RAISED_BY,
                          STAFF_NOTE, STATUS_NAMES, banner, came_from, edited_words, flag_words, friendly_dates,
                          authority_labels, authority_name, is_note, model_names_of, open_flags, places, plural, practice_words, pretty_date, series,
                          site_name, status_words, step_numbers, still_open)
from export.numbering import passage_key, passage_numbers

BANNER = ADVISORY

SERIF = "Georgia"  # the document: draft text, quoted source text, the title, source names
SANS = "Segoe UI"  # the tool: labels, marks, numbers, tables, the header and footer
SYMBOLS = "Segoe UI Symbol"  # the shapes of the marks
FALLBACK = {SERIF: "Times New Roman", SANS: "Arial", SYMBOLS: "Arial"}

# The colours, in one place, by the names the viewer's tokens use, so they can be matched when its values are final.
# Needs review is red with a triangle; found word for word is a plain number (yellow only in the marks' key, never
# as a fill behind a number: on paper it read as marker pen). No green.
COLOURS = {
    "ink": "15213B",          # text, headings, rules that close a table
    "ink-2": "38445A",        # quieter text in the tool's voice
    "ink-3": "586377",        # labels, captions, the footer, the no-authority mark
    "rule": "D5DBE3",         # lines and borders
    "table": "E9EDF2",        # a table's header row
    "wash": "F5F7F9",         # quiet panels: the status band, the key, a group row
    "link": "1F57D6",         # a link to a web page
    "found-tint": "F8D878",   # behind a number found word for word, and in the key
    "found-ink": "15213B",    # the tick and the number of found word for word: ink
    "review-tint": "F7DDDA",  # behind a number that needs review, with its small solid triangle
    "review-ink": "B3261E",   # the triangle and the reason of needs review
    "practice": "0B6B64",     # the diamond of MDRS practice
    "edited": "5533B5",       # the pencil of edited by staff
}
FOUND_TINT, FOUND_INK = COLOURS["found-tint"], COLOURS["found-ink"]
REVIEW_TINT, REVIEW_INK = COLOURS["review-tint"], COLOURS["review-ink"]
RULE, TABLE, WASH = COLOURS["rule"], COLOURS["table"], COLOURS["wash"]
STRONG_RULE = COLOURS["ink"]


def _rgb(name: str) -> RGBColor:
    return RGBColor.from_string(COLOURS[name])


INK, INK_2, INK_3, LINK = _rgb("ink"), _rgb("ink-2"), _rgb("ink-3"), _rgb("link")

# The shapes of the marks, as the page draws them.
SIGNS = {"found": "✓", "review": "▲", "none": "⊘", "practice": "◆", "edited": "✎", "open": "⚑", "outdated": "†"}
# The standings where the current law may say something different from the quoted words: a citation to one carries
# the dagger, [27†]. Every other standing is a plain number, its status given in words in the head note and
# Appendix A.
OUTDATED = ("old_edition", "proposed", "repealed")
# Each mark after a part: its character style and colour.
PART_MARKS = {"none": ("Mark None", "ink-3"), "practice": ("Mark Practice", "practice"),
              "edited": ("Mark Edited", "edited")}

TEXT_WIDTH = 16.51  # cm: US Letter with 1 inch margins
STEP_INDENT = 1.06  # cm
AUTHORITY_INDENT = 0.6  # cm: how far a second line of an Authority entry sits in
GUTTER = 1.05  # cm: the number column of Appendix A
NBSP = "\u00a0"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"

PLACEHOLDER = re.compile(r"(\[[^\]]*\])")
_NOT_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_WEB_LINK = re.compile(r"https?://[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+")

# Child order inside property elements, as the file format requires. Word asks to repair a file whose
# properties are out of order.
PPR = ("w:pStyle", "w:keepNext", "w:keepLines", "w:pageBreakBefore", "w:framePr", "w:widowControl", "w:numPr",
       "w:suppressLineNumbers", "w:pBdr", "w:shd", "w:tabs", "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap",
       "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd",
       "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc",
       "w:textDirection", "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle",
       "w:rPr", "w:sectPr", "w:pPrChange")
RPR = ("w:rStyle", "w:rFonts", "w:b", "w:bCs", "w:i", "w:iCs", "w:caps", "w:smallCaps", "w:strike", "w:dstrike",
       "w:outline", "w:shadow", "w:emboss", "w:imprint", "w:noProof", "w:snapToGrid", "w:vanish", "w:webHidden",
       "w:color", "w:spacing", "w:w", "w:kern", "w:position", "w:sz", "w:szCs", "w:highlight", "w:u", "w:effect",
       "w:bdr", "w:shd", "w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang", "w:eastAsianLayout",
       "w:specVanish", "w:oMath")
TBLPR = ("w:tblStyle", "w:tblpPr", "w:tblOverlap", "w:bidiVisual", "w:tblStyleRowBandSize",
         "w:tblStyleColBandSize", "w:tblW", "w:jc", "w:tblCellSpacing", "w:tblInd", "w:tblBorders", "w:shd",
         "w:tblLayout", "w:tblCellMar", "w:tblLook", "w:tblCaption", "w:tblDescription", "w:tblPrChange")
TCPR = ("w:cnfStyle", "w:tcW", "w:gridSpan", "w:hMerge", "w:vMerge", "w:tcBorders", "w:shd", "w:noWrap", "w:tcMar",
        "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark", "w:headers", "w:cellIns", "w:cellDel",
        "w:cellMerge", "w:tcPrChange")
SEQUENCES = {"pPr": PPR, "rPr": RPR, "tblPr": TBLPR, "tcPr": TCPR}

JURISDICTION_ORDER = {"federal": 0, "mississippi": 1, "mdrs": 2, "professional": 3}
NOT_IN_LIBRARY = "Not in the TraceBright library"


def safe(text) -> str:
    """Text Word can hold: no control characters, lone surrogates or other characters XML refuses."""
    return _NOT_XML.sub("", printable(str(text)))


def _put(parent, tag: str, **attrs):
    """Set the child `tag` of a property element, in the order the file format requires, replacing any there."""
    for old in parent.findall(qn(tag)):
        parent.remove(old)
    child = OxmlElement(tag)
    for key, value in attrs.items():
        child.set(qn(f"w:{key}"), str(value))
    order = SEQUENCES[parent.tag.rsplit("}", 1)[1]]
    parent.insert_element_before(child, *order[order.index(tag) + 1:])
    return child


def _edges(parent, tag: str, sides: dict[str, tuple[int, str, int]]):
    """A border element (pBdr, tblBorders, tcBorders) with its sides in schema order. sides: side -> (size, colour,
    space)."""
    borders = _put(parent, tag)
    for side in ("top", "left", "bottom", "right", "insideH", "insideV"):
        if side in sides:
            size, color, space = sides[side]
            edge = OxmlElement(f"w:{side}")
            for key, value in (("val", "single" if size else "nil"), ("sz", size), ("space", space),
                               ("color", color)):
                edge.set(qn(f"w:{key}"), str(value))
            borders.append(edge)
    return borders


NO_EDGES = {side: (0, "auto", 0) for side in ("top", "left", "bottom", "right", "insideH", "insideV")}


def _natural(text: str) -> list:
    return [(0, int(part), "") if part.isdigit() else (1, 0, part.lower()) for part in re.split(r"(\d+)", text)]


def _clip(text: str, limit: int = 90) -> str:
    """The first words of a text, cut at a word and never inside a [blank]."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    cut = cut[:space] if space > limit * 0.6 else cut
    if cut.rfind("[") > cut.rfind("]"):
        cut = cut[:cut.rfind("[")]
    return cut.rstrip(" ,;:—-") + "…"


def _sentence(text: str) -> str:
    """A note as a sentence: a capital first, a full stop last."""
    text = " ".join(text.split())
    if not text:
        return ""
    return text[:1].upper() + text[1:] + ("" if text[-1] in ".!?" else ".")


def _title_parts(title: str) -> tuple[str, str]:
    """A source's title as the name staff know it and the rest: "34 CFR Part 361" and "The State Vocational
    Rehabilitation Services Program". A title with no short name in front is kept whole."""
    title = " ".join(title.split())
    name, sep, rest = title.partition(", ")
    if sep and len(name) <= 32 and re.search(r"\d", name) and rest:
        return name, rest
    return title, ""


def _shown_title(title: str) -> str:
    """A source's title without the name of the file it was loaded from: "...; part 02-ch3-ethics" is dropped."""
    return re.sub(r";\s*part\s+[\w-]+\s*$", "", " ".join(title.split()))


def _tidy(text: str) -> str:
    """Words put together by code, without a doubled full stop where a note that ends a sentence was joined."""
    return re.sub(r"(?<!\.)\.\.(?!\.)", ".", text)


def _shared_name(citations: list[str]) -> str:
    """What the citations of one source's sections share, cut where a citation's own part starts: "34 CFR 361" from
    "34 CFR 361.12" and "34 CFR 361.41". Empty when they share too little to name the source."""
    shared = citations[0]
    for citation in citations[1:]:
        while not citation.startswith(shared):
            shared = shared[:-1]
    if any(len(c) > len(shared) and c[len(shared)].isalnum() for c in citations) and shared[-1:].isalnum():
        shared = re.sub(r"[^\W_]+$", "", shared)  # a part of a number or word they do not all have
    shared = shared.rstrip(" ,.;:-–§(")
    return shared if len(shared) >= 4 and (" " in shared or any(c.isdigit() for c in shared)) else ""


def _quote_key(citation: Citation) -> tuple[str, str]:
    return passage_key(citation.section_ref, citation.quote)


# The numbers -------------------------------------------------------------------------------------------------

@dataclass(eq=False)
class Passage:
    """One quoted passage: the words of a section the draft quotes, with its number and every part citing it."""
    number: int
    ref: str
    quote: str
    label: str
    uses: list[tuple[Block, Citation]] = field(default_factory=list)

    @property
    def found(self) -> bool:
        """Found word for word wherever it is cited."""
        return all(c.check == "verified" for _, c in self.uses)

    def blocks(self) -> list[Block]:
        return list({id(b): b for b, _ in self.uses}.values())


def number_passages(draft: Draft) -> list[Passage]:
    """The draft's quoted passages in number order (export/numbering.py), each with the parts citing it."""
    numbers = passage_numbers(draft)
    found: dict[tuple[str, str], Passage] = {}
    for section in sorted(draft.sections, key=lambda s: s.number):
        for block in section.blocks:
            for citation in block.citations:
                key = _quote_key(citation)
                if key not in found:
                    found[key] = Passage(numbers[key], citation.section_ref, key[1], citation.label)
                found[key].uses.append((block, citation))
    return sorted(found.values(), key=lambda p: p.number)


def ranges(numbers: list[tuple[int, str]]) -> list[tuple[int, int, str]]:
    """Numbers in order as runs of three or more in a row, each with its sign: [(31, 34, ""), (36, 36, "†")]. A run
    joins only numbers with the same sign, so a range is broken at a marked number, [4–6, 7†, 8–12], and a run of
    marked numbers carries the sign at both ends, [4†–6†]."""
    out: list[tuple[int, int, str]] = []
    i = 0
    while i < len(numbers):
        j = i
        while j + 1 < len(numbers) and numbers[j + 1][0] == numbers[j][0] + 1 and numbers[j + 1][1] == numbers[i][1]:
            j += 1
        if j - i >= 2:
            out.append((numbers[i][0], numbers[j][0], numbers[i][1]))
            i = j + 1
        else:
            out.append((numbers[i][0], numbers[i][0], numbers[i][1]))
            i += 1
    return out


@dataclass(eq=False)
class SourceGroup:
    """A source in Appendix A with the passages quoted from it."""
    name: str
    subtitle: str
    status: str | None  # None: not in the library
    note: str
    origin: str
    url: str
    retrieved: str
    jurisdiction: str
    web_found: bool = False
    passages: list[Passage] = field(default_factory=list)

    @property
    def unconfirmed(self) -> bool:
        return self.status is not None and (self.status != "in_force" or self.web_found)


# Styles ----------------------------------------------------------------------------------------------------

def _fonts(rpr, font: str = SERIF) -> None:
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = _put(rpr, "w:rFonts")
    for key in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
        fonts.attrib.pop(qn(f"w:{key}"), None)
    for key in ("ascii", "hAnsi", "eastAsia", "cs"):
        fonts.set(qn(f"w:{key}"), font)


def _look(style, size: float, bold=False, italic=False, color=INK, font: str = SERIF) -> None:
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.italic = italic
    style.font.color.rgb = color
    rpr = style.element.get_or_add_rPr()
    _fonts(rpr, font)
    for tag in ("w:spacing", "w:kern"):
        for old in rpr.findall(qn(tag)):
            rpr.remove(old)


def _tabular(style) -> None:
    """Figures of equal width, where the font has them (Word 2010 and later; others ignore it)."""
    rpr = style.element.get_or_add_rPr()
    spacing = etree.SubElement(rpr, f"{{{W14}}}numSpacing")
    spacing.set(f"{{{W14}}}val", "tabular")


def _spacing(style, before=0.0, after=6.0, keep=False, line=None, left=None, hanging=None, right=None):
    form = style.paragraph_format
    form.space_before, form.space_after = Pt(before), Pt(after)
    form.keep_with_next = keep or None
    if line:
        form.line_spacing = line
    if left is not None:
        form.left_indent = Cm(left)
    if hanging is not None:
        form.first_line_indent = Cm(-hanging)
    if right is not None:
        form.right_indent = Cm(right)


def _paragraph_style(document, name: str, base: str = "Normal"):
    style = document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
    style.base_style = document.styles[base]
    style.next_paragraph_style = document.styles["Normal"]
    style.quick_style = True
    return style


def _character_style(document, name: str, font: str | None = None, color=None, bold=None, italic=None,
                     size: float | None = None, fill: str | None = None):
    style = document.styles.add_style(name, WD_STYLE_TYPE.CHARACTER)
    style.base_style = document.styles["Default Paragraph Font"]
    if font:
        _fonts(style.element.get_or_add_rPr(), font)
    if bold is not None:
        style.font.bold = bold
    if italic is not None:
        style.font.italic = italic
    if color is not None:
        style.font.color.rgb = color
    if size:
        style.font.size = Pt(size)
    if fill:
        _put(style.element.get_or_add_rPr(), "w:shd", val="clear", color="auto", fill=fill)
    return style


def _setup_styles(document) -> None:
    styles = document.styles
    defaults = styles.element.find(qn("w:docDefaults"))
    rpr = defaults.find(qn("w:rPrDefault")).find(qn("w:rPr"))
    _fonts(rpr)
    _put(rpr, "w:lang", val="en-US", eastAsia="en-US", bidi="ar-SA")

    normal = styles["Normal"]
    _look(normal, 10.5)
    _spacing(normal, after=7, line=1.3)

    title = styles["Title"]
    _look(title, 21, bold=True)
    _spacing(title, after=6, keep=True, line=1.05)
    for old in title.element.get_or_add_pPr().findall(qn("w:pBdr")):
        title.element.pPr.remove(old)

    heading = styles["Heading 1"]
    _look(heading, 12.5, bold=True, font=SANS)
    _spacing(heading, before=20, after=8, keep=True, line=1.0)
    _edges(heading.element.get_or_add_pPr(), "w:pBdr", {"bottom": (6, RULE, 3)})
    heading = styles["Heading 2"]
    _look(heading, 9, bold=True, color=INK_2, font=SANS)
    _spacing(heading, before=10, after=3, keep=True, line=1.0)

    appendix = _paragraph_style(document, "Appendix Heading")
    _look(appendix, 14, bold=True, font=SANS)
    _spacing(appendix, after=5, keep=True, line=1.0)
    appendix.paragraph_format.page_break_before = True
    _edges(appendix.element.get_or_add_pPr(), "w:pBdr", {"bottom": (10, STRONG_RULE, 4)})
    _put(appendix.element.get_or_add_pPr(), "w:outlineLvl", val=0)

    status = _paragraph_style(document, "Status")
    _look(status, 8.5, font=SANS)
    _spacing(status, after=10, keep=True, line=1.15, left=0.25, right=0.15)
    _edges(status.element.get_or_add_pPr(), "w:pBdr", {"left": (24, STRONG_RULE, 7)})
    _put(status.element.get_or_add_pPr(), "w:shd", val="clear", color="auto", fill=WASH)

    facts = _paragraph_style(document, "Document Facts")
    _look(facts, 8.5, color=INK_3, font=SANS)
    _spacing(facts, after=10, keep=True, line=1.15)
    _edges(facts.element.get_or_add_pPr(), "w:pBdr", {"bottom": (10, STRONG_RULE, 8)})

    for name, size, bold, color in (("Box Number", 15, True, INK), ("Box Label", 8, False, INK_2)):
        box = _paragraph_style(document, name)
        _look(box, size, bold=bold, color=color, font=SANS)
        _spacing(box, after=0, line=1.1)
    note = _paragraph_style(document, "Box Note")
    _look(note, 8, color=INK_3, font=SANS)
    _spacing(note, before=4, after=4, line=1.2)

    step = _paragraph_style(document, "Step")
    _spacing(step, after=7, left=STEP_INDENT, hanging=STEP_INDENT)
    step.paragraph_format.tab_stops.add_tab_stop(Cm(STEP_INDENT))

    staff = _paragraph_style(document, "Staff Note")
    _spacing(staff, before=2, after=8, left=0.35)
    _edges(staff.element.get_or_add_pPr(), "w:pBdr", {"left": (12, RULE, 8)})

    hint = _paragraph_style(document, "Hint")
    _look(hint, 8.5, color=INK_3, font=SANS)
    _spacing(hint, after=6, keep=True, line=1.2)

    for name, bold in (("Table Text", False), ("Table Heading", True)):
        cell = _paragraph_style(document, name)
        _look(cell, 8.5, bold=bold, color=INK_2 if not bold else INK, font=SANS)
        _spacing(cell, after=0, line=1.15)
    serif = _paragraph_style(document, "Table Serif")
    _look(serif, 9.5)
    _spacing(serif, after=0, line=1.15)
    key = _paragraph_style(document, "Key Text")
    _look(key, 8, color=INK_2, font=SANS)
    _spacing(key, after=0, line=1.2)

    source = _paragraph_style(document, "Source Heading")
    _look(source, 10.5, bold=True)
    _spacing(source, before=11, after=0, keep=True, line=1.1)
    _put(source.element.get_or_add_pPr(), "w:outlineLvl", val=1)
    origin = _paragraph_style(document, "Source Status")
    _look(origin, 8.5, color=INK_3, font=SANS)
    _spacing(origin, before=1, after=4, keep=True, line=1.15)
    passage = _paragraph_style(document, "Passage")
    _look(passage, 9.5)
    _spacing(passage, after=4, line=1.15, left=GUTTER, hanging=GUTTER)
    passage.paragraph_format.keep_together = True
    passage.paragraph_format.tab_stops.add_tab_stop(Cm(GUTTER - 0.2), WD_TAB_ALIGNMENT.RIGHT)
    passage.paragraph_format.tab_stops.add_tab_stop(Cm(GUTTER))

    sign = _paragraph_style(document, "Sign Line")
    _look(sign, 8.5, color=INK_3, font=SANS)
    _spacing(sign, after=0, line=1.1)

    _spacing(styles["List Bullet"], after=6)
    # Section 3: one line for each law, rule or standard cited, its title after it; a gap between sources.
    authority = _paragraph_style(document, "Authority Source")
    _spacing(authority, before=9, after=2.5, keep=True, line=1.2)
    authority = _paragraph_style(document, "Authority Item")
    _spacing(authority, after=2, line=1.25, left=2 * AUTHORITY_INDENT, hanging=AUTHORITY_INDENT)

    for name, size in (("Header", 8), ("Footer", 7.5)):
        _look(styles[name], size, color=INK_3, font=SANS)
        styles[name].paragraph_format.line_spacing = 1.25
        styles[name].paragraph_format.tab_stops.clear_all()
        styles[name].paragraph_format.tab_stops.add_tab_stop(Cm(TEXT_WIDTH), WD_TAB_ALIGNMENT.RIGHT)

    # The numbers in the text and their marks.
    _character_style(document, "Cite Found", font=SANS, color=INK_3, size=8)
    _character_style(document, "Cite Review", font=SANS, color=_rgb("review-ink"), size=8, bold=True)
    _character_style(document, "Mark Found", font=SYMBOLS, color=_rgb("found-ink"))
    _character_style(document, "Mark Review", font=SYMBOLS, color=_rgb("review-ink"))
    for name, colour in PART_MARKS.values():
        _character_style(document, name, font=SYMBOLS, color=_rgb(colour))
    _character_style(document, "Review Words", font=SANS, color=_rgb("review-ink"), size=8.5)
    _character_style(document, "Passage Label", font=SANS, color=INK, bold=True, size=8.5)
    _character_style(document, "Place", font=SANS, color=INK_3, size=8)

    blank = _character_style(document, "Blank", color=INK_2, italic=True)
    blank.font.underline = WD_UNDERLINE.DOTTED
    blank.element.rPr.find(qn("w:u")).set(qn("w:color"), COLOURS["ink-3"])
    _character_style(document, "Quiet", color=INK_3)
    _character_style(document, "Label", font=SANS, color=INK, bold=True)
    _character_style(document, "Number", font=SANS, color=INK, bold=True, size=9.5)
    _character_style(document, "Hyperlink", color=LINK).font.underline = True

    for name in ("Table Text", "Document Facts", "Box Number", "Footer", "Number", "Cite Found", "Cite Review",
                 "Place"):
        _tabular(styles[name])


def _font_table(document) -> None:
    """Name each font's family and the font to use where it is missing (Word reads these)."""
    part = next(p for p in document.part.package.iter_parts() if str(p.partname) == "/word/fontTable.xml")
    root = etree.fromstring(part.blob)
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    known = {font.get(f"{{{w}}}name") for font in root}
    looks = {SERIF: ("02040502050405020303", "roman"), SANS: ("020B0502040204020203", "swiss"),
             SYMBOLS: ("020B0502040204020203", "auto")}
    for name, (panose, family) in looks.items():
        if name in known:
            continue
        font = etree.SubElement(root, f"{{{w}}}font")
        font.set(f"{{{w}}}name", name)
        for tag, value in (("altName", FALLBACK[name]), ("panose1", panose), ("charset", "00"), ("family", family),
                           ("pitch", "variable")):
            child = etree.SubElement(font, f"{{{w}}}{tag}")
            child.set(f"{{{w}}}val", value)
    part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _settings(document) -> None:
    """Open in Word's current mode, not compatibility mode."""
    for setting in document.settings.element.iter(qn("w:compatSetting")):
        if setting.get(qn("w:name")) == "compatibilityMode":
            setting.set(qn("w:val"), "15")


# The file ---------------------------------------------------------------------------------------------------

class _WordFile:
    def __init__(self, draft: Draft, store: SourceStore, finalized: str | None, made: date, usage: dict | None = None):
        self.draft, self.store, self.finalized, self.made = draft, store, finalized, made
        self.usage = usage
        self.final = draft.state == "finalized"
        self.state_line = banner(draft, finalized)
        self.numbers = step_numbers(draft)
        self.where = places(draft)
        self.listed = {b.block_id for s in draft.sections if s.number == AUTHORITY_SECTION for b in s.blocks
                       if authority_labels(b)}
        self.passages = number_passages(draft)
        self.passage_of = {passage_key(p.ref, p.quote): p for p in self.passages}
        self.document = Document()
        self._sections: dict[str, Section | None] = {}
        self._records: dict[str, SourceRecord | None] = {}
        self._style_ids: dict[str, str] = {}
        self._bookmarks = 0
        # Bookmarks that start with "_" are hidden from Word's bookmark list.
        self.part_marks = {b.block_id: f"_tb_part_{i}" for i, b in enumerate(draft.blocks(), 1)}

    # lookups

    def section(self, ref: str) -> Section | None:
        if ref not in self._sections:
            try:
                self._sections[ref] = self.store.get(ref)
            except (ValueError, KeyError, OSError):
                self._sections[ref] = None
        return self._sections[ref]

    def record(self, source_id: str) -> SourceRecord | None:
        if source_id not in self._records:
            try:
                self._records[source_id] = self.store.get_source(source_id)
            except (ValueError, KeyError, OSError):
                self._records[source_id] = None
        return self._records[source_id]

    def unconfirmed(self, ref: str) -> bool:
        """The section's source is not confirmed in force: an older edition, proposed, repealed, a synthetic example,
        found on the web, or its status not known."""
        section = self.section(ref)
        return section is not None and (section.status != "in_force" or section.origin == "web_found")

    def dagger(self, ref: str) -> str:
        """The dagger after the number of a passage from an older edition, a proposed text or a repealed one, where
        the current law may say something different; nothing for any other source."""
        section = self.section(ref)
        return SIGNS["outdated"] if section is not None and section.status in OUTDATED else ""

    def passage(self, citation: Citation) -> Passage:
        return self.passage_of[_quote_key(citation)]

    def reason(self, citation: Citation, block: Block) -> str:
        """Why a citation needs review, in the page's words, naming the number or the other section."""
        return re.sub(r'"([^"]*)"', r"“\1”", self._reason(citation, block))

    def _reason(self, citation: Citation, block: Block) -> str:
        if citation.reason == "number_not_in_quote":
            missing = missing_numbers(block.text, [c.quote for c in block.citations])
            return message_for("number_not_in_quote", **({"number": ", ".join(missing)} if missing else {}))
        if citation.reason == "quote_in_other_section":
            other = None
            try:
                source_id, section_id = split_ref(citation.section_ref)
                other = find_other_section(source_id, section_id, citation.quote, self.store)
            except (ValueError, KeyError, OSError):
                pass
            return message_for("quote_in_other_section", **({"section": other.citation} if other else {}))
        return message_for(citation.reason or "quote_not_found")

    def plain_places(self, text: str) -> str:
        """ "Cited in blocks 5.p1 and 7.3" as staff find them: "Cited in section 5 and step 7.3"."""
        def name(match: re.Match) -> str:
            ids = re.split(r", | and ", match.group(2))
            tail = ""
            if ids[-1].endswith("."):
                ids[-1], tail = ids[-1][:-1], "."
            if not all(i in self.where for i in ids):
                return match.group()
            spots = [self.where[i][:1].lower() + self.where[i][1:] for i in ids]
            return (spots[0] if len(spots) == 1 else ", ".join(spots[:-1]) + f" and {spots[-1]}") + tail
        return re.sub(r"\b(blocks?) ([\w.-]+(?:(?:, | and )[\w.-]+)*)", name, text)

    def no_source(self, block: Block, number: int) -> bool:
        """A part with no authority identified, as the page marks it: never in section 1, never a staff note."""
        return block.basis == "none_identified" and number != 1 and not is_note(block)

    # writing

    def style(self, element, name: str | None) -> None:
        """Give a paragraph or run a style by name. python-docx looks the name up slowly, so ids are kept."""
        if name is None:
            return
        if name not in self._style_ids:
            self._style_ids[name] = self.document.styles[name].style_id
        element.style = self._style_ids[name]

    def text(self, paragraph, text: str, *, style=None, bold=None, italic=None, size=None, color=None,
             placeholders=False, into=None, font: str | None = None) -> None:
        """Add text. With `placeholders`, anything in [square brackets] is a blank for staff to fill in, set as
        the page sets it: italic, dotted underline, never a colour of the marks."""
        text = safe(text)
        for piece in PLACEHOLDER.split(text) if placeholders else [text]:
            if not piece:
                continue
            blank = placeholders and PLACEHOLDER.fullmatch(piece)
            run = paragraph.add_run(piece)
            self.style(run._r, "Blank" if blank else style)
            if bold is not None:
                run.bold = bold
            if italic is not None:
                run.italic = italic
            if size:
                run.font.size = Pt(size)
            if color is not None:
                run.font.color.rgb = color
            if font:
                _fonts(run._r.get_or_add_rPr(), font)
            if into is not None:
                into.append(run._r)

    def sign(self, paragraph, kind: str, style: str, into=None) -> None:
        """The shape of a mark, in the symbol font."""
        self.text(paragraph, SIGNS[kind], style=style, font=SYMBOLS, into=into)

    def link(self, paragraph, anchor: str | None = None, url: str | None = None):
        link = OxmlElement("w:hyperlink")
        if anchor:
            link.set(qn("w:anchor"), anchor)
        else:
            link.set(qn("r:id"), self.document.part.relate_to(url, RT.HYPERLINK, is_external=True))
        link.set(qn("w:history"), "1")
        paragraph._p.append(link)
        return link

    def bookmark(self, paragraph, name: str) -> None:
        self._bookmarks += 1
        start, end = OxmlElement("w:bookmarkStart"), OxmlElement("w:bookmarkEnd")
        start.set(qn("w:id"), str(self._bookmarks))
        start.set(qn("w:name"), name)
        end.set(qn("w:id"), str(self._bookmarks))
        p = paragraph._p
        if p.pPr is not None:
            p.pPr.addnext(start)
        else:
            p.insert(0, start)
        p.append(end)

    def paragraph(self, style: str | None = None, text: str | None = None, **kwargs):
        paragraph = self.document.add_paragraph()
        self.style(paragraph._p, style)
        if text:
            self.text(paragraph, text, **kwargs)
        return paragraph

    def field(self, paragraph, instruction: str, shown: str) -> None:
        for kind in ("begin", "instr", "separate", "shown", "end"):
            run = paragraph.add_run()
            if kind == "instr":
                code = OxmlElement("w:instrText")
                code.set(qn("xml:space"), "preserve")
                code.text = f" {instruction} "
                run._r.append(code)
            elif kind == "shown":
                run.text = shown
            else:
                char = OxmlElement("w:fldChar")
                char.set(qn("w:fldCharType"), kind)
                run._r.append(char)

    def to_place(self, paragraph, block_id: str | None, words: str | None = None, **kwargs) -> None:
        """Where a part is, linked to it."""
        if block_id and block_id in self.where:
            self.text(paragraph, words or self.where[block_id],
                      into=self.link(paragraph, anchor=self.part_marks[block_id]), **kwargs)
        else:
            self.text(paragraph, words or "Whole draft", **kwargs)

    # tables

    def grid(self, widths: list[float], caption: str, borders: dict | None = None,
             margins: tuple[int, int, int, int] = (60, 100, 60, 100)):
        """A table of one row laid out to `widths` (cm), with its borders and cell margins (twips: top, left, bottom,
        right). Rows are added by the caller."""
        table = self.document.add_table(rows=1, cols=len(widths))
        table.alignment = WD_TABLE_ALIGNMENT.LEFT
        table.autofit = False
        tblpr = table._tbl.tblPr
        _put(tblpr, "w:tblW", w=int(sum(widths) / 2.54 * 1440), type="dxa")
        _edges(tblpr, "w:tblBorders", borders or NO_EDGES)
        _put(tblpr, "w:tblLayout", type="fixed")
        cell_margins = _put(tblpr, "w:tblCellMar")
        for side, width in zip(("top", "left", "bottom", "right"), margins):
            edge = OxmlElement(f"w:{side}")
            edge.set(qn("w:w"), str(width))
            edge.set(qn("w:type"), "dxa")
            cell_margins.append(edge)
        _put(tblpr, "w:tblCaption", val=safe(caption)[:250])
        for column, width in zip(table.columns, widths):
            column.width = Cm(width)
        return table

    @staticmethod
    def fit(table, widths: list[float]) -> None:
        """Give each cell its column's width, or the sum of the columns it spans."""
        for tr in table._tbl.tr_lst:
            column = 0
            for tc in tr.tc_lst:
                tc.width = Cm(sum(widths[column:column + tc.grid_span]))
                column += tc.grid_span

    def table(self, headers: list[str], widths: list[float], rows: list[list], caption: str):
        """A data table with a header row that repeats on each page. A cell is text, or a function that fills it,
        or None to join it to the cell before (a row that spans the table)."""
        table = self.grid(widths, caption, {"top": (10, STRONG_RULE, 0), "left": (0, "auto", 0),
                                            "bottom": (10, STRONG_RULE, 0), "right": (0, "auto", 0),
                                            "insideH": (4, RULE, 0), "insideV": (0, "auto", 0)},
                          margins=(70, 100, 70, 100))
        for cell, title in zip(table.rows[0].cells, headers):
            paragraph = cell.paragraphs[0]
            self.style(paragraph._p, "Table Heading")
            self.text(paragraph, title)
            tcpr = cell._tc.get_or_add_tcPr()
            _edges(tcpr, "w:tcBorders", {"bottom": (6, COLOURS["ink-3"], 0)})
            _put(tcpr, "w:shd", val="clear", color="auto", fill=TABLE)
        header = table.rows[0]._tr.get_or_add_trPr()
        for tag in ("w:cantSplit", "w:tblHeader"):
            header.append(OxmlElement(tag))
        for values in rows:
            row = table.add_row()
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            for cell, value in zip(row.cells, values):
                paragraph = cell.paragraphs[0]
                self.style(paragraph._p, "Table Text")
                if callable(value):
                    value(cell)
                elif value:
                    self.text(paragraph, value)
            span = [i for i, value in enumerate(values) if value is None]
            if span:
                first = span[0] - 1
                row.cells[first].merge(row.cells[span[-1]])
        self.fit(table, widths)
        return table

    def cell_line(self, cell, first: bool = True, style: str = "Table Text"):
        """The cell's first paragraph, or a new one below the last."""
        if first:
            return cell.paragraphs[0]
        paragraph = cell.add_paragraph()
        self.style(paragraph._p, style)
        return paragraph

    # the frame: page, header, footer, properties

    def frame(self) -> None:
        section = self.document.sections[0]
        section.page_width, section.page_height = Cm(21.59), Cm(27.94)
        section.left_margin = section.right_margin = Cm(2.54)
        section.top_margin, section.bottom_margin = Cm(2.2), Cm(2.4)
        section.header_distance, section.footer_distance = Cm(1.1), Cm(0.9)
        section.different_first_page_header_footer = True

        header = section.header.paragraphs[0]
        header.style = self.document.styles["Header"]
        self.text(header, _clip(self.draft.title, 80))
        self.text(header, "\t" + ("Finalized" + (f" {pretty_date(self.finalized)}" if self.finalized else "")
                                  if self.final else "Advisory draft"))
        _edges(header._p.get_or_add_pPr(), "w:pBdr", {"bottom": (4, RULE, 3)})
        section.first_page_header.paragraphs[0].style = self.document.styles["Header"]

        for footer in (section.footer, section.first_page_footer):
            paragraph = footer.paragraphs[0]
            paragraph.style = self.document.styles["Footer"]
            _edges(paragraph._p.get_or_add_pPr(), "w:pBdr", {"top": (4, RULE, 4)})
            self.key_line(paragraph)
            self.text(paragraph, "\tPage ")
            self.field(paragraph, "PAGE", "1")
            self.text(paragraph, " of ")
            self.field(paragraph, "NUMPAGES", "1")

        properties = self.document.core_properties
        now = datetime.now(timezone.utc).replace(microsecond=0)
        properties.title = safe(self.draft.title)[:250]
        properties.subject = "Procedure"
        properties.category = "Procedure"
        properties.author = properties.last_modified_by = "TraceBright"
        properties.comments = self.state_line
        properties.content_status = "Finalized by staff" if self.final else "Advisory draft"
        properties.keywords = "procedure; advisory draft" if not self.final else "procedure; finalized"
        properties.language = "en-US"
        properties.created = properties.modified = now.replace(tzinfo=None)
        properties.revision = 1

    def key_line(self, paragraph) -> None:
        """The key to the marks in one line, as they appear in the text."""
        self.text(paragraph, "[n]", style="Cite Found")
        self.text(paragraph, f"{NBSP}found word for word, Appendix A · ")
        self.text(paragraph, "[", style="Cite Review")
        self.sign(paragraph, "review", "Cite Review")
        paragraph.runs[-1].font.color.rgb = _rgb("review-ink")
        self.text(paragraph, "n]", style="Cite Review")
        self.text(paragraph, f"{NBSP}{NEEDS_REVIEW.lower()} · {SIGNS['outdated']}{NBSP}older edition, proposed or "
                             "repealed: check the current law · ")
        for kind, words in (("none", NO_AUTHORITY.lower()), ("practice", PRACTICE), ("edited", EDITED.lower())):
            self.sign(paragraph, kind, PART_MARKS[kind][0])
            self.text(paragraph, f"{NBSP}{words}" + (" · " if kind != "edited" else ""))

    # page 1: the head

    def head(self) -> None:
        draft = self.draft
        status = self.paragraph("Status")
        self.text(status, self.state_line + ".", bold=True)
        opened = len(open_flags(draft))
        if self.final:
            detail = still_open(draft) or "Every item for staff review has been resolved."
        elif opened:
            detail = (f"TraceBright wrote this draft. Staff decide the {plural(opened, 'open item')} in section 12, "
                      "then finalize it before anyone relies on it.")
        else:
            detail = "TraceBright wrote this draft. Staff read it through and finalize it before anyone relies on it."
        self.text(status, " " + detail)

        self.paragraph("Title", draft.title)
        self.facts()
        self.box()

    def facts(self) -> None:
        """One line: the type, the mode and models that made the draft, lessons applied, the day the file was made."""
        draft = self.draft
        names = model_names_of(draft, self.usage)
        parts = ["New procedure" if draft.procedure_kind == "new" else "Update of an existing procedure"]
        if mode_name(draft.mode):  # a draft made in one of the two modes; none for older drafts
            parts.append(mode_name(draft.mode))
        parts.append(f"{'Model' if len(names) == 1 else 'Models'}: {', '.join(names)}" if names
                     else "Models not recorded")
        if draft.lessons_applied:
            parts.append(f"{plural(len(draft.lessons_applied), 'lesson')} from earlier staff edits")
        parts.append(f"File made {pretty_date(self.made.isoformat())}")
        self.paragraph("Document Facts", " · ".join(parts))

    def counts(self) -> dict[str, int]:
        draft = self.draft
        blocks = [(b, s.number) for s in draft.sections for b in s.blocks]
        found = [p for p in self.passages if p.found]
        return {
            "found": len(found),
            "review": len(self.passages) - len(found),
            "none": sum(self.no_source(b, n) for b, n in blocks),
            "practice": sum(b.basis == "practice_lesson" for b, _ in blocks),
            "edited": sum(b.edited_by_staff and not is_note(b) for b, _ in blocks),
            "open": len(open_flags(draft)),
        }

    def box(self) -> None:
        """Four numbers: found, needs review, no authority, open items. Then what the numbers in brackets are."""
        counts = self.counts()
        cells = [
            (counts["found"], "found", "Mark Found",
             "quoted passage found word for word" if counts["found"] == 1 else "quoted passages found word for word"),
            (counts["review"], "review", "Mark Review",
             "quoted passage needs review" if counts["review"] == 1 else "quoted passages need review"),
            (counts["none"], "none", "Mark None",
             f"{'part' if counts['none'] == 1 else 'parts'} with no authority identified"),
            (counts["open"], "open", "Label",
             f"{'item' if counts['open'] == 1 else 'items'} {'still open' if self.final else 'open for staff'}, "
             "section 12"),
        ]
        widths = [TEXT_WIDTH / 4] * 4
        table = self.grid(widths, "Before you rely on it",
                          {"top": (6, RULE, 0), "left": (6, RULE, 0), "bottom": (6, RULE, 0),
                           "right": (6, RULE, 0), "insideH": (0, "auto", 0), "insideV": (6, RULE, 0)},
                          margins=(110, 150, 120, 150))
        table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for cell, (number, kind, style, words) in zip(table.rows[0].cells, cells):
            top = cell.paragraphs[0]
            self.style(top._p, "Box Number")
            self.text(top, str(number))
            label = self.cell_line(cell, first=False, style="Box Label")
            self.sign(label, kind, style)
            self.text(label, f" {words}")
        self.fit(table, widths)

        note = self.paragraph("Box Note")
        said = []
        unconfirmed = [p for p in self.passages if p.found and self.unconfirmed(p.ref)]
        if unconfirmed:
            kinds: dict[str, int] = {}
            for p in unconfirmed:
                section = self.section(p.ref)
                kind = "web_found" if section.origin == "web_found" else section.status
                kinds[kind] = kinds.get(kind, 0) + 1
            words = {"synthetic": ("a synthetic example", "synthetic examples"),
                     "old_edition": ("from an older edition", "from older editions"),
                     "unknown": ("status not confirmed", "status not confirmed"),
                     "proposed": ("proposed, not in force", "proposed, not in force"),
                     "repealed": ("repealed", "repealed"),
                     "web_found": ("found on the web", "found on the web")}
            breakdown = ", ".join(f"{n} {words.get(kind, (kind, kind))[n != 1]}" for kind, n in kinds.items())
            total = len(unconfirmed)
            said.append(f"{total} of the found passages {'comes' if total == 1 else 'come'} from sources not "
                        f"confirmed in force ({breakdown}); each source's status is under its name in Appendix A.")
        if any(self.dagger(p.ref) for p in self.passages):
            said.append(f"A number marked {SIGNS['outdated']} is from an older edition, proposed or repealed: check "
                        "the current law.")
        if self.passages:
            said.append("A number in brackets after a part points to the words it quotes, in Appendix A. Found means "
                        "the words are in the source. It does not mean the step is right.")
        else:
            said.append("This draft quotes no sources.")
        also = []
        if counts["practice"]:
            n = counts["practice"]
            also.append(f"{plural(n, 'part')} {'follows' if n == 1 else 'follow'} {PRACTICE}")
        if counts["edited"]:
            n = counts["edited"]
            also.append(f"{n if also else plural(n, 'part')} {'was' if n == 1 else 'were'} edited by staff")
        if also:
            said.append(f"{' and '.join(also)}; Appendix B lists them.")
        self.text(note, " ".join(said))

    # the procedure

    def body(self) -> None:
        last = len(self.draft.sections)
        for section in self.draft.sections:
            heading = self.paragraph("Heading 1")
            self.text(heading, f"{section.number}. ", color=INK_3)
            self.text(heading, section.title)
            headed = any(b.heading and not is_note(b) for b in section.blocks)
            steps_said = False
            for block in section.blocks:
                if block.kind == "step" and headed and not steps_said and not block.heading:
                    self.paragraph("Heading 2", "Steps")
                steps_said = steps_said or block.kind == "step"
                self.block(block, section.number)
            if not section.blocks and section.number != last:
                self.paragraph("Hint", "No text was drafted for this section.")
            if section.number == last:
                self.review()
                if self.final:
                    self.approval()

    def authority(self, block: Block) -> bool:
        """An entry of section 3 as the source's name once, then one line for each of its sections cited: the
        section, its title, its own number. False when the entry is not the list code builds (agents/authority.py),
        and then it is written as it is."""
        labels = authority_labels(block)
        if not labels:
            return False
        note = block.text[len("; ".join(labels)):].strip()  # the standing when not in force: "(old edition)"
        split = [label.partition(" (") for label in labels]
        entries = [(cited, title[:-1]) if title.endswith(")") else (label, "")
                   for label, (cited, _, title) in zip(labels, split)]
        parts = [cited.split(", ") for cited, _ in entries]
        named, shared = authority_name([cited for cited, _ in entries])
        record = self.record(block.citations[0].section_ref.partition("#")[0])
        name, subtitle = _title_parts(_shown_title(record.title)) if record is not None else ("", "")
        if not subtitle:  # the library's title is not a short name: name the source by what its citations share
            name = named
        elif name != named:
            shared = 0
        if not name and len(entries) > 1:  # no short name and no shared part: what the citations begin with
            name = _shared_name([cited for cited, _ in entries])
        marked = False
        if name and name != getattr(self, "_authority_named", None):
            head = self.paragraph("Authority Source")
            self.text(head, name, bold=True)
            if subtitle:
                self.text(head, "  " + subtitle, color=INK_2)
            if note:
                self.text(head, "  " + note, color=INK_3)
            self.bookmark(head, self.part_marks[block.block_id])
            marked = True
        self._authority_named = name
        for position, (label, (cited, title)) in enumerate(zip(labels, entries)):
            paragraph = self.paragraph("Authority Item" if name else "Authority Source")
            own = ", ".join(parts[position][shared:]) if shared else cited
            if own.startswith(name + ", "):
                own = own[len(name) + 2:]
            self.text(paragraph, own, bold=bool(title) or not name)
            if title:
                self.text(paragraph, "  " + title)
            if note and not name:
                self.text(paragraph, "  " + note, color=INK_3)
            if not marked and not position:
                self.bookmark(paragraph, self.part_marks[block.block_id])
            self.cites(paragraph, block.model_copy(update={"citations": [c for c in block.citations if c.label == label]}))
            if block.edited_by_staff and position == len(labels) - 1:
                self.text(paragraph, NBSP)
                self.sign(paragraph, "edited", PART_MARKS["edited"][0])
        return True

    def block(self, block: Block, number: int) -> None:
        if number == AUTHORITY_SECTION and block.kind == "bullet" and not is_note(block) and not block.heading \
                and self.authority(block):
            return
        if is_note(block):
            paragraph = self.paragraph("Staff Note")
            self.text(paragraph, f"{STAFF_NOTE}: ", bold=True)
            self.text(paragraph, block.text, placeholders=True)
            self.bookmark(paragraph, self.part_marks[block.block_id])
            return
        if block.heading:
            self.paragraph("Heading 2", block.heading)
        if block.kind == "step":
            paragraph = self.paragraph("Step")
            self.text(paragraph, f"{self.numbers[block.block_id]}\t", style="Number")
        else:
            paragraph = self.paragraph("List Bullet" if block.kind == "bullet" else None)
        self.text(paragraph, block.text, placeholders=True)
        self.bookmark(paragraph, self.part_marks[block.block_id])
        self.cites(paragraph, block)
        marks = (["none"] if self.no_source(block, number) else []) + \
            (["practice"] if block.basis == "practice_lesson" else []) + (["edited"] if block.edited_by_staff else [])
        for kind in marks:
            self.text(paragraph, NBSP)
            self.sign(paragraph, kind, PART_MARKS[kind][0])

    def cited(self, block: Block) -> list[tuple[Passage, bool]]:
        """The passages a part cites, each once, in number order, and whether each was found word for word there."""
        found: dict[int, tuple[Passage, bool]] = {}
        for citation in block.citations:
            passage = self.passage(citation)
            ok = citation.check == "verified" and found.get(passage.number, (passage, True))[1]
            found[passage.number] = (passage, ok)
        return [found[n] for n in sorted(found)]

    def cites(self, paragraph, block: Block) -> None:
        """The part's numbers: the found ones in one bracket, "[8, 27, 28]" or "[31–34]", then each that needs review
        in its own, "[▲29]". A dagger marks a passage from an older edition, proposed or repealed, "[12†]",
        "[▲29†]". Each number links to its passage."""
        cited = self.cited(block)
        found = [(p.number, self.dagger(p.ref)) for p, ok in cited if ok]
        review = [p for p, ok in cited if not ok]
        if found:
            groups = ranges(found)
            gap = NBSP if len(groups) <= 4 else " "
            self.text(paragraph, " ")
            self.text(paragraph, "[", style="Cite Found")
            for position, (first, end, mark) in enumerate(groups):
                if position:
                    self.text(paragraph, "," + gap, style="Cite Found")
                self.text(paragraph, f"{first}{mark}", style="Cite Found",
                          into=self.link(paragraph, anchor=f"_tb_q_{first}"))
                if end != first:
                    self.text(paragraph, "–", style="Cite Found")
                    self.text(paragraph, f"{end}{mark}", style="Cite Found",
                              into=self.link(paragraph, anchor=f"_tb_q_{end}"))
            self.text(paragraph, "]", style="Cite Found")
        for passage in review:
            self.text(paragraph, " ")
            self.text(paragraph, "[", style="Cite Review")
            link = self.link(paragraph, anchor=f"_tb_q_{passage.number}")
            self.sign(paragraph, "review", "Cite Review", into=link)
            _put(link[-1].get_or_add_rPr(), "w:color", val=REVIEW_INK)
            self.text(paragraph, f"{passage.number}{self.dagger(passage.ref)}", style="Cite Review", into=link)
            self.text(paragraph, "]", style="Cite Review")

    # section 12

    def review(self) -> None:
        flags = self.draft.flags
        opened = open_flags(self.draft)
        resolved = [f for f in flags if f.resolved]
        intro = self.paragraph("Hint")
        intro.paragraph_format.keep_with_next = True
        total = len(flags)
        if not opened:
            self.text(intro, "Nothing is left to decide.")
            if resolved:
                self.text(intro, f" Staff resolved {plural(len(resolved), 'item')}; "
                                 f"{'its note is' if len(resolved) == 1 else 'their notes are'} kept below.")
        else:
            self.text(intro, f"{len(opened)} of {total} {'item is' if total == 1 else 'items are'} open.")
            self.text(intro, " Staff finalized the draft with these items open." if self.final else
                      " Start at the top: the first group decides whether a step can be relied on. Write each "
                      "decision in the last column, then record it in TraceBright.")
        if not flags:
            return
        first = {g.type for g in FLAG_GROUPS if g.first}
        order = {g.type: i for i, g in enumerate(FLAG_GROUPS)}
        named = {g.type: g.one[:1].upper() + g.one[1:] for g in FLAG_GROUPS}
        groups = [("Check first: these decide whether a step can be relied on",
                   sorted((f for f in opened if f.type in first), key=lambda f: order[f.type])),
                  ("Then", sorted((f for f in opened if f.type not in first), key=lambda f: order[f.type])),
                  ("Resolved: staff marked these resolved, and their notes are kept as a record", resolved)]
        rows: list[list] = []
        count = 0

        def group_row(title: str):
            def fill(cell):
                self.text(cell.paragraphs[0], title, bold=True, color=INK)
                cell.paragraphs[0].paragraph_format.keep_with_next = True
                _put(cell._tc.get_or_add_tcPr(), "w:shd", val="clear", color="auto", fill=WASH)
            return fill

        def where(flag: Flag):
            def fill(cell):
                self.to_place(cell.paragraphs[0], flag.block_id, bold=True, color=INK)
            return fill

        def item(flag: Flag):
            def fill(cell):
                paragraph = cell.paragraphs[0]
                self.text(paragraph, f"{named.get(flag.type, 'Item')}. ", bold=True, color=INK)
                self.text(paragraph, _tidy(self.plain_places(flag_words(flag.text))))
                source = RAISED_BY.get(flag.raised_by, RAISED_BY["writer"])
                self.text(self.cell_line(cell, first=False), source, style="Quiet", size=7.5)
            return fill

        for title, items in groups:
            if not items:
                continue
            rows.append([group_row(title), None, None, None])
            for flag in items:
                count += 1
                decision = ((friendly_dates(flag.resolution_note) if flag.resolution_note
                             else "Marked resolved, with no note.") if flag.resolved else "")
                rows.append([str(count), where(flag), item(flag), decision])
        self.table(["No.", "Where", "What to decide", "Staff decision"], [0.85, 3.0, 9.3, TEXT_WIDTH - 13.15],
                   rows, "Items for staff review")

    def approval(self) -> None:
        """The sign-off lines, on a finalized file only."""
        self.paragraph("Heading 2", "Approval")
        hint = self.paragraph("Hint", "Staff finalized this procedure in TraceBright. Sign below to adopt it.")
        hint.paragraph_format.space_after = Pt(30)
        widths = [7.75, 1.01, 7.75]
        table = self.grid(widths, "Approval", margins=(50, 0, 0, 0))
        table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        for position, cell in enumerate(table.rows[0].cells):
            paragraph = cell.paragraphs[0]
            self.style(paragraph._p, "Sign Line")
            if position == 1:
                continue
            paragraph.paragraph_format.tab_stops.add_tab_stop(Cm(widths[position] - 0.05), WD_TAB_ALIGNMENT.RIGHT)
            self.text(paragraph, ("Reviewed by" if position == 0 else "Approved by") + "\tDate")
            _edges(cell._tc.get_or_add_tcPr(), "w:tcBorders", {"top": (6, STRONG_RULE, 0)})
        self.fit(table, widths)

    # Appendix A: sources and quoted words

    def source_groups(self) -> list[SourceGroup]:
        """The passages by source, each source once. The sections of one source in the library go under it, named as
        the library names the source (or, where it keeps no record of the source, by what their citations share). A
        section found on the web is its own source; sections not in the library are listed together."""
        buckets: dict[tuple[str, str], list[Passage]] = {}
        for passage in self.passages:
            section = self.section(passage.ref)
            if section is None:
                key = ("missing", "")
            elif section.origin != "library":
                key = ("section", passage.ref)
            else:
                key = ("source", section.source_id)
            buckets.setdefault(key, []).append(passage)

        groups: list[SourceGroup] = []
        for (kind, _), passages in buckets.items():
            if kind == "missing":
                groups.append(SourceGroup(NOT_IN_LIBRARY, "", None, "", "", "", "", "", passages=passages))
                continue
            sections = list({p.ref: self.section(p.ref) for p in passages}.values())
            first = sections[0]
            record = self.record(first.source_id) if kind == "source" else None
            if record is not None:
                title, subtitle = _title_parts(_shown_title(record.title))
                same = next((g for g in groups if (g.name, g.subtitle, g.status, g.note, g.origin, g.url, g.retrieved)
                             == (title, subtitle, record.status, record.status_note, "library", record.url,
                                 record.retrieved)), None)
                if same is not None:  # one publication loaded as several files: one source on paper
                    same.passages.extend(passages)
                    same.passages.sort(key=lambda p: p.number)
                    continue
                groups.append(SourceGroup(title, subtitle, record.status, record.status_note, "library", record.url,
                                          record.retrieved, record.jurisdiction, passages=passages))
                continue
            shared = _shared_name([s.citation for s in sections]) if len(sections) > 1 else ""
            parts = [passages] if len(sections) == 1 or shared else \
                [[p for p in passages if p.ref == s.ref] for s in sections]
            for share in parts:
                section = self.section(share[0].ref)
                title, subtitle = (shared, "") if len(parts) == 1 and shared else (section.citation, section.heading)
                groups.append(SourceGroup(title, subtitle, section.status, section.status_note, section.origin,
                                          section.url, section.retrieved, section.jurisdiction,
                                          web_found=section.origin == "web_found", passages=share))

        def order(group: SourceGroup):
            if group.status is None:
                return (10, [])
            return (JURISDICTION_ORDER.get(group.jurisdiction, 8), _natural(group.name + " " + group.subtitle))
        return sorted(groups, key=order)

    def key(self) -> None:
        """The full key to the marks, at the head of Appendix A."""
        widths = [TEXT_WIDTH / 2] * 2
        table = self.grid(widths, "The marks", margins=(70, 140, 70, 140))
        table.add_row()

        def found(p):
            self.text(p, "[n]", style="Cite Found")
            self.text(p, f" {FOUND}. ", bold=True, color=INK)
            self.text(p, "Code found these exact words in the cited section. It does not mean the step is right.")

        def review(p):
            self.text(p, "[", style="Cite Review")
            self.sign(p, "review", "Cite Review")
            p.runs[-1].font.color.rgb = _rgb("review-ink")
            self.text(p, "n]", style="Cite Review")
            self.text(p, f" {NEEDS_REVIEW}. ", bold=True, color=INK)
            self.text(p, "Not found as quoted, or a number in the part is not in the quote. The reason is given at "
                         "its number.")

        def dagger(p):
            self.text(p, f"[n{SIGNS['outdated']}]", style="Cite Found")
            self.text(p, " Older edition, proposed or repealed. ", bold=True, color=INK)
            self.text(p, "The current law may say something different: check it. Every source's status, such as not "
                         "confirmed or a synthetic example, is under its name.")

        def parts(p):
            for kind, words in (("none", NO_AUTHORITY), ("practice", PRACTICE), ("edited", EDITED)):
                self.sign(p, kind, PART_MARKS[kind][0])
                self.text(p, f" {words}. ", bold=True, color=INK)
            self.text(p, "After a part. Listed in Appendix B. They may be fine; staff decide.")

        for cell, fill in zip([c for row in table.rows for c in row.cells], (found, review, dagger, parts)):
            paragraph = cell.paragraphs[0]
            self.style(paragraph._p, "Key Text")
            fill(paragraph)
            _put(cell._tc.get_or_add_tcPr(), "w:shd", val="clear", color="auto", fill=WASH)
        self.fit(table, widths)

    def sources(self) -> None:
        self.paragraph("Appendix Heading", "Appendix A. Sources and quoted words")
        if not self.passages:
            self.paragraph(None, "This draft cites no sources.")
            return
        self.paragraph("Hint", "Every passage the procedure quotes, under its source, with the number it carries in "
                               "the text and the parts that cite it.")
        self.key()
        for group in self.source_groups():
            heading = self.paragraph("Source Heading")
            self.text(heading, group.name)
            if group.subtitle:
                self.text(heading, "  " + group.subtitle, font=SANS, bold=False, size=8.5, color=INK_3)
            self.source_status(group)
            # Under its source's name a passage is named by its own part: "Rule 2.1 (Purpose)", "¶ 3.11 (Objectivity)".
            labels = list(dict.fromkeys(p.label for p in group.passages))
            _, shared = authority_name(labels) if len(labels) > 1 else ("", 0)
            for passage in group.passages:
                self.passage_line(passage, group, shared)

    def source_status(self, group: SourceGroup) -> None:
        line = self.paragraph("Source Status")
        if group.status is None:
            self.text(line, "These sections could not be found in the library, so their quotes were not checked.")
            return
        name = "Found on the web, not in the reviewed library" if group.web_found else \
            STATUS_NAMES.get(group.status, group.status)
        if group.web_found and group.status in OUTDATED:
            name += f". {STATUS_NAMES[group.status]}"  # what its passages' dagger stands for
        self.text(line, f"{name}.", bold=group.unconfirmed, color=INK if group.unconfirmed else None)
        if group.note:
            self.text(line, " " + _sentence(group.note))
        origin = (site_name(group.url) or "Web page") if group.web_found else \
            came_from(group.status, group.origin, group.jurisdiction, group.url)
        self.text(line, " ")
        url = group.url.strip()
        if group.status != "synthetic" and _WEB_LINK.fullmatch(url) and len(url) < 2000:
            self.text(line, origin, style="Hyperlink", into=self.link(line, url=url))
        else:
            self.text(line, origin)
        self.text(line, f", retrieved {pretty_date(group.retrieved)}.")

    def passage_line(self, passage: Passage, group: SourceGroup, shared: int = 0) -> None:
        """A passage once: its number, its label, why it needs review if it does, its quoted words, and the parts
        citing it."""
        line = self.paragraph("Passage")
        self.bookmark(line, f"_tb_q_{passage.number}")
        dagger = self.dagger(passage.ref)
        self.text(line, "\t")
        if passage.found:
            self.text(line, f"{NBSP}{passage.number}{dagger}{NBSP}", style="Cite Found")
        else:
            self.text(line, NBSP, style="Cite Review")
            self.sign(line, "review", "Cite Review")
            line.runs[-1].font.color.rgb = _rgb("review-ink")
            self.text(line, f"{passage.number}{dagger}{NBSP}", style="Cite Review")
        self.text(line, "\t")
        cited, bracket, title = passage.label.partition(" (")
        label = ", ".join(cited.split(", ")[shared:]) + bracket + title if shared else passage.label
        self.text(line, label.rstrip(".") + ".", style="Passage Label")
        section = self.section(passage.ref)
        if section is not None and section.status != group.status:
            words = status_words(section.status, section.status_note, section.origin, section.retrieved)
            if words:
                self.text(line, f" {words}.", style="Quiet", italic=True, font=SANS, size=8.5)

        reasons: dict[str, list[str]] = {}
        for block, citation in passage.uses:
            if citation.check != "verified":
                spots = reasons.setdefault(self.reason(citation, block), [])
                if block.block_id not in spots:
                    spots.append(block.block_id)
        everywhere = len(reasons) == 1 and len(next(iter(reasons.values()))) == len(passage.blocks())
        for reason, spots in reasons.items():
            where = "" if everywhere else " in " + series([self.where.get(b, "the draft") for b in spots])
            self.text(line, f" {NEEDS_REVIEW}{where}: {reason}", style="Review Words")
        self.text(line, f" “{passage.quote}”")

        blocks = passage.blocks()
        blocks = [b for b in blocks if b.block_id not in self.listed] or blocks  # section 3 lists every source
        self.text(line, " ", style="Place")
        for position, block in enumerate(blocks):
            if position:
                self.text(line, "; ", style="Place")
            self.to_place(line, block.block_id, self.where[block.block_id].replace("Section ", "Sec. "),
                          style="Place")

    # Appendix B: parts without a quoted source

    def unsourced(self) -> None:
        self.paragraph("Appendix Heading", "Appendix B. Parts without a quoted source")
        listed: list[tuple[Block, int]] = []
        for section in self.draft.sections:
            for block in section.blocks:
                if self.no_source(block, section.number) or block.basis == "practice_lesson" or \
                        (block.edited_by_staff and not is_note(block)):
                    listed.append((block, section.number))
        if not listed:
            self.paragraph(None, "Every part rests on a quoted source, and staff have edited none.")
            return
        self.paragraph("Hint", "The parts of the procedure that no quoted passage stands behind, and the parts staff "
                               "changed. They may be right. Staff decide.")

        def where(block: Block):
            def fill(cell):
                self.to_place(cell.paragraphs[0], block.block_id, bold=True, color=INK)
            return fill

        def says(block: Block):
            def fill(cell):
                paragraph = cell.paragraphs[0]
                self.style(paragraph._p, "Table Serif")
                self.text(paragraph, _clip(block.text, 110), placeholders=True)
            return fill

        def rests(block: Block, number: int):
            def fill(cell):
                lines = []
                if self.no_source(block, number):
                    lines.append(("none", NO_AUTHORITY))
                if block.basis == "practice_lesson":
                    lines.append(("practice", practice_words(block) + ". Practice, not a legal citation"))
                if block.edited_by_staff:
                    review = [p for p, ok in self.cited(block) if not ok]
                    if not block.citations:
                        words = edited_words(block)
                    elif not review:
                        words = edited_words(block) + ". Its quotes still pass"
                    else:
                        words = (f"{edited_words(block)}. Its quotes were checked again; "
                                 f"{plural(len(review), 'passage')} {'needs' if len(review) == 1 else 'need'} review: "
                                 + ", ".join(f"▲{p.number}" for p in review))
                    lines.append(("edited", words))
                for position, (kind, words) in enumerate(lines):
                    paragraph = self.cell_line(cell, first=position == 0)
                    self.sign(paragraph, kind, PART_MARKS[kind][0])
                    self.text(paragraph, f" {words}.")
            return fill

        rows = [[where(b), says(b), rests(b, n)] for b, n in listed]
        self.table(["Where", "What it says", "What it rests on"], [3.1, 7.6, TEXT_WIDTH - 10.7], rows,
                   "Parts without a quoted source")
        counts = self.counts()
        said = [f"{NO_AUTHORITY}: {counts['none']}." if counts["none"] else "",
                f"{PRACTICE}: {counts['practice']}." if counts["practice"] else "",
                f"{EDITED}: {counts['edited']}." if counts["edited"] else ""]
        tally = self.paragraph("Hint", " ".join([f"Listed: {plural(len(listed), 'part')}."] + [s for s in said if s]))
        tally.paragraph_format.space_before = Pt(5)

    def build(self) -> bytes:
        _setup_styles(self.document)
        _font_table(self.document)
        _settings(self.document)
        self.frame()
        self.head()
        self.body()
        self.sources()
        self.unsourced()
        buffer = io.BytesIO()
        self.document.save(buffer)
        return buffer.getvalue()


def to_word(draft: Draft, store: SourceStore, finalized: str | None = None, *, made: date | None = None,
            usage: dict | None = None) -> bytes:
    """The draft as a .docx file, as bytes. `finalized` is when staff finalized it; `made` is the date the file
    says it was made (today when not given); `usage` is the run's usage (status.usage), from which a draft saved
    before it kept its models' names is named. The file never names where a model ran."""
    draft = Draft.model_validate(printable(draft.model_dump()))
    return _WordFile(draft, store, finalized, made or date.today(), usage).build()
