import io
import json
import re
import shutil
import subprocess
import zipfile
from datetime import date
from pathlib import Path

import pytest
from docx import Document
from lxml import etree

from checks.auto_flags import add_flags
from checks.citation_check import check_draft
from core.draft import TEMPLATE_SECTIONS, Block, Citation, Draft, Flag
from core.runs import ReadLog
from core.sources import Section, SourceRecord, open_store
from export.marks import FLAG_GROUPS
from export.word import (BANNER, COLOURS, PPR, RPR, SANS, SERIF, SYMBOLS, TBLPR, TCPR, number_passages, ranges,
                         to_word)
from tests.conftest import make_draft

FIXTURES = Path(__file__).parent / "fixtures"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
W14 = "{http://schemas.microsoft.com/office/word/2010/wordml}"
MADE = date(2026, 11, 27)
NEEDS_REVIEW = "Needs review"
APPENDIX_A = "Appendix A. Sources and quoted words"
APPENDIX_B = "Appendix B. Parts without a quoted source"
KEY = ("[n] found word for word, Appendix A · [▲n] needs review · † older edition, proposed or repealed: check the "
       "current law · ⊘ no authority identified · ◆ MDRS practice · ✎ edited by staff")
PASSAGE = re.compile(r"\t ?(▲?)(\d+)(†?) ?\t(.*)", re.S)
BRACKET = re.compile(r"\[(▲?[\d†–, ]+)\]")


@pytest.fixture(scope="module")
def store(tmp_path_factory):
    root = tmp_path_factory.mktemp("library")
    shutil.copytree(FIXTURES / "sections", root / "sections")
    return open_store(str(root))


@pytest.fixture(scope="module")
def sample():
    return Draft.model_validate(json.loads((FIXTURES / "draft-new-procedure.json").read_text(encoding="utf-8")))


def word(draft, store, finalized=None) -> bytes:
    return to_word(draft, store, finalized, made=MADE)


def open_docx(data: bytes) -> Document:
    return Document(io.BytesIO(data))


def plain(text: str) -> str:
    return text.replace("\xa0", " ").replace(" ", " ")


def lines(document) -> list[str]:
    return [plain(p.text) for p in document.paragraphs]


def styled(document, style: str) -> list[str]:
    return [plain(p.text) for p in document.paragraphs if p.style.name == style]


def body_lines(document) -> list[str]:
    """The procedure itself, from section 1 to the end of section 12."""
    text = lines(document)
    return text[text.index("1. Title and owner"):text.index(APPENDIX_A)]


def table_rows(table) -> list[list[str]]:
    return [[plain(c.text) for c in row.cells] for row in table.rows]


def table_after(document, heading: str):
    """The first table that follows the paragraph `heading`."""
    start = next(p for p in document.paragraphs if plain(p.text) == heading)._p
    for element in start.itersiblings():
        if element.tag == f"{W}tbl":
            return next(t for t in document.tables if t._tbl is element)
    raise AssertionError(f"no table after {heading}")


def items(document) -> list[list[str]]:
    """Section 12's table, without its header row."""
    return table_rows(table_after(document, "12. For staff review"))[1:]


def passages(document) -> dict[int, tuple[bool, bool, str]]:
    """Appendix A's passages by number: (needs review, dagger, the rest of the line)."""
    found = {}
    for line in styled(document, "Passage"):
        match = PASSAGE.fullmatch(line)
        assert match, line
        assert int(match.group(2)) not in found, f"passage {match.group(2)} is printed twice"
        found[int(match.group(2))] = (bool(match.group(1)), bool(match.group(3)), match.group(4))
    return found


def numbers_of(line: str) -> list[str]:
    """The numbers in a part's brackets, as printed: ["1†", "3–9", "▲27"]."""
    return [n for group in BRACKET.findall(line) for n in group.split(", ")]


def with_blocks(draft: Draft, number: int, blocks: list[Block]) -> Draft:
    return draft.model_copy(update={"sections": [
        s.model_copy(update={"blocks": blocks}) if s.number == number else s for s in draft.sections]})


def checked_sample(sample, store) -> Draft:
    log = ReadLog()
    for source in ("34-cfr-361", "crm-synthetic", "ms-admin-code-32-21", "ms-code-25-65"):
        for section_id, _ in store.list_source(source):
            log.add(f"{source}#{section_id}")
    checked, failed = check_draft(sample, store, log)
    assert failed == ["7.6"]
    return add_flags(checked, store, [])


def xml_of(data: bytes, part: str = "word/document.xml") -> bytes:
    return zipfile.ZipFile(io.BytesIO(data)).read(part)


# the shape of the file

def test_opens_with_twelve_top_level_headings_in_order(store, sample):
    document = open_docx(word(sample, store))
    assert styled(document, "Heading 1") == [f"{n}. {title}" for n, title in enumerate(TEMPLATE_SECTIONS, 1)]


def test_page_one_is_the_head_then_the_procedure(store, sample):
    document = open_docx(word(checked_sample(sample, store), store))
    names = [p.style.name for p in document.paragraphs]
    assert names[:5] == ["Status", "Title", "Document Facts", "Box Note", "Heading 1"]
    assert plain(document.paragraphs[4].text) == "1. Title and owner"
    assert "What the marks mean" not in lines(document) and "Before you rely on it" not in lines(document)


def test_headings_never_skip_a_level_and_the_appendices_and_sources_are_in_the_outline(store, sample):
    document = open_docx(word(checked_sample(sample, store), store))
    level = {"Heading 1": 1, "Appendix Heading": 1, "Heading 2": 2, "Source Heading": 2, "Heading 3": 3}
    order = [(level[p.style.name], plain(p.text)) for p in document.paragraphs if p.style.name in level]
    assert order[0] == (1, "1. Title and owner")
    assert [t for n, t in order if n == 1][-2:] == [APPENDIX_A, APPENDIX_B]
    for (before, _), (after, text) in zip(order, order[1:]):
        assert after <= before + 1, text
    for name, value in (("Appendix Heading", "0"), ("Source Heading", "1")):
        outline = document.styles[name].element.pPr.find(f"{W}outlineLvl")
        assert outline is not None and outline.get(f"{W}val") == value
    assert document.paragraphs[1].style.name == "Title"


def test_the_file_names_its_title_and_language_and_opens_in_current_word(store, sample):
    data = word(sample, store)
    document = open_docx(data)
    props = document.core_properties
    assert props.title == sample.title and props.language == "en-US" and props.author == "TraceBright"
    assert "python-docx" not in (props.comments + props.author + props.last_modified_by)
    assert props.created.year >= 2026
    lang = document.styles.element.find(f"{W}docDefaults").find(f".//{W}lang")
    assert lang.get(f"{W}val") == "en-US"
    settings = xml_of(data, "word/settings.xml").decode()
    assert 'w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"' in settings


def test_every_footer_is_the_key_to_the_marks_and_page_x_of_y(store, sample):
    document = open_docx(word(sample, store))
    section = document.sections[0]
    assert plain(section.header.paragraphs[0].text) == f"{sample.title}\tAdvisory draft"
    footer = section.footer.paragraphs[0]
    assert plain(footer.text) == f"{KEY}\tPage 1 of 1"
    codes = [t.text.strip() for t in footer._p.iter(f"{W}instrText")]
    assert codes == ["PAGE", "NUMPAGES"]
    assert section.different_first_page_header_footer
    assert plain(section.first_page_footer.paragraphs[0].text) == plain(footer.text)
    assert plain(section.first_page_header.paragraphs[0].text) == ""
    runs = {r.text: r.style.name for r in footer.runs}
    assert runs["[n]"] == "Cite Found" and runs["⊘"] == "Mark None" and runs["◆"] == "Mark Practice"


def test_no_empty_paragraphs_are_used_for_spacing(store, sample):
    for draft in (checked_sample(sample, store), make_draft(), make_draft(state="finalized")):
        document = open_docx(word(draft, store, "2026-11-27"))
        assert all(p.text.strip() for p in document.paragraphs)


# status

def test_a_draft_not_yet_finalized_says_so_at_the_top_and_on_every_later_page(store):
    document = open_docx(word(flagged(), store))
    text = lines(document)
    assert text[0] == (f"{BANNER}. TraceBright wrote this draft. Staff decide the 3 open items in section 12, then "
                       "finalize it before anyone relies on it.")
    assert BANNER == "Advisory draft · not yet finalized"
    assert document.sections[0].header.paragraphs[0].text.endswith("\tAdvisory draft")
    assert document.core_properties.content_status == "Advisory draft"
    assert not any("Finalized" in line for line in text)
    cells = [plain(c.text) for table in document.tables for row in table.rows for c in row.cells]
    assert "Approval" not in text and not any("Reviewed by" in c for c in cells)


def test_a_finalized_draft_says_when_and_what_was_still_open_and_has_the_sign_off(store):
    final = flagged().model_copy(update={"state": "finalized"})
    data = word(final, store, finalized="2026-11-27T15:04:00+00:00")
    document = open_docx(data)
    text = lines(document)
    assert text[0] == ("Finalized on Nov 27, 2026 by staff review · 3 items were still open. Still open: 1 missing "
                       "reference (step 7.2); 2 open questions (step 7.1 and the whole draft). They are listed in "
                       "section 12, For staff review.")
    assert document.sections[0].header.paragraphs[0].text.endswith("\tFinalized Nov 27, 2026")
    everything = zipfile.ZipFile(io.BytesIO(data))
    for part in everything.namelist():
        if part.endswith(".xml"):
            assert b"Advisory" not in everything.read(part), part
    assert document.core_properties.content_status == "Finalized by staff"
    assert "3 of 4 items are open. Staff finalized the draft with these items open." in text
    assert text.index("Approval") > text.index("12. For staff review") and text.index("Approval") < \
        text.index(APPENDIX_A)
    sign = table_after(document, "Approval")
    assert [plain(c.text) for c in sign.rows[0].cells] == ["Reviewed by\tDate", "", "Approved by\tDate"]
    assert "items still open, section 12" in plain(document.tables[0].rows[0].cells[3].text)


def test_a_finalized_draft_with_nothing_open_says_so(store):
    document = open_docx(word(make_draft(state="finalized"), store, finalized="2026-11-27"))
    text = lines(document)
    assert text[0] == ("Finalized on Nov 27, 2026 by staff review · no items were still open. Every item for staff "
                       "review has been resolved.")
    assert "Nothing is left to decide." in text and "Approval" in text


# the line of facts: type, mode, models, lessons, the day the file was made

def facts(data: bytes) -> str:
    return styled(open_docx(data), "Document Facts")[0]


def test_the_facts_are_one_line(store, sample):
    assert facts(word(sample, store)) == "New procedure · Model: Opus 4.6 · File made Nov 27, 2026"
    lessons = make_draft(procedure_kind="existing", lessons_applied=["l-1", "l-2"], model_names=["Haiku 5.5"])
    assert facts(word(lessons, store)) == ("Update of an existing procedure · Model: Haiku 5.5 · 2 lessons from "
                                           "earlier staff edits · File made Nov 27, 2026")
    assert facts(word(make_draft(model=None), store)) == "New procedure · Models not recorded · File made Nov 27, 2026"


OPUS_46, SONNET_46 = "us.anthropic.claude-opus-4-6-v1", "us.anthropic.claude-sonnet-4-6"
OPUS_45, SONNET_45 = "us.anthropic.claude-opus-4-5-20251101-v1:0", "us.anthropic.claude-sonnet-4-5-20250929-v1:0"
HAIKU_45 = "us.anthropic.claude-haiku-4-5-20251001-v1:0"
HAIKU_55, SONNET_55 = "anthropic/claude-haiku-5.5", "anthropic/claude-sonnet-5.5"


@pytest.mark.parametrize("models, model, shown", [
    ([], SONNET_46, "Model: Sonnet 4.6"),  # a draft from before every model was kept
    ([SONNET_46], SONNET_46, "Model: Sonnet 4.6"),
    ([OPUS_46, SONNET_46], SONNET_46, "Models: Sonnet 4.6, Opus 4.6"),  # the model that wrote it first
    ([OPUS_46, SONNET_46, OPUS_45], OPUS_45, "Models: Opus 4.5, Opus 4.6, Sonnet 4.6"),
    ([SONNET_45, HAIKU_45], None, "Models: Sonnet 4.5, Haiku 4.5"),
    (["some-new-model"], None, "Model: some-new-model"),
])
def test_a_draft_saved_before_the_names_were_kept_is_named_from_its_models(store, models, model, shown):
    assert f" · {shown} · " in facts(word(make_draft(models=models, model=model), store))


def usage_of(mode=None, **roles) -> dict:
    """A run's usage as the engine keeps it: for each role, the models that answered, with label and provider."""
    from core.settings import label_of, provider_of
    return {"mode": mode, "by_role": {role: {"models": {m: {"label": label_of(m), "provider": provider_of(m)}
                                                        for m in models}}
                                      for role, models in roles.items()}}


def test_the_head_gives_the_mode_and_the_models_and_no_provider_anywhere(store):
    draft = make_draft(model=SONNET_55, models=[SONNET_55, HAIKU_55], mode="expert", model_names=["Sonnet 5.5", "Haiku 5.5"])
    usage = usage_of("expert", lead=[SONNET_55], researcher=[HAIKU_55], writer=[SONNET_55], editor=[SONNET_55])
    data = to_word(draft, store, made=MADE, usage=usage)
    assert facts(data) == "New procedure · Expert · Models: Sonnet 5.5, Haiku 5.5 · File made Nov 27, 2026"
    for part in ("word/document.xml", "word/footer1.xml", "word/header1.xml", "docProps/core.xml"):
        xml = xml_of(data, part) if part in zipfile.ZipFile(io.BytesIO(data)).namelist() else b""
        for word_ in (b"OpenRouter", b"How this draft was made", b"Written by", b"Claude", b"AWS", b"Bedrock",
                      b"outside"):
            assert word_ not in xml, (part, word_)
    professional = make_draft(model=HAIKU_55, mode="professional", model_names=["Haiku 5.5"])
    assert " · Professional · Model: Haiku 5.5 · " in facts(to_word(professional, store, made=MADE))


@pytest.mark.parametrize("mode", [None, "quality", "balanced", "low_cost"])
def test_a_draft_made_before_the_two_modes_names_no_mode(store, mode):
    line = facts(to_word(make_draft(model=OPUS_45, mode=mode), store, made=MADE))
    assert line == "New procedure · Model: Opus 4.5 · File made Nov 27, 2026"


def test_an_older_draft_with_its_run_usage_is_named_by_role_the_writers_first(store):
    draft = make_draft(models=[SONNET_45, OPUS_45], model=OPUS_45)
    usage = usage_of("quality", lead=[OPUS_45], researcher=[SONNET_45], writer=[OPUS_45])
    assert "Models: Opus 4.5, Sonnet 4.5 ·" in facts(to_word(draft, store, made=MADE, usage=usage))
    cost = usage_of("low_cost", lead=[OPUS_45], researcher=[HAIKU_45], writer=[SONNET_45])
    assert "Models: Sonnet 4.5, Opus 4.5, Haiku 4.5 ·" in facts(to_word(draft, store, made=MADE, usage=cost))
    usage_kept_before_labels = {"mode": None, "by_role": {"lead": {"models": {OPUS_45: {"input": 10}}},
                                                          "writer": {"models": {HAIKU_45: {"input": 10}}}}}
    assert "Models: Haiku 4.5, Opus 4.5 ·" in facts(to_word(draft, store, made=MADE, usage=usage_kept_before_labels))


@pytest.mark.parametrize("usage", [None, {"mode": "quality"}, {"by_role": {"writer": {"models": {}}}}])
def test_without_a_record_by_role_the_models_the_draft_records_are_named(store, usage):
    draft = make_draft(models=[SONNET_45, OPUS_45], model=OPUS_45)
    assert "Models: Opus 4.5, Sonnet 4.5 ·" in facts(to_word(draft, store, made=MADE, usage=usage))


@pytest.mark.parametrize("usage", [None, {}, {"seconds": 120.5, "cost_usd": 1.2, "tokens": {"input": 10}},
                                   {"mode": None, "by_role": {}}, {"by_role": "not a table"}])
def test_drafts_without_the_new_details_come_out_exactly_as_before(store, sample, usage):
    before = xml_of(to_word(sample, store, made=MADE))
    assert xml_of(to_word(sample, store, made=MADE, usage=usage)) == before
    assert b"How this draft was made" not in before and b"OpenRouter" not in before


def test_models_take_their_short_names_from_the_settings():
    from core.settings import MODELS, short_name
    for choice in MODELS:
        assert short_name(choice.model_id) == choice.label.removeprefix("Claude ")
    names = {short_name(m) for m in (OPUS_46, SONNET_46, OPUS_45, SONNET_45, HAIKU_45)}
    assert names == {"Opus 4.6", "Sonnet 4.6", "Opus 4.5", "Sonnet 4.5", "Haiku 4.5"}
    assert short_name("us.anthropic.claude-sonnet-9-1-20990101-v1:0") == "Sonnet 9.1"


# the four numbers

def test_the_head_gives_four_numbers_and_what_the_brackets_mean(store, sample):
    checked = checked_sample(sample, store)
    document = open_docx(word(checked, store))
    box = document.tables[0]
    assert len(box.rows) == 1 and box._tbl.tblPr.find(f"{W}tblCaption").get(f"{W}val") == "Before you rely on it"
    cells = [plain(c.text) for c in box.rows[0].cells]
    count = len(number_passages(checked))
    open_items = sum(not f.resolved for f in checked.flags)
    none = sum(b.basis == "none_identified" for s in checked.sections if s.number > 1 for b in s.blocks)
    assert cells == [f"{count - 1}\n✓ quoted passages found word for word", "1\n▲ quoted passage needs review",
                     f"{none}\n⊘ parts with no authority identified", f"{open_items}\n⚑ items open for staff, section 12"]
    note = styled(document, "Box Note")[0]
    assert re.match(r"\d+ of the found passages come from sources not confirmed in force \(.*older edition.*\); "
                    r"each source's status is under its name in Appendix A\. A number marked † is from an older "
                    r"edition, proposed or repealed: check the current law\. ", note)
    assert "A number in brackets after a part points to the words it quotes, in Appendix A." in note
    assert note.endswith("Found means the words are in the source. It does not mean the step is right.")
    # the file's own words say found word for word, never verified (the draft's text and quotes are left as written)
    own = ("Status", "Document Facts", "Box Note", "Hint", "Source Status", "Appendix Heading", "Key Text")
    words = [plain(p.text) for p in document.paragraphs if p.style.name in own]
    words += [plain(c.text) for table in document.tables for row in table.rows[:1] for c in row.cells]
    assert words and not [w for w in words if "erif" in w]


def test_practice_and_edits_are_counted_under_the_numbers(store):
    base = make_draft()
    lesson = Block(block_id="7.2", kind="step", actor="Program Auditor", text="Draw six files.",
                   basis="practice_lesson", lesson_id="l-1", lesson_date="2026-11-20")
    edited = base.blocks()[0].model_copy(update={"edited_by_staff": True})
    note = styled(open_docx(word(with_blocks(base, 7, [edited, lesson]), store)), "Box Note")[0]
    assert note.endswith("1 part follows MDRS practice and 1 was edited by staff; Appendix B lists them.")


# the numbers in the text

def test_each_quoted_passage_has_one_number_in_order_of_first_use(store, sample):
    checked = checked_sample(sample, store)
    numbered = number_passages(checked)
    order = []
    for block in checked.blocks():
        for citation in block.citations:
            key = (citation.section_ref, " ".join(citation.quote.split()))
            if key not in order:
                order.append(key)
    assert [(p.ref, p.quote) for p in numbered] == order
    assert [p.number for p in numbered] == list(range(1, len(order) + 1))
    printed = passages(open_docx(word(checked, store)))
    assert sorted(printed) == [p.number for p in numbered]  # each passage printed once


def test_the_same_passage_cited_again_keeps_its_number(store):
    base = make_draft()
    first = base.blocks()[0]
    again = first.model_copy(update={"block_id": "7.2", "text": "Check the record again."})
    twice = first.model_copy(update={"block_id": "7.3", "text": "Check it a third time.",
                                     "citations": [*first.citations, first.citations[0].model_copy(
                                         update={"label": "34 CFR 361.47(a)"})]})
    document = open_docx(word(with_blocks(base, 7, [first, again, twice]), store))
    steps = styled(document, "Step")
    assert [numbers_of(s) for s in steps] == [["1"], ["1"], ["1"]]
    found = passages(document)
    assert list(found) == [1] and found[1][2].endswith("Step 7.1; Step 7.2; Step 7.3")


def test_numbers_run_as_ranges_and_a_dagger_marks_an_older_edition_proposed_or_repealed(store, sample):
    assert ranges([(1, ""), (2, ""), (3, ""), (5, "†"), (6, "†"), (8, "")]) == [(1, 3, ""), (5, 5, "†"),
                                                                                  (6, 6, "†"), (8, 8, "")]
    assert ranges([(4, "†"), (5, "†"), (6, "†"), (7, "")]) == [(4, 6, "†"), (7, 7, "")]
    # a range is broken at a marked number
    assert ranges([(n, "†" if n == 7 else "") for n in range(4, 13)]) == [(4, 6, ""), (7, 7, "†"), (8, 12, "")]
    document = open_docx(word(checked_sample(sample, store), store))
    authority = styled(document, "List Bullet")
    assert authority[0].endswith(" [1†, 2†]")  # Mississippi Code, the 2013 edition
    assert authority[1].endswith(" [3–9]")  # seven 34 CFR passages in a row, in force
    manual = next(line for line in authority if line.startswith("Program Evaluation OVR/OVRB Case Review Manual"))
    assert numbers_of(manual) == ["11–23"]  # the synthetic manual: a plain number, its status in Appendix A
    assert not [line for line in lines(document) if "°" in line]


def test_section_3_names_each_source_once_and_gives_each_section_cited_its_own_line_and_number(store, sample):
    """Section 3 as code builds it (agents/authority.py): on paper no run of citations joined by semicolons."""
    from agents.authority import with_authority
    checked = checked_sample(sample, store)
    checked = checked.model_copy(update={"flags": [f for f in checked.flags if not (f.block_id or "").startswith("3.")]})
    checked = with_authority(checked, store)
    document = open_docx(word(checked, store))
    body = body_lines(document)
    section = body[body.index("3. Authority") + 1:body.index("4. Roles and responsibilities")]
    assert section and not [line for line in section if "; " in line and line.count(" CFR ") > 1]
    items = styled(document, "Authority Item")
    cfr = [line for line in items if line.startswith("34 CFR 361.")]
    assert len(cfr) >= 5 and all(len(numbers_of(line)) == 1 for line in cfr)  # one section, one line, its number
    assert any(line.startswith("CRM-1.1  File documentation") for line in items)  # the section, then its title
    heads = styled(document, "Authority Source")
    assert len([h for h in heads if h.startswith("34 CFR 361")]) == 1  # the source is named once
    cited = {c.label for b in checked.sections[2].blocks for c in b.citations}
    assert len(items) + len([h for h in heads if numbers_of(h)]) == len(cited)  # every section cited is listed
    # a place in section 3 is named by its source, since the list has no numbered items on paper
    assert not [line for line in lines(document) if "Section 3, item" in line or "Sec. 3, item" in line]


def test_a_range_with_one_older_edition_breaks_at_its_number_and_needs_review_shows_both_marks(store):
    """34 CFR is in force, the Mississippi Code an older edition, the case review manual a synthetic example."""
    def cite(ref: str, quote: str, check: str = "verified") -> Citation:
        return Citation(section_ref=ref, quote=quote, label=ref.split("#")[1], check=check,
                        reason=None if check == "verified" else "quote_not_found")
    refs = ["34-cfr-361#361.12", "34-cfr-361#361.41", "34-cfr-361#361.42", "ms-code-25-65#25-65-3",
            "34-cfr-361#361.43", "34-cfr-361#361.45", "crm-synthetic#CRM-1.1"]
    citations = [cite(ref, f"the quoted words of passage {n}") for n, ref in enumerate(refs, 1)]
    citations.append(cite("ms-code-25-65#25-65-9", "words that are not in the older edition", "not_verified"))
    step = make_draft().blocks()[0].model_copy(update={"citations": citations})
    document = open_docx(word(with_blocks(make_draft(), 7, [step]), store))
    line = styled(document, "Step")[0]
    assert numbers_of(line) == ["1–3", "4†", "5–7", "▲8†"]
    assert line.endswith(" [1–3, 4†, 5–7] [▲8†]")
    printed = passages(document)
    assert [n for n, (_, dagger, _) in printed.items() if dagger] == [4, 8]
    assert printed[8][0] and not printed[7][1]  # needs review keeps its triangle; the synthetic example is plain


def test_a_part_with_twenty_citations_reads_as_a_short_bracket(store):
    draft = long_draft(store, citations=40, big=20)
    document = open_docx(word(draft, store))
    first = next(s for s in styled(document, "Step") if s.startswith("7.1\t"))
    assert first.startswith("7.1\tCheck every source listed. [") and len(numbers_of(first)) < 20


def test_each_number_links_to_its_passage_in_appendix_a(store, sample):
    data = word(checked_sample(sample, store), store)
    xml = etree.fromstring(xml_of(data))
    marks = {b.get(f"{W}name") for b in xml.iter(f"{W}bookmarkStart")}
    linked = [h.get(f"{W}anchor") for h in xml.iter(f"{W}hyperlink") if (h.get(f"{W}anchor") or "").startswith("_tb_q_")]
    assert linked and set(linked) <= marks
    count = len(number_passages(checked_sample(sample, store)))
    assert {f"_tb_q_{n}" for n in range(1, count + 1)} <= marks


def test_found_numbers_are_plain_and_needs_review_is_red_with_a_triangle(store, sample):
    document = open_docx(word(checked_sample(sample, store), store))
    step = next(p for p in document.paragraphs if p.text.startswith("7.6\t"))
    shown = numbers_of(plain(step.text))
    assert shown[-1] == "▲27" and not any("▲" in n for n in shown[:-1])
    runs = [r for link in step._p.iter(f"{W}hyperlink") for r in link.iter(f"{W}r")]
    styles = {r.find(f"{W}rPr/{W}rStyle").get(f"{W}val") for r in runs}
    assert styles == {"CiteFound", "CiteReview"}
    triangle = next(r for r in runs if "".join(t.text for t in r.iter(f"{W}t")) == "▲")
    assert triangle.find(f"{W}rPr/{W}rFonts").get(f"{W}hAnsi") == SYMBOLS
    assert triangle.find(f"{W}rPr/{W}color").get(f"{W}val") == COLOURS["review-ink"]


def test_the_colours_live_in_one_place_and_mean_one_thing(store, sample):
    # the owner's values: red for needs review, teal for MDRS practice, no green. On paper a number has no fill
    # behind it (the owner, 29 November: the yellow boxes read as marker pen); the page keeps yellow for found.
    assert COLOURS["found-tint"] == "F8D878" and COLOURS["found-ink"] == COLOURS["ink"] == "15213B"
    assert COLOURS["review-tint"] == "F7DDDA" and COLOURS["review-ink"] == "B3261E"
    assert COLOURS["practice"] == "0B6B64" and COLOURS["edited"] == "5533B5"
    data = word(checked_sample(sample, store), store)
    styles = etree.fromstring(xml_of(data, "word/styles.xml"))

    def shaded(colour):
        return sorted(s.find(f"{W}name").get(f"{W}val") for s in styles.iter(f"{W}style")
                      if any(shd.get(f"{W}fill") == colour for shd in s.iter(f"{W}shd")))
    assert shaded(COLOURS["found-tint"]) == [] and shaded(COLOURS["review-tint"]) == []
    cite = {s.find(f"{W}name").get(f"{W}val"): s for s in styles.iter(f"{W}style")}
    assert cite["Cite Review"].find(f"{W}rPr/{W}color").get(f"{W}val") == COLOURS["review-ink"]
    assert cite["Cite Found"].find(f"{W}rPr/{W}color").get(f"{W}val") == COLOURS["ink-3"]
    for part in ("word/document.xml", "word/styles.xml", "word/footer1.xml"):
        xml = xml_of(data, part)
        assert COLOURS["found-tint"].encode() not in xml or part == "word/styles.xml"
        for old in (b"B4E3C4", b"176B41", b"DDF3E4", b"1F7A44", b"7A5A00", b"2B5C8A", b"FFD43B", b"w:highlight"):
            assert old not in xml, (part, old)  # no green, no ochre, no lamp, no highlighting


# marks after a part

def test_parts_without_a_source_carry_the_mark_but_never_in_section_one(store, sample):
    text = lines(open_docx(word(sample, store)))
    step = next(line for line in text if line.startswith("7.1\t"))
    assert step.endswith(" ⊘") and "No authority identified" not in step
    roles = text[text.index("4. Roles and responsibilities") + 1]
    assert roles.endswith(" ⊘")
    owner = text[text.index("1. Title and owner") + 1]
    assert "⊘" not in owner  # the page expects none in section 1
    assert not any(line.startswith("Authority:") for line in text)


def test_marks_are_shapes_in_the_symbol_font_with_their_colour(store):
    base = make_draft()
    lesson = Block(block_id="7.2", kind="step", actor="Program Auditor", text="Draw six files.",
                   basis="practice_lesson", lesson_id="l-1", lesson_date="2026-11-20")
    edited = Block(block_id="7.p1", kind="paragraph", text="Staff wrote this.", basis="none_identified",
                   edited_by_staff=True)
    document = open_docx(word(with_blocks(base, 7, [base.blocks()[0], lesson, edited]), store))
    text = lines(document)
    assert "7.2\tDraw six files. ◆" in text and "Staff wrote this. ⊘ ✎" in text
    colours = {"Mark None": "ink-3", "Mark Practice": "practice", "Mark Edited": "edited", "Mark Found": "found-ink",
               "Mark Review": "review-ink"}
    for name, colour in colours.items():
        rpr = document.styles[name].element.rPr
        assert rpr.find(f"{W}color").get(f"{W}val") == COLOURS[colour]
        assert rpr.find(f"{W}rFonts").get(f"{W}hAnsi") == SYMBOLS
    shapes = [r for p in document.paragraphs for r in p.runs if r.text in ("⊘", "◆", "✎")]
    assert shapes and all(r._r.rPr.find(f"{W}rFonts").get(f"{W}hAnsi") == SYMBOLS for r in shapes)


def test_a_staff_note_reads_as_a_note_with_no_mark(store):
    note = Block(block_id="7.p9", kind="paragraph", heading="Staff note", text="Ask for the key.",
                 basis="none_identified", edited_by_staff=True)
    document = open_docx(word(with_blocks(make_draft(), 7, [*make_draft().sections[6].blocks, note]), store))
    assert "Staff note: Ask for the key." in styled(document, "Staff Note")
    assert "Staff note" not in styled(document, "Heading 2")
    assert not any("Ask for the key" in line for line in lines(document)[lines(document).index(APPENDIX_B):])


def test_steps_are_numbered_as_the_page_numbers_them(store):
    base = make_draft()
    first = base.blocks()[0]
    added = Block(block_id="7.new-1", kind="step", actor="Program Auditor", text="Added by staff.",
                  basis="none_identified", edited_by_staff=True)
    last = first.model_copy(update={"block_id": "7.9", "text": "The last step."})
    draft = with_blocks(base, 7, [first, added, last]).model_copy(update={"flags": [
        Flag(flag_id="flag-1", type="missing_reference", block_id="7.new-1", text="No authority.", raised_by="code")]})
    document = open_docx(word(draft, store))
    text = lines(document)
    assert "7.2\tAdded by staff. ⊘ ✎" in text
    assert any(line.startswith("7.3\tThe last step.") for line in text)
    assert items(document)[1][:2] == ["1", "Step 7.2"]


def test_a_steps_heading_comes_before_the_steps_of_a_section_with_headed_parts(store):
    base = make_draft()
    headed = Block(block_id="7.p1", kind="paragraph", heading="Sample", text="Ten files.", basis="none_identified")
    document = open_docx(word(with_blocks(base, 7, [headed, base.blocks()[0]]), store))
    assert styled(document, "Heading 2") == ["Sample", "Steps"]
    assert styled(open_docx(word(base, store)), "Heading 2") == []


def test_blanks_are_set_as_the_page_sets_them_and_never_in_a_mark_colour(store, sample):
    document = open_docx(word(sample, store))
    start = next(i for i, p in enumerate(document.paragraphs) if p.text == "1. Title and owner")
    runs = [r for p in document.paragraphs[start:] for r in p.runs if r.text.startswith("[") and r.text.endswith("]")
            and r.style.name == "Blank"]
    assert runs and all(r.font.highlight_color is None for r in runs)
    blank = document.styles["Blank"]
    assert blank.font.italic and blank.element.rPr.find(f"{W}u").get(f"{W}val") == "dotted"
    assert blank.element.rPr.find(f"{W}shd") is None
    quoted = [r for p in document.paragraphs if p.style.name == "Passage" for r in p.runs]
    assert quoted and all(r.style.name != "Blank" for r in quoted)


def test_georgia_carries_the_document_and_segoe_ui_the_tool(store, sample):
    data = word(sample, store)
    document = open_docx(data)

    def font(name):
        style = document.styles[name]
        fonts = style.element.rPr.find(f"{W}rFonts") if style.element.rPr is not None else None
        if fonts is not None:
            return fonts.get(f"{W}ascii")
        if style.base_style is None:  # the document default
            return document.styles.element.find(f"{W}docDefaults").find(f".//{W}rFonts").get(f"{W}ascii")
        return font(style.base_style.name)

    for name in ("Normal", "Title", "Passage", "Step", "Staff Note", "Source Heading", "Table Serif"):
        assert font(name) == SERIF, name
    for name in ("Heading 1", "Heading 2", "Appendix Heading", "Status", "Document Facts", "Box Number",
                 "Box Note", "Source Status", "Table Text", "Table Heading", "Header", "Footer", "Hint", "Label",
                 "Cite Found", "Cite Review", "Passage Label", "Review Words", "Key Text"):
        assert font(name) == SANS, name
    assert document.styles["Title"].font.color.rgb == document.styles["Heading 1"].font.color.rgb
    assert str(document.styles["Heading 1"].font.color.rgb) == "15213B"
    table = etree.fromstring(xml_of(data, "word/fontTable.xml"))
    alternates = {f.get(f"{W}name"): f.find(f"{W}altName").get(f"{W}val") for f in table
                  if f.find(f"{W}altName") is not None}
    assert alternates[SANS] == "Arial" and alternates[SERIF] == "Times New Roman"


def test_counts_use_tabular_figures(store):
    document = open_docx(word(make_draft(), store))
    for name in ("Table Text", "Document Facts", "Box Number", "Footer", "Number", "Cite Found", "Cite Review"):
        spacing = document.styles[name].element.rPr.find(f"{W14}numSpacing")
        assert spacing is not None and spacing.get(f"{W14}val") == "tabular", name


def test_the_status_band_is_ink_on_wash_not_a_warning(store):
    for draft, when in ((make_draft(), None), (make_draft(state="finalized"), "2026-11-27")):
        document = open_docx(word(draft, store, when))
        assert document.paragraphs[0].style.name == "Status"
        band = document.styles["Status"].element.pPr
        assert band.find(f"{W}shd").get(f"{W}fill") == COLOURS["wash"]
        rule = band.find(f"{W}pBdr").find(f"{W}left")
        assert rule.get(f"{W}color") == COLOURS["ink"] and int(rule.get(f"{W}sz")) >= 24


def test_a_found_draft_has_no_review_mark_in_the_body(store):
    document = open_docx(word(make_draft(), store))
    assert not any("▲" in line or NEEDS_REVIEW in line for line in body_lines(document)[:-1])


# section 12, For staff review

def test_items_for_review_are_one_table_check_first_then_the_rest(store, sample):
    checked = checked_sample(sample, store)
    document = open_docx(word(checked, store))
    text = lines(document)
    start = text.index("12. For staff review")
    opened = sum(not f.resolved for f in checked.flags)
    assert text[start + 1].startswith(f"{opened} of {len(checked.flags)} items are open. Start at the top")
    assert styled(document, "Heading 2")[-1] != "Citations that need review (1)"
    table = table_after(document, "12. For staff review")
    rows = table_rows(table)
    assert rows[0] == ["No.", "Where", "What to decide", "Staff decision"]
    assert rows[1] == ["Check first: these decide whether a step can be relied on"] * 4  # one cell across
    assert rows[2][:2] == ["1", "Step 7.6"] and rows[2][2].startswith("Citation needs review. ")
    then = next(i for i, row in enumerate(rows) if row[0] == "Then")
    first = {g.type for g in FLAG_GROUPS if g.first}
    assert then - 2 == sum(f.type in first for f in checked.flags)
    named = [row[2].split(". ")[0] for row in rows[2:] if row[0].isdigit()]
    titles = [g.one[:1].upper() + g.one[1:] for g in FLAG_GROUPS]
    assert named == sorted(named, key=titles.index)
    assert [row[0] for row in rows[2:] if row[0].isdigit()] == [str(n) for n in range(1, opened + 1)]
    header = table.rows[0]._tr.find(f"{W}trPr/{W}tblHeader")
    assert header is not None
    assert len([t for t in document.tables if t._tbl.tblPr.find(f"{W}tblCaption").get(f"{W}val")
                == "Items for staff review"]) == 1


def test_each_item_points_to_where_it_is(store, sample):
    rows = items(open_docx(word(sample, store)))
    missing = [row for row in rows if row[2].startswith("Missing reference. ")]
    assert [row[1] for row in missing] == ["Step 7.1", "Step 7.2", "Step 7.3", "Step 7.11", "Section 8",
                                           "Section 3, item 5"]
    assert missing[0][2].startswith("Missing reference. No authority found for sample parameters; confirm none is "
                                    "required.")
    assert missing[0][2].endswith("\nRaised while writing")
    assert missing[0][3] == ""  # for the staff decision, on paper
    questions = [row for row in rows if row[2].startswith("Open question. ")]
    assert len(questions) == 9 and all(row[1] == "Whole draft" for row in questions)


def test_item_where_links_to_the_part(store, sample):
    xml = etree.fromstring(xml_of(word(sample, store)))
    names = {b.get(f"{W}name") for b in xml.iter(f"{W}bookmarkStart")}
    anchors = [h.get(f"{W}anchor") for h in xml.iter(f"{W}hyperlink") if h.get(f"{W}anchor")]
    assert any(a.startswith("_tb_part_") for a in anchors) and set(anchors) <= names


def test_resolved_items_are_kept_with_the_staff_note(store, sample):
    flags = [f.model_copy(update={"resolved": True, "resolution_note": "Agreed on 2026-12-01."})
             if f.flag_id == "flag-1" else f for f in sample.flags]
    rows = items(open_docx(word(sample.model_copy(update={"flags": flags}), store)))
    group = next(i for i, row in enumerate(rows) if row[0].startswith("Resolved"))
    assert rows[group + 1][1] == "Step 7.1" and rows[group + 1][3] == "Agreed on December 1, 2026."
    assert sum(row[2].startswith("Missing reference. ") for row in rows[:group]) == 5


def test_no_open_items_says_nothing_is_left_to_decide_and_draws_no_table(store):
    document = open_docx(word(make_draft(), store))
    text = lines(document)
    assert text[text.index("12. For staff review") + 1] == "Nothing is left to decide."
    assert not [t for t in document.tables if t._tbl.tblPr.find(f"{W}tblCaption").get(f"{W}val")
                == "Items for staff review"]


def test_a_section_with_no_text_says_so(store):
    text = lines(open_docx(word(make_draft(), store)))
    assert text[text.index("2. Purpose and scope") + 1] == "No text was drafted for this section."


def test_item_text_is_written_for_people(store):
    base = make_draft()
    other = Block(block_id="5.p1", kind="paragraph", text="Works apart.", basis="none_identified")
    draft = with_blocks(base, 5, [other]).model_copy(update={"flags": [
        Flag(flag_id="flag-1", type="outdated_reference", block_id="7.1", raised_by="code",
             text="X comes from an old edition. Cited in blocks 7.1 and 5.p1. Check it."),
        Flag(flag_id="flag-2", type="open_question", raised_by="writer",
             text="Is the start date 2027-01-04 (finding f-12)? Who can answer: the Director."),
    ]})
    rows = items(open_docx(word(draft, store)))
    assert rows[1][2].startswith("Outdated reference. X comes from an old edition. Cited in step 7.1 and section 5. "
                                 "Check it.")
    assert rows[3][2].startswith("Open question. Is the start date January 4, 2027? Who can answer: the Director.")


def test_failure_codes_never_reach_the_document(store, sample):
    checked, _ = check_draft(sample, store, ReadLog())
    xml = xml_of(word(add_flags(checked, store, ["records"]), store)).decode()
    assert "not_read_this_run" not in xml and "quote_not_found" not in xml and "number_not_in_quote" not in xml
    assert "without being read during this run" in xml
    assert "TraceBright found little on records" in xml


# Appendix A, sources and quoted words

def test_appendix_a_holds_every_passage_once_word_for_word_with_the_parts_citing_it(store, sample):
    checked = checked_sample(sample, store)
    document = open_docx(word(checked, store))
    printed = passages(document)
    for passage in number_passages(checked):
        review, _, rest = printed[passage.number]
        assert f"“{passage.quote}”" in rest
        assert review == (not passage.found)
        parts = passage.label.rstrip(".").split(", ")  # under its source a passage is named by its own part
        assert any(rest.startswith(", ".join(parts[k:]) + ".") for k in range(len(parts)))
    text = lines(document)
    assert text.index(APPENDIX_A) < text.index(APPENDIX_B)
    key = table_after(document, APPENDIX_A)
    assert "Found word for word." in plain(key.rows[0].cells[0].text) and "Listed in Appendix B." in \
        plain(key.rows[1].cells[1].text)


def test_a_passage_that_needs_review_says_why_in_appendix_a(store, sample):
    printed = passages(open_docx(word(checked_sample(sample, store), store)))
    review, _, rest = printed[27]
    assert review and rest.startswith("34 CFR 361.45(d)(5). Needs review: The quoted words were not found in this "
                                      "section. Check the source before relying on this step. “")
    assert rest.endswith("” Step 7.6")


def test_a_number_the_quote_lacks_is_named_only_where_it_is_missing(store):
    base = make_draft()
    found = base.blocks()[0]
    failed = found.citations[0].model_copy(update={"check": "not_verified", "reason": "number_not_in_quote"})
    step = found.model_copy(update={"block_id": "7.2", "text": "Confirm the record within 45 days.",
                                    "citations": [failed]})
    document = open_docx(word(with_blocks(base, 7, [found, step]), store))
    assert [numbers_of(s) for s in styled(document, "Step")] == [["1"], ["▲1"]]
    review, _, rest = passages(document)[1]
    from core.errors import message_for
    reason = re.sub(r'"([^"]*)"', r"“\1”", message_for("number_not_in_quote", number="45"))
    assert review and f"Needs review in Step 7.2: {reason}" in rest
    assert plain(styled(document, "Box Note")[0])  # the head still reads
    assert [plain(c.text) for c in document.tables[0].rows[0].cells][1].startswith("1\n")


def test_sources_are_grouped_once_with_their_status_and_where_their_text_came_from(store, sample, tmp_path):
    shutil.copytree(FIXTURES / "sections", tmp_path / "sections")
    described = open_store(str(tmp_path))
    described.put_source(SourceRecord(
        source_id="34-cfr-361", title="34 CFR Part 361, The State Vocational Rehabilitation Services Program",
        url="https://www.ecfr.gov/current/title-34/part-361", retrieved="2026-11-26", status="in_force",
        status_note="current as of the version date", kind="law", jurisdiction="federal"))
    described.put_source(SourceRecord(
        source_id="ms-code-25-65", title="Mississippi Code of 1972 Annotated, Title 25, Chapter 65",
        url="https://law.resource.org/pub/us/code/ms/ms.xml.2013/title-25.xml", retrieved="2026-11-26",
        status="old_edition", status_note="2013 edition of the Mississippi Code; later amendments are not reflected",
        kind="law", jurisdiction="mississippi"))
    document = open_docx(word(sample, described))
    heads = styled(document, "Source Heading")
    assert heads[0] == "34 CFR Part 361  The State Vocational Rehabilitation Services Program"
    assert heads.count("34 CFR Part 361  The State Vocational Rehabilitation Services Program") == 1
    assert "Mississippi Code of 1972 Annotated, Title 25, Chapter 65" in heads
    statuses = styled(document, "Source Status")
    assert statuses[0] == "In force. Current as of the version date. eCFR, retrieved Nov 26, 2026."
    old = statuses[heads.index("Mississippi Code of 1972 Annotated, Title 25, Chapter 65")]
    assert old == ("Older edition. 2013 edition of the Mississippi Code; later amendments are not reflected. "
                   "Public.Resource.Org, retrieved Nov 26, 2026.")
    # a source the library keeps no record of is named by what its sections' citations share
    assert heads.count("Program Evaluation OVR/OVRB Case Review Manual") == 1
    assert statuses[heads.index("Program Evaluation OVR/OVRB Case Review Manual")] == \
        "Synthetic example. Made for the prototype, retrieved Nov 26, 2026."
    order = [h.split("  ")[0] for h in heads]
    assert order == ["34 CFR Part 361", "Miss. Admin. Code, Title 32, Part 21, Rule 1.1.4",
                     "Mississippi Code of 1972 Annotated, Title 25, Chapter 65",
                     "Program Evaluation OVR/OVRB Case Review Manual"]  # federal, then Mississippi, then the rest
    assert len(styled(document, "Passage")) == len(number_passages(sample))
    # a passage from an older edition carries the dagger in the text and in the appendix; one from a synthetic
    # example or a source in force is a plain number
    printed = passages(document)
    assert printed[1][1] and not printed[3][1] and not printed[11][1]


def test_sections_whose_source_has_no_record_are_still_one_source(store, sample):
    heads = styled(open_docx(word(sample, store)), "Source Heading")
    assert heads == ["34 CFR 361", "Miss. Admin. Code, Title 32, Part 21, Rule 1.1.4  Case File Documentation",
                     "Mississippi Code § 25-65", "Program Evaluation OVR/OVRB Case Review Manual"]
    passages_ = passages(open_docx(word(sample, store)))
    assert passages_[3][2].startswith("34 CFR 361.12. ")  # each passage keeps its own citation


def test_a_section_found_on_the_web_is_its_own_source(store, tmp_path):
    shutil.copytree(FIXTURES / "sections", tmp_path / "sections")
    run_store = open_store(str(tmp_path))
    page = Section(source_id="capture-2026-11-28", section_id="rsa-911", citation="RSA-911 page",
                   heading="Case Service Report", text="The dates reported must agree with the record of services.",
                   kind="guidance", jurisdiction="federal", status="unknown", url="https://rsa.ed.gov/",
                   retrieved="2026-11-28", origin="web_found")
    run_store.put(page)
    base = make_draft()
    cited = Citation(section_ref=page.ref, quote="must agree with the record of services", label="RSA-911 page",
                     check="verified")
    proposal = Section(source_id="capture-2026-11-28", section_id="fr-doc", citation="FR Doc. 2026-1",
                       heading="Proposed rule", text="Each record must show the date of the decision.",
                       kind="rule", jurisdiction="federal", status="proposed", url="https://www.federalregister.gov/",
                       retrieved="2026-11-28", origin="web_found")
    run_store.put(proposal)
    proposed = Citation(section_ref=proposal.ref, quote="must show the date of the decision", label="FR Doc. 2026-1",
                        check="verified")
    step = base.blocks()[0].model_copy(update={"citations": [cited, proposed]})
    document = open_docx(word(with_blocks(base, 7, [step]), run_store))
    assert styled(document, "Source Heading") == ["FR Doc. 2026-1  Proposed rule", "RSA-911 page  Case Service Report"]
    assert styled(document, "Source Status") == [
        "Found on the web, not in the reviewed library. Proposed, not in force. Federal Register, retrieved Nov 28, "
        "2026.", "Found on the web, not in the reviewed library. rsa.ed.gov, retrieved Nov 28, 2026."]
    # found on the web is a plain number; a proposed text found on the web still carries the dagger
    assert numbers_of(styled(document, "Step")[0]) == ["1", "2†"]


def test_a_citation_to_a_section_not_in_the_library_still_exports(store):
    draft = make_draft()
    ghost = Citation(section_ref="nowhere#1", quote="a quote that is long enough", label="Ghost 1",
                     check="not_verified", reason="section_not_found")
    draft = with_blocks(draft, 7, [draft.blocks()[0].model_copy(update={"citations": [ghost]})])
    document = open_docx(word(draft, store))
    assert styled(document, "Source Heading") == ["Not in the TraceBright library"]
    review, degree, rest = passages(document)[1]
    assert review and not degree
    assert rest == ("Ghost 1. Needs review: This section is not in the TraceBright library. “a quote that is long "
                    "enough” Step 7.1")
    assert numbers_of(styled(document, "Step")[0]) == ["▲1"]


def test_a_draft_without_citations_says_so_and_still_has_both_appendices(store):
    draft = make_draft()
    plain_step = Block(block_id="7.1", kind="step", actor="Program Auditor", text="Do it.", basis="none_identified")
    document = open_docx(word(with_blocks(draft, 7, [plain_step]), store))
    text = lines(document)
    assert text[text.index(APPENDIX_A) + 1] == "This draft cites no sources."
    assert APPENDIX_B in text and not styled(document, "Passage")
    assert styled(document, "Box Note") == ["This draft quotes no sources."]
    assert [plain(c.text).split("\n")[0] for c in document.tables[0].rows[0].cells] == ["0", "0", "1", "0"]


# Appendix B, parts without a quoted source

def test_appendix_b_lists_parts_with_no_authority_practice_or_a_staff_edit(store):
    base = make_draft()
    found = base.blocks()[0]
    lesson = Block(block_id="7.2", kind="step", actor="Program Auditor", text="Draw six files.",
                   basis="practice_lesson", lesson_id="l-1", lesson_date="2026-11-20")
    edited = found.model_copy(update={"block_id": "7.3", "edited_by_staff": True})
    failed = found.citations[0].model_copy(update={"check": "not_verified", "reason": "number_not_in_quote"})
    broken = found.model_copy(update={"block_id": "7.4", "text": "Confirm within 45 days.", "citations": [failed],
                                      "edited_by_staff": True})
    none = Block(block_id="7.p1", kind="paragraph", text="Untouched [to be set] text.", basis="none_identified")
    front = Block(block_id="1.p1", kind="paragraph", text="Owner: the Director.", basis="none_identified")
    draft = with_blocks(with_blocks(base, 7, [found, lesson, edited, broken, none]), 1, [front])
    document = open_docx(word(draft, store))
    rows = table_rows(table_after(document, APPENDIX_B))
    assert rows[0] == ["Where", "What it says", "What it rests on"]
    assert rows[1:] == [
        ["Step 7.2", "Draw six files.", "◆ MDRS practice, from a staff edit on Nov 20, 2026. Practice, not a legal "
                                         "citation."],
        ["Step 7.3", found.text, "✎ Edited by staff · re-checked. Its quotes still pass."],
        ["Step 7.4", "Confirm within 45 days.", "✎ Edited by staff. Its quotes were checked again; 1 passage needs "
                                                "review: ▲1."],  # the same passage as step 7.1, its number kept
        ["Section 7", "Untouched [to be set] text.", "⊘ No authority identified."],  # its only paragraph
    ]
    assert lines(document)[-1] == ("Listed: 4 parts. No authority identified: 1. MDRS practice: 1. "
                                   "Edited by staff: 2.")


def test_appendix_b_says_so_when_every_part_rests_on_a_source(store):
    text = lines(open_docx(word(make_draft(), store)))
    assert text[-1] == "Every part rests on a quoted source, and staff have edited none."


def test_the_product_says_mdrs_practice_never_agency_practice(store, sample):
    lesson = Block(block_id="7.1", kind="step", actor="Program Auditor", text="Draw six files.",
                   basis="practice_lesson", lesson_id="l-1", lesson_date="2026-11-20")
    data = word(with_blocks(make_draft(), 7, [lesson]), store)
    for part in ("word/document.xml", "word/footer1.xml"):
        xml = xml_of(data, part)
        assert b"MDRS practice" in xml and b"Agency practice" not in xml and b"agency practice" not in xml


# a whole real run, and files that must still open cleanly

def test_whole_pipeline_on_the_sample(store, sample):
    document = open_docx(word(checked_sample(sample, store), store))
    body = body_lines(document)
    assert sum("▲" in line for line in body) == 1
    assert sum(review for review, _, _ in passages(document).values()) == 1


def property_order_problems(xml: bytes) -> list[str]:
    """Children of property elements out of the order the file format requires: Word asks to repair those."""
    sequences = {"pPr": PPR, "rPr": RPR, "tblPr": TBLPR, "tcPr": TCPR}
    problems = []
    for element in etree.fromstring(xml).iter():
        name = etree.QName(element).localname
        if name not in sequences or etree.QName(element).namespace != W[1:-1]:
            continue
        ours = [child for child in element if etree.QName(child).namespace == W[1:-1]]
        later = [i for i, child in enumerate(element) if etree.QName(child).namespace != W[1:-1]]
        if later and later[0] < len(ours):  # Word's 2010 additions come after every main element
            problems.append(f"{name}: an addition before a main element")
        order = [f"w:{etree.QName(child).localname}" for child in ours]
        ranks = [sequences[name].index(tag) if tag in sequences[name] else -1 for tag in order]
        if -1 in ranks or ranks != sorted(ranks):
            problems.append(f"{name}: {order}")
    return problems


def assert_clean(data: bytes) -> Document:
    package = zipfile.ZipFile(io.BytesIO(data))
    assert package.testzip() is None
    for part in package.namelist():
        if part.endswith(".xml") and part.startswith("word/"):
            assert property_order_problems(package.read(part)) == [], part
    xml = etree.fromstring(package.read("word/document.xml"))
    starts = [b.get(f"{W}id") for b in xml.iter(f"{W}bookmarkStart")]
    ends = [b.get(f"{W}id") for b in xml.iter(f"{W}bookmarkEnd")]
    names = [b.get(f"{W}name") for b in xml.iter(f"{W}bookmarkStart")]
    assert sorted(starts) == sorted(ends) and len(set(starts)) == len(starts) and len(set(names)) == len(names)
    assert all(len(n) <= 40 for n in names)
    rels = package.read("word/_rels/document.xml.rels").decode()
    R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
    for link in xml.iter(f"{W}hyperlink"):
        assert link.get(f"{W}anchor") in names or f'Id="{link.get(f"{R}id")}"' in rels
    for table in xml.iter(f"{W}tbl"):
        assert table.find(f"{W}tblPr/{W}tblCaption") is not None
        first = table.find(f"{W}tr")
        headed = first.find(f".//{W}pStyle")
        if headed is not None and headed.get(f"{W}val") == "TableHeading":  # a table of data repeats its header
            assert first.find(f"{W}trPr/{W}tblHeader") is not None
        grid = [int(c.get(f"{W}w")) for c in table.find(f"{W}tblGrid")]
        for row in table.iter(f"{W}tr"):
            spans = [int(tc.find(f"{W}tcPr/{W}gridSpan").get(f"{W}val")) if tc.find(f"{W}tcPr/{W}gridSpan")
                     is not None else 1 for tc in row.iter(f"{W}tc")]
            assert sum(spans) == len(grid)
    return open_docx(data)


def long_draft(store, citations: int = 150, big: int = 27) -> Draft:
    """A draft with `citations` found citations, one step holding `big` of them."""
    sections = []
    for source in ("34-cfr-361", "crm-synthetic", "ms-admin-code-32-21", "ms-code-25-65"):
        for section_id, _ in store.list_source(source):
            sections.append(store.get(f"{source}#{section_id}"))

    def cite(n: int) -> Citation:
        section = sections[n % len(sections)]
        words = section.text.split()
        start = (n * 7) % max(1, len(words) - 12)
        return Citation(section_ref=section.ref, quote=" ".join(words[start:start + 12]),
                        label=f"{section.citation} ({section.heading})", check="verified")

    pool = [cite(n) for n in range(citations)]
    steps = [Block(block_id="7.1", kind="step", actor="Program Auditor", text="Check every source listed.",
                   citations=pool[:big], basis="cited")]
    rest = pool[big:]
    for n in range(0, len(rest), 3):
        steps.append(Block(block_id=f"7.{n // 3 + 2}", kind="step", actor="Program Auditor",
                           text=f"Check part {n // 3 + 1} of the file.", citations=rest[n:n + 3], basis="cited"))
    base = make_draft()
    return with_blocks(base, 7, steps)


def test_a_long_draft_with_150_citations_and_a_part_with_27_opens_cleanly(store):
    draft = long_draft(store)
    assert sum(len(b.citations) for b in draft.blocks()) == 150
    document = assert_clean(word(draft, store))
    assert len(passages(document)) == len(number_passages(draft))
    first = next(line for line in styled(document, "Step") if line.startswith("7.1\t"))
    shown = numbers_of(first)
    assert shown[0].startswith("1") and len(shown) < 27  # runs of numbers are ranges


def test_the_finalized_sample_and_an_unusual_draft_open_cleanly(store, sample):
    assert_clean(word(checked_sample(sample, store).model_copy(update={"state": "finalized"}), store, "2026-11-27"))
    base = make_draft(mode="quality")
    ghost = Citation(section_ref="nowhere#1", quote="a quote that is long enough", label="Ghost 1",
                     check="not_verified", reason="section_not_found")
    odd = base.blocks()[0].model_copy(update={"citations": [*base.blocks()[0].citations, ghost],
                                              "edited_by_staff": True})
    note = Block(block_id="7.p9", kind="paragraph", heading="Staff note", text="Ask.", basis="none_identified",
                 edited_by_staff=True)
    draft = with_blocks(base, 7, [odd, note]).model_copy(update={"flags": [
        Flag(flag_id="flag-1", type="open_question", text="Who?", raised_by="writer", resolved=True)]})
    assert_clean(word(draft, store))


@pytest.mark.parametrize("bad", ["\x00", "\x0b", "\x0c", "\x1b[31m", "\ud800", "￿", "￾"])
def test_characters_xml_refuses_do_not_break_the_file(store, bad):
    base = make_draft(title=f"Routine{bad} review")
    step = base.blocks()[0].model_copy(update={"text": f"Check the file.{bad}Then the sheet."})
    flag = Flag(flag_id="flag-1", type="open_question", text=f"Who{bad} signs?", raised_by="writer")
    draft = with_blocks(base, 7, [step]).model_copy(update={"flags": [flag]})
    text = lines(assert_clean(word(draft, store)))
    assert any(line.startswith("7.1\tCheck the file.") and "Then the sheet." in line for line in text)


def test_unusual_characters_and_very_long_words_keep_their_text(store):
    long_word = "Notwithstanding" * 30
    odd = "Résumé ½ — “quotes” <tags> & 'apostrophes' ☃ 😀 العربية עברית é ‍ [to be set]"
    base = make_draft(title=f"Review {odd}")
    step = base.blocks()[0].model_copy(update={"text": f"{odd} {long_word}", "heading": odd})
    flag = Flag(flag_id="flag-1", type="open_question", block_id="7.1", text=f"{odd} {long_word}?",
                raised_by="writer")
    draft = with_blocks(base, 7, [step]).model_copy(update={"flags": [flag]})
    document = assert_clean(word(draft, store))
    text = lines(document)
    assert any(odd in line and long_word in line for line in text)
    assert document.core_properties.title == f"Review {odd}"
    assert long_word in items(document)[1][2]


@pytest.mark.skipif(shutil.which("soffice") is None, reason="LibreOffice is not installed")
def test_libreoffice_opens_the_long_and_the_finalized_file(store, sample, tmp_path):
    files = {"long.docx": word(long_draft(store), store),
             "final.docx": word(checked_sample(sample, store).model_copy(update={"state": "finalized"}), store,
                                "2026-11-27")}
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)
    profile = (tmp_path / "profile").as_uri()
    subprocess.run(["soffice", f"-env:UserInstallation={profile}", "--headless", "--convert-to", "pdf",
                    "--outdir", str(tmp_path), *[str(tmp_path / n) for n in files]],
                   check=True, capture_output=True, timeout=180)
    for name in files:
        pdf = (tmp_path / name).with_suffix(".pdf").read_bytes()
        assert len(re.findall(rb"/Type\s*/Page\b", pdf)) >= 4


# a draft with each kind of open item, for the status tests

def flagged() -> Draft:
    base = make_draft()
    lone = Block(block_id="7.2", kind="step", actor="Program Auditor", text="Pick the sample.", basis="none_identified")
    draft = base.model_copy(update={"sections": [
        s.model_copy(update={"blocks": [*s.blocks, lone]}) if s.number == 7 else s for s in base.sections]})
    return draft.model_copy(update={"flags": [
        Flag(flag_id="flag-1", type="missing_reference", block_id="7.2", text="No authority.", raised_by="code"),
        Flag(flag_id="flag-2", type="open_question", block_id="7.1", text="Who signs?", raised_by="writer"),
        Flag(flag_id="flag-3", type="open_question", text="How often?", raised_by="writer"),
        Flag(flag_id="flag-4", type="open_question", text="Done.", raised_by="writer", resolved=True)]})
