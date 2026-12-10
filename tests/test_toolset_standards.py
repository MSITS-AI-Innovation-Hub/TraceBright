import pytest

from core.sources import Section
from tests.fakeweb import make_run
from toolsets import tools_module


def section(source_id, section_id, citation, heading, text, kind="standard", jurisdiction="professional",
            status="in_force"):
    return Section(source_id=source_id, section_id=section_id, citation=citation, heading=heading, text=text,
                   kind=kind, jurisdiction=jurisdiction, status=status, url="https://www.gao.gov/x", retrieved="2026-11-26")


SECTIONS = [
    section("gao-yellow-book-2024", "3.18", "GAO Government Auditing Standards, ¶ 3.18", "Independence",
            "Auditors should be independent of the audited entity."),
    section("gao-yellow-book-2024", "3.19", "GAO Government Auditing Standards, ¶ 3.19", "Threats", "Threats to independence."),
    section("gao-green-book-2025", "OV1.04", "GAO Standards for Internal Control, ¶ OV1.04", "Overview", "Internal control is a process."),
    section("mspb-policy", "5.1", "MSPB Policy Manual, § 5.1", "Hiring", "Agencies must follow the hiring rules.",
            kind="manual", jurisdiction="mississippi"),
    section("iia-standards", "7.1", "IIA Standard 7.1 Organizational Independence", "Independence index entry",
            "Domain III, Principle 7, Standard 7.1: numbers and titles only.", status="unknown"),
    section("iia-standards", "1110", "IIA Standard 1110 (2017 numbering)", "Organizational Independence (2017)",
            "2017 reference 1110 maps to 2025 Standard 7.1.", status="old_edition"),
]


@pytest.fixture
def run(tmp_path):
    return make_run(tmp_path, SECTIONS)


@pytest.fixture
def standard_paragraph(run):
    return tools_module("standards").make_tools(run)[0]


def test_tool_name(run):
    assert tools_module("standards").make_tools(run)[0].tool_name == "standard_paragraph"


@pytest.mark.parametrize("standard,paragraph,citation", [
    ("Yellow Book", "3.18", "GAO Government Auditing Standards, ¶ 3.18"),
    ("GAGAS", "¶ 3.19", "GAO Government Auditing Standards, ¶ 3.19"),
    ("Green Book", "OV1.04", "GAO Standards for Internal Control, ¶ OV1.04"),
    ("MSPB policy manual", "5.1", "MSPB Policy Manual, § 5.1"),
    ("State Personnel Board", "§ 5.1", "MSPB Policy Manual, § 5.1"),
])
def test_paragraphs_are_read_with_status_and_logged(standard_paragraph, run, standard, paragraph, citation):
    answer = standard_paragraph(standard, paragraph)
    assert f"Citation: {citation}" in answer and "Status: in_force" in answer
    assert len(run.read_log) == 1


def test_missing_paragraph_gives_nearest_in_the_same_standard(standard_paragraph, run):
    answer = standard_paragraph("Yellow Book", "3.99")
    assert "No section found" in answer and "GAO Government Auditing Standards, ¶ 3.1" in answer
    assert "Green Book" not in answer and "MSPB" not in answer
    assert "Text:" not in answer and len(run.read_log) == 0


def test_standard_not_in_the_library(standard_paragraph):
    assert "holds no text of the State Personnel Board State Employee Handbook" in standard_paragraph("MSPB handbook", "2.1")


def test_unknown_standard_and_bad_paragraph(standard_paragraph):
    assert "do not know the standard" in standard_paragraph("ISO 9001", "4.1")
    assert "paragraph must be a number" in standard_paragraph("Yellow Book", "3 18; drop")


def test_iia_returns_the_index_entry_and_says_full_text_is_not_held(standard_paragraph, run):
    answer = standard_paragraph("IIA", "7.1")
    assert "Full text not held" in answer and "numbers and titles only" in answer
    assert "IIA Standard 7.1 Organizational Independence" in answer
    assert "iia-standards#7.1" in run.read_log


def test_iia_2017_number_finds_its_mapping_entry(standard_paragraph):
    answer = standard_paragraph("IIA standards", "1110")
    assert "Status: old_edition" in answer and "maps to 2025 Standard 7.1" in answer


def test_iia_without_an_entry_still_says_full_text_is_not_held(standard_paragraph):
    answer = standard_paragraph("IIA", "9.9")
    assert "Full text not held" in answer and "No index entry" in answer
