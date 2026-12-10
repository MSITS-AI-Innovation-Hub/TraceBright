import json
from pathlib import Path

import pytest

from tests.fakeweb import FakeWeb, load_fixture_sections, make_run, tiny_pdf
from toolsets import tools_module
from toolsets._shared import capture

module = tools_module("mississippi-code")
PDF_URL = "https://www.sos.ms.gov/adminsearch/ACCode/00000347c.pdf"
PDF_LINES = [
    "Chapters", "1.1 General Policies", "1.1.1 Nondiscrimination", "1.1.4 Case File Documentation",
    "1.1.5 Cost Effective Service Provision",
    "1.1.1 Nondiscrimination", "MDRS shall not discriminate against any person.",
    "1.1.4 Case File Documentation", "A case file must be kept for each client.",
    "The counselor records all decisions.",
    "1.1.5 Cost Effective Service Provision", "Services must be cost effective.",
]


@pytest.fixture
def web(monkeypatch):
    fake = FakeWeb()
    monkeypatch.setattr(capture, "_transport", fake)
    monkeypatch.setattr(capture, "today", lambda: "2026-11-27")
    return fake


@pytest.fixture
def run(tmp_path):
    return make_run(tmp_path, load_fixture_sections())


@pytest.fixture
def tools(run):
    admin, code = module.make_tools(run)
    return admin, code


def test_tool_names(run):
    assert [t.tool_name for t in module.make_tools(run)] == ["ms_admin_code", "ms_code_section"]


def test_admin_rule_is_read_from_the_library_first(web, tools, run):
    answer = tools[0](32, 21, "1.1.4")
    assert "Case File Documentation" in answer and "A case file must be maintained" in answer
    assert "Status: unknown" in answer and "Part 10 was adopted in 2022" in answer
    assert web.calls == []
    assert "ms-admin-code-32-21#1.1.4" in run.read_log


def test_admin_part_without_rule_lists_rules(web, tools, run):
    answer = tools[0](32, 21)
    assert "Rule 1.1.4: Case File Documentation" in answer
    assert len(run.read_log) == 0
    assert "holds no rules" in tools[0](32, 99)


def test_refresh_downloads_the_pdf_and_saves_the_rule(web, tools, run):
    web.add(PDF_URL, tiny_pdf(PDF_LINES), content_type="application/pdf")
    answer = tools[0](32, 21, "1.1.4", refresh=True)
    assert "The counselor records all decisions." in answer
    assert "Cost Effective" not in answer.split("Text:")[1]
    assert "Citation: Miss. Admin. Code, Title 32, Part 21, Rule 1.1.4" in answer
    ref = next(line for line in answer.splitlines() if line.startswith("Section ref:")).split(": ")[1]
    saved = run.store.get(ref)
    assert saved.origin == "web_found" and saved.url == PDF_URL and saved.kind == "rule"
    assert saved.jurisdiction == "mississippi" and ref in run.read_log


def test_rule_not_stored_is_taken_from_the_pdf(web, tools, run):
    web.add(PDF_URL, tiny_pdf(PDF_LINES), content_type="application/pdf")
    answer = tools[0](32, 21, "1.1.5")
    assert "Services must be cost effective." in answer and "Not in the library" in answer


def test_rule_missing_from_the_pdf(web, tools):
    web.add(PDF_URL, tiny_pdf(PDF_LINES), content_type="application/pdf")
    assert "has no Rule 9.9.9" in tools[0](32, 21, "9.9.9")


def test_refresh_with_the_site_down_shows_the_stored_copy(web, tools, monkeypatch):
    def down(url, **kwargs):
        raise OSError("down")

    monkeypatch.setattr(capture, "_transport", down)
    answer = tools[0](32, 21, "1.1.4", refresh=True)
    assert "did not respond" in answer and "A case file must be maintained" in answer


def test_part_without_an_address(web, tools):
    answer = tools[0](32, 101, "1.1")
    assert "no Secretary of State PDF address" in answer


def test_bad_rule_is_refused(web, tools):
    assert "number such as 1.1.4" in tools[0](32, 21, "../x")
    assert web.calls == []


def test_extract_rule_picks_the_body_not_the_table_of_contents():
    text = "\n".join(PDF_LINES)
    heading, body = module.extract_rule(text, "1.1.4")
    assert heading == "1.1.4 Case File Documentation"
    assert body.endswith("The counselor records all decisions.")
    _, parent = module.extract_rule("1.1 General\nintro\n1.1.1 One\ntext one\n1.2 Next\nother", "1.1")
    assert "text one" in parent and "other" not in parent
    assert module.extract_rule(text, "7.7") is None
    _, dotted = module.extract_rule("1.1.4. Case File\nbody four\n1.1.5. Data\nbody five", "1.1.4")
    assert "body four" in dotted and "body five" not in dotted


def test_code_section_is_stored_2013_text_with_a_notice(web, tools, run):
    answer = tools[1]("§ 25-65-9")
    assert "Citation: Mississippi Code § 25-65-9" in answer
    assert "Status: old_edition" in answer and "2013 edition" in answer
    assert "flagged" in answer
    assert "ms-code-25-65#25-65-9" in run.read_log
    assert web.calls == []


def test_unknown_code_section_gives_nearest(web, tools):
    answer = tools[1]("25-65-99")
    assert "does not hold" in answer and "Mississippi Code § 25-65" in answer
    assert "must look like" in tools[1]("hello")


def test_addresses_file_matches_the_library_url_lines():
    library = Path(__file__).parents[1] / "library"
    if not library.exists():
        pytest.skip("the library folder is not here")
    assert module_build().build(library) == json.loads(module.ADDRESSES.read_text(encoding="utf-8"))


def module_build():
    import importlib
    return importlib.import_module("toolsets.mississippi-code.build_pdf_addresses")


def test_every_address_is_an_official_site():
    for key, entry in module.pdf_addresses().items():
        assert entry["url"] is None or capture.url_allowed(entry["url"]), key
    assert module.pdf_addresses()["32-21"]["url"] == PDF_URL


@pytest.mark.live
def test_live_refresh_of_a_rule_from_the_secretary_of_state_pdf(tmp_path):
    run = make_run(tmp_path, load_fixture_sections())
    answer = module.make_tools(run)[0](32, 21, "1.1.4", refresh=True)
    assert "A case file must be maintained" in answer and "Section ref: capture-" in answer
